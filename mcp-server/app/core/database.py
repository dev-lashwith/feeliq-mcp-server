from __future__ import annotations

import json
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, cast

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import DATABASE_URL, DB_POOL_MAX, DB_POOL_MIN


MIGRATIONS_PATH = Path(__file__).resolve().parents[2] / "migrations" / "postgres"
_initialized = False
_pg_pool: ConnectionPool | None = None
_pg_pool_dsn: str = ""
_pg_pool_lock = threading.Lock()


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
    """Validate PostgreSQL UUID identifiers."""
    return is_valid_uuid(value)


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


def _normalize_postgres_dsn(dsn: str) -> str:
    cleaned = (dsn or "").strip()
    if not cleaned:
        return ""
    lowered = cleaned.lower()
    if ("supabase.co" in lowered or "supabase.com" in lowered) and "sslmode=" not in lowered:
        sep = "&" if "?" in cleaned else "?"
        cleaned = f"{cleaned}{sep}sslmode=require"
    return cleaned


def _build_pg_pool(dsn: str) -> ConnectionPool:
    return ConnectionPool(
        dsn,
        min_size=DB_POOL_MIN,
        max_size=DB_POOL_MAX,
        open=True,
        kwargs={
            "prepare_threshold": None,
            "autocommit": False,
            "row_factory": dict_row,
        },
    )


def _get_pg_pool() -> ConnectionPool:
    global _pg_pool, _pg_pool_dsn
    dsn = _normalize_postgres_dsn(DATABASE_URL)
    if not dsn:
        raise RuntimeError(
            "DATABASE_URL must be configured (PostgreSQL / Supabase connection string)."
        )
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


def _ensure_postgres_schema_parity(pg_conn: Any) -> None:
    """Keep legacy PostgreSQL deployments aligned with runtime SQL column expectations."""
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


def _apply_postgres_migrations(pool: ConnectionPool) -> None:
    """Apply all sorted PostgreSQL migrations idempotently under an advisory transaction lock."""
    with pool.connection() as pg_conn:
        try:
            pg_conn.execute("SELECT pg_advisory_xact_lock(7421901)")
            pg_conn.execute("CREATE SCHEMA IF NOT EXISTS extensions")
            pg_conn.execute(
                """CREATE TABLE IF NOT EXISTS public.schema_migrations (
                       version TEXT PRIMARY KEY,
                       applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                       created_by TEXT NOT NULL DEFAULT 'system',
                       updated_by TEXT NOT NULL DEFAULT 'system'
                   )"""
            )
            applied_rows = pg_conn.execute(
                "SELECT version FROM public.schema_migrations"
            ).fetchall()
            applied = {str(cast(dict[str, Any], row)["version"]) for row in applied_rows}
            for migration in sorted(MIGRATIONS_PATH.glob("*.sql")):
                if migration.name in applied:
                    continue
                sql = migration.read_text(encoding="utf-8")
                if sql.strip():
                    pg_conn.execute(cast(Any, sql))
                pg_conn.execute(
                    """INSERT INTO public.schema_migrations(version, created_by, updated_by)
                       VALUES (%s, 'system', 'system')
                       ON CONFLICT (version) DO NOTHING""",
                    (migration.name,),
                )
            _ensure_postgres_schema_parity(pg_conn)
            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise


def initialize_database() -> None:
    """Initialize the PostgreSQL connection pool and apply pending migrations."""
    global _initialized
    pool = _get_pg_pool()
    if not _initialized:
        _apply_postgres_migrations(pool)
        _initialized = True


@contextmanager
def database() -> Iterator[_PgConnectionWrapper]:
    initialize_database()
    pool = _get_pg_pool()
    with pool.connection() as pg_conn:
        try:
            yield _PgConnectionWrapper(pg_conn)
            pg_conn.commit()
        except Exception:
            pg_conn.rollback()
            raise


def row_dict(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, dict):
        return _normalize_row(row)
    return dict(row)


def database_health() -> dict[str, Any]:
    """Return safe, secret-free runtime status of the PostgreSQL backend."""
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
