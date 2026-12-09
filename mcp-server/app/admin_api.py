from __future__ import annotations

import csv
import io
import re
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .admin_security import (
    ADMIN_SESSION_HOURS,
    MCP_KEY_PREFIX,
    audit_admin_action,
    authenticate_mcp_key,
    check_login_lockout,
    clear_login_failures,
    extract_client_ip,
    hash_password,
    invalidate_auth_cache,
    key_digest,
    needs_password_rehash,
    parse_allowed_cidrs,
    record_login_failure,
    token_hash,
    utc_now,
    utc_stamp,
    verify_password,
)
from .config import (
    ADMIN_LOGIN_LOCKOUT_MINUTES,
    ADMIN_LOGIN_MAX_ATTEMPTS,
    AUTH_CACHE_TTL_SECONDS,
    MCP_KEY_PEPPER,
    MCP_RATE_LIMIT_PER_MIN,
    TRUST_PROXY_HEADERS,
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


class UserUpdate(BaseModel):
    is_active: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=500)


UserStatusUpdate = UserUpdate


class KeyCreate(BaseModel):
    user_id: str
    name: str = Field(min_length=1, max_length=100)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    scope: str = Field(default="approve", pattern="^(read|extract|approve)$")
    rate_limit_per_min: int | None = Field(default=None, ge=1, le=10000)
    allowed_cidrs: str = Field(default="", max_length=1000)


class KeyUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    scope: str | None = Field(default=None, pattern="^(read|extract|approve)$")
    rate_limit_per_min: int | None = Field(default=None, ge=0, le=10000)
    clear_rate_limit: bool = False
    allowed_cidrs: str | None = Field(default=None, max_length=1000)


class KeyRotateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    grace_minutes: int = Field(default=0, ge=0, le=10080)


class KeyTestRequest(BaseModel):
    api_key: str = Field(min_length=1, max_length=512)


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class AdminUserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=12, max_length=256)
    role: str = Field(default="admin", pattern="^(superadmin|admin)$")


class AdminUserUpdate(BaseModel):
    is_active: bool | None = None
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    role: str | None = Field(default=None, pattern="^(superadmin|admin)$")


def _require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Admin sign-in required.", headers={"WWW-Authenticate": "Bearer"})
    digest = token_hash(credentials.credentials)
    with database() as connection:
        row = connection.execute(
            """SELECT u.id, u.email, u.display_name, u.is_active, COALESCE(u.role, 'admin') AS role,
                      s.expires_at, s.token_hash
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
    with database() as connection:
        connection.execute("UPDATE admin_sessions SET last_seen_at = CURRENT_TIMESTAMP WHERE token_hash = ?", (digest,))
    return {
        "id": row["id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "role": row["role"],
        "token_hash": row["token_hash"],
    }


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
async def login(request: Request, payload: LoginRequest) -> dict:
    email = _valid_email(payload.email)
    client_ip = extract_client_ip(request)
    user_agent = (request.headers.get("user-agent") or "")[:300]
    locked, retry_after = check_login_lockout(email, client_ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed sign-in attempts. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
    with database() as connection:
        user = connection.execute(
            "SELECT id, email, display_name, password_hash, COALESCE(role, 'admin') AS role FROM admin_users WHERE email = ? AND is_active = 1",
            (email,),
        ).fetchone()
    if not user or not verify_password(payload.password, user["password_hash"]):
        now_locked, lock_retry = record_login_failure(email, client_ip)
        audit_admin_action(user["id"] if user else None, "admin.login_failed", "admin_user", email)
        if now_locked:
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed sign-in attempts. Locked for {lock_retry} seconds.",
                headers={"Retry-After": str(lock_retry)},
            )
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")

    clear_login_failures(email, client_ip)
    raw_token = secrets.token_urlsafe(40)
    now = utc_now()
    expires_at = utc_stamp(now + timedelta(hours=ADMIN_SESSION_HOURS))
    with database() as connection:
        if needs_password_rehash(user["password_hash"]):
            connection.execute(
                "UPDATE admin_users SET password_hash = ? WHERE id = ?",
                (hash_password(payload.password), user["id"]),
            )
        connection.execute(
            "DELETE FROM admin_sessions WHERE admin_user_id = ? AND expires_at <= ?",
            (user["id"], utc_stamp(now)),
        )
        connection.execute(
            """INSERT INTO admin_sessions(token_hash, admin_user_id, expires_at, ip_address, user_agent, last_seen_at)
               VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            (token_hash(raw_token), user["id"], expires_at, client_ip, user_agent),
        )
        connection.execute("UPDATE admin_users SET last_login_at = CURRENT_TIMESTAMP WHERE id = ?", (user["id"],))
    audit_admin_action(user["id"], "admin.login", "admin_user", str(user["id"]))
    return {
        "access_token": raw_token,
        "token_type": "bearer",
        "expires_at": expires_at,
        "admin": {
            "id": user["id"],
            "email": user["email"],
            "display_name": user["display_name"],
            "role": user["role"],
        },
    }


