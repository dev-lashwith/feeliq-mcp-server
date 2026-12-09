from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import secrets
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from fastapi.responses import JSONResponse

from .config import (
    ADMIN_BOOTSTRAP_EMAIL,
    ADMIN_BOOTSTRAP_PASSWORD,
    ADMIN_LOGIN_LOCKOUT_MINUTES,
    ADMIN_LOGIN_MAX_ATTEMPTS,
    AUTH_CACHE_TTL_SECONDS,
    MCP_KEY_PEPPER,
    MCP_RATE_LIMIT_PER_MIN,
    TRUST_PROXY_HEADERS,
)
from .database import database


PASSWORD_HASH_ROUNDS = 600_000
ADMIN_SESSION_HOURS = 12
MCP_KEY_PREFIX = "timetable_live_"
SCOPE_LEVELS = {"read": 1, "extract": 2, "approve": 3}

current_mcp_key_id: ContextVar[str | None] = ContextVar("current_mcp_key_id", default=None)
current_mcp_key_scope: ContextVar[str] = ContextVar("current_mcp_key_scope", default="approve")
current_mcp_auth_info: ContextVar[dict | None] = ContextVar("current_mcp_auth_info", default=None)

_cache_lock = threading.Lock()
_auth_cache: dict[str, tuple[float, dict]] = {}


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


def bootstrap_admin() -> None:
    """Create the first admin once, from environment configuration, without a default password."""
    if not ADMIN_BOOTSTRAP_EMAIL or not ADMIN_BOOTSTRAP_PASSWORD:
        return
    if len(ADMIN_BOOTSTRAP_PASSWORD) < 12:
        raise RuntimeError("ADMIN_BOOTSTRAP_PASSWORD must contain at least 12 characters.")
    with database() as connection:
        existing = connection.execute(
            "SELECT id FROM admin_users WHERE email = ?", (ADMIN_BOOTSTRAP_EMAIL,)
        ).fetchone()
        if existing:
            return
        connection.execute(
            "INSERT INTO admin_users(email, display_name, password_hash) VALUES (?, ?, ?)",
            (ADMIN_BOOTSTRAP_EMAIL, "Administrator", hash_password(ADMIN_BOOTSTRAP_PASSWORD)),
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
                _auth_cache.pop(cache_key, None)

    with database() as connection:
        if peppered == legacy:
            row = connection.execute(
                """SELECT k.id AS key_id, k.user_id, k.name AS key_name, k.key_prefix, k.status,
                          k.expires_at, k.scope, k.rate_limit_per_min, k.allowed_cidrs,
                          u.is_active, u.name AS user_name, u.email AS user_email
                   FROM api_keys k JOIN api_users u ON u.id = k.user_id WHERE k.key_hash = ?""",
                (peppered,),
            ).fetchone()
        else:
            row = connection.execute(
                """SELECT k.id AS key_id, k.user_id, k.name AS key_name, k.key_prefix, k.status,
                          k.expires_at, k.scope, k.rate_limit_per_min, k.allowed_cidrs,
                          u.is_active, u.name AS user_name, u.email AS user_email
                   FROM api_keys k JOIN api_users u ON u.id = k.user_id
                   WHERE k.key_hash = ? OR k.key_hash = ?""",
                (peppered, legacy),
            ).fetchone()

    if not row or row["status"] != "active" or not row["is_active"]:
        return None
    if _is_expired(row["expires_at"]):
        return None

    scope = row["scope"] if row["scope"] in SCOPE_LEVELS else "approve"
    payload = {
        "key_id": row["key_id"],
        "user_id": row["user_id"],
        "key_name": row["key_name"],
        "key_prefix": row["key_prefix"],
        "user_name": row["user_name"],
        "user_email": row["user_email"],
        "scope": scope,
        "rate_limit_per_min": row["rate_limit_per_min"],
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
    """Distributed SQLite WAL fixed-minute window rate limiter.

    Returns ``(allowed, retry_after_seconds, remaining, limit)``.
    """
    limit = key_limit if key_limit is not None else MCP_RATE_LIMIT_PER_MIN
    if not limit or limit <= 0:
        return True, 0, 0, 0
    now_sec = time.time()
    bucket = int(now_sec // 60)
    reset_sec = max(1, 60 - int(now_sec % 60))
    with database() as connection:
        count = connection.execute(
            """INSERT INTO rate_limit_windows(key_id, window_epoch, request_count)
               VALUES (?, ?, 1)
               ON CONFLICT(key_id, window_epoch)
               DO UPDATE SET request_count = request_count + 1
               RETURNING request_count""",
            (key_id, bucket),
        ).fetchone()[0]
        if bucket % 5 == 0 and count == 1:
            connection.execute("DELETE FROM rate_limit_windows WHERE window_epoch < ?", (bucket - 2,))
    if count > limit:
        return False, reset_sec, 0, limit
    return True, reset_sec, max(0, limit - count), limit


def check_login_lockout(email: str, client_ip: str = "") -> tuple[bool, int]:
    keys = [f"email:{email.lower()}"] + ([f"ip:{client_ip}"] if client_ip else [])
    now = utc_now()
    with database() as connection:
        for attempt_key in keys:
            row = connection.execute(
                "SELECT locked_until FROM admin_login_attempts WHERE attempt_key = ?",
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
                "SELECT failures, first_failed_at FROM admin_login_attempts WHERE attempt_key = ?",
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
                """INSERT INTO admin_login_attempts(attempt_key, failures, first_failed_at, locked_until)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(attempt_key) DO UPDATE SET
                     failures = excluded.failures,
                     first_failed_at = CASE WHEN excluded.failures = 1 THEN excluded.first_failed_at ELSE admin_login_attempts.first_failed_at END,
                     locked_until = excluded.locked_until""",
                (attempt_key, failures, now_iso, locked_str),
            )
    return locked_any, ADMIN_LOGIN_LOCKOUT_MINUTES * 60 if locked_any else 0


def clear_login_failures(email: str, client_ip: str = "") -> None:
    keys = [f"email:{email.lower()}"] + ([f"ip:{client_ip}"] if client_ip else [])
    with database() as connection:
        for attempt_key in keys:
            connection.execute("DELETE FROM admin_login_attempts WHERE attempt_key = ?", (attempt_key,))


def record_mcp_usage(key_id: str, tool_name: str, success: bool, duration_ms: int) -> None:
    with database() as connection:
        key = connection.execute("SELECT user_id FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        if not key:
            return
        connection.execute(
            """INSERT INTO api_activity(api_key_id, user_id, tool_name, success, duration_ms)
               VALUES (?, ?, ?, ?, ?)""",
            (key_id, key["user_id"], tool_name, int(success), max(0, duration_ms)),
        )
        connection.execute(
            "UPDATE api_keys SET usage_count = usage_count + 1, last_used_at = CURRENT_TIMESTAMP WHERE id = ?",
            (key_id,),
        )


def audit_admin_action(admin_user_id: int | None, action: str, target_type: str, target_id: str | None = None) -> None:
    with database() as connection:
        connection.execute(
            "INSERT INTO admin_audit(admin_user_id, action, target_type, target_id) VALUES (?, ?, ?, ?)",
            (admin_user_id, action, target_type, target_id),
        )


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
