from __future__ import annotations

import csv
import io
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from ..security.admin_security import (
    ADMIN_SESSION_HOURS,
    MCP_KEY_PREFIX,
    audit_admin_action,
    authenticate_mcp_key,
    check_login_lockout,
    clear_login_failures,
    expire_stale_api_keys,
    extract_client_ip,
    get_platform_settings,
    hash_password,
    invalidate_auth_cache,
    key_digest,
    needs_password_rehash,
    parse_allowed_cidrs,
    record_login_failure,
    token_hash,
    update_platform_settings,
    utc_now,
    utc_stamp,
    verify_password,
)
from ..core.config import (
    ADMIN_LOGIN_LOCKOUT_MINUTES,
    ADMIN_LOGIN_MAX_ATTEMPTS,
    AUTH_CACHE_TTL_SECONDS,
    DEFAULT_KEY_EXPIRY_DAYS,
    MCP_KEY_PEPPER,
    MCP_RATE_LIMIT_PER_MIN,
    STORAGE_ROOT,
    TRUST_PROXY_HEADERS,
)
from ..core.database import database, database_health, is_postgres, require_pg_uuid, row_dict
from ..core.storage_backend import delete_document_assets, storage_mode


router = APIRouter(prefix="/admin", tags=["Admin"])
bearer = HTTPBearer(auto_error=False, scheme_name="Admin session")


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    notes: str = Field(default="", max_length=500)
    max_keys: int | None = Field(default=None, ge=1, le=100)
    max_rate_limit_per_min: int | None = Field(default=None, ge=1, le=10000)


class UserUpdate(BaseModel):
    is_active: bool | None = None
    name: str | None = Field(default=None, min_length=1, max_length=100)
    notes: str | None = Field(default=None, max_length=500)
    approval_status: str | None = Field(default=None, pattern="^(pending|approved|rejected)$")
    role: str | None = Field(default=None, pattern="^(developer|staff|admin)$")
    max_keys: int | None = Field(default=None, ge=1, le=100)
    max_rate_limit_per_min: int | None = Field(default=None, ge=1, le=10000)
    clear_quotas: bool = False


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


class PlatformSettingsUpdate(BaseModel):
    allow_public_signup: bool | None = None
    require_signup_approval: bool | None = None
    default_user_max_keys: int | None = Field(default=None, ge=1, le=100)
    default_rate_limit_per_min: int | None = Field(default=None, ge=0, le=10000)
    maintenance_mode: bool | None = None
    platform_announcement: str | None = Field(default=None, max_length=500)


def _is_unique_violation(error: Exception) -> bool:
    text = str(error).lower()
    return "unique constraint failed" in text or "duplicate key value violates unique constraint" in text


