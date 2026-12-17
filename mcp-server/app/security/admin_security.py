from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import secrets
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.responses import JSONResponse

from ..core.config import (
    ADMIN_BOOTSTRAP_EMAIL,
    ADMIN_BOOTSTRAP_PASSWORD,
    ADMIN_LOGIN_LOCKOUT_MINUTES,
    ADMIN_LOGIN_MAX_ATTEMPTS,
    AUTH_CACHE_TTL_SECONDS,
    MCP_KEY_PEPPER,
    MCP_RATE_LIMIT_PER_MIN,
    TRUST_PROXY_HEADERS,
    USER_SESSION_TTL_HOURS,
)
from ..core.database import database, parse_json_field, require_pg_uuid, row_dict


PASSWORD_HASH_ROUNDS = 600_000
ADMIN_SESSION_HOURS = 12
MCP_KEY_PREFIX = "timetable_live_"
SCOPE_LEVELS = {"read": 1, "extract": 2, "approve": 3}

DEFAULT_PLATFORM_SETTINGS: dict[str, Any] = {
    "allow_public_signup": True,
    "require_signup_approval": False,
    "default_user_max_keys": 5,
    "default_rate_limit_per_min": MCP_RATE_LIMIT_PER_MIN or 120,
    "maintenance_mode": False,
    "platform_announcement": "",
}

current_mcp_key_id: ContextVar[str | None] = ContextVar("current_mcp_key_id", default=None)
current_mcp_key_scope: ContextVar[str] = ContextVar("current_mcp_key_scope", default="approve")
current_mcp_auth_info: ContextVar[dict | None] = ContextVar("current_mcp_auth_info", default=None)

