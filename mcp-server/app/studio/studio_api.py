from __future__ import annotations

import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import BaseModel

from ..security.admin_security import (
    MCP_KEY_PREFIX,
    SCOPE_LEVELS,
    authenticate_user_session,
    check_login_lockout,
    clear_login_failures,
    create_user_session,
    current_mcp_auth_info,
    current_mcp_key_id,
    current_mcp_key_scope,
    expire_stale_api_keys,
    extract_client_ip,
    get_platform_settings,
    hash_password,
    invalidate_auth_cache,
    key_digest,
    needs_password_rehash,
    parse_allowed_cidrs,
    record_login_failure,
    revoke_user_session,
    utc_now,
    utc_stamp,
    verify_password,
)
from ..core.config import DEFAULT_KEY_EXPIRY_DAYS
from ..core.database import database, parse_json_field, require_pg_uuid, row_dict
from ..mcp.mcp_openapi import tool_result_payload
from ..mcp.mcp_server import mcp
from .schedule_reports import DAYS, REPORTS, build_report, report_pdf


STUDIO_SESSION_COOKIE = "feeliq_studio_session"
STUDIO_CSRF_COOKIE = "feeliq_studio_csrf"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PLAYGROUND_READ_TOOLS = {
    "check_backend_status",
    "list_documents",
    "list_timetables",
    "get_timetable",
    "query_timetable_slots",
    "find_free_faculty",
    "find_free_rooms",
    "get_faculty_schedule",
    "get_weekly_workload_audit",
    "detect_schedule_clashes",
}

router = APIRouter(prefix="/studio/api", tags=["Studio"])


class StudioSignup(BaseModel):
    name: str
    email: str
    password: str
    notes: str = ""


class StudioLogin(BaseModel):
    email: str
    password: str


class StudioAccountUpdate(BaseModel):
    name: str | None = None
    notes: str | None = None
    current_password: str | None = None
    new_password: str | None = None


class StudioKeyCreate(BaseModel):
    name: str
    scope: str = "read"
    rate_limit_per_min: int | None = None
    allowed_cidrs: str = ""
    expires_in_days: int | None = None


class StudioKeyUpdate(BaseModel):
    name: str | None = None
    scope: str | None = None
    rate_limit_per_min: int | None = None
    allowed_cidrs: str | None = None


class StudioKeyRotate(BaseModel):
    grace_hours: int = 0


class StudioPlaygroundRun(BaseModel):
    tool_name: str
    arguments: dict[str, Any] | None = None
    key_id: str | None = None


def _validate_email(raw: str) -> str:
    email = (raw or "").strip().lower()
    if not email or len(email) > 160 or not _EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    return email


def _validate_password(password: str) -> str:
    if not password or len(password) < 10:
        raise HTTPException(status_code=422, detail="Password must be at least 10 characters.")
    if not any(ch.isalpha() for ch in password) or not any(ch.isdigit() for ch in password):
        raise HTTPException(status_code=422, detail="Password must contain both letters and numbers.")
    return password


def _validate_scope(scope: str) -> str:
    cleaned = (scope or "read").strip().lower()
    if cleaned not in SCOPE_LEVELS:
        raise HTTPException(status_code=422, detail="Scope must be one of read, extract, approve.")
    return cleaned


def _public_user_dict(row: dict[str, Any], settings: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = settings or get_platform_settings()
    max_keys = row.get("max_keys")
    effective_max_keys = int(max_keys) if max_keys is not None else int(cfg.get("default_user_max_keys", 5))
    max_rate = row.get("max_rate_limit_per_min")
    effective_max_rate = (
        int(max_rate) if max_rate is not None else int(cfg.get("default_rate_limit_per_min", 120))
    )
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "notes": row.get("notes") or "",
        "role": row.get("role") or "developer",
        "approval_status": row.get("approval_status") or "approved",
        "is_active": bool(row.get("is_active", True)),
        "max_keys": max_keys,
        "effective_max_keys": effective_max_keys,
        "max_rate_limit_per_min": max_rate,
        "effective_max_rate_limit_per_min": effective_max_rate,
        "created_by": row.get("created_by") or "system",
        "updated_by": row.get("updated_by") or "system",
        "created_at": row.get("created_at"),
        "last_login_at": row.get("last_login_at"),
    }


