from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import hmac
import secrets
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from .config import ADMIN_BOOTSTRAP_EMAIL, ADMIN_BOOTSTRAP_PASSWORD, MCP_RATE_LIMIT_PER_MIN
from .database import database


PASSWORD_HASH_ROUNDS = 310_000
ADMIN_SESSION_HOURS = 12
MCP_KEY_PREFIX = "timetable_live_"
SCOPE_LEVELS = {"read": 1, "extract": 2, "approve": 3}
current_mcp_key_id: ContextVar[str | None] = ContextVar("current_mcp_key_id", default=None)
current_mcp_key_scope: ContextVar[str] = ContextVar("current_mcp_key_scope", default="approve")

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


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


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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


def authenticate_mcp_key(raw_key: str) -> dict | None:
    if not raw_key.startswith(MCP_KEY_PREFIX):
        return None
    digest = token_hash(raw_key)
    with database() as connection:
        row = connection.execute(
            """SELECT k.id AS key_id, k.user_id, k.status, k.expires_at, k.scope, k.rate_limit_per_min, u.is_active
               FROM api_keys k JOIN api_users u ON u.id = k.user_id WHERE k.key_hash = ?""",
            (digest,),
        ).fetchone()
    if not row or row["status"] != "active" or not row["is_active"]:
        return None
    if row["expires_at"]:
        try:
            expiry = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            return None
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        if expiry <= utc_now():
            return None
    scope = row["scope"] if row["scope"] in SCOPE_LEVELS else "approve"
    return {
        "key_id": row["key_id"],
        "user_id": row["user_id"],
        "scope": scope,
        "rate_limit_per_min": row["rate_limit_per_min"],
    }


def scope_allows(held_scope: str, required_scope: str) -> bool:
    return SCOPE_LEVELS.get(held_scope, 0) >= SCOPE_LEVELS.get(required_scope, 99)


def check_mcp_rate_limit(key_id: str, key_limit: int | None = None) -> tuple[bool, int]:
    """Sliding 60s window limiter. Returns (allowed, retry_after_seconds)."""
    limit = key_limit if key_limit is not None else MCP_RATE_LIMIT_PER_MIN
    if not limit or limit <= 0:
        return True, 0
    now = time.monotonic()
    cutoff = now - 60.0
    with _rate_lock:
        bucket = _rate_buckets[key_id]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(60.0 - (now - bucket[0])) + 1)
            return False, retry_after
        bucket.append(now)
    return True, 0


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


def audit_admin_action(admin_user_id: int, action: str, target_type: str, target_id: str | None = None) -> None:
    with database() as connection:
        connection.execute(
            "INSERT INTO admin_audit(admin_user_id, action, target_type, target_id) VALUES (?, ?, ?, ?)",
            (admin_user_id, action, target_type, target_id),
        )
