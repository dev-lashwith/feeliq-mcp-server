from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import DATABASE_URL, DB_POOL_MAX, DB_POOL_MIN, STORAGE_ROOT

try:
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except ImportError:  # pragma: no cover - optional when running offline SQLite tests without psycopg installed
    ConnectionPool = None
    dict_row = None


DATABASE_PATH = STORAGE_ROOT / "timetable_analyzer.sqlite3"
MIGRATIONS_PATH = Path(__file__).resolve().parents[2] / "migrations"
_initialized = False
_pg_pool: Any = None
_pg_pool_dsn: str = ""
_pg_pool_lock = threading.Lock()

_SINGLE_QUOTED_RE = re.compile(r"'(?:''|[^'])*'")
_SCHEMA_PREFIX_RE = re.compile(r"\b(?:core|schedule|access|telemetry|platform)\.")
_CAST_SUFFIX_RE = re.compile(r"::(?:jsonb|json|uuid|text|citext|bigint|integer|boolean)\b", re.IGNORECASE)


def is_postgres() -> bool:
    return bool((DATABASE_URL or "").strip())


def is_valid_uuid(value: object) -> bool:
    if isinstance(value, uuid.UUID):
        return True
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        uuid.UUID(value.strip())
    except ValueError:
        return False
    return True


def require_pg_uuid(value: object) -> bool:
    return (not is_postgres()) or is_valid_uuid(value)


def parse_json_field(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list, bool, int, float)):
        return value
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return default
        try:
            return json.loads(text)
        except ValueError:
            return default
    return default


