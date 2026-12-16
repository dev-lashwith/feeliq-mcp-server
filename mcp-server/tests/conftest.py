"""Shared PostgreSQL test isolation.

Tests run hermetically against the configured Supabase/PostgreSQL
``DATABASE_URL`` inside a single session-scoped uncommitted transaction whose
outer ``ROLLBACK`` at session exit guarantees zero persisted changes.
A root savepoint (``pytest_root``) is established after cleaning transaction-
local table state so each test resets instantaneously via
``ROLLBACK TO SAVEPOINT pytest_root``.
Binary storage remains isolated to a temporary ``STORAGE_ROOT`` directory.
"""

from __future__ import annotations

from contextlib import contextmanager
import importlib
import json
import os
import threading
from typing import Any, Iterator, cast

import psycopg
from psycopg.rows import dict_row
import pytest

import app.core.config as config_module
import app.core.database as database_module
import app.core.storage_backend as storage_backend_module
import app.security.admin_security as admin_security


_CLEAN_TABLES_ORDER = (
    "telemetry.rate_limit_windows",
    "telemetry.api_activity",
    "telemetry.admin_audit",
    "schedule.schedule_slots",
    "schedule.subjects",
    "schedule.faculty",
    "core.verification_log",
    "core.page_extractions",
    "core.timetable_versions",
    "core.timetables",
    "core.pages",
    "core.documents",
    "access.api_keys",
    "access.user_sessions",
    "access.admin_sessions",
    "access.admin_login_attempts",
    "access.api_users",
    "access.admin_users",
)

_DEFAULT_SETTINGS = {
    "allow_public_signup": True,
    "require_signup_approval": False,
    "default_user_max_keys": 5,
    "default_rate_limit_per_min": 120,
    "maintenance_mode": False,
    "platform_announcement": "",
}

_PATCHED_MODULES = (
    "app.admin.admin_api",
    "app.admin.admin_main",
    "app.api.main",
    "app.documents.document_api",
    "app.mcp.mcp_api_main",
    "app.schedules.schedule_parser",
    "app.schedules.schedule_queries",
    "app.security.admin_security",
    "app.studio.studio_api",
)


class _TxSavepointConnection(database_module._PgConnectionWrapper):
    def __init__(self, connection: Any, savepoint_name: str, lock: threading.RLock) -> None:
        super().__init__(connection)
        self._savepoint_name = savepoint_name
        self._lock = lock

    def execute(self, sql: str, params: tuple | list | dict | None = None):
        with self._lock:
            return super().execute(sql, params)

    def executemany(self, sql: str, seq_of_params) -> None:
        with self._lock:
            super().executemany(sql, seq_of_params)

    def commit(self) -> None:
        with self._lock:
            self._connection.execute(cast(Any, f"RELEASE SAVEPOINT {self._savepoint_name}"))
            self._connection.execute(cast(Any, f"SAVEPOINT {self._savepoint_name}"))

    def rollback(self) -> None:
        with self._lock:
            self._connection.execute(cast(Any, f"ROLLBACK TO SAVEPOINT {self._savepoint_name}"))


@pytest.fixture(scope="session")
def _pg_session_state():
    state: dict[str, Any] = {
        "conn": None,
        "lock": threading.RLock(),
        "sp_seq": 0,
    }
    yield state
    pg_conn = state["conn"]
    if pg_conn is not None:
        try:
            pg_conn.rollback()
        finally:
            pg_conn.close()


@pytest.fixture(autouse=True)
def isolated_pg_and_storage(monkeypatch, tmp_path, _pg_session_state):
    storage = tmp_path / "test_storage"
    monkeypatch.setattr(config_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(config_module, "SUPABASE_URL", "")
    monkeypatch.setattr(config_module, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setattr(storage_backend_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(storage_backend_module, "SUPABASE_URL", "")
    monkeypatch.setattr(storage_backend_module, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")

    with admin_security._cache_lock:
        admin_security._auth_cache.clear()
    admin_security.invalidate_platform_settings_cache()

    test_dsn = os.getenv("TEST_DATABASE_URL", "").strip()
    if test_dsn:
        monkeypatch.setattr(database_module, "DATABASE_URL", test_dsn)
        monkeypatch.setattr(config_module, "DATABASE_URL", test_dsn)

    lock: threading.RLock = _pg_session_state["lock"]

    def _ensure_session_conn() -> Any:
        dsn = database_module._normalize_postgres_dsn(database_module.DATABASE_URL)
        if not dsn:
            raise RuntimeError(
                "DATABASE_URL must be configured (PostgreSQL / Supabase connection string)."
            )
        with lock:
            conn = _pg_session_state["conn"]
            if conn is None:
                pg_conn: Any = psycopg.connect(
                    dsn,
                    autocommit=False,
                    prepare_threshold=None,
                    row_factory=cast(Any, dict_row),
                )
                for table in _CLEAN_TABLES_ORDER:
                    pg_conn.execute(cast(Any, f"DELETE FROM {table}"))
                for key, value in _DEFAULT_SETTINGS.items():
                    pg_conn.execute(
                        """INSERT INTO platform.settings(key, value_json, created_by, updated_by)
                           VALUES (%s, %s::jsonb, 'system', 'system')
                           ON CONFLICT(key) DO UPDATE SET
                             value_json = excluded.value_json,
                             updated_by = 'system'""",
                        (key, json.dumps(value)),
                    )
                pg_conn.execute(cast(Any, "SAVEPOINT pytest_root"))
                _pg_session_state["conn"] = pg_conn
                return pg_conn
            return conn

    def _tx_initialize_database() -> None:
        _ensure_session_conn()
        database_module._initialized = True

    @contextmanager
    def _tx_database() -> Iterator[_TxSavepointConnection]:
        _tx_initialize_database()
        pg_conn = _ensure_session_conn()
        with lock:
            _pg_session_state["sp_seq"] += 1
            sp_name = f"pytest_sp_{_pg_session_state['sp_seq']}"
            pg_conn.execute(cast(Any, f"SAVEPOINT {sp_name}"))
        try:
            yield _TxSavepointConnection(pg_conn, sp_name, lock)
            with lock:
                pg_conn.execute(cast(Any, f"RELEASE SAVEPOINT {sp_name}"))
        except Exception:
            with lock:
                pg_conn.execute(cast(Any, f"ROLLBACK TO SAVEPOINT {sp_name}"))
                pg_conn.execute(cast(Any, f"RELEASE SAVEPOINT {sp_name}"))
            raise

    monkeypatch.setattr(database_module, "initialize_database", _tx_initialize_database)
    monkeypatch.setattr(database_module, "database", _tx_database)
    for mod_name in _PATCHED_MODULES:
        mod = importlib.import_module(mod_name)
        if hasattr(mod, "database"):
            monkeypatch.setattr(mod, "database", _tx_database)
        if hasattr(mod, "initialize_database"):
            monkeypatch.setattr(mod, "initialize_database", _tx_initialize_database)

    try:
        yield
    finally:
        with admin_security._cache_lock:
            admin_security._auth_cache.clear()
        admin_security.invalidate_platform_settings_cache()
        with lock:
            pg_conn = _pg_session_state["conn"]
            if pg_conn is not None:
                try:
                    pg_conn.execute(cast(Any, "ROLLBACK TO SAVEPOINT pytest_root"))
                except Exception:
                    try:
                        pg_conn.rollback()
                    finally:
                        pg_conn.close()
                    _pg_session_state["conn"] = None