def _set_studio_cookies(response: JSONResponse, token: str, request: Request) -> None:
    is_https = getattr(getattr(request, "url", None), "scheme", "http") == "https"
    csrf_token = secrets.token_urlsafe(24)
    response.set_cookie(
        STUDIO_SESSION_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
        max_age=7 * 86400,
    )
    response.set_cookie(
        STUDIO_CSRF_COOKIE,
        csrf_token,
        httponly=False,
        samesite="lax",
        secure=is_https,
        path="/",
        max_age=7 * 86400,
    )


def _extract_session_token(request: Request) -> tuple[str | None, bool]:
    """Return ``(token, from_cookie)`` from X-Studio-Session, Bearer header, or cookie."""
    header_token = request.headers.get("x-studio-session", "").strip()
    if header_token:
        return header_token, False
    auth = request.headers.get("authorization", "")
    scheme, _, cred = auth.partition(" ")
    if scheme.lower() == "bearer" and cred.strip() and not cred.strip().startswith(MCP_KEY_PREFIX):
        return cred.strip(), False
    cookie_token = request.cookies.get(STUDIO_SESSION_COOKIE)
    if cookie_token:
        return cookie_token, True
    return None, False


def _require_studio_user(request: Request) -> dict[str, Any]:
    token, from_cookie = _extract_session_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in to access FeelIQ Developer Studio.")
    if from_cookie and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        csrf_cookie = request.cookies.get(STUDIO_CSRF_COOKIE, "")
        csrf_header = request.headers.get("x-csrf-token", "")
        if not csrf_cookie or not csrf_header or not secrets.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(status_code=403, detail="CSRF verification failed. Reload Studio and retry.")
    user = authenticate_user_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Studio session is invalid or expired.")
    return user


@router.get("/public-config", summary="Get safe public Studio configuration flags")
async def studio_public_config() -> dict[str, Any]:
    settings = get_platform_settings()
    return {
        "allow_public_signup": bool(settings.get("allow_public_signup", True)),
        "require_signup_approval": bool(settings.get("require_signup_approval", False)),
        "maintenance_mode": bool(settings.get("maintenance_mode", False)),
        "platform_announcement": str(settings.get("platform_announcement") or ""),
    }


@router.post("/signup", summary="Register a new Studio developer account")
async def signup(request: Request, payload: StudioSignup):
    settings = get_platform_settings()
    if not settings.get("allow_public_signup", True):
        raise HTTPException(status_code=403, detail="Public signup is currently disabled by an administrator.")

    name = " ".join((payload.name or "").split())
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Enter a display name of at least 2 characters.")
    email = _validate_email(payload.email)
    password = _validate_password(payload.password)

    approval_status = "pending" if settings.get("require_signup_approval", False) else "approved"
    user_id = str(uuid.uuid4())
    now_iso = utc_stamp()
    pw_hash = hash_password(password)

    with database() as connection:
        existing = connection.execute(
            "SELECT id FROM access.api_users WHERE LOWER(email) = %s",
            (email,),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with that email address already exists.")
        connection.execute(
            """INSERT INTO access.api_users(
                   id, name, email, password_hash, notes, role, approval_status,
                   is_active, email_verified, created_by, updated_by, created_at, updated_at
               ) VALUES (%s, %s, %s, %s, %s, 'developer', %s, TRUE, FALSE, %s, %s, %s, %s)""",
            (user_id, name[:80], email, pw_hash, (payload.notes or "").strip()[:300], approval_status, email, email, now_iso, now_iso),
        )
        row = connection.execute("SELECT * FROM access.api_users WHERE id = %s", (user_id,)).fetchone()

    if approval_status != "approved":
        return {
            "created": True,
            "authenticated": False,
            "approval_status": "pending",
            "message": "Account created and awaiting administrator approval before signing in.",
        }

    client_ip = extract_client_ip(request)
    user_agent = request.headers.get("user-agent", "") if hasattr(request, "headers") else ""
    token, expires_at = create_user_session(user_id, client_ip=client_ip, user_agent=user_agent)
    response = JSONResponse(
        {
            "created": True,
            "authenticated": True,
            "approval_status": "approved",
            "expires_at": expires_at,
            "user": _public_user_dict(row_dict(row) or {}, settings),
        }
    )
    _set_studio_cookies(response, token, request)
    return response


@router.post("/login", summary="Sign in to FeelIQ Developer Studio")
async def login(request: Request, payload: StudioLogin):
    email = _validate_email(payload.email)
    client_ip = extract_client_ip(request)
    locked, retry_after = check_login_lockout(email, client_ip)
    if locked:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed sign-in attempts. Retry in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )

    with database() as connection:
        row = row_dict(
            connection.execute(
                "SELECT * FROM access.api_users WHERE LOWER(email) = %s",
                (email,),
            ).fetchone()
        )

    if not row or not row.get("password_hash") or not verify_password(payload.password, row["password_hash"]):
        now_locked, lock_sec = record_login_failure(email, client_ip)
        if now_locked:
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed sign-in attempts. Retry in {lock_sec} seconds.",
                headers={"Retry-After": str(lock_sec)},
            )
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    if not row["is_active"]:
        raise HTTPException(status_code=403, detail="This account has been suspended by an administrator.")
    status = row.get("approval_status") or "approved"
    if status == "pending":
        raise HTTPException(status_code=403, detail="Your developer account is awaiting administrator approval.")
    if status == "rejected":
        raise HTTPException(status_code=403, detail="Your signup request was declined by an administrator.")

    clear_login_failures(email, client_ip)
    if needs_password_rehash(row["password_hash"]):
        with database() as connection:
            connection.execute(
                "UPDATE access.api_users SET password_hash = %s, updated_by = %s WHERE id = %s",
                (hash_password(payload.password), email, row["id"]),
            )

    user_agent = request.headers.get("user-agent", "") if hasattr(request, "headers") else ""
    token, expires_at = create_user_session(row["id"], client_ip=client_ip, user_agent=user_agent)
    settings = get_platform_settings()
    response = JSONResponse(
        {
            "authenticated": True,
            "expires_at": expires_at,
            "user": _public_user_dict(row_dict(row) or {}, settings),
        }
    )
    _set_studio_cookies(response, token, request)
    return response


