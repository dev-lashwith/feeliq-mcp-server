from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .admin_security import (
    ADMIN_SESSION_HOURS,
    MCP_KEY_PREFIX,
    audit_admin_action,
    authenticate_mcp_key,
    hash_password,
    token_hash,
    utc_now,
    utc_stamp,
    verify_password,
)
from .database import database


router = APIRouter(prefix="/admin", tags=["Admin"])
bearer = HTTPBearer(auto_error=False, scheme_name="Admin session")


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    notes: str = Field(default="", max_length=500)


class UserStatusUpdate(BaseModel):
    is_active: bool


class KeyCreate(BaseModel):
    user_id: str
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    scope: str = Field(default="approve", pattern="^(read|extract|approve)$")
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=10000)


class KeyTestRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=512)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


def _require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Admin sign-in required.", headers={"WWW-Authenticate": "Bearer"})
    digest = token_hash(credentials.credentials)
    with database() as connection:
        row = connection.execute(
            """SELECT u.id, u.email, u.display_name, u.is_active, s.expires_at, s.token_hash
               FROM admin_sessions s JOIN admin_users u ON u.id = s.admin_user_id
               WHERE s.token_hash = ?""",
            (digest,),
        ).fetchone()
    if not row or not row["is_active"]:
        raise HTTPException(status_code=401, detail="Admin session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"})
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        expires_at = utc_now() - timedelta(seconds=1)
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=utc_now().tzinfo)
    if expires_at <= utc_now():
        with database() as connection:
            connection.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (digest,))
        raise HTTPException(status_code=401, detail="Admin session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"})
    return {"id": row["id"], "email": row["email"], "display_name": row["display_name"], "token_hash": row["token_hash"]}


def _valid_email(value: str) -> str:
    email = value.strip().lower()
    if not re.fullmatch(r"[^\s@]+@(?:localhost|(?:[^\s@.]+\.)+[^\s@.]+)", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return email


@router.get("/bootstrap-status", summary="Check admin setup status")
async def bootstrap_status() -> dict:
    with database() as connection:
        count = connection.execute("SELECT COUNT(*) AS count FROM admin_users WHERE is_active = 1").fetchone()["count"]
    return {"admin_configured": count > 0}


@router.post("/login", summary="Sign in to the admin dashboard")
async def login(payload: LoginRequest) -> dict:
    email = _valid_email(payload.email)
    with database() as connection:
        user = connection.execute(
            "SELECT id, email, display_name, password_hash FROM admin_users WHERE email = ? AND is_active = 1",
            (email,),
        ).fetchone()
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    raw_token = secrets.token_urlsafe(40)
    expires_at = utc_stamp(utc_now() + timedelta(hours=ADMIN_SESSION_HOURS))
    with database() as connection:
        connection.execute(
            "INSERT INTO admin_sessions(token_hash, admin_user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash(raw_token), user["id"], expires_at),
        )
        connection.execute("UPDATE admin_users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?", (user["id"],))
    audit_admin_action(user["id"], "admin.login", "admin_user", str(user["id"]))
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "admin": {"id": user["id"], "email": user["email"], "display_name": user["display_name"]},
    }


@router.get("/me", summary="Get the signed-in admin")
async def get_me(admin: dict = Depends(_require_admin)) -> dict:
    return {"id": admin["id"], "email": admin["email"], "display_name": admin["display_name"]}


@router.post("/logout", summary="Sign out this admin session")
async def logout(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        connection.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (admin["token_hash"],))
    audit_admin_action(admin["id"], "admin.logout", "admin_user", str(admin["id"]))
    return {"signed_out": True}


