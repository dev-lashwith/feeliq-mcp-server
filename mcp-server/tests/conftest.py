"""Shared test isolation.

The app config loads ``DATABASE_URL`` from ``mcp-server/.env`` (a live
Postgres DSN) at import time. Individual test helpers historically only
patched ``DATABASE_PATH`` (the SQLite path), so tests still hit the live
Postgres database. This autouse fixture forces the SQLite path for the
duration of every test:

* ``app.core.database.DATABASE_URL`` — the global actually read by
  ``is_postgres()`` (imported by value into that module).
* ``app.core.config.DATABASE_URL`` — the source module, for any code that
  re-reads it.
* ``os.environ["DATABASE_URL"]`` — for any subprocess spawned by a test.

Tests that deliberately exercise Postgres mode (see
``test_database_dual_mode.py``) set a non-empty ``DATABASE_URL`` via their
own ``monkeypatch`` after this fixture runs, so they override it correctly.
"""

from __future__ import annotations

import pytest

import app.core.config as config_module
import app.core.database as database_module
import app.core.storage_backend as storage_backend_module


@pytest.fixture(autouse=True)
def force_sqlite(monkeypatch):
    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(config_module, "DATABASE_URL", "")
    monkeypatch.setattr(config_module, "SUPABASE_URL", "")
    monkeypatch.setattr(config_module, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setattr(storage_backend_module, "SUPABASE_URL", "")
    monkeypatch.setattr(storage_backend_module, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_SECRET_KEY", "")