@router.post("/logout", summary="Sign out of FeelIQ Developer Studio")
async def logout(request: Request) -> JSONResponse:
    token, _ = _extract_session_token(request)
    revoke_user_session(token)
    response = JSONResponse({"logged_out": True})
    response.delete_cookie(STUDIO_SESSION_COOKIE, path="/")
    response.delete_cookie(STUDIO_CSRF_COOKIE, path="/")
    return response


@router.get("/me", summary="Get the signed-in Studio developer profile")
async def studio_me(user: dict[str, Any] = Depends(_require_studio_user)) -> dict[str, Any]:
    return {"authenticated": True, "user": _public_user_dict(user)}


@router.patch("/account", summary="Update Studio profile or password")
async def studio_update_account(
    payload: StudioAccountUpdate,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    updates: list[str] = []
    params: list[Any] = []
    if payload.name is not None:
        cleaned = " ".join(payload.name.split())
        if len(cleaned) < 2:
            raise HTTPException(status_code=422, detail="Name must be at least 2 characters.")
        updates.append("name = %s")
        params.append(cleaned[:80])
    if payload.notes is not None:
        updates.append("notes = %s")
        params.append(payload.notes.strip()[:300])
    if payload.new_password is not None:
        with database() as connection:
            pw_row = row_dict(
                connection.execute(
                    "SELECT password_hash FROM access.api_users WHERE id = %s",
                    (user["id"],),
                ).fetchone()
            )
        if not pw_row or not pw_row.get("password_hash") or not verify_password(
            payload.current_password or "", pw_row["password_hash"]
        ):
            raise HTTPException(status_code=403, detail="Current password is incorrect.")
        _validate_password(payload.new_password)
        updates.append("password_hash = %s")
        params.append(hash_password(payload.new_password))

    if updates:
        updates.append("updated_by = %s")
        params.append(user.get("email") or "system")
        updates.append("updated_at = %s")
        params.append(utc_stamp())
        params.append(user["id"])
        with database() as connection:
            connection.execute(
                f"UPDATE access.api_users SET {', '.join(updates)} WHERE id = %s",
                params,
            )
            row = connection.execute("SELECT * FROM access.api_users WHERE id = %s", (user["id"],)).fetchone()
        return {"user": _public_user_dict(row_dict(row) or {})}
    return {"user": _public_user_dict(user)}


@router.get("/keys", summary="List API keys owned by the signed-in developer")
async def list_studio_keys(user: dict[str, Any] = Depends(_require_studio_user)) -> dict[str, Any]:
    settings = get_platform_settings()
    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        rows = connection.execute(
            """SELECT id, name, key_prefix, status, scope, rate_limit_per_min,
                      allowed_cidrs, rotated_from_id, expires_at, last_used_at,
                      usage_count, created_by, updated_by, created_at, updated_at, revoked_at
               FROM access.api_keys
               WHERE user_id = %s
               ORDER BY created_at DESC""",
            (user["id"],),
        ).fetchall()
    keys = [dict(r) for r in rows]
    active_count = sum(1 for k in keys if k["status"] == "active")
    max_keys = (
        int(user["max_keys"])
        if user.get("max_keys") is not None
        else int(settings.get("default_user_max_keys", 5))
    )
    return {
        "keys": keys,
        "quota": {
            "active": active_count,
            "max_keys": max_keys,
            "remaining": max(0, max_keys - active_count),
        },
    }


def _check_rate_ceiling(requested: int | None, user: dict[str, Any], settings: dict[str, Any]) -> int | None:
    if requested is None:
        return None
    val = int(requested)
    if val < 1 or val > 10000:
        raise HTTPException(status_code=422, detail="rate_limit_per_min must be between 1 and 10000.")
    user_cap = user.get("max_rate_limit_per_min")
    ceiling = int(user_cap) if user_cap is not None and int(user_cap) > 0 else int(
        settings.get("default_rate_limit_per_min", 120) or 10000
    )
    if user_cap is not None and int(user_cap) > 0 and val > int(user_cap):
        raise HTTPException(
            status_code=422,
            detail=f"Rate limit cannot exceed your account maximum of {int(user_cap)} req/min.",
        )
    return min(val, ceiling) if user_cap is not None and int(user_cap) > 0 else val


@router.post("/keys", summary="Create a scoped MCP API key for the signed-in developer")
async def create_studio_key(
    payload: StudioKeyCreate,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    name = " ".join((payload.name or "").split())
    if len(name) < 2:
        raise HTTPException(status_code=422, detail="Key label must be at least 2 characters.")
    scope = _validate_scope(payload.scope)
    try:
        allowed_cidrs = parse_allowed_cidrs(payload.allowed_cidrs)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=f"Invalid CIDR or IP address: {error}") from error

    settings = get_platform_settings()
    rate_limit = _check_rate_ceiling(payload.rate_limit_per_min, user, settings)
    max_keys = (
        int(user["max_keys"])
        if user.get("max_keys") is not None
        else int(settings.get("default_user_max_keys", 5))
    )

    expiry_days = DEFAULT_KEY_EXPIRY_DAYS if payload.expires_in_days is None else int(payload.expires_in_days)
    if expiry_days < 1 or expiry_days > 3650:
        raise HTTPException(status_code=422, detail="expires_in_days must be between 1 and 3650.")
    now = utc_now()
    now_iso = utc_stamp(now)
    expires_at = utc_stamp(now + timedelta(days=expiry_days))
    actor = str(user.get("email") or user["id"])

    key_id = str(uuid.uuid4())
    raw_key = f"{MCP_KEY_PREFIX}{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:24]
    digest = key_digest(raw_key)

    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        active_row = row_dict(
            connection.execute(
                "SELECT COUNT(*) AS count FROM access.api_keys WHERE user_id = %s AND status = 'active'",
                (user["id"],),
            ).fetchone()
        )
        active_count = int((active_row or {}).get("count", 0))
        if active_count >= max_keys:
            raise HTTPException(
                status_code=403,
                detail=f"Key quota reached ({active_count}/{max_keys}). Revoke an unused key or contact an administrator.",
            )
        connection.execute(
            """INSERT INTO access.api_keys(
                   id, user_id, name, key_prefix, key_hash, status, scope,
                   rate_limit_per_min, allowed_cidrs, expires_at,
                   created_by, updated_by, created_at, updated_at
               ) VALUES (%s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s)""",
            (key_id, user["id"], name[:80], key_prefix, digest, scope, rate_limit, allowed_cidrs, expires_at, actor, actor, now_iso, now_iso),
        )
        row = connection.execute(
            """SELECT id, name, key_prefix, status, scope, rate_limit_per_min,
                      allowed_cidrs, expires_at, created_by, updated_by, created_at, updated_at
               FROM access.api_keys WHERE id = %s""",
            (key_id,),
        ).fetchone()
    return {**(row_dict(row) or {}), "api_key": raw_key}


@router.patch("/keys/{key_id}", summary="Update an existing Studio API key's settings")
async def update_studio_key(
    key_id: str,
    payload: StudioKeyUpdate,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    settings = get_platform_settings()
    actor = str(user.get("email") or user["id"])
    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        existing = connection.execute(
            "SELECT * FROM access.api_keys WHERE id = %s AND user_id = %s",
            (key_id, user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        if existing["status"] == "expired":
            raise HTTPException(status_code=409, detail="Expired API keys cannot be modified.")
        updates: list[str] = []
        params: list[Any] = []
        if payload.name is not None:
            cleaned = " ".join(payload.name.split())
            if len(cleaned) < 2:
                raise HTTPException(status_code=422, detail="Key label must be at least 2 characters.")
            updates.append("name = %s")
            params.append(cleaned[:80])
        if payload.scope is not None:
            updates.append("scope = %s")
            params.append(_validate_scope(payload.scope))
        if payload.rate_limit_per_min is not None:
            capped = _check_rate_ceiling(payload.rate_limit_per_min, user, settings)
            updates.append("rate_limit_per_min = %s")
            params.append(capped)
        if payload.allowed_cidrs is not None:
            try:
                updates.append("allowed_cidrs = %s")
                params.append(parse_allowed_cidrs(payload.allowed_cidrs))
            except ValueError as error:
                raise HTTPException(status_code=422, detail=f"Invalid CIDR or IP address: {error}") from error

        if updates:
            updates.append("updated_by = %s")
            params.append(actor)
            updates.append("updated_at = %s")
            params.append(utc_stamp())
            params.extend([key_id, user["id"]])
            connection.execute(
                f"UPDATE access.api_keys SET {', '.join(updates)} WHERE id = %s AND user_id = %s",
                params,
            )
            invalidate_auth_cache(key_id=key_id)
        updated = connection.execute(
            """SELECT id, name, key_prefix, status, scope, rate_limit_per_min,
                      allowed_cidrs, expires_at, last_used_at, usage_count,
                      created_by, updated_by, created_at, updated_at, revoked_at
               FROM access.api_keys WHERE id = %s AND user_id = %s""",
            (key_id, user["id"]),
        ).fetchone()
    return row_dict(updated) or {}


@router.post("/keys/{key_id}/rotate", summary="Rotate an active Studio API key")
async def rotate_studio_key(
    key_id: str,
    payload: StudioKeyRotate | None = None,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    grace_hours = max(0, min(168, int((payload.grace_hours if payload else 0) or 0)))
    raw_key = f"{MCP_KEY_PREFIX}{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:24]
    new_key_id = str(uuid.uuid4())
    digest = key_digest(raw_key)
    now = utc_now()
    now_iso = utc_stamp(now)
    actor = str(user.get("email") or user["id"])

    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        existing = connection.execute(
            "SELECT * FROM access.api_keys WHERE id = %s AND user_id = %s",
            (key_id, user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        if existing["status"] != "active":
            raise HTTPException(status_code=400, detail="Only active API keys can be rotated.")
        new_expires_at = existing["expires_at"] or utc_stamp(now + timedelta(days=DEFAULT_KEY_EXPIRY_DAYS))
        connection.execute(
            """INSERT INTO access.api_keys(
                   id, user_id, name, key_prefix, key_hash, status, scope,
                   rate_limit_per_min, allowed_cidrs, rotated_from_id, expires_at,
                   created_by, updated_by, created_at, updated_at
               ) VALUES (%s, %s, %s, %s, %s, 'active', %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                new_key_id,
                user["id"],
                existing["name"],
                key_prefix,
                digest,
                existing["scope"],
                existing["rate_limit_per_min"],
                existing["allowed_cidrs"],
                key_id,
                new_expires_at,
                actor,
                actor,
                now_iso,
                now_iso,
            ),
        )
        if grace_hours > 0:
            grace_iso = utc_stamp(now + timedelta(hours=grace_hours))
            connection.execute(
                "UPDATE access.api_keys SET expires_at = %s, updated_by = %s, updated_at = %s WHERE id = %s",
                (grace_iso, actor, now_iso, key_id),
            )
        else:
            connection.execute(
                "UPDATE access.api_keys SET status = 'revoked', revoked_at = %s, updated_by = %s, updated_at = %s WHERE id = %s",
                (now_iso, actor, now_iso, key_id),
            )
        created = connection.execute(
            """SELECT id, name, key_prefix, status, scope, rate_limit_per_min,
                      allowed_cidrs, rotated_from_id, expires_at, created_by, updated_by, created_at, updated_at
               FROM access.api_keys WHERE id = %s""",
            (new_key_id,),
        ).fetchone()
    invalidate_auth_cache(key_id=key_id)
    return {**(row_dict(created) or {}), "api_key": raw_key, "rotated_from_id": key_id, "grace_hours": grace_hours}


@router.post("/keys/{key_id}/revoke", summary="Revoke one of the developer's API keys")
async def revoke_studio_key(
    key_id: str,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    actor = str(user.get("email") or user["id"])
    now_iso = utc_stamp()
    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        existing = connection.execute(
            "SELECT id, status FROM access.api_keys WHERE id = %s AND user_id = %s",
            (key_id, user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        if existing["status"] == "active":
            connection.execute(
                "UPDATE access.api_keys SET status = 'revoked', revoked_at = %s, updated_by = %s, updated_at = %s WHERE id = %s AND user_id = %s",
                (now_iso, actor, now_iso, key_id, user["id"]),
            )
    invalidate_auth_cache(key_id=key_id)
    return {"revoked": existing["status"] != "expired", "status": "revoked" if existing["status"] == "active" else existing["status"], "id": key_id}


@router.delete("/keys/{key_id}", summary="Permanently delete one of the developer's API keys")
async def delete_studio_key(
    key_id: str,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    if not require_pg_uuid(key_id):
        raise HTTPException(status_code=404, detail="API key not found.")
    with database() as connection:
        existing = connection.execute(
            "SELECT id FROM access.api_keys WHERE id = %s AND user_id = %s",
            (key_id, user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="API key not found.")
        connection.execute(
            "DELETE FROM access.api_keys WHERE id = %s AND user_id = %s",
            (key_id, user["id"]),
        )
    invalidate_auth_cache(key_id=key_id)
    return {"deleted": True, "id": key_id}


def _parse_ts_hour(ts_value: Any) -> str | None:
    if not ts_value:
        return None
    text = str(ts_value).strip().replace("Z", "+00:00").replace(" ", "T")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return str(ts_value)[:13] + ":00"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:00")


@router.get("/overview", summary="Developer-scoped usage & key telemetry overview")
async def studio_overview(user: dict[str, Any] = Depends(_require_studio_user)) -> dict[str, Any]:
    now = utc_now()
    since_24h = utc_stamp(now - timedelta(hours=24))
    settings = get_platform_settings()
    user_info = _public_user_dict(user, settings)

    with database() as connection:
        expire_stale_api_keys(connection, user_id=user["id"])
        key_rows = connection.execute(
            """SELECT id, name, key_prefix, status, scope, usage_count, last_used_at
               FROM access.api_keys WHERE user_id = %s ORDER BY usage_count DESC""",
            (user["id"],),
        ).fetchall()
        activity_rows = connection.execute(
            """SELECT tool_name, success, duration_ms, created_at
               FROM telemetry.api_activity
               WHERE user_id = %s AND created_at >= %s
               ORDER BY created_at DESC""",
            (user["id"], since_24h),
        ).fetchall()

    total_calls = len(activity_rows)
    failed_calls = sum(1 for r in activity_rows if not r["success"])
    avg_ms = round(sum(float(r["duration_ms"] or 0) for r in activity_rows) / total_calls, 1) if total_calls else 0.0

    # Build continuous 24h hourly buckets for crisp chart rendering.
    hourly_map: dict[str, dict[str, Any]] = {}
    for offset in range(23, -1, -1):
        label = (now - timedelta(hours=offset)).strftime("%Y-%m-%d %H:00")
        hourly_map[label] = {"hour": label, "calls": 0, "failed": 0}
    tool_counts: dict[str, dict[str, Any]] = {}
    for row in activity_rows:
        bucket = _parse_ts_hour(row["created_at"])
        if bucket in hourly_map:
            hourly_map[bucket]["calls"] += 1
            if not row["success"]:
                hourly_map[bucket]["failed"] += 1
        tname = row["tool_name"]
        entry = tool_counts.setdefault(tname, {"tool_name": tname, "calls": 0, "total_ms": 0.0})
        entry["calls"] += 1
        entry["total_ms"] += float(row["duration_ms"] or 0)

    top_tools = [
        {
            "tool_name": t["tool_name"],
            "calls": t["calls"],
            "avg_ms": round(t["total_ms"] / t["calls"], 1) if t["calls"] else 0.0,
        }
        for t in sorted(tool_counts.values(), key=lambda x: -x["calls"])[:6]
    ]
    active_keys = sum(1 for k in key_rows if k["status"] == "active")
    return {
        "user": user_info,
        "summary": {
            "active_keys": active_keys,
            "max_keys": user_info["effective_max_keys"],
            "total_all_time_calls": sum(int(k["usage_count"] or 0) for k in key_rows),
            "calls_24h": total_calls,
            "failed_24h": failed_calls,
            "avg_duration_ms_24h": avg_ms,
        },
        "hourly": list(hourly_map.values()),
        "top_tools": top_tools,
        "keys": [dict(k) for k in key_rows],
    }


@router.get("/usage", summary="List paginated MCP activity for the signed-in developer")
async def studio_usage(
    key_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    tool: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    clauses = ["a.user_id = %s"]
    params: list[Any] = [user["id"]]
    if key_id:
        if not require_pg_uuid(key_id):
            return {"total": 0, "limit": limit, "offset": offset, "events": []}
        clauses.append("a.api_key_id = %s")
        params.append(key_id)
    if status == "success":
        clauses.append("a.success = TRUE")
    elif status == "failed":
        clauses.append("a.success = FALSE")
    if tool and tool.strip():
        clauses.append("LOWER(a.tool_name) LIKE %s")
        params.append(f"%{tool.strip().lower()}%")

    where = "WHERE " + " AND ".join(clauses)
    with database() as connection:
        total_row = row_dict(
            connection.execute(
                f"SELECT COUNT(*) AS total FROM telemetry.api_activity a {where}",
                params,
            ).fetchone()
        )
        rows = connection.execute(
            f"""SELECT a.id, a.api_key_id, a.tool_name, a.success, a.duration_ms, a.created_at,
                       k.name AS key_name, k.key_prefix
                FROM telemetry.api_activity a
                LEFT JOIN access.api_keys k ON k.id = a.api_key_id
                {where}
                ORDER BY a.created_at DESC
                LIMIT %s OFFSET %s""",
            [*params, limit, offset],
        ).fetchall()
    return {"total": int((total_row or {}).get("total", 0)), "limit": limit, "offset": offset, "events": [dict(r) for r in rows]}


def _report_slots(user_id: str) -> list[dict[str, Any]]:
    with database() as connection:
        rows = connection.execute(
            """SELECT s.* FROM schedule.schedule_slots s
               JOIN core.timetables t ON t.id = s.timetable_id
               WHERE t.owner_user_id = %s AND s.verification_status = 'approved'
                 AND s.is_break = FALSE
               ORDER BY s.day_order, s.start_minutes, s.section, s.id""",
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


@router.get("/reports/options", summary="List available approved report filters")
async def studio_report_options(user: dict[str, Any] = Depends(_require_studio_user)):
    slots = _report_slots(user["id"])
    with database() as connection:
        counts = connection.execute(
            """SELECT count(DISTINCT t.id) AS timetables,
                      count(s.id) FILTER (WHERE NOT s.is_break) AS slots
               FROM core.timetables t
               LEFT JOIN schedule.schedule_slots s ON s.timetable_id = t.id
               WHERE t.owner_user_id = %s""",
            (user["id"],),
        ).fetchone()
    return {"semesters": sorted({s["semester"] for s in slots if s["semester"]}),
            "sessions": sorted({s["academic_session"] for s in slots if s["academic_session"]}),
            "owned_timetables": int(counts["timetables"]),
            "indexed_slots": int(counts["slots"]),
            "approved_slots": len(slots)}


def _report_minutes(value: str | None) -> int | None:
    if not value:
        return None
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise HTTPException(status_code=422, detail="Time must use HH:MM.")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


@router.get("/reports", summary="Generate an approved schedule report")
async def studio_schedule_report(
    report: str = "free_faculty", day: str = "Monday", semester: str = "",
    session: str = "", start: str = "", end: str = "", format: str = "json",
    user: dict[str, Any] = Depends(_require_studio_user),
):
    if report not in REPORTS or day not in DAYS or format not in ("json", "pdf"):
        raise HTTPException(status_code=422, detail="Invalid report, day or format.")
    lo, hi = _report_minutes(start), _report_minutes(end)
    if (lo is None) != (hi is None) or (lo is not None and hi is not None and hi <= lo):
        raise HTTPException(status_code=422, detail="Provide both times, with end after start.")
    slots = _report_slots(user["id"])
    if session:
        slots = [s for s in slots if s["academic_session"] == session]
    result = build_report(slots, report, day, semester, lo, hi)
    if format == "pdf":
        title = report.replace("_", " ").title()
        subtitle = f"{day} | Semester: {semester or 'All'} | Session: {session or 'All'}"
        data = report_pdf(title, subtitle, result["columns"], result["rows"])
        return Response(data, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{report}.pdf"',
                                 "Cache-Control": "no-store"})
    return result


@router.get("/timetables", summary="List saved campus and developer timetables")
async def studio_timetables(user: dict[str, Any] = Depends(_require_studio_user)) -> dict[str, Any]:
    with database() as connection:
        rows = connection.execute(
            """SELECT t.id, t.owner_user_id, t.metadata_json, d.filename, p.page_number, p.crop_status,
                      (SELECT verification_status FROM core.timetable_versions v
                       WHERE v.timetable_id = t.id ORDER BY version_number DESC LIMIT 1) AS verification_status
               FROM core.timetables t
               JOIN core.pages p ON p.id = t.page_id
               JOIN core.documents d ON d.id = p.document_id
               ORDER BY d.uploaded_at DESC, p.page_number
               LIMIT 100"""
        ).fetchall()
    return {
        "timetables": [
            {
                "id": r["id"],
                "owned_by_me": r["owner_user_id"] == user["id"],
                "filename": r["filename"],
                "page_number": r["page_number"],
                "crop_status": r["crop_status"],
                "verification_status": r["verification_status"] or "unverified",
                "metadata": parse_json_field(r["metadata_json"], {}),
            }
            for r in rows
        ]
    }


@router.post("/playground/run", summary="Execute a safe MCP tool inside Studio Playground")
async def studio_playground_run(
    payload: StudioPlaygroundRun,
    user: dict[str, Any] = Depends(_require_studio_user),
) -> dict[str, Any]:
    tool_name = (payload.tool_name or "").strip()
    if tool_name not in _PLAYGROUND_READ_TOOLS:
        raise HTTPException(
            status_code=403,
            detail=f"Playground restricts execution to read-only inspection tools ({', '.join(sorted(_PLAYGROUND_READ_TOOLS))}).",
        )
    available = {tool.name for tool in await mcp.list_tools()}
    if tool_name not in available:
        raise HTTPException(status_code=404, detail=f"Unknown MCP tool: {tool_name}")

    selected_key: dict[str, Any] | None = None
    if payload.key_id:
        if not require_pg_uuid(payload.key_id):
            raise HTTPException(status_code=404, detail="Selected API key was not found.")
        with database() as connection:
            selected_key = connection.execute(
                "SELECT id, name, key_prefix, scope, status FROM access.api_keys WHERE id = %s AND user_id = %s",
                (payload.key_id, user["id"]),
            ).fetchone()
        if not selected_key or selected_key["status"] != "active":
            raise HTTPException(status_code=400, detail="Selected API key must be active and owned by your account.")

    key_tok = current_mcp_key_id.set(selected_key["id"] if selected_key else None)
    scope_tok = current_mcp_key_scope.set(selected_key["scope"] if selected_key else "read")
    info_tok = current_mcp_auth_info.set(
        {
            "user_id": user["id"],
            "user_name": user["name"],
            "user_email": user["email"],
            "key_id": selected_key["id"] if selected_key else None,
            "scope": selected_key["scope"] if selected_key else "read",
        }
    )
    started = time.perf_counter()
    try:
        raw_result = await mcp.call_tool(tool_name, payload.arguments or {})
        result = tool_result_payload(raw_result)
        duration_ms = round((time.perf_counter() - started) * 1000.0, 1)
        return {"ok": True, "tool_name": tool_name, "duration_ms": duration_ms, "result": result}
    except ToolError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    finally:
        current_mcp_auth_info.reset(info_tok)
        current_mcp_key_scope.reset(scope_tok)
        current_mcp_key_id.reset(key_tok)