@router.post("/password", summary="Change the admin password")
async def change_password(payload: PasswordChange, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT password_hash FROM admin_users WHERE id = ?", (admin["id"],)).fetchone()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(status_code=403, detail="Current password is incorrect.")

    raw_token = secrets.token_urlsafe(40)
    expires_at = utc_stamp(utc_now() + timedelta(hours=ADMIN_SESSION_HOURS))
    digest = token_hash(raw_token)
    with database() as connection:
        connection.execute("UPDATE admin_users SET password_hash = ? WHERE id = ?", (hash_password(payload.new_password), admin["id"]))
        connection.execute("DELETE FROM admin_sessions WHERE admin_user_id = ?", (admin["id"],))
        connection.execute(
            "INSERT INTO admin_sessions(token_hash, admin_user_id, expires_at) VALUES (?, ?, ?)",
            (digest, admin["id"], expires_at),
        )
    audit_admin_action(admin["id"], "admin.password_changed", "admin_user", str(admin["id"]))
    return {"access_token": raw_token, "token_type": "bearer", "expires_at": expires_at}


@router.get("/metrics", summary="Get dashboard metrics")
async def metrics(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        counts = connection.execute(
            """SELECT
                 (SELECT COUNT(*) FROM api_users WHERE is_active = 1) AS active_users,
                 (SELECT COUNT(*) FROM api_keys WHERE status = 'active'
                    AND (expires_at IS NULL OR expires_at > ?)
                    AND user_id IN (SELECT id FROM api_users WHERE is_active = 1)) AS active_keys,
                 (SELECT COUNT(*) FROM api_activity WHERE created_at >= datetime('now', '-24 hours')) AS tool_calls_24h,
                 (SELECT COUNT(*) FROM api_activity WHERE success = 0
                    AND created_at >= datetime('now', '-24 hours')) AS failed_calls_24h,
                 (SELECT MAX(created_at) FROM api_activity) AS last_api_activity""",
            (utc_stamp(),),
        ).fetchone()
        top_keys = connection.execute(
            """SELECT k.id, k.name, k.key_prefix, k.usage_count, u.name AS user_name,
                      COALESCE(SUM(CASE WHEN a.created_at >= datetime('now', '-24 hours') THEN 1 ELSE 0 END), 0) AS calls_24h
               FROM api_keys k JOIN api_users u ON u.id = k.user_id
               LEFT JOIN api_activity a ON a.api_key_id = k.id
               WHERE k.status = 'active' AND u.is_active = 1
               GROUP BY k.id ORDER BY calls_24h DESC, k.usage_count DESC LIMIT 8"""
        ).fetchall()
        hourly = connection.execute(
            """SELECT strftime('%Y-%m-%d %H:00', created_at) AS hour,
                      COUNT(*) AS calls, SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failed
               FROM api_activity WHERE created_at >= datetime('now', '-24 hours')
               GROUP BY hour ORDER BY hour"""
        ).fetchall()
    return {**dict(counts), "top_keys": [dict(row) for row in top_keys], "hourly_usage": [dict(row) for row in hourly]}


@router.get("/users", summary="List API users")
async def list_users(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        rows = connection.execute(
            """SELECT u.id, u.name, u.email, u.notes, u.is_active, u.created_at, u.updated_at,
                      COUNT(DISTINCT CASE WHEN k.status = 'active' AND (k.expires_at IS NULL OR datetime(k.expires_at) > CURRENT_TIMESTAMP) THEN k.id END) AS active_key_count,
                      COALESCE(SUM(k.usage_count), 0) AS total_calls
               FROM api_users u LEFT JOIN api_keys k ON k.user_id = u.id
               GROUP BY u.id ORDER BY u.created_at DESC"""
        ).fetchall()
    return {"users": [dict(row) for row in rows]}


@router.post("/users", status_code=201, summary="Create an API user")
async def create_user(payload: UserCreate, admin: dict = Depends(_require_admin)) -> dict:
    email = _valid_email(payload.email)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank.")
    user_id = str(uuid.uuid4())
    try:
        with database() as connection:
            connection.execute(
                "INSERT INTO api_users(id, name, email, notes) VALUES (?, ?, ?, ?)",
                (user_id, name, email, payload.notes.strip()),
            )
    except Exception as error:
        if "UNIQUE constraint failed" in str(error):
            raise HTTPException(status_code=409, detail="An API user with that email already exists.") from error
        raise
    audit_admin_action(admin["id"], "api_user.created", "api_user", user_id)
    return {"id": user_id, "name": name, "email": email, "notes": payload.notes.strip(), "is_active": True}


@router.patch("/users/{user_id}", summary="Activate or suspend an API user")
async def update_user(user_id: str, payload: UserStatusUpdate, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT id FROM api_users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="API user not found.")
        connection.execute(
            "UPDATE api_users SET is_active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (int(payload.is_active), user_id),
        )
        if not payload.is_active:
            connection.execute(
                "UPDATE api_keys SET status = 'revoked', revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND status = 'active'",
                (user_id,),
            )
        updated = connection.execute(
            "SELECT id, name, email, notes, is_active, created_at, updated_at FROM api_users WHERE id = ?", (user_id,)
        ).fetchone()
    audit_admin_action(admin["id"], "api_user.activated" if payload.is_active else "api_user.suspended", "api_user", user_id)
    return dict(updated)


@router.get("/keys", summary="List API keys without exposing their secrets")
async def list_keys(
    user_id: str | None = None,
    status: str | None = Query(default=None, pattern="^(active|revoked)$"),
    admin: dict = Depends(_require_admin),
) -> dict:
    clauses: list[str] = []
    params: list[object] = []
    if user_id:
        clauses.append("k.user_id = ?")
        params.append(user_id)
    if status:
        clauses.append("k.status = ?")
        params.append(status)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        rows = connection.execute(
            f"""SELECT k.id, k.user_id, u.name AS user_name, u.email AS user_email,
                       k.name, k.key_prefix, k.status, k.scope, k.rate_limit_per_min,
                       k.usage_count, k.expires_at, k.last_used_at, k.created_at, k.revoked_at
                FROM api_keys k JOIN api_users u ON u.id = k.user_id {where}
                ORDER BY k.created_at DESC""",
            params,
        ).fetchall()
    return {"keys": [dict(row) for row in rows]}


@router.post("/keys/test", summary="Check whether an API key is accepted by MCP")
async def test_key(payload: KeyTestRequest, admin: dict = Depends(_require_admin)) -> dict:
    secret = payload.api_key.strip()
    authenticated = authenticate_mcp_key(secret)
    if not authenticated:
        return {
            "valid": False,
            "message": "This key is invalid, expired, revoked, or belongs to a suspended user.",
        }
    with database() as connection:
        row = connection.execute(
            """SELECT k.name AS key_name, k.key_prefix, k.scope, k.rate_limit_per_min, k.expires_at,
                      u.name AS user_name, u.email AS user_email
               FROM api_keys k JOIN api_users u ON u.id = k.user_id WHERE k.id = ? AND u.id = ?""",
            (authenticated["key_id"], authenticated["user_id"]),
        ).fetchone()
    if not row:
        return {"valid": False, "message": "This key is no longer available."}
    audit_admin_action(admin["id"], "api_key.tested", "api_key", authenticated["key_id"])
    return {"valid": True, "message": "This key is currently accepted by the MCP server.", **dict(row)}


@router.post("/keys", status_code=201, summary="Generate a new MCP API key")
async def create_key(payload: KeyCreate, admin: dict = Depends(_require_admin)) -> dict:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Key label cannot be blank.")
    with database() as connection:
        user = connection.execute("SELECT id, is_active FROM api_users WHERE id = ?", (payload.user_id,)).fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="API user not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=409, detail="Activate the API user before issuing a key.")

    secret = f"{MCP_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_id = str(uuid.uuid4())
    prefix = secret[:24]
    expires_at = utc_stamp(utc_now() + timedelta(days=payload.expires_in_days)) if payload.expires_in_days else None
    with database() as connection:
        connection.execute(
            """INSERT INTO api_keys(id, user_id, name, key_prefix, key_hash, expires_at, scope, rate_limit_per_min)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (key_id, payload.user_id, name, prefix, token_hash(secret), expires_at, payload.scope, payload.rate_limit_per_min),
        )
    audit_admin_action(admin["id"], "api_key.created", "api_key", key_id)
    return {
        "id": key_id,
        "user_id": payload.user_id,
        "name": name,
        "key_prefix": prefix,
        "api_key": secret,
        "scope": payload.scope,
        "rate_limit_per_min": payload.rate_limit_per_min,
        "expires_at": expires_at,
        "created_at": utc_stamp(),
        "message": "Copy this key now. Its secret is shown only once.",
    }


@router.post("/keys/{key_id}/revoke", summary="Revoke an MCP API key")
async def revoke_key(key_id: str, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        key = connection.execute("SELECT id, status FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if not key:
            raise HTTPException(status_code=404, detail="API key not found.")
        if key["status"] == "active":
            connection.execute(
                "UPDATE api_keys SET status = 'revoked', revoked_at = CURRENT_TIMESTAMP WHERE id = ?", (key_id,)
            )
    audit_admin_action(admin["id"], "api_key.revoked", "api_key", key_id)
    return {"id": key_id, "status": "revoked"}


@router.get("/usage", summary="Review API usage and activity")
async def usage(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    with database() as connection:
        rows = connection.execute(
            """SELECT event_id, event_kind, actor, key_prefix, action, success, duration_ms, created_at
               FROM (
                 SELECT 'api-' || a.id AS event_id, 'MCP tool' AS event_kind,
                        u.name AS actor, k.key_prefix AS key_prefix, a.tool_name AS action,
                        a.success AS success, a.duration_ms AS duration_ms, a.created_at AS created_at
                 FROM api_activity a
                 LEFT JOIN api_users u ON u.id = a.user_id
                 LEFT JOIN api_keys k ON k.id = a.api_key_id
                 UNION ALL
                 SELECT 'admin-' || l.id AS event_id, 'Admin action' AS event_kind,
                        COALESCE(u.display_name, u.email, 'Administrator') AS actor,
                        '' AS key_prefix, l.action AS action, 1 AS success, 0 AS duration_ms,
                        l.created_at AS created_at
                 FROM admin_audit l LEFT JOIN admin_users u ON u.id = l.admin_user_id
               ) ORDER BY created_at DESC, event_id DESC LIMIT ? OFFSET ?""",
            (limit, offset),
        ).fetchall()
    return {"activities": [dict(row) for row in rows], "limit": limit, "offset": offset}