@router.get("/me", summary="Get the signed-in admin")
async def get_me(admin: dict = Depends(_require_admin)) -> dict:
    return {
        "id": admin["id"],
        "email": admin["email"],
        "display_name": admin["display_name"],
        "role": admin.get("role", "admin"),
    }


@router.get("/sessions", summary="List active admin sessions")
async def list_sessions(admin: dict = Depends(_require_admin)) -> dict:
    now_iso = utc_stamp()
    with database() as connection:
        rows = connection.execute(
            """SELECT token_hash, ip_address, user_agent, expires_at, created_at, last_seen_at
               FROM admin_sessions
               WHERE admin_user_id = ? AND expires_at > ?
               ORDER BY COALESCE(last_seen_at, created_at) DESC""",
            (admin["id"], now_iso),
        ).fetchall()
    sessions = [
        {
            "is_current": row["token_hash"] == admin["token_hash"],
            "ip_address": row["ip_address"] or "",
            "user_agent": row["user_agent"] or "",
            "expires_at": row["expires_at"],
            "created_at": row["created_at"],
            "last_seen_at": row["last_seen_at"],
        }
        for row in rows
    ]
    return {"sessions": sessions}


@router.post("/logout", summary="Sign out this admin session")
async def logout(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        connection.execute("DELETE FROM admin_sessions WHERE token_hash = ?", (admin["token_hash"],))
    audit_admin_action(admin["id"], "admin.logout", "admin_user", str(admin["id"]))
    return {"signed_out": True}


@router.post("/logout-all", summary="Revoke all admin sessions for this account")
async def logout_all(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM admin_sessions WHERE admin_user_id = ?", (admin["id"],))
        revoked = cursor.rowcount
    audit_admin_action(admin["id"], "admin.logout_all", "admin_user", str(admin["id"]))
    return {"signed_out_all": True, "revoked_sessions": revoked}


@router.post("/password", summary="Change the admin password")
async def change_password(request: Request, payload: PasswordChange, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT password_hash FROM admin_users WHERE id = ?", (admin["id"],)).fetchone()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(status_code=403, detail="Current password is incorrect.")

    raw_token = secrets.token_urlsafe(40)
    expires_at = utc_stamp(utc_now() + timedelta(hours=ADMIN_SESSION_HOURS))
    digest = token_hash(raw_token)
    client_ip = extract_client_ip(request)
    user_agent = (request.headers.get("user-agent") or "")[:300]
    with database() as connection:
        connection.execute("UPDATE admin_users SET password_hash = ? WHERE id = ?", (hash_password(payload.new_password), admin["id"]))
        connection.execute("DELETE FROM admin_sessions WHERE admin_user_id = ?", (admin["id"],))
        connection.execute(
            """INSERT INTO admin_sessions(token_hash, admin_user_id, expires_at, ip_address, user_agent, last_seen_at)
               VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)""",
            (digest, admin["id"], expires_at, client_ip, user_agent),
        )
    audit_admin_action(admin["id"], "admin.password_changed", "admin_user", str(admin["id"]))
    return {"access_token": raw_token, "token_type": "bearer", "expires_at": expires_at}


@router.get("/metrics", summary="Get dashboard metrics")
async def metrics(admin: dict = Depends(_require_admin)) -> dict:
    now = utc_now()
    now_iso = utc_stamp(now)
    soon_iso = utc_stamp(now + timedelta(days=14))
    with database() as connection:
        counts = connection.execute(
            """SELECT
                 (SELECT COUNT(*) FROM api_users WHERE is_active = 1) AS active_users,
                 (SELECT COUNT(*) FROM api_users) AS total_users,
                 (SELECT COUNT(*) FROM api_keys WHERE status = 'active'
                    AND (expires_at IS NULL OR expires_at > ?)
                    AND user_id IN (SELECT id FROM api_users WHERE is_active = 1)) AS active_keys,
                 (SELECT COUNT(*) FROM api_keys) AS total_keys,
                 (SELECT COUNT(*) FROM api_keys WHERE status = 'active'
                    AND expires_at IS NOT NULL AND expires_at > ? AND expires_at <= ?) AS expiring_soon_keys,
                 (SELECT COUNT(*) FROM api_activity WHERE created_at >= datetime('now', '-24 hours')) AS tool_calls_24h,
                 (SELECT COUNT(*) FROM api_activity WHERE success = 0
                    AND created_at >= datetime('now', '-24 hours')) AS failed_calls_24h,
                 (SELECT ROUND(COALESCE(AVG(duration_ms), 0), 1) FROM api_activity
                    WHERE created_at >= datetime('now', '-24 hours')) AS avg_duration_ms_24h,
                 (SELECT COUNT(*) FROM admin_sessions WHERE expires_at > ?) AS active_sessions,
                 (SELECT COUNT(*) FROM admin_login_attempts WHERE locked_until IS NOT NULL AND locked_until > ?) AS locked_attempts,
                 (SELECT MAX(created_at) FROM api_activity) AS last_api_activity""",
            (now_iso, now_iso, soon_iso, now_iso, now_iso),
        ).fetchone()
        top_keys = connection.execute(
            """SELECT k.id, k.name, k.key_prefix, k.scope, k.usage_count, u.name AS user_name,
                      COALESCE(SUM(CASE WHEN a.created_at >= datetime('now', '-24 hours') THEN 1 ELSE 0 END), 0) AS calls_24h
               FROM api_keys k JOIN api_users u ON u.id = k.user_id
               LEFT JOIN api_activity a ON a.api_key_id = k.id
               WHERE k.status = 'active' AND u.is_active = 1
               GROUP BY k.id ORDER BY calls_24h DESC, k.usage_count DESC LIMIT 8"""
        ).fetchall()
        top_tools = connection.execute(
            """SELECT tool_name,
                      COUNT(*) AS calls_24h,
                      SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failed_24h,
                      ROUND(COALESCE(AVG(duration_ms), 0), 1) AS avg_ms
               FROM api_activity
               WHERE created_at >= datetime('now', '-24 hours')
               GROUP BY tool_name
               ORDER BY calls_24h DESC
               LIMIT 8"""
        ).fetchall()
        hourly = connection.execute(
            """SELECT strftime('%Y-%m-%d %H:00', created_at) AS hour,
                      COUNT(*) AS calls, SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END) AS failed
               FROM api_activity WHERE created_at >= datetime('now', '-24 hours')
               GROUP BY hour ORDER BY hour"""
        ).fetchall()
    return {
        **dict(counts),
        "top_keys": [dict(row) for row in top_keys],
        "top_tools": [dict(row) for row in top_tools],
        "hourly_usage": [dict(row) for row in hourly],
    }


@router.get("/users", summary="List API users")
async def list_users(
    q: str = Query(default="", max_length=120),
    status: str | None = Query(default=None, pattern="^(active|suspended)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    clauses: list[str] = []
    params: list[object] = []
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(u.name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(u.notes) LIKE ?)")
        params.extend([like, like, like])
    if status == "active":
        clauses.append("u.is_active = 1")
    elif status == "suspended":
        clauses.append("u.is_active = 0")
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total = connection.execute(f"SELECT COUNT(*) AS total FROM api_users u {where}", params).fetchone()["total"]
        rows = connection.execute(
            f"""SELECT u.id, u.name, u.email, u.notes, u.is_active, u.created_at, u.updated_at,
                       COUNT(DISTINCT CASE WHEN k.status = 'active' AND (k.expires_at IS NULL OR datetime(k.expires_at) > CURRENT_TIMESTAMP) THEN k.id END) AS active_key_count,
                       COALESCE(SUM(k.usage_count), 0) AS total_calls
                FROM api_users u LEFT JOIN api_keys k ON k.user_id = u.id
                {where}
                GROUP BY u.id ORDER BY u.created_at DESC LIMIT ? OFFSET ?""",
            [*params, limit, offset],
        ).fetchall()
    return {"users": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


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


@router.patch("/users/{user_id}", summary="Update, activate, or suspend an API user")
async def update_user(user_id: str, payload: UserUpdate, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT id, name, notes, is_active FROM api_users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="API user not found.")
        next_name = payload.name.strip() if payload.name is not None else row["name"]
        if not next_name:
            raise HTTPException(status_code=422, detail="Name cannot be blank.")
        next_notes = payload.notes.strip() if payload.notes is not None else row["notes"]
        next_active = int(payload.is_active) if payload.is_active is not None else row["is_active"]
        connection.execute(
            "UPDATE api_users SET name = ?, notes = ?, is_active = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (next_name, next_notes, next_active, user_id),
        )
        if payload.is_active is False:
            connection.execute(
                "UPDATE api_keys SET status = 'revoked', revoked_at = CURRENT_TIMESTAMP WHERE user_id = ? AND status = 'active'",
                (user_id,),
            )
        updated = connection.execute(
            "SELECT id, name, email, notes, is_active, created_at, updated_at FROM api_users WHERE id = ?", (user_id,)
        ).fetchone()
    invalidate_auth_cache(user_id=user_id)
    if payload.is_active is not None and payload.is_active != bool(row["is_active"]):
        action = "api_user.activated" if payload.is_active else "api_user.suspended"
    else:
        action = "api_user.updated"
    audit_admin_action(admin["id"], action, "api_user", user_id)
    return dict(updated)


@router.get("/keys", summary="List API keys without exposing their secrets")
async def list_keys(
    user_id: str | None = None,
    status: str | None = Query(default=None, pattern="^(active|revoked)$"),
    scope: str | None = Query(default=None, pattern="^(read|extract|approve)$"),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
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
    if scope:
        clauses.append("k.scope = ?")
        params.append(scope)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append(
            "(LOWER(k.name) LIKE ? OR LOWER(k.key_prefix) LIKE ? OR LOWER(u.name) LIKE ? OR LOWER(u.email) LIKE ? OR LOWER(COALESCE(k.allowed_cidrs, '')) LIKE ?)"
        )
        params.extend([like, like, like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total = connection.execute(
            f"SELECT COUNT(*) AS total FROM api_keys k JOIN api_users u ON u.id = k.user_id {where}",
            params,
        ).fetchone()["total"]
        rows = connection.execute(
            f"""SELECT k.id, k.user_id, u.name AS user_name, u.email AS user_email,
                       k.name, k.key_prefix, k.status, k.scope, k.rate_limit_per_min,
                       k.allowed_cidrs, k.rotated_from_id,
                       k.usage_count, k.expires_at, k.last_used_at, k.created_at, k.revoked_at
                FROM api_keys k JOIN api_users u ON u.id = k.user_id {where}
                ORDER BY k.created_at DESC LIMIT ? OFFSET ?""",
            [*params, limit, offset],
        ).fetchall()
    return {"keys": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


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
    try:
        normalized_cidrs = parse_allowed_cidrs(payload.allowed_cidrs)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=f"Invalid CIDR or IP allowlist entry: {error}") from error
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
            """INSERT INTO api_keys(id, user_id, name, key_prefix, key_hash, expires_at, scope, rate_limit_per_min, allowed_cidrs)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                key_id,
                payload.user_id,
                name,
                prefix,
                key_digest(secret),
                expires_at,
                payload.scope,
                payload.rate_limit_per_min,
                normalized_cidrs,
            ),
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
        "allowed_cidrs": normalized_cidrs,
        "expires_at": expires_at,
        "created_at": utc_stamp(),
        "message": "Copy this key now. Its secret is shown only once.",
    }


@router.post("/keys/{key_id}/rotate", status_code=201, summary="Rotate an active MCP API key")
async def rotate_key(key_id: str, payload: KeyRotateRequest | None = None, admin: dict = Depends(_require_admin)) -> dict:
    options = payload or KeyRotateRequest()
    now = utc_now()
    with database() as connection:
        existing = connection.execute(
            """SELECT k.id, k.user_id, k.name, k.status, k.scope, k.rate_limit_per_min,
                      k.expires_at, k.allowed_cidrs, u.is_active AS user_active
               FROM api_keys k JOIN api_users u ON u.id = k.user_id
               WHERE k.id = ?""",
            (key_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        if existing["status"] != "active":
            raise HTTPException(status_code=409, detail="Only active API keys can be rotated.")
        if not existing["user_active"]:
            raise HTTPException(status_code=409, detail="Activate the API user before rotating a key.")

        new_name = (options.name if options.name is not None else existing["name"]).strip()
        if not new_name:
            raise HTTPException(status_code=422, detail="Key label cannot be blank.")

        new_secret = f"{MCP_KEY_PREFIX}{secrets.token_urlsafe(32)}"
        new_key_id = str(uuid.uuid4())
        new_prefix = new_secret[:24]
        connection.execute(
            """INSERT INTO api_keys(
                   id, user_id, name, key_prefix, key_hash, expires_at, scope,
                   rate_limit_per_min, allowed_cidrs, rotated_from_id
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                new_key_id,
                existing["user_id"],
                new_name,
                new_prefix,
                key_digest(new_secret),
                existing["expires_at"],
                existing["scope"],
                existing["rate_limit_per_min"],
                existing["allowed_cidrs"] or "",
                key_id,
            ),
        )

        prev_status = "revoked"
        prev_expires_at = existing["expires_at"]
        if options.grace_minutes > 0:
            prev_status = "active"
            grace_cutoff = now + timedelta(minutes=options.grace_minutes)
            if existing["expires_at"]:
                try:
                    existing_exp = datetime.fromisoformat(existing["expires_at"])
                    if existing_exp.tzinfo is None:
                        existing_exp = existing_exp.replace(tzinfo=now.tzinfo)
                    if existing_exp < grace_cutoff:
                        grace_cutoff = existing_exp
                except ValueError:
                    pass
            prev_expires_at = utc_stamp(grace_cutoff)
            connection.execute(
                "UPDATE api_keys SET expires_at = ? WHERE id = ?",
                (prev_expires_at, key_id),
            )
        else:
            connection.execute(
                "UPDATE api_keys SET status = 'revoked', revoked_at = CURRENT_TIMESTAMP WHERE id = ?",
                (key_id,),
            )

    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.rotated", "api_key", f"{key_id}->{new_key_id}")
    return {
        "id": new_key_id,
        "rotated_from_id": key_id,
        "user_id": existing["user_id"],
        "name": new_name,
        "key_prefix": new_prefix,
        "api_key": new_secret,
        "scope": existing["scope"],
        "rate_limit_per_min": existing["rate_limit_per_min"],
        "allowed_cidrs": existing["allowed_cidrs"] or "",
        "expires_at": existing["expires_at"],
        "previous_key_status": prev_status,
        "previous_key_expires_at": prev_expires_at,
        "created_at": utc_stamp(now),
        "message": "Copy this rotated key now. Its secret is shown only once.",
    }


@router.patch("/keys/{key_id}", summary="Update scope, rate limit, label, or CIDR allowlist for a key")
async def update_key(key_id: str, payload: KeyUpdate, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        existing = connection.execute(
            "SELECT id, name, scope, rate_limit_per_min, allowed_cidrs, status FROM api_keys WHERE id = ?",
            (key_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        next_name = payload.name.strip() if payload.name is not None else existing["name"]
        if not next_name:
            raise HTTPException(status_code=422, detail="Key label cannot be blank.")
        next_scope = payload.scope or existing["scope"]
        if payload.clear_rate_limit or payload.rate_limit_per_min == 0:
            next_limit = None
        elif payload.rate_limit_per_min is not None:
            next_limit = payload.rate_limit_per_min
        else:
            next_limit = existing["rate_limit_per_min"]
        if payload.allowed_cidrs is not None:
            try:
                next_cidrs = parse_allowed_cidrs(payload.allowed_cidrs)
            except ValueError as error:
                raise HTTPException(status_code=422, detail=f"Invalid CIDR or IP allowlist entry: {error}") from error
        else:
            next_cidrs = existing["allowed_cidrs"] or ""

        connection.execute(
            """UPDATE api_keys
               SET name = ?, scope = ?, rate_limit_per_min = ?, allowed_cidrs = ?
               WHERE id = ?""",
            (next_name, next_scope, next_limit, next_cidrs, key_id),
        )
        updated = connection.execute(
            """SELECT k.id, k.user_id, u.name AS user_name, u.email AS user_email,
                      k.name, k.key_prefix, k.status, k.scope, k.rate_limit_per_min,
                      k.allowed_cidrs, k.rotated_from_id, k.usage_count,
                      k.expires_at, k.last_used_at, k.created_at, k.revoked_at
               FROM api_keys k JOIN api_users u ON u.id = k.user_id WHERE k.id = ?""",
            (key_id,),
        ).fetchone()
    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.updated", "api_key", key_id)
    return dict(updated)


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
    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.revoked", "api_key", key_id)
    return {"id": key_id, "status": "revoked"}


_USAGE_UNION_SQL = """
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
"""


def _query_usage_rows(*, q: str, kind: str | None, success: int | None, limit: int, offset: int) -> tuple[list[dict], int]:
    clauses: list[str] = []
    params: list[object] = []
    if kind == "api":
        clauses.append("event_kind = 'MCP tool'")
    elif kind == "admin":
        clauses.append("event_kind = 'Admin action'")
    if success is not None:
        clauses.append("success = ?")
        params.append(success)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(COALESCE(actor,'')) LIKE ? OR LOWER(COALESCE(key_prefix,'')) LIKE ? OR LOWER(action) LIKE ?)")
        params.extend([like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total = connection.execute(f"SELECT COUNT(*) AS total FROM ({_USAGE_UNION_SQL}) {where}", params).fetchone()["total"]
        rows = connection.execute(
            f"""SELECT event_id, event_kind, actor, key_prefix, action, success, duration_ms, created_at
                FROM ({_USAGE_UNION_SQL}) {where}
                ORDER BY created_at DESC, event_id DESC LIMIT ? OFFSET ?""",
            [*params, limit, offset],
        ).fetchall()
    return [dict(row) for row in rows], total


@router.get("/usage", summary="Review API usage and activity")
async def usage(
    q: str = Query(default="", max_length=120),
    kind: str | None = Query(default=None, pattern="^(api|admin)$"),
    success: int | None = Query(default=None, ge=0, le=1),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    activities, total = _query_usage_rows(q=q, kind=kind, success=success, limit=limit, offset=offset)
    return {"activities": activities, "total": total, "limit": limit, "offset": offset}


def _csv_safe(value: object) -> str:
    text = str("" if value is None else value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


@router.get("/usage/export", summary="Export filtered activity logs as CSV")
async def export_usage_csv(
    q: str = Query(default="", max_length=120),
    kind: str | None = Query(default=None, pattern="^(api|admin)$"),
    success: int | None = Query(default=None, ge=0, le=1),
    admin: dict = Depends(_require_admin),
) -> Response:
    activities, _ = _query_usage_rows(q=q, kind=kind, success=success, limit=5000, offset=0)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["created_at", "event_id", "event_kind", "actor", "key_prefix", "action", "success", "duration_ms"])
    for row in activities:
        writer.writerow([
            _csv_safe(row["created_at"]),
            _csv_safe(row["event_id"]),
            _csv_safe(row["event_kind"]),
            _csv_safe(row["actor"]),
            _csv_safe(row["key_prefix"]),
            _csv_safe(row["action"]),
            row["success"],
            row["duration_ms"],
        ])
    audit_admin_action(admin["id"], "admin.usage_exported", "api_activity", str(len(activities)))
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="admin_activity_audit.csv"'},
    )


@router.get("/admins", summary="List dashboard administrator accounts")
async def list_admins(admin: dict = Depends(_require_admin)) -> dict:
    now_iso = utc_stamp()
    with database() as connection:
        rows = connection.execute(
            """SELECT u.id, u.email, u.display_name, COALESCE(u.role, 'admin') AS role,
                      u.is_active, u.created_at, u.last_login_at,
                      (SELECT COUNT(*) FROM admin_sessions s WHERE s.admin_user_id = u.id AND s.expires_at > ?) AS active_sessions
               FROM admin_users u
               ORDER BY u.id ASC""",
            (now_iso,),
        ).fetchall()
    return {"admins": [dict(row) for row in rows]}


@router.post("/admins", status_code=201, summary="Create an additional administrator account")
async def create_admin(payload: AdminUserCreate, admin: dict = Depends(_require_admin)) -> dict:
    email = _valid_email(payload.email)
    display_name = payload.display_name.strip()
    if not display_name:
        raise HTTPException(status_code=422, detail="Display name cannot be blank.")
    try:
        with database() as connection:
            cursor = connection.execute(
                "INSERT INTO admin_users(email, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
                (email, display_name, hash_password(payload.password), payload.role),
            )
            admin_id = cursor.lastrowid
            row = connection.execute(
                """SELECT id, email, display_name, COALESCE(role, 'admin') AS role, is_active, created_at, last_login_at
                   FROM admin_users WHERE id = ?""",
                (admin_id,),
            ).fetchone()
    except Exception as error:
        if "UNIQUE constraint failed" in str(error):
            raise HTTPException(status_code=409, detail="An admin account with that email already exists.") from error
        raise
    audit_admin_action(admin["id"], "admin_user.created", "admin_user", str(admin_id))
    return dict(row)


@router.patch("/admins/{admin_id}", summary="Update or deactivate an administrator account")
async def update_admin(admin_id: int, payload: AdminUserUpdate, admin: dict = Depends(_require_admin)) -> dict:
    if admin_id == admin["id"] and payload.is_active is False:
        raise HTTPException(status_code=409, detail="You cannot deactivate your own active admin account.")
    with database() as connection:
        existing = connection.execute(
            "SELECT id, display_name, COALESCE(role, 'admin') AS role, is_active FROM admin_users WHERE id = ?",
            (admin_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Admin user not found.")
        next_name = payload.display_name.strip() if payload.display_name is not None else existing["display_name"]
        if not next_name:
            raise HTTPException(status_code=422, detail="Display name cannot be blank.")
        next_role = payload.role or existing["role"]
        next_active = int(payload.is_active) if payload.is_active is not None else existing["is_active"]
        connection.execute(
            "UPDATE admin_users SET display_name = ?, role = ?, is_active = ? WHERE id = ?",
            (next_name, next_role, next_active, admin_id),
        )
        if payload.is_active is False:
            connection.execute("DELETE FROM admin_sessions WHERE admin_user_id = ?", (admin_id,))
        updated = connection.execute(
            """SELECT id, email, display_name, COALESCE(role, 'admin') AS role, is_active, created_at, last_login_at
               FROM admin_users WHERE id = ?""",
            (admin_id,),
        ).fetchone()
    audit_admin_action(admin["id"], "admin_user.updated", "admin_user", str(admin_id))
    return dict(updated)


@router.get("/security/lockouts", summary="List active brute-force login lockouts")
async def list_lockouts(admin: dict = Depends(_require_admin)) -> dict:
    now_iso = utc_stamp()
    with database() as connection:
        rows = connection.execute(
            """SELECT attempt_key, failures, first_failed_at, locked_until
               FROM admin_login_attempts
               WHERE locked_until IS NOT NULL AND locked_until > ?
               ORDER BY locked_until DESC""",
            (now_iso,),
        ).fetchall()
    return {"lockouts": [dict(row) for row in rows]}


@router.delete("/security/lockouts/{attempt_key:path}", summary="Clear an active brute-force login lockout")
async def unlock_attempt(attempt_key: str, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM admin_login_attempts WHERE attempt_key = ?", (attempt_key,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Lockout record not found.")
    audit_admin_action(admin["id"], "admin.lockout_cleared", "admin_login_attempt", attempt_key)
    return {"cleared": True, "attempt_key": attempt_key}


@router.get("/system-status", summary="Inspect server security posture and database health")
async def system_status(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        migrations_count = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
        doc_stats = connection.execute(
            """SELECT
                 (SELECT COUNT(*) FROM documents) AS documents,
                 (SELECT COUNT(*) FROM timetables) AS timetables,
                 (SELECT COUNT(*) FROM schedule_slots) AS schedule_slots"""
        ).fetchone()
    return {
        "database": {
            "journal_mode": str(journal_mode),
            "migrations_applied": migrations_count,
            **dict(doc_stats),
        },
        "security": {
            "pepper_enabled": bool(MCP_KEY_PEPPER),
            "auth_cache_ttl_seconds": AUTH_CACHE_TTL_SECONDS,
            "trust_proxy_headers": TRUST_PROXY_HEADERS,
            "admin_login_max_attempts": ADMIN_LOGIN_MAX_ATTEMPTS,
            "admin_login_lockout_minutes": ADMIN_LOGIN_LOCKOUT_MINUTES,
            "default_rate_limit_per_min": MCP_RATE_LIMIT_PER_MIN,
            "password_pbkdf2_rounds": 600000,
        },
    }