_cache_lock = threading.Lock()
_auth_cache: dict[str, tuple[float, dict]] = {}
_settings_lock = threading.Lock()
_settings_cache: tuple[float, dict[str, Any]] | None = None
_SETTINGS_CACHE_TTL = 10.0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_stamp(value: datetime | None = None) -> str:
    return (value or utc_now()).isoformat(timespec="seconds")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_HASH_ROUNDS)
    return f"pbkdf2_sha256${PASSWORD_HASH_ROUNDS}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, rounds, salt_hex, digest_hex = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(rounds))
        return hmac.compare_digest(derived.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def needs_password_rehash(stored: str) -> bool:
    try:
        algorithm, rounds, _salt_hex, _digest_hex = stored.split("$", 3)
        return algorithm != "pbkdf2_sha256" or int(rounds) < PASSWORD_HASH_ROUNDS
    except (ValueError, TypeError):
        return True


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def key_digest(raw_key: str) -> str:
    """Compute keyed HMAC-SHA256 digest when MCP_KEY_PEPPER is configured, else SHA-256."""
    if MCP_KEY_PEPPER:
        return hmac.new(MCP_KEY_PEPPER.encode("utf-8"), raw_key.encode("utf-8"), hashlib.sha256).hexdigest()
    return token_hash(raw_key)


def current_mcp_actor() -> str:
    info = current_mcp_auth_info.get() or {}
    return str(info.get("user_email") or info.get("key_id") or "system")


def invalidate_auth_cache(key_id: str | None = None, user_id: str | None = None) -> None:
    with _cache_lock:
        if key_id is None and user_id is None:
            _auth_cache.clear()
            return
        stale = [
            digest
            for digest, (_exp, payload) in _auth_cache.items()
            if (key_id and payload.get("key_id") == key_id) or (user_id and payload.get("user_id") == user_id)
        ]
        for digest in stale:
            _auth_cache.pop(digest, None)


def invalidate_platform_settings_cache() -> None:
    global _settings_cache
    with _settings_lock:
        _settings_cache = None


def get_platform_settings(connection=None) -> dict[str, Any]:
    global _settings_cache
    if connection is None:
        with _settings_lock:
            if _settings_cache and _settings_cache[0] > time.monotonic():
                return dict(_settings_cache[1])
        with database() as conn:
            return get_platform_settings(connection=conn)

    settings = dict(DEFAULT_PLATFORM_SETTINGS)
    try:
        rows = connection.execute("SELECT key, value_json FROM platform.settings").fetchall()
    except Exception:
        return settings
    for row in rows:
        key = row["key"]
        if key in settings:
            parsed = parse_json_field(row["value_json"], settings[key])
            if key in {"allow_public_signup", "require_signup_approval", "maintenance_mode"}:
                settings[key] = bool(parsed)
            elif key in {"default_user_max_keys", "default_rate_limit_per_min"}:
                try:
                    settings[key] = max(0, int(parsed))
                except (TypeError, ValueError):
                    pass
            elif key == "platform_announcement":
                settings[key] = str(parsed or "").strip()[:500]
    with _settings_lock:
        _settings_cache = (time.monotonic() + _SETTINGS_CACHE_TTL, dict(settings))
    return settings


def update_platform_settings(updates: dict[str, Any], updated_by: str) -> dict[str, Any]:
    allowed = set(DEFAULT_PLATFORM_SETTINGS.keys())
    clean_updates: dict[str, Any] = {}
    for key, val in updates.items():
        if key not in allowed or val is None:
            continue
        if key in {"allow_public_signup", "require_signup_approval", "maintenance_mode"}:
            clean_updates[key] = bool(val)
        elif key == "default_user_max_keys":
            clean_updates[key] = max(1, min(100, int(val)))
        elif key == "default_rate_limit_per_min":
            clean_updates[key] = max(0, min(10000, int(val)))
        elif key == "platform_announcement":
            clean_updates[key] = str(val).strip()[:500]

    if clean_updates:
        now_iso = utc_stamp()
        with database() as connection:
            for key, val in clean_updates.items():
                connection.execute(
                    """INSERT INTO platform.settings(key, value_json, created_by, updated_by, updated_at)
                       VALUES (%s, %s, %s, %s, %s)
                       ON CONFLICT(key) DO UPDATE SET
                         value_json = excluded.value_json,
                         updated_by = excluded.updated_by,
                         updated_at = excluded.updated_at""",
                    (key, json.dumps(val), updated_by, updated_by, now_iso),
                )
        invalidate_platform_settings_cache()
        invalidate_auth_cache()
    return get_platform_settings()


def bootstrap_admin() -> None:
    """Create the first admin once, from environment configuration, without a default password."""
    if not ADMIN_BOOTSTRAP_EMAIL or not ADMIN_BOOTSTRAP_PASSWORD:
        return
    if len(ADMIN_BOOTSTRAP_PASSWORD) < 12:
        raise RuntimeError("ADMIN_BOOTSTRAP_PASSWORD must contain at least 12 characters.")
    with database() as connection:
        existing = connection.execute(
            "SELECT id FROM access.admin_users WHERE email = %s", (ADMIN_BOOTSTRAP_EMAIL,)
        ).fetchone()
        if existing:
            return
        connection.execute(
            "INSERT INTO access.admin_users(email, display_name, password_hash, created_by, updated_by) VALUES (%s, %s, %s, %s, %s)",
            (ADMIN_BOOTSTRAP_EMAIL, "Administrator", hash_password(ADMIN_BOOTSTRAP_PASSWORD), "system", "system"),
        )


def parse_allowed_cidrs(raw_cidrs: str) -> str:
    """Validate and normalize comma-separated IP/CIDR entries."""
    cleaned = [part.strip() for part in (raw_cidrs or "").split(",") if part.strip()]
    normalized: list[str] = []
    for entry in cleaned:
        net = ipaddress.ip_network(entry, strict=False)
        normalized.append(str(net))
    return ", ".join(normalized)


def extract_client_ip(request) -> str:
    if TRUST_PROXY_HEADERS and hasattr(request, "headers"):
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    client = getattr(request, "client", None)
    return (getattr(client, "host", None) or "").strip()


def ip_allowed(client_ip: str, allowed_cidrs: str | None) -> bool:
    if not allowed_cidrs or not allowed_cidrs.strip():
        return True
    if not client_ip:
        return False
    try:
        addr = ipaddress.ip_address(client_ip.strip())
    except ValueError:
        return False
    for entry in allowed_cidrs.split(","):
        candidate = entry.strip()
        if not candidate:
            continue
        try:
            if addr in ipaddress.ip_network(candidate, strict=False):
                return True
        except ValueError:
            continue
    return False


def _mark_key_expired(key_id: str, now_iso: str | None = None) -> None:
    stamp = now_iso or utc_stamp()
    with database() as connection:
        connection.execute(
            """UPDATE access.api_keys
               SET status = 'expired', updated_by = 'system', updated_at = %s
               WHERE id = %s AND status = 'active'""",
            (stamp, key_id),
        )
    invalidate_auth_cache(key_id=key_id)


def expire_stale_api_keys(connection=None, *, user_id: str | None = None) -> int:
    """Persistently transition active keys whose expires_at timestamp has passed to 'expired'."""
    now_iso = utc_stamp()

    def _run(conn) -> list[str]:
        if user_id:
            rows = conn.execute(
                "SELECT id, expires_at FROM access.api_keys WHERE user_id = %s AND status = 'active' AND expires_at IS NOT NULL",
                (user_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id, expires_at FROM access.api_keys WHERE status = 'active' AND expires_at IS NOT NULL"
            ).fetchall()
        expired_ids = [
            str(r["id"])
            for r in rows
            if _is_expired(str(r["expires_at"]) if r["expires_at"] is not None else None)
        ]
        for exp_id in expired_ids:
            conn.execute(
                """UPDATE access.api_keys
                   SET status = 'expired', updated_by = 'system', updated_at = %s
                   WHERE id = %s AND status = 'active'""",
                (now_iso, exp_id),
            )
        return expired_ids

    if connection is not None:
        expired_ids = _run(connection)
    else:
        with database() as owned_conn:
            expired_ids = _run(owned_conn)

    for exp_id in expired_ids:
        invalidate_auth_cache(key_id=exp_id)
    return len(expired_ids)


def authenticate_mcp_key(raw_key: str) -> dict | None:
    if not raw_key or len(raw_key) > 256 or not raw_key.startswith(MCP_KEY_PREFIX):
        return None
    peppered = key_digest(raw_key)
    legacy = token_hash(raw_key)
    cache_key = peppered

    if AUTH_CACHE_TTL_SECONDS > 0:
        with _cache_lock:
            cached = _auth_cache.get(cache_key)
            if cached:
                exp_mono, payload = cached
                if exp_mono > time.monotonic():
                    if not _is_expired(payload.get("expires_at")):
                        return dict(payload)
                    expired_id = str(payload.get("key_id") or "")
                    _auth_cache.pop(cache_key, None)
                    if expired_id:
                        _mark_key_expired(expired_id)
                    return None
                _auth_cache.pop(cache_key, None)

    with database() as connection:
        row = row_dict(
            connection.execute(
                """SELECT k.id AS key_id, k.user_id, k.name AS key_name, k.key_prefix, k.status,
                          k.expires_at, k.scope, k.rate_limit_per_min, k.allowed_cidrs,
                          u.is_active, u.approval_status, u.max_rate_limit_per_min,
                          u.name AS user_name, u.email AS user_email
                   FROM access.api_keys k JOIN access.api_users u ON u.id = k.user_id
                   WHERE k.key_hash = %s OR k.key_hash = %s""",
                (peppered, legacy),
            ).fetchone()
        )

    if (
        not row
        or row["status"] != "active"
        or not row["is_active"]
        or (row["approval_status"] or "approved") != "approved"
    ):
        return None
    if _is_expired(row["expires_at"]):
        _mark_key_expired(str(row["key_id"]))
        return None

    explicit_limit = row["rate_limit_per_min"]
    user_cap = row["max_rate_limit_per_min"]
    if explicit_limit is not None and user_cap is not None and user_cap > 0:
        explicit_limit = min(int(explicit_limit), int(user_cap))
    elif explicit_limit is None and user_cap is not None and user_cap > 0:
        explicit_limit = int(user_cap)

    scope = row["scope"] if row["scope"] in SCOPE_LEVELS else "approve"
    payload = {
        "key_id": row["key_id"],
        "user_id": row["user_id"],
        "key_name": row["key_name"],
        "key_prefix": row["key_prefix"],
        "user_name": row["user_name"],
        "user_email": row["user_email"],
        "scope": scope,
        "rate_limit_per_min": explicit_limit,
        "allowed_cidrs": row["allowed_cidrs"] or "",
        "expires_at": row["expires_at"],
    }
    if AUTH_CACHE_TTL_SECONDS > 0:
        with _cache_lock:
            _auth_cache[cache_key] = (time.monotonic() + AUTH_CACHE_TTL_SECONDS, payload)
    return dict(payload)


def _is_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        expiry = datetime.fromisoformat(expires_at)
    except ValueError:
        return True
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    return expiry <= utc_now()


def scope_allows(held_scope: str, required_scope: str) -> bool:
    return SCOPE_LEVELS.get(held_scope, 0) >= SCOPE_LEVELS.get(required_scope, 99)


def check_mcp_rate_limit(key_id: str, key_limit: int | None = None) -> tuple[bool, int, int, int]:
    """Fixed-minute window rate limiter backed by telemetry.rate_limit_windows.

    Returns ``(allowed, retry_after_seconds, remaining, limit)``.
    """
    if key_limit is not None:
        limit = key_limit
    else:
        settings = get_platform_settings()
        limit = int(settings.get("default_rate_limit_per_min") or MCP_RATE_LIMIT_PER_MIN)
    if not limit or limit <= 0 or not require_pg_uuid(key_id):
        return True, 0, 0, 0
    now_sec = time.time()
    bucket = int(now_sec // 60)
    reset_sec = max(1, 60 - int(now_sec % 60))
    with database() as connection:
        row = connection.execute(
            """INSERT INTO telemetry.rate_limit_windows(key_id, window_epoch, hit_count, created_by, updated_by)
               VALUES (%s, %s, 1, %s, %s)
               ON CONFLICT(key_id, window_epoch)
               DO UPDATE SET hit_count = rate_limit_windows.hit_count + 1, updated_by = excluded.updated_by
               RETURNING hit_count""",
            (key_id, bucket, key_id, key_id),
        ).fetchone()
        count = int(row["hit_count"]) if row else 1
        if bucket % 5 == 0 and count == 1:
            connection.execute("DELETE FROM telemetry.rate_limit_windows WHERE window_epoch < %s", (bucket - 2,))
    if count > limit:
        return False, reset_sec, 0, limit
    return True, reset_sec, max(0, limit - count), limit


def check_login_lockout(email: str, client_ip: str = "") -> tuple[bool, int]:
    keys = [f"email:{email.lower()}"] + ([f"ip:{client_ip}"] if client_ip else [])
    now = utc_now()
    with database() as connection:
        for attempt_key in keys:
            row = connection.execute(
                "SELECT locked_until FROM access.admin_login_attempts WHERE attempt_key = %s",
                (attempt_key,),
            ).fetchone()
            if not row or not row["locked_until"]:
                continue
            try:
                until = datetime.fromisoformat(row["locked_until"])
            except ValueError:
                continue
            if until.tzinfo is None:
                until = until.replace(tzinfo=timezone.utc)
            if until > now:
                return True, max(1, int((until - now).total_seconds()) + 1)
    return False, 0


def record_login_failure(email: str, client_ip: str = "") -> tuple[bool, int]:
    keys = [f"email:{email.lower()}"] + ([f"ip:{client_ip}"] if client_ip else [])
    now = utc_now()
    now_iso = utc_stamp(now)
    lock_until = utc_stamp(now + timedelta(minutes=ADMIN_LOGIN_LOCKOUT_MINUTES))
    locked_any = False
    with database() as connection:
        for attempt_key in keys:
            row = connection.execute(
                "SELECT failures, first_failed_at FROM access.admin_login_attempts WHERE attempt_key = %s",
                (attempt_key,),
            ).fetchone()
            failures = 1
            if row:
                try:
                    first = datetime.fromisoformat(row["first_failed_at"])
                    if first.tzinfo is None:
                        first = first.replace(tzinfo=timezone.utc)
                    if (now - first) < timedelta(minutes=ADMIN_LOGIN_LOCKOUT_MINUTES):
                        failures = int(row["failures"]) + 1
                except ValueError:
                    failures = 1
            locked_str = lock_until if failures >= ADMIN_LOGIN_MAX_ATTEMPTS else None
            if locked_str:
                locked_any = True
            connection.execute(
                """INSERT INTO access.admin_login_attempts(attempt_key, failures, first_failed_at, locked_until, created_by, updated_by)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT(attempt_key) DO UPDATE SET
                     failures = excluded.failures,
                     first_failed_at = CASE WHEN excluded.failures = 1 THEN excluded.first_failed_at ELSE admin_login_attempts.first_failed_at END,
                     locked_until = excluded.locked_until,
                     updated_by = excluded.updated_by""",
                (attempt_key, failures, now_iso, locked_str, email.lower(), email.lower()),
            )
    return locked_any, ADMIN_LOGIN_LOCKOUT_MINUTES * 60 if locked_any else 0


def clear_login_failures(email: str, client_ip: str = "") -> None:
    keys = [f"email:{email.lower()}"] + ([f"ip:{client_ip}"] if client_ip else [])
    with database() as connection:
        for attempt_key in keys:
            connection.execute("DELETE FROM access.admin_login_attempts WHERE attempt_key = %s", (attempt_key,))


def record_mcp_usage(key_id: str, tool_name: str, success: bool, duration_ms: int) -> None:
    if not require_pg_uuid(key_id):
        return
    with database() as connection:
        key = connection.execute("SELECT user_id FROM access.api_keys WHERE id = %s", (key_id,)).fetchone()
        if not key:
            return
        connection.execute(
            """INSERT INTO telemetry.api_activity(api_key_id, user_id, tool_name, success, duration_ms, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s)""",
            (key_id, key["user_id"], tool_name, bool(success), max(0, duration_ms), key_id, key_id),
        )
        connection.execute(
            "UPDATE access.api_keys SET usage_count = usage_count + 1, last_used_at = NOW() WHERE id = %s",
            (key_id,),
        )


def audit_admin_action(
    admin_user_id: int | None,
    action: str,
    target_type: str,
    target_id: str | None = None,
    *,
    details: dict[str, Any] | None = None,
    admin_email: str = "",
) -> None:
    actor = admin_email or (str(admin_user_id) if admin_user_id is not None else "system")
    with database() as connection:
        connection.execute(
            """INSERT INTO telemetry.admin_audit(admin_user_id, admin_email, action, target_type, target_id, details_json, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                admin_user_id,
                admin_email,
                action,
                target_type,
                target_id,
                json.dumps(details) if details is not None else None,
                actor,
                actor,
            ),
        )


def create_user_session(user_id: str, *, client_ip: str = "", user_agent: str = "") -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    digest = token_hash(raw_token)
    now_iso = utc_stamp()
    expires_at = utc_stamp(utc_now() + timedelta(hours=USER_SESSION_TTL_HOURS))
    with database() as connection:
        connection.execute("DELETE FROM access.user_sessions WHERE expires_at <= %s", (now_iso,))
        connection.execute(
            """INSERT INTO access.user_sessions(token_hash, user_id, ip_address, user_agent, last_seen_at, expires_at, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (digest, user_id, client_ip[:80], user_agent[:200], now_iso, expires_at, user_id, user_id),
        )
        connection.execute("UPDATE access.api_users SET last_login_at = %s WHERE id = %s", (now_iso, user_id))
    return raw_token, expires_at


def authenticate_user_session(raw_token: str) -> dict[str, Any] | None:
    if not raw_token:
        return None
    digest = token_hash(raw_token)
    now_iso = utc_stamp()
    with database() as connection:
        row = connection.execute(
            """SELECT s.token_hash, s.expires_at, s.ip_address, s.last_seen_at,
                      u.id, u.name, u.email, u.notes, u.role, u.approval_status,
                      u.max_keys, u.max_rate_limit_per_min, u.is_active, u.created_by, u.updated_by, u.created_at, u.last_login_at
               FROM access.user_sessions s
               JOIN access.api_users u ON u.id = s.user_id
               WHERE s.token_hash = %s""",
            (digest,),
        ).fetchone()
        if not row or not row["is_active"] or (row["approval_status"] or "approved") != "approved":
            return None
        if _is_expired(row["expires_at"]):
            connection.execute("DELETE FROM access.user_sessions WHERE token_hash = %s", (digest,))
            return None
        connection.execute(
            "UPDATE access.user_sessions SET last_seen_at = %s WHERE token_hash = %s",
            (now_iso, digest),
        )
    return dict(row)


def revoke_user_session(raw_token: str | None) -> None:
    if not raw_token:
        return
    digest = token_hash(raw_token)
    with database() as connection:
        connection.execute("DELETE FROM access.user_sessions WHERE token_hash = %s", (digest,))


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def _apply_headers(response, extra: dict[str, str] | None = None):
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if extra:
        for name, value in extra.items():
            response.headers[name] = value
    return response


async def enforce_mcp_bearer_auth(
    request,
    call_next,
    *,
    protected: bool,
    auth_fn=None,
    rate_limit_fn=None,
):
    if not protected or request.method == "OPTIONS":
        return _apply_headers(await call_next(request))

    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        return _apply_headers(
            JSONResponse(
                {"detail": "A valid MCP API key is required in the Authorization: Bearer header."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        )

    authenticator = auth_fn or authenticate_mcp_key
    authenticated = await asyncio.to_thread(authenticator, credential.strip())
    if not authenticated:
        return _apply_headers(
            JSONResponse(
                {"detail": "MCP API key is invalid, expired, revoked, or assigned to a suspended user."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
        )

    client_ip = extract_client_ip(request)
    if not ip_allowed(client_ip, authenticated.get("allowed_cidrs")):
        return _apply_headers(
            JSONResponse(
                {"detail": "Client IP address is not permitted for this MCP API key."},
                status_code=403,
            )
        )

    limiter = rate_limit_fn or check_mcp_rate_limit
    allowed, reset_sec, remaining, limit = limiter(
        str(authenticated["key_id"]),
        authenticated.get("rate_limit_per_min"),
    )
    rate_headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset_sec),
    }
    if not allowed:
        return _apply_headers(
            JSONResponse(
                {"detail": "Rate limit exceeded for this MCP API key. Slow down and retry."},
                status_code=429,
                headers={**rate_headers, "Retry-After": str(reset_sec)},
            )
        )

    key_token = current_mcp_key_id.set(authenticated["key_id"])
    scope_token = current_mcp_key_scope.set(authenticated.get("scope", "approve"))
    info_token = current_mcp_auth_info.set(dict(authenticated))
    try:
        response = await call_next(request)
        return _apply_headers(response, rate_headers)
    finally:
        current_mcp_auth_info.reset(info_token)
        current_mcp_key_scope.reset(scope_token)
        current_mcp_key_id.reset(key_token)
