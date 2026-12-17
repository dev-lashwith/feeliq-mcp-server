from datetime import datetime, timezone
import uuid

import pytest

import app.core.database as database_module


def test_missing_database_url_fails_fast(monkeypatch):
    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "_initialized", False)
    with pytest.raises(RuntimeError, match="DATABASE_URL must be configured"):
        database_module.initialize_database()
    with pytest.raises(RuntimeError, match="DATABASE_URL must be configured"):
        with database_module.database():
            pass
    health = database_module.database_health()
    assert health["backend"] == "postgres"
    assert health["connected"] is False


def test_normalize_pg_value_and_parse_json_field():
    uid = uuid.uuid4()
    dt = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    assert database_module._normalize_pg_value(uid) == str(uid)
    assert database_module._normalize_pg_value(dt) == "2026-12-09T12:00:00+00:00"
    assert database_module.parse_json_field('{"a": 1}') == {"a": 1}
    assert database_module.parse_json_field({"a": 2}) == {"a": 2}
    assert database_module.parse_json_field(None, default={}) == {}
    assert database_module.is_valid_uuid(str(uid)) is True
    assert database_module.is_valid_uuid("not-a-uuid") is False
    assert database_module.require_pg_uuid(str(uid)) is True
    assert database_module.require_pg_uuid("not-a-uuid") is False


def test_supabase_dsn_normalization_and_pool_prepare_threshold(monkeypatch):
    dsn = database_module._normalize_postgres_dsn(
        "postgresql://postgres.ref:pw@aws-0-ap-northeast-1.pooler.supabase.com:6543/postgres"
    )
    assert "sslmode=require" in dsn

    captured = {}

    class _FakePool:
        def __init__(self, conninfo, **kwargs):
            captured["conninfo"] = conninfo
            captured["kwargs"] = kwargs

    monkeypatch.setattr(database_module, "ConnectionPool", _FakePool, raising=False)
    pool = database_module._build_pg_pool(dsn)
    assert pool is not None
    assert captured["kwargs"]["kwargs"]["prepare_threshold"] is None
    assert captured["kwargs"]["kwargs"]["autocommit"] is False


def test_postgres_tables_have_audit_columns_and_expired_key_status():
    with database_module.database() as connection:
        rows = connection.execute(
            """SELECT c.table_schema, c.table_name,
                      COUNT(CASE WHEN c.column_name IN ('created_by', 'updated_by') THEN 1 END) AS audit_cols
               FROM information_schema.columns c
               JOIN information_schema.tables t
                 ON t.table_schema = c.table_schema AND t.table_name = c.table_name
               WHERE c.table_schema IN ('access', 'core', 'schedule', 'telemetry', 'platform')
                 AND t.table_type = 'BASE TABLE'
               GROUP BY c.table_schema, c.table_name
               ORDER BY c.table_schema, c.table_name"""
        ).fetchall()
        assert len(rows) == 19
        for row in rows:
            assert row["audit_cols"] == 2, f"{row['table_schema']}.{row['table_name']} missing audit columns"

        user_id = str(uuid.uuid4())
        key_id = str(uuid.uuid4())
        connection.execute(
            "INSERT INTO access.api_users(id, name, email, approval_status, is_active) VALUES (%s, %s, %s, %s, %s)",
            (user_id, "Dev User", "pg-audit-check@example.com", "approved", True),
        )
        connection.execute(
            """INSERT INTO access.api_keys(id, user_id, name, key_prefix, key_hash, status, expires_at)
               VALUES (%s, %s, 'Expired Test Key', 'tt_test', 'hash-expired-pg-1', 'expired', '2020-01-01T00:00:00Z')""",
            (key_id, user_id),
        )
        row = connection.execute("SELECT status FROM access.api_keys WHERE id = %s", (key_id,)).fetchone()
        assert row is not None and row["status"] == "expired"