def _require_admin(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Admin sign-in required.", headers={"WWW-Authenticate": "Bearer"})
    digest = token_hash(credentials.credentials)
    with database() as connection:
        row = row_dict(
            connection.execute(
                """SELECT u.id, u.email, u.display_name, u.is_active, COALESCE(u.role, 'admin') AS role,
                          s.expires_at, s.token_hash
                   FROM access.admin_sessions s JOIN access.admin_users u ON u.id = s.admin_user_id
                   WHERE s.token_hash = %s""",
                (digest,),
            ).fetchone()
        )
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
            connection.execute("DELETE FROM access.admin_sessions WHERE token_hash = %s", (digest,))
        raise HTTPException(status_code=401, detail="Admin session is invalid or expired.", headers={"WWW-Authenticate": "Bearer"})
    now_iso = utc_stamp()
    with database() as connection:
        connection.execute(
            "UPDATE access.admin_sessions SET last_seen_at = %s, updated_by = %s WHERE token_hash = %s",
            (now_iso, row["email"], digest),
        )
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
        row = connection.execute("SELECT COUNT(*) AS count FROM access.admin_users WHERE is_active = TRUE").fetchone()
    return {"admin_configured": bool(row and row["count"] > 0)}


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
        user = row_dict(
            connection.execute(
                "SELECT id, email, display_name, password_hash, COALESCE(role, 'admin') AS role FROM access.admin_users WHERE email = %s AND is_active = TRUE",
                (email,),
            ).fetchone()
        )
    if not user or not verify_password(payload.password, user["password_hash"]):
        now_locked, lock_retry = record_login_failure(email, client_ip)
        audit_admin_action(user["id"] if user else None, "admin.login_failed", "admin_user", email, admin_email=email)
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
    now_iso = utc_stamp(now)
    expires_at = utc_stamp(now + timedelta(hours=ADMIN_SESSION_HOURS))
    with database() as connection:
        if needs_password_rehash(user["password_hash"]):
            connection.execute(
                "UPDATE access.admin_users SET password_hash = %s, updated_by = %s WHERE id = %s",
                (hash_password(payload.password), email, user["id"]),
            )
        connection.execute(
            "DELETE FROM access.admin_sessions WHERE admin_user_id = %s AND expires_at <= %s",
            (user["id"], now_iso),
        )
        connection.execute(
            """INSERT INTO access.admin_sessions(token_hash, admin_user_id, expires_at, ip_address, user_agent, last_seen_at, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (token_hash(raw_token), user["id"], expires_at, client_ip, user_agent, now_iso, email, email),
        )
        connection.execute(
            "UPDATE access.admin_users SET last_login_at = %s, updated_by = %s WHERE id = %s",
            (now_iso, email, user["id"]),
        )
    audit_admin_action(user["id"], "admin.login", "admin_user", str(user["id"]), admin_email=user["email"])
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
               FROM access.admin_sessions
               WHERE admin_user_id = %s AND expires_at > %s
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
        connection.execute("DELETE FROM access.admin_sessions WHERE token_hash = %s", (admin["token_hash"],))
    audit_admin_action(admin["id"], "admin.logout", "admin_user", str(admin["id"]), admin_email=admin["email"])
    return {"signed_out": True}


@router.post("/logout-all", summary="Revoke all admin sessions for this account")
async def logout_all(admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM access.admin_sessions WHERE admin_user_id = %s", (admin["id"],))
        revoked = cursor.rowcount
    audit_admin_action(admin["id"], "admin.logout_all", "admin_user", str(admin["id"]), admin_email=admin["email"])
    return {"signed_out_all": True, "revoked_sessions": revoked}


@router.post("/password", summary="Change the admin password")
async def change_password(request: Request, payload: PasswordChange, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        row = connection.execute("SELECT password_hash FROM access.admin_users WHERE id = %s", (admin["id"],)).fetchone()
    if not row or not verify_password(payload.current_password, row["password_hash"]):
        raise HTTPException(status_code=403, detail="Current password is incorrect.")

    raw_token = secrets.token_urlsafe(40)
    now = utc_now()
    now_iso = utc_stamp(now)
    expires_at = utc_stamp(now + timedelta(hours=ADMIN_SESSION_HOURS))
    digest = token_hash(raw_token)
    client_ip = extract_client_ip(request)
    user_agent = (request.headers.get("user-agent") or "")[:300]
    with database() as connection:
        connection.execute(
            "UPDATE access.admin_users SET password_hash = %s, updated_by = %s WHERE id = %s",
            (hash_password(payload.new_password), admin["email"], admin["id"]),
        )
        connection.execute("DELETE FROM access.admin_sessions WHERE admin_user_id = %s", (admin["id"],))
        connection.execute(
            """INSERT INTO access.admin_sessions(token_hash, admin_user_id, expires_at, ip_address, user_agent, last_seen_at, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (digest, admin["id"], expires_at, client_ip, user_agent, now_iso, admin["email"], admin["email"]),
        )
    audit_admin_action(admin["id"], "admin.password_changed", "admin_user", str(admin["id"]), admin_email=admin["email"])
    return {"access_token": raw_token, "token_type": "bearer", "expires_at": expires_at}


def _hour_bucket(ts_value: Any) -> str:
    text = str(ts_value or "").strip().replace("Z", "+00:00").replace(" ", "T")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return str(ts_value or "")[:13] + ":00"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:00")


@router.get("/metrics", summary="Get dashboard metrics")
async def metrics(admin: dict = Depends(_require_admin)) -> dict:
    now = utc_now()
    now_iso = utc_stamp(now)
    since_24h = utc_stamp(now - timedelta(hours=24))
    soon_iso = utc_stamp(now + timedelta(days=14))
    with database() as connection:
        expire_stale_api_keys(connection)
        counts = row_dict(
            connection.execute(
                """SELECT
                     (SELECT COUNT(*) FROM access.api_users WHERE is_active = TRUE) AS active_users,
                     (SELECT COUNT(*) FROM access.api_users WHERE approval_status = 'pending') AS pending_users,
                     (SELECT COUNT(*) FROM access.api_users) AS total_users,
                     (SELECT COUNT(*) FROM access.api_keys WHERE status = 'active'
                        AND (expires_at IS NULL OR expires_at > %s)
                        AND user_id IN (SELECT id FROM access.api_users WHERE is_active = TRUE)) AS active_keys,
                     (SELECT COUNT(*) FROM access.api_keys) AS total_keys,
                     (SELECT COUNT(*) FROM access.api_keys WHERE status = 'active'
                        AND expires_at IS NOT NULL AND expires_at > %s AND expires_at <= %s) AS expiring_soon_keys,
                     (SELECT COUNT(*) FROM access.admin_sessions WHERE expires_at > %s) AS active_sessions,
                     (SELECT COUNT(*) FROM access.user_sessions WHERE expires_at > %s) AS active_studio_sessions,
                     (SELECT COUNT(*) FROM access.admin_login_attempts WHERE locked_until IS NOT NULL AND locked_until > %s) AS locked_attempts,
                     (SELECT MAX(created_at) FROM telemetry.api_activity) AS last_api_activity""",
                (now_iso, now_iso, soon_iso, now_iso, now_iso, now_iso),
            ).fetchone()
        ) or {}
        recent_activity = connection.execute(
            """SELECT api_key_id, tool_name, success, duration_ms, created_at
               FROM telemetry.api_activity WHERE created_at >= %s""",
            (since_24h,),
        ).fetchall()
        key_rows = connection.execute(
            """SELECT k.id, k.name, k.key_prefix, k.scope, k.usage_count, u.name AS user_name
               FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id
               WHERE k.status = 'active' AND u.is_active = TRUE
               ORDER BY k.usage_count DESC LIMIT 32"""
        ).fetchall()

    calls_24h = len(recent_activity)
    failed_24h = sum(1 for a in recent_activity if not a["success"])
    avg_ms_24h = round(sum(float(a["duration_ms"] or 0) for a in recent_activity) / calls_24h, 1) if calls_24h else 0.0

    key_calls_24h: dict[str, int] = {}
    tool_stats: dict[str, dict[str, Any]] = {}
    hour_stats: dict[str, dict[str, Any]] = {}
    for act in recent_activity:
        kid = act["api_key_id"]
        if kid:
            key_calls_24h[kid] = key_calls_24h.get(kid, 0) + 1
        tname = act["tool_name"]
        te = tool_stats.setdefault(tname, {"tool_name": tname, "calls_24h": 0, "failed_24h": 0, "_dur": 0.0})
        te["calls_24h"] += 1
        if not act["success"]:
            te["failed_24h"] += 1
        te["_dur"] += float(act["duration_ms"] or 0)
        hr = _hour_bucket(act["created_at"])
        he = hour_stats.setdefault(hr, {"hour": hr, "calls": 0, "failed": 0})
        he["calls"] += 1
        if not act["success"]:
            he["failed"] += 1

    top_keys = sorted(
        [{**dict(k), "calls_24h": key_calls_24h.get(k["id"], 0)} for k in key_rows],
        key=lambda x: (-x["calls_24h"], -int(x["usage_count"] or 0)),
    )[:8]
    top_tools = [
        {
            "tool_name": t["tool_name"],
            "calls_24h": t["calls_24h"],
            "failed_24h": t["failed_24h"],
            "avg_ms": round(t["_dur"] / t["calls_24h"], 1) if t["calls_24h"] else 0.0,
        }
        for t in sorted(tool_stats.values(), key=lambda x: -x["calls_24h"])[:8]
    ]
    hourly_usage = [hour_stats[k] for k in sorted(hour_stats.keys())]

    return {
        **counts,
        "tool_calls_24h": calls_24h,
        "failed_calls_24h": failed_24h,
        "avg_duration_ms_24h": avg_ms_24h,
        "top_keys": top_keys,
        "top_tools": top_tools,
        "hourly_usage": hourly_usage,
    }


@router.get("/users", summary="List API users")
async def list_users(
    q: str = Query(default="", max_length=120),
    status: str | None = Query(default=None, pattern="^(active|suspended)$"),
    approval_status: str | None = Query(default=None, pattern="^(pending|approved|rejected)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    clauses: list[str] = []
    params: list[object] = []
    now_iso = utc_stamp()
    if isinstance(q, str) and q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(u.name) LIKE %s OR LOWER(u.email) LIKE %s OR LOWER(u.notes) LIKE %s)")
        params.extend([like, like, like])
    if status == "active":
        clauses.append("u.is_active = TRUE")
    elif status == "suspended":
        clauses.append("u.is_active = FALSE")
    if isinstance(approval_status, str) and approval_status:
        clauses.append("u.approval_status = %s")
        params.append(approval_status)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total_row = row_dict(
            connection.execute(f"SELECT COUNT(*) AS total FROM access.api_users u {where}", params).fetchone()
        )
        total = int((total_row or {}).get("total", 0))
        rows = connection.execute(
            f"""SELECT u.id, u.name, u.email, u.notes, u.role, u.approval_status,
                       u.max_keys, u.max_rate_limit_per_min, u.is_active, u.last_login_at,
                       u.created_by, u.updated_by, u.created_at, u.updated_at,
                       COUNT(DISTINCT CASE WHEN k.status = 'active' AND (k.expires_at IS NULL OR k.expires_at > %s) THEN k.id END) AS active_key_count,
                       COALESCE(SUM(k.usage_count), 0) AS total_calls
                FROM access.api_users u LEFT JOIN access.api_keys k ON k.user_id = u.id
                {where}
                GROUP BY u.id ORDER BY u.created_at DESC LIMIT %s OFFSET %s""",
            [now_iso, *params, limit, offset],
        ).fetchall()
    return {"users": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/users", status_code=201, summary="Create an API user")
async def create_user(payload: UserCreate, admin: dict = Depends(_require_admin)) -> dict:
    email = _valid_email(payload.email)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Name cannot be blank.")
    user_id = str(uuid.uuid4())
    now_iso = utc_stamp()
    actor = str(admin.get("email") or "admin")
    try:
        with database() as connection:
            connection.execute(
                """INSERT INTO access.api_users(
                       id, name, email, notes, approval_status, max_keys, max_rate_limit_per_min,
                       is_active, created_by, updated_by, created_at, updated_at
                   ) VALUES (%s, %s, %s, %s, 'approved', %s, %s, TRUE, %s, %s, %s, %s)""",
                (user_id, name, email, payload.notes.strip(), payload.max_keys, payload.max_rate_limit_per_min, actor, actor, now_iso, now_iso),
            )
    except Exception as error:
        if _is_unique_violation(error):
            raise HTTPException(status_code=409, detail="An API user with that email already exists.") from error
        raise
    audit_admin_action(admin["id"], "api_user.created", "api_user", user_id, admin_email=admin["email"])
    return {
        "id": user_id,
        "name": name,
        "email": email,
        "notes": payload.notes.strip(),
        "approval_status": "approved",
        "max_keys": payload.max_keys,
        "max_rate_limit_per_min": payload.max_rate_limit_per_min,
        "is_active": True,
        "created_by": actor,
        "updated_by": actor,
    }


@router.patch("/users/{user_id}", summary="Update, approve, configure quotas, or suspend an API user")
async def update_user(user_id: str, payload: UserUpdate, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(user_id):
        raise HTTPException(status_code=404, detail="API user not found.")
    now_iso = utc_stamp()
    with database() as connection:
        row = row_dict(
            connection.execute(
                """SELECT id, name, notes, is_active, approval_status, role, max_keys, max_rate_limit_per_min
                   FROM access.api_users WHERE id = %s""",
                (user_id,),
            ).fetchone()
        )
        if not row:
            raise HTTPException(status_code=404, detail="API user not found.")
        next_name = payload.name.strip() if payload.name is not None else row["name"]
        if not next_name:
            raise HTTPException(status_code=422, detail="Name cannot be blank.")
        next_notes = payload.notes.strip() if payload.notes is not None else row["notes"]
        next_active = bool(payload.is_active) if payload.is_active is not None else bool(row["is_active"])
        next_approval = payload.approval_status or row.get("approval_status") or "approved"
        next_role = payload.role or row.get("role") or "developer"
        if payload.clear_quotas:
            next_max_keys = None
            next_max_rate = None
        else:
            next_max_keys = payload.max_keys if payload.max_keys is not None else row.get("max_keys")
            next_max_rate = (
                payload.max_rate_limit_per_min
                if payload.max_rate_limit_per_min is not None
                else row.get("max_rate_limit_per_min")
            )
        actor = str(admin.get("email") or "admin")
        connection.execute(
            """UPDATE access.api_users
               SET name = %s, notes = %s, is_active = %s, approval_status = %s,
                   role = %s, max_keys = %s, max_rate_limit_per_min = %s, updated_by = %s, updated_at = %s
               WHERE id = %s""",
            (next_name, next_notes, next_active, next_approval, next_role, next_max_keys, next_max_rate, actor, now_iso, user_id),
        )
        if payload.is_active is False or next_approval == "rejected":
            connection.execute(
                "UPDATE access.api_keys SET status = 'revoked', revoked_at = %s WHERE user_id = %s AND status = 'active'",
                (now_iso, user_id),
            )
            connection.execute("DELETE FROM access.user_sessions WHERE user_id = %s", (user_id,))
        updated = connection.execute(
            """SELECT id, name, email, notes, role, approval_status, max_keys, max_rate_limit_per_min,
                      is_active, last_login_at, created_by, updated_by, created_at, updated_at
               FROM access.api_users WHERE id = %s""",
            (user_id,),
        ).fetchone()
    invalidate_auth_cache(user_id=user_id)
    if payload.is_active is not None and payload.is_active != bool(row["is_active"]):
        action = "api_user.activated" if payload.is_active else "api_user.suspended"
    else:
        action = "api_user.updated"
    audit_admin_action(admin["id"], action, "api_user", user_id, admin_email=admin["email"])
    return row_dict(updated) or {}


@router.post("/users/{user_id}/approve", summary="Approve a pending Studio developer signup")
async def approve_user(user_id: str, admin: dict = Depends(_require_admin)) -> dict:
    updated = await update_user(user_id, UserUpdate(approval_status="approved", is_active=True), admin=admin)
    audit_admin_action(admin["id"], "api_user.approved", "api_user", user_id, admin_email=admin["email"])
    return updated


@router.post("/users/{user_id}/reject", summary="Decline a Studio developer signup and revoke access")
async def reject_user(user_id: str, admin: dict = Depends(_require_admin)) -> dict:
    updated = await update_user(user_id, UserUpdate(approval_status="rejected", is_active=False), admin=admin)
    audit_admin_action(admin["id"], "api_user.rejected", "api_user", user_id, admin_email=admin["email"])
    return updated


@router.get("/keys", summary="List API keys without exposing their secrets")
async def list_keys(
    user_id: str | None = None,
    status: str | None = Query(default=None, pattern="^(active|revoked|expired)$"),
    scope: str | None = Query(default=None, pattern="^(read|extract|approve)$"),
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    clauses: list[str] = []
    params: list[object] = []
    if user_id:
        if not require_pg_uuid(user_id):
            return {"keys": [], "total": 0, "limit": limit, "offset": offset}
        clauses.append("k.user_id = %s")
        params.append(user_id)
    if status:
        clauses.append("k.status = %s")
        params.append(status)
    if scope:
        clauses.append("k.scope = %s")
        params.append(scope)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append(
            "(LOWER(k.name) LIKE %s OR LOWER(k.key_prefix) LIKE %s OR LOWER(u.name) LIKE %s OR LOWER(u.email) LIKE %s OR LOWER(COALESCE(k.allowed_cidrs, '')) LIKE %s)"
        )
        params.extend([like, like, like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        expire_stale_api_keys(connection)
        total_row = row_dict(
            connection.execute(
                f"SELECT COUNT(*) AS total FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id {where}",
                params,
            ).fetchone()
        )
        total = int((total_row or {}).get("total", 0))
        rows = connection.execute(
            f"""SELECT k.id, k.user_id, u.name AS user_name, u.email AS user_email,
                       k.name, k.key_prefix, k.status, k.scope, k.rate_limit_per_min,
                       k.allowed_cidrs, k.rotated_from_id,
                       k.usage_count, k.expires_at, k.last_used_at,
                       k.created_by, k.updated_by, k.created_at, k.updated_at, k.revoked_at
                FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id {where}
                ORDER BY k.created_at DESC LIMIT %s OFFSET %s""",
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
               FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id WHERE k.id = %s AND u.id = %s""",
            (authenticated["key_id"], authenticated["user_id"]),
        ).fetchone()
    if not row:
        return {"valid": False, "message": "This key is no longer available."}
    audit_admin_action(admin["id"], "api_key.tested", "api_key", authenticated["key_id"], admin_email=admin["email"])
    return {"valid": True, "message": "This key is currently accepted by the MCP server.", **dict(row)}


@router.post("/keys", status_code=201, summary="Generate a new MCP API key")
async def create_key(payload: KeyCreate, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(payload.user_id):
        raise HTTPException(status_code=404, detail="API user not found.")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Key label cannot be blank.")
    try:
        normalized_cidrs = parse_allowed_cidrs(payload.allowed_cidrs)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=f"Invalid CIDR or IP allowlist entry: {error}") from error
    with database() as connection:
        user = connection.execute("SELECT id, is_active FROM access.api_users WHERE id = %s", (payload.user_id,)).fetchone()
    if not user:
        raise HTTPException(status_code=404, detail="API user not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=409, detail="Activate the API user before issuing a key.")

    secret = f"{MCP_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    key_id = str(uuid.uuid4())
    prefix = secret[:24]
    actor = str(admin.get("email") or "admin")
    now = utc_now()
    now_iso = utc_stamp(now)
    expiry_days = payload.expires_in_days if payload.expires_in_days is not None else DEFAULT_KEY_EXPIRY_DAYS
    expires_at = utc_stamp(now + timedelta(days=expiry_days))
    with database() as connection:
        connection.execute(
            """INSERT INTO access.api_keys(
                   id, user_id, name, key_prefix, key_hash, status, expires_at,
                   scope, rate_limit_per_min, allowed_cidrs, created_by, updated_by, created_at, updated_at
               ) VALUES (%s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s)""",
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
                actor,
                actor,
                now_iso,
                now_iso,
            ),
        )
    audit_admin_action(admin["id"], "api_key.created", "api_key", key_id, admin_email=admin["email"])
    return {
        "id": key_id,
        "user_id": payload.user_id,
        "name": name,
        "key_prefix": prefix,
        "api_key": secret,
        "status": "active",
        "scope": payload.scope,
        "rate_limit_per_min": payload.rate_limit_per_min,
        "allowed_cidrs": normalized_cidrs,
        "expires_at": expires_at,
        "created_by": actor,
        "updated_by": actor,
        "created_at": now_iso,
        "updated_at": now_iso,
        "message": "Copy this key now. Its secret is shown only once.",
    }


@router.post("/keys/{key_id}/rotate", status_code=201, summary="Rotate an active MCP API key")
async def rotate_key(key_id: str, payload: KeyRotateRequest | None = None, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    options = payload or KeyRotateRequest()
    now = utc_now()
    now_iso = utc_stamp(now)
    actor = str(admin.get("email") or "admin")
    with database() as connection:
        expire_stale_api_keys(connection)
        existing = connection.execute(
            """SELECT k.id, k.user_id, k.name, k.status, k.scope, k.rate_limit_per_min,
                      k.expires_at, k.allowed_cidrs, u.is_active AS user_active
               FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id
               WHERE k.id = %s""",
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
        new_expires_at = existing["expires_at"] or utc_stamp(now + timedelta(days=DEFAULT_KEY_EXPIRY_DAYS))
        connection.execute(
            """INSERT INTO access.api_keys(
                   id, user_id, name, key_prefix, key_hash, status, expires_at, scope,
                   rate_limit_per_min, allowed_cidrs, rotated_from_id, created_by, updated_by, created_at, updated_at
               ) VALUES (%s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                new_key_id,
                existing["user_id"],
                new_name,
                new_prefix,
                key_digest(new_secret),
                new_expires_at,
                existing["scope"],
                existing["rate_limit_per_min"],
                existing["allowed_cidrs"] or "",
                key_id,
                actor,
                actor,
                now_iso,
                now_iso,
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
                "UPDATE access.api_keys SET expires_at = %s, updated_by = %s, updated_at = %s WHERE id = %s",
                (prev_expires_at, actor, now_iso, key_id),
            )
        else:
            connection.execute(
                "UPDATE access.api_keys SET status = 'revoked', revoked_at = %s, updated_by = %s, updated_at = %s WHERE id = %s",
                (now_iso, actor, now_iso, key_id),
            )

    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.rotated", "api_key", f"{key_id}->{new_key_id}", admin_email=admin["email"])
    return {
        "id": new_key_id,
        "rotated_from_id": key_id,
        "user_id": existing["user_id"],
        "name": new_name,
        "key_prefix": new_prefix,
        "api_key": new_secret,
        "status": "active",
        "scope": existing["scope"],
        "rate_limit_per_min": existing["rate_limit_per_min"],
        "allowed_cidrs": existing["allowed_cidrs"] or "",
        "expires_at": new_expires_at,
        "previous_key_status": prev_status,
        "previous_key_expires_at": prev_expires_at,
        "created_by": actor,
        "updated_by": actor,
        "created_at": now_iso,
        "updated_at": now_iso,
        "message": "Copy this rotated key now. Its secret is shown only once.",
    }


@router.patch("/keys/{key_id}", summary="Update scope, rate limit, label, or CIDR allowlist for a key")
async def update_key(key_id: str, payload: KeyUpdate, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    actor = str(admin.get("email") or "admin")
    now_iso = utc_stamp()
    with database() as connection:
        expire_stale_api_keys(connection)
        existing = connection.execute(
            "SELECT id, name, scope, rate_limit_per_min, allowed_cidrs, status FROM access.api_keys WHERE id = %s",
            (key_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        if existing["status"] == "expired":
            raise HTTPException(status_code=409, detail="Expired API keys cannot be modified.")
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
            """UPDATE access.api_keys
               SET name = %s, scope = %s, rate_limit_per_min = %s, allowed_cidrs = %s,
                   updated_by = %s, updated_at = %s
               WHERE id = %s""",
            (next_name, next_scope, next_limit, next_cidrs, actor, now_iso, key_id),
        )
        updated = connection.execute(
            """SELECT k.id, k.user_id, u.name AS user_name, u.email AS user_email,
                      k.name, k.key_prefix, k.status, k.scope, k.rate_limit_per_min,
                      k.allowed_cidrs, k.rotated_from_id, k.usage_count,
                      k.expires_at, k.last_used_at, k.created_by, k.updated_by,
                      k.created_at, k.updated_at, k.revoked_at
               FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id WHERE k.id = %s""",
            (key_id,),
        ).fetchone()
    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.updated", "api_key", key_id, admin_email=admin["email"])
    return row_dict(updated) or {}


@router.post("/keys/{key_id}/revoke", summary="Revoke an MCP API key")
async def revoke_key(key_id: str, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    actor = str(admin.get("email") or "admin")
    now_iso = utc_stamp()
    with database() as connection:
        expire_stale_api_keys(connection)
        key = connection.execute("SELECT id, status FROM access.api_keys WHERE id = %s", (key_id,)).fetchone()
        if not key:
            raise HTTPException(status_code=404, detail="API key not found.")
        if key["status"] == "active":
            connection.execute(
                "UPDATE access.api_keys SET status = 'revoked', revoked_at = %s, updated_by = %s, updated_at = %s WHERE id = %s",
                (now_iso, actor, now_iso, key_id),
            )
    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.revoked", "api_key", key_id, admin_email=admin["email"])
    return {"id": key_id, "status": "revoked" if key["status"] == "active" else key["status"]}


@router.delete("/keys/{key_id}", summary="Permanently delete an MCP API key")
async def delete_key(key_id: str, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    with database() as connection:
        existing = connection.execute("SELECT id FROM access.api_keys WHERE id = %s", (key_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        connection.execute("DELETE FROM access.api_keys WHERE id = %s", (key_id,))
    invalidate_auth_cache(key_id=key_id)
    audit_admin_action(admin["id"], "api_key.deleted", "api_key", key_id, admin_email=admin["email"])
    return {"deleted": True, "id": key_id}


_USAGE_UNION_SQL = """
  SELECT 'api-' || CAST(a.id AS TEXT) AS event_id, 'MCP tool' AS event_kind,
         u.name AS actor, k.key_prefix AS key_prefix, a.tool_name AS action,
         a.success AS success, a.duration_ms AS duration_ms, a.created_at AS created_at
  FROM telemetry.api_activity a
  LEFT JOIN access.api_users u ON u.id = a.user_id
  LEFT JOIN access.api_keys k ON k.id = a.api_key_id
  UNION ALL
  SELECT 'admin-' || CAST(l.id AS TEXT) AS event_id, 'Admin action' AS event_kind,
         COALESCE(u.display_name, u.email, NULLIF(l.admin_email, ''), 'Administrator') AS actor,
         '' AS key_prefix, l.action AS action, TRUE AS success, 0 AS duration_ms,
         l.created_at AS created_at
  FROM telemetry.admin_audit l LEFT JOIN access.admin_users u ON u.id = l.admin_user_id
"""


def _query_usage_rows(*, q: str, kind: str | None, success: int | None, limit: int, offset: int) -> tuple[list[dict], int]:
    clauses: list[str] = []
    params: list[object] = []
    if kind == "api":
        clauses.append("event_kind = 'MCP tool'")
    elif kind == "admin":
        clauses.append("event_kind = 'Admin action'")
    if success is not None:
        clauses.append("success = %s")
        params.append(bool(success))
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(COALESCE(actor,'')) LIKE %s OR LOWER(COALESCE(key_prefix,'')) LIKE %s OR LOWER(action) LIKE %s)")
        params.extend([like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total_row = row_dict(
            connection.execute(f"SELECT COUNT(*) AS total FROM ({_USAGE_UNION_SQL}) AS combined {where}", params).fetchone()
        )
        total = int((total_row or {}).get("total", 0))
        rows = connection.execute(
            f"""SELECT event_id, event_kind, actor, key_prefix, action, success, duration_ms, created_at
                FROM ({_USAGE_UNION_SQL}) AS combined {where}
                ORDER BY created_at DESC, event_id DESC LIMIT %s OFFSET %s""",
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
    audit_admin_action(admin["id"], "admin.usage_exported", "api_activity", str(len(activities)), admin_email=admin["email"])
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="admin_activity_audit.csv"'},
    )


@router.get("/platform/settings", summary="Read global website platform settings")
async def get_platform_settings_endpoint(admin: dict = Depends(_require_admin)) -> dict:
    return {"settings": get_platform_settings()}


@router.put("/platform/settings", summary="Update global website platform settings")
async def update_platform_settings_endpoint(
    payload: PlatformSettingsUpdate,
    admin: dict = Depends(_require_admin),
) -> dict:
    updated = update_platform_settings(payload.model_dump(exclude_none=True), admin["email"])
    audit_admin_action(
        admin["id"],
        "platform.settings_updated",
        "platform_settings",
        "global",
        details=payload.model_dump(exclude_none=True),
        admin_email=admin["email"],
    )
    return {"settings": updated}


@router.get("/documents", summary="List uploaded timetable documents across the platform")
async def list_admin_documents(
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    admin: dict = Depends(_require_admin),
) -> dict:
    clauses: list[str] = []
    params: list[object] = []
    if q.strip():
        like = f"%{q.strip().lower()}%"
        clauses.append("(LOWER(d.filename) LIKE %s OR LOWER(COALESCE(u.email, '')) LIKE %s OR LOWER(COALESCE(u.name, '')) LIKE %s)")
        params.extend([like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    with database() as connection:
        total_row = row_dict(
            connection.execute(
                f"SELECT COUNT(*) AS total FROM core.documents d LEFT JOIN access.api_users u ON u.id = d.owner_user_id {where}",
                params,
            ).fetchone()
        )
        total = int((total_row or {}).get("total", 0))
        rows = connection.execute(
            f"""SELECT d.id, d.filename, d.page_count, d.uploaded_at, d.owner_user_id,
                       u.name AS owner_name, u.email AS owner_email,
                       (SELECT COUNT(*) FROM core.timetables t JOIN core.pages p ON p.id = t.page_id WHERE p.document_id = d.id) AS timetable_count
                FROM core.documents d
                LEFT JOIN access.api_users u ON u.id = d.owner_user_id
                {where}
                ORDER BY d.uploaded_at DESC LIMIT %s OFFSET %s""",
            [*params, limit, offset],
        ).fetchall()
    return {"documents": [dict(row) for row in rows], "total": total, "limit": limit, "offset": offset}


@router.delete("/documents/{document_id}", summary="Moderate and delete a stored timetable document")
async def delete_admin_document(document_id: str, admin: dict = Depends(_require_admin)) -> dict:
    if not require_pg_uuid(document_id):
        raise HTTPException(status_code=404, detail="Document not found.")
    with database() as connection:
        doc = connection.execute(
            "SELECT id, filename, storage_dir FROM core.documents WHERE id = %s",
            (document_id,),
        ).fetchone()
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found.")
        connection.execute("DELETE FROM core.documents WHERE id = %s", (document_id,))
    delete_document_assets(document_id, doc["storage_dir"], storage_root=STORAGE_ROOT)
    audit_admin_action(admin["id"], "document.moderated_deleted", "document", document_id, admin_email=admin["email"])
    return {"deleted": True, "document_id": document_id, "filename": doc["filename"]}


@router.get("/admins", summary="List dashboard administrator accounts")
async def list_admins(admin: dict = Depends(_require_admin)) -> dict:
    now_iso = utc_stamp()
    with database() as connection:
        rows = connection.execute(
            """SELECT u.id, u.email, u.display_name, COALESCE(u.role, 'admin') AS role,
                      u.is_active, u.created_at, u.last_login_at,
                      (SELECT COUNT(*) FROM access.admin_sessions s WHERE s.admin_user_id = u.id AND s.expires_at > %s) AS active_sessions
               FROM access.admin_users u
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
    actor = str(admin.get("email") or "admin")
    try:
        with database() as connection:
            inserted = row_dict(
                connection.execute(
                    "INSERT INTO access.admin_users(email, display_name, password_hash, role, created_by, updated_by) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                    (email, display_name, hash_password(payload.password), payload.role, actor, actor),
                ).fetchone()
            )
            if not inserted:
                raise HTTPException(status_code=500, detail="Could not create admin user.")
            admin_id = inserted["id"]
            row = connection.execute(
                """SELECT id, email, display_name, COALESCE(role, 'admin') AS role, is_active, created_by, updated_by, created_at, last_login_at
                   FROM access.admin_users WHERE id = %s""",
                (admin_id,),
            ).fetchone()
    except Exception as error:
        if _is_unique_violation(error):
            raise HTTPException(status_code=409, detail="An admin account with that email already exists.") from error
        raise
    audit_admin_action(admin["id"], "admin_user.created", "admin_user", str(admin_id), admin_email=admin["email"])
    return row_dict(row) or {}


@router.patch("/admins/{admin_id}", summary="Update or deactivate an administrator account")
async def update_admin(admin_id: int, payload: AdminUserUpdate, admin: dict = Depends(_require_admin)) -> dict:
    if admin_id == admin["id"] and payload.is_active is False:
        raise HTTPException(status_code=409, detail="You cannot deactivate your own active admin account.")
    with database() as connection:
        existing = connection.execute(
            "SELECT id, display_name, COALESCE(role, 'admin') AS role, is_active FROM access.admin_users WHERE id = %s",
            (admin_id,),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Admin user not found.")
        next_name = payload.display_name.strip() if payload.display_name is not None else existing["display_name"]
        if not next_name:
            raise HTTPException(status_code=422, detail="Display name cannot be blank.")
        next_role = payload.role or existing["role"]
        next_active = bool(payload.is_active) if payload.is_active is not None else bool(existing["is_active"])
        connection.execute(
            "UPDATE access.admin_users SET display_name = %s, role = %s, is_active = %s, updated_by = %s WHERE id = %s",
            (next_name, next_role, next_active, str(admin.get("email") or "admin"), admin_id),
        )
        if payload.is_active is False:
            connection.execute("DELETE FROM access.admin_sessions WHERE admin_user_id = %s", (admin_id,))
        updated = connection.execute(
            """SELECT id, email, display_name, COALESCE(role, 'admin') AS role, is_active, created_by, updated_by, created_at, last_login_at
               FROM access.admin_users WHERE id = %s""",
            (admin_id,),
        ).fetchone()
    audit_admin_action(admin["id"], "admin_user.updated", "admin_user", str(admin_id), admin_email=admin["email"])
    return row_dict(updated) or {}


@router.get("/security/lockouts", summary="List active brute-force login lockouts")
async def list_lockouts(admin: dict = Depends(_require_admin)) -> dict:
    now_iso = utc_stamp()
    with database() as connection:
        rows = connection.execute(
            """SELECT attempt_key, failures, first_failed_at, locked_until
               FROM access.admin_login_attempts
               WHERE locked_until IS NOT NULL AND locked_until > %s
               ORDER BY locked_until DESC""",
            (now_iso,),
        ).fetchall()
    return {"lockouts": [dict(row) for row in rows]}


@router.delete("/security/lockouts/{attempt_key:path}", summary="Clear an active brute-force login lockout")
async def unlock_attempt(attempt_key: str, admin: dict = Depends(_require_admin)) -> dict:
    with database() as connection:
        cursor = connection.execute("DELETE FROM access.admin_login_attempts WHERE attempt_key = %s", (attempt_key,))
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Lockout record not found.")
    audit_admin_action(admin["id"], "admin.lockout_cleared", "admin_login_attempt", attempt_key, admin_email=admin["email"])
    return {"cleared": True, "attempt_key": attempt_key}


@router.get("/system-status", summary="Inspect server security posture and database health")
async def system_status(admin: dict = Depends(_require_admin)) -> dict:
    health = database_health()
    now_iso = utc_stamp()
    journal_mode = "postgres-pool" if is_postgres() else "wal"
    migrations_count = 0
    with database() as connection:
        if not is_postgres():
            jm_row = row_dict(connection.execute("PRAGMA journal_mode").fetchone()) or {}
            journal_mode = str(jm_row.get("journal_mode") or next(iter(jm_row.values()), journal_mode))
            mig_row = row_dict(connection.execute("SELECT COUNT(*) AS count FROM schema_migrations").fetchone()) or {}
            migrations_count = int(mig_row.get("count", 0))
        else:
            migrations_count = 1
        doc_stats = row_dict(
            connection.execute(
                """SELECT
                     (SELECT COUNT(*) FROM core.documents) AS documents,
                     (SELECT COUNT(*) FROM core.timetables) AS timetables,
                     (SELECT COUNT(*) FROM schedule.schedule_slots) AS schedule_slots,
                     (SELECT COUNT(*) FROM access.api_users WHERE approval_status = 'pending') AS pending_users,
                     (SELECT COUNT(*) FROM access.user_sessions WHERE expires_at > %s) AS active_studio_sessions""",
                (now_iso,),
            ).fetchone()
        ) or {}
    return {
        "database": {
            "backend": health.get("backend"),
            "storage_backend": storage_mode(),
            "journal_mode": journal_mode,
            "migrations_applied": migrations_count,
            **doc_stats,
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
        "platform": get_platform_settings(),
    }