def _normalize_pg_value(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    return value


def _normalize_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {key: _normalize_pg_value(val) for key, val in row.items()}


def _translate_sql_chunk(chunk: str) -> str:
    chunk = chunk.replace("%s", "?")
    chunk = re.sub(r"\bplatform\.settings\b", "platform_settings", chunk)
    chunk = _SCHEMA_PREFIX_RE.sub("", chunk)
    chunk = _CAST_SUFFIX_RE.sub("", chunk)
    chunk = re.sub(r"\bNOW\(\)", "CURRENT_TIMESTAMP", chunk, flags=re.IGNORECASE)
    chunk = re.sub(r"\bILIKE\b", "LIKE", chunk, flags=re.IGNORECASE)
    return chunk


def _translate_sql_for_sqlite(sql: str) -> str:
    parts: list[str] = []
    last = 0
    for match in _SINGLE_QUOTED_RE.finditer(sql):
        if match.start() > last:
            parts.append(_translate_sql_chunk(sql[last : match.start()]))
        parts.append(match.group(0))
        last = match.end()
    if last < len(sql):
        parts.append(_translate_sql_chunk(sql[last:]))
    return "".join(parts)


def _normalize_postgres_dsn(dsn: str) -> str:
    cleaned = (dsn or "").strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if ("supabase.co" in lowered or "supabase.com" in lowered) and "sslmode=" not in lowered:
        sep = "&" if "?" in cleaned else "?"
        cleaned = f"{cleaned}{sep}sslmode=require"
    return cleaned


def _build_pg_pool(dsn: str) -> Any:
    if ConnectionPool is None:
        raise RuntimeError("psycopg_pool is not installed. Run `pip install -r requirements.txt`.")
    conn_kwargs: dict[str, Any] = {
        "prepare_threshold": None,
        "autocommit": False,
    }
    if dict_row is not None:
        conn_kwargs["row_factory"] = dict_row
    return ConnectionPool(
        dsn,
        min_size=DB_POOL_MIN,
        max_size=DB_POOL_MAX,
        open=True,
        kwargs=conn_kwargs,
    )


def _get_pg_pool() -> Any:
    global _pg_pool, _pg_pool_dsn
    dsn = _normalize_postgres_dsn(DATABASE_URL)
    if not dsn:
        raise RuntimeError("DATABASE_URL is empty.")
    with _pg_pool_lock:
        if _pg_pool is not None and _pg_pool_dsn == dsn:
            return _pg_pool
        if _pg_pool is not None:
            try:
                _pg_pool.close()
            except Exception:
                pass
        _pg_pool = _build_pg_pool(dsn)
        _pg_pool_dsn = dsn
        return _pg_pool


class _PgCursorWrapper:
    def __init__(self, cursor) -> None:
        self._cursor = cursor

    def fetchone(self) -> dict[str, Any] | None:
        return _normalize_row(self._cursor.fetchone())

    def fetchall(self) -> list[dict[str, Any]]:
        return [_normalize_row(row) or {} for row in self._cursor.fetchall()]

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    def __iter__(self):
        for row in self._cursor:
            yield _normalize_row(row)


class _PgConnectionWrapper:
    def __init__(self, connection) -> None:
        self._connection = connection

    def execute(self, sql: str, params: tuple | list | dict | None = None) -> _PgCursorWrapper:
        cursor = self._connection.execute(sql, params)
        return _PgCursorWrapper(cursor)

    def executemany(self, sql: str, seq_of_params) -> None:
        with self._connection.cursor() as cursor:
            cursor.executemany(sql, seq_of_params)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()


class _SqliteCompatConnection:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def execute(self, sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
        return self._connection.execute(_translate_sql_for_sqlite(sql), params)

    def executemany(self, sql: str, seq_of_params) -> sqlite3.Cursor:
        return self._connection.executemany(_translate_sql_for_sqlite(sql), seq_of_params)

    def executescript(self, sql_script: str) -> sqlite3.Cursor:
        return self._connection.executescript(sql_script)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


def _configure_connection(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.execute("PRAGMA cache_size = -16000")
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
    except sqlite3.OperationalError:
        pass


_AUDIT_COLS: list[tuple[str, str]] = [
    ("created_by", "TEXT NOT NULL DEFAULT 'system'"),
    ("updated_by", "TEXT NOT NULL DEFAULT 'system'"),
]

_SQLITE_COLUMN_GUARDS: dict[str, list[tuple[str, str]]] = {
    "admin_users": list(_AUDIT_COLS),
    "admin_sessions": list(_AUDIT_COLS),
    "admin_login_attempts": list(_AUDIT_COLS),
    "admin_audit": [
        ("admin_email", "TEXT NOT NULL DEFAULT ''"),
        ("details_json", "TEXT"),
        *_AUDIT_COLS,
    ],
    "api_users": [
        ("password_hash", "TEXT"),
        ("role", "TEXT NOT NULL DEFAULT 'developer'"),
        ("approval_status", "TEXT NOT NULL DEFAULT 'approved'"),
        ("max_keys", "INTEGER"),
        ("max_rate_limit_per_min", "INTEGER"),
        ("email_verified", "INTEGER NOT NULL DEFAULT 0"),
        ("last_login_at", "TEXT"),
        *_AUDIT_COLS,
    ],
    "user_sessions": list(_AUDIT_COLS),
    "api_keys": [
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
        *_AUDIT_COLS,
    ],
    "documents": [
        ("owner_user_id", "TEXT REFERENCES api_users(id) ON DELETE SET NULL"),
        *_AUDIT_COLS,
    ],
    "pages": list(_AUDIT_COLS),
    "timetables": [
        ("owner_user_id", "TEXT REFERENCES api_users(id) ON DELETE SET NULL"),
        *_AUDIT_COLS,
    ],
    "timetable_versions": list(_AUDIT_COLS),
    "page_extractions": list(_AUDIT_COLS),
    "verification_log": list(_AUDIT_COLS),
    "subjects": list(_AUDIT_COLS),
    "faculty": list(_AUDIT_COLS),
    "schedule_slots": list(_AUDIT_COLS),
    "api_activity": list(_AUDIT_COLS),
    "rate_limit_windows": list(_AUDIT_COLS),
    "platform_settings": [
        ("created_by", "TEXT NOT NULL DEFAULT 'system'"),
    ],
}


def _ensure_sqlite_api_keys_status_check(connection: sqlite3.Connection) -> None:
    """Allow 'expired' in api_keys.status CHECK constraint on existing SQLite DBs."""
    ddl_row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'api_keys'"
    ).fetchone()
    if not ddl_row or "'expired'" in (ddl_row[0] or ""):
        return
    existing_cols = {row[1] for row in connection.execute("PRAGMA table_info(api_keys)")}
    select_exprs = [
        ("id", "id"),
        ("user_id", "user_id"),
        ("name", "name"),
        ("key_prefix", "key_prefix"),
        ("key_hash", "key_hash"),
        ("status", "status"),
        ("usage_count", "COALESCE(usage_count, 0)"),
        ("expires_at", "expires_at"),
        ("last_used_at", "last_used_at"),
        ("created_at", "COALESCE(created_at, CURRENT_TIMESTAMP)"),
        ("revoked_at", "revoked_at"),
        ("scope", "COALESCE(scope, 'approve')"),
        ("rate_limit_per_min", "rate_limit_per_min"),
        ("allowed_cidrs", "COALESCE(allowed_cidrs, '')"),
        ("rotated_from_id", "rotated_from_id"),
        ("created_by", "COALESCE(created_by, 'system')"),
        ("updated_by", "COALESCE(updated_by, 'system')"),
        ("updated_at", "COALESCE(updated_at, '')"),
    ]
    defaults = {
        "usage_count": "0",
        "expires_at": "NULL",
        "last_used_at": "NULL",
        "created_at": "CURRENT_TIMESTAMP",
        "revoked_at": "NULL",
        "scope": "'approve'",
        "rate_limit_per_min": "NULL",
        "allowed_cidrs": "''",
        "rotated_from_id": "NULL",
        "created_by": "'system'",
        "updated_by": "'system'",
        "updated_at": "''",
    }
    select_clause = ", ".join(
        expr if col in existing_cols else f"{defaults[col]} AS {col}"
        for col, expr in select_exprs
    )
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        connection.executescript(
            f"""
            BEGIN IMMEDIATE;
            CREATE TABLE api_keys_new (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES api_users(id) ON DELETE RESTRICT,
                name TEXT NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'expired')),
                usage_count INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT,
                last_used_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                revoked_at TEXT,
                scope TEXT NOT NULL DEFAULT 'approve',
                rate_limit_per_min INTEGER,
                allowed_cidrs TEXT NOT NULL DEFAULT '',
                rotated_from_id TEXT,
                created_by TEXT NOT NULL DEFAULT 'system',
                updated_by TEXT NOT NULL DEFAULT 'system',
                updated_at TEXT NOT NULL DEFAULT ''
            );
            INSERT INTO api_keys_new(
                id, user_id, name, key_prefix, key_hash, status, usage_count,
                expires_at, last_used_at, created_at, revoked_at, scope,
                rate_limit_per_min, allowed_cidrs, rotated_from_id,
                created_by, updated_by, updated_at
            )
            SELECT {select_clause} FROM api_keys;
            DROP TABLE api_keys;
            ALTER TABLE api_keys_new RENAME TO api_keys;
            CREATE INDEX IF NOT EXISTS api_keys_user_idx ON api_keys(user_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS api_keys_hash_idx ON api_keys(key_hash);
            CREATE INDEX IF NOT EXISTS idx_api_keys_rotated_from ON api_keys(rotated_from_id);
            COMMIT;
            """
        )
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


def _ensure_sqlite_schema_parity(connection: sqlite3.Connection) -> None:
    """Backfill columns added cleanly to parity migrations on pre-existing SQLite DBs."""
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for table, specs in _SQLITE_COLUMN_GUARDS.items():
        if table not in tables:
            continue
        existing_cols = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        for col_name, col_ddl in specs:
            if col_name not in existing_cols:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_ddl}")
    if "api_keys" in tables:
        _ensure_sqlite_api_keys_status_check(connection)


def _ensure_postgres_schema_parity(pool: Any) -> None:
    """Keep legacy PostgreSQL deployments aligned with runtime SQL column expectations."""
    with pool.connection() as pg_conn:
        try:
            pg_conn.execute(
                """DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'access'
                          AND table_name = 'admin_login_attempts'
                          AND column_name = 'failed_count'
                    ) AND NOT EXISTS (
                        SELECT 1 FROM information_schema.columns
                        WHERE table_schema = 'access'
                          AND table_name = 'admin_login_attempts'
                          AND column_name = 'failures'
                    ) THEN
                        ALTER TABLE access.admin_login_attempts RENAME COLUMN failed_count TO failures;
                    END IF;
                END $$;"""
            )
            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise


def initialize_database() -> None:
    """Ensure the configured database backend is initialized."""
    global _initialized
    if is_postgres():
        pool = _get_pg_pool()
        if not _initialized:
            _ensure_postgres_schema_parity(pool)
        _initialized = True
        return
    if _initialized:
        return
    STORAGE_ROOT.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DATABASE_PATH, timeout=30) as connection:
        _configure_connection(connection)
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations "
            "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        applied = {row[0] for row in connection.execute("SELECT version FROM schema_migrations")}
        for migration in sorted(MIGRATIONS_PATH.glob("*.sql")):
            if migration.name in applied:
                continue
            sql = migration.read_text(encoding="utf-8")
            connection.executescript(
                "BEGIN IMMEDIATE;\n"
                + sql
                + f"\nINSERT INTO schema_migrations(version) VALUES ({migration.name!r});\nCOMMIT;"
            )
        _ensure_sqlite_schema_parity(connection)
    _initialized = True


@contextmanager
def database() -> Iterator[_PgConnectionWrapper | _SqliteCompatConnection]:
    if is_postgres():
        pool = _get_pg_pool()
        with pool.connection() as pg_conn:
            try:
                yield _PgConnectionWrapper(pg_conn)
                pg_conn.commit()
            except Exception:
                pg_conn.rollback()
                raise
        return

    initialize_database()
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    _configure_connection(connection)
    try:
        yield _SqliteCompatConnection(connection)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def row_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, dict):
        return _normalize_row(row)
    return dict(row)


def database_health() -> dict[str, Any]:
    """Return safe, secret-free runtime status of the configured database backend."""
    if is_postgres():
        try:
            with database() as conn:
                conn.execute("SELECT 1").fetchone()
            pool = _get_pg_pool()
            stats = pool.get_stats() if hasattr(pool, "get_stats") else {}
            return {
                "backend": "postgres",
                "connected": True,
                "pool_min": DB_POOL_MIN,
                "pool_max": DB_POOL_MAX,
                "pool_stats": stats,
            }
        except Exception as error:
            return {"backend": "postgres", "connected": False, "error": str(error)[:160]}
    return {
        "backend": "sqlite",
        "connected": True,
        "path": str(DATABASE_PATH),
    }
