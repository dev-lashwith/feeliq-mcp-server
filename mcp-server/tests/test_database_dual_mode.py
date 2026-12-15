from datetime import datetime, timezone
import uuid

import app.core.database as database_module


def test_sqlite_sql_translator_preserves_string_literals_and_translates_schema():
    sql = (
        "SELECT id, email FROM access.api_users "
        "WHERE approval_status = 'access.pending' AND is_active = %s AND created_at <= NOW()"
    )
    translated = database_module._translate_sql_for_sqlite(sql)
    assert "FROM api_users" in translated
    assert "'access.pending'" in translated
    assert "%s" not in translated
    assert "is_active = ?" in translated
    assert "CURRENT_TIMESTAMP" in translated

    settings_sql = "SELECT value_json FROM platform.settings WHERE key = %s"
    assert database_module._translate_sql_for_sqlite(settings_sql) == (
        "SELECT value_json FROM platform_settings WHERE key = ?"
    )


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


def test_sqlite_compat_executes_pg_style_queries(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()

    user_id = str(uuid.uuid4())
    with database_module.database() as connection:
        connection.execute(
            "INSERT INTO access.api_users(id, name, email, approval_status, is_active) VALUES (%s, %s, %s, %s, %s)",
            (user_id, "Dev User", "dev@example.com", "approved", True),
        )
        row = connection.execute(
            "SELECT id, name, approval_status FROM access.api_users WHERE id = %s AND is_active = TRUE",
            (user_id,),
        ).fetchone()
        setting = connection.execute(
            "SELECT key, value_json FROM platform.settings WHERE key = %s",
            ("allow_public_signup",),
        ).fetchone()
    assert row is not None and row["id"] == user_id
    assert setting is not None and database_module.parse_json_field(setting["value_json"]) is True


def test_initialize_database_heals_missing_admin_audit_columns(monkeypatch, tmp_path):
    import sqlite3

    storage = tmp_path / "legacy_store"
    storage.mkdir(parents=True, exist_ok=True)
    db_path = storage / "timetable_analyzer.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute(
            "CREATE TABLE admin_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, admin_user_id INTEGER, action TEXT NOT NULL, target_type TEXT NOT NULL, target_id TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
        )
        for name in sorted(p.name for p in database_module.MIGRATIONS_PATH.glob("*.sql")):
            conn.execute("INSERT INTO schema_migrations(version) VALUES (?)", (name,))

    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "DATABASE_PATH", db_path)
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()

    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(admin_audit)")}
    assert "admin_email" in cols
    assert "details_json" in cols
    assert "created_by" in cols
    assert "updated_by" in cols


def test_all_sqlite_tables_have_audit_columns_and_expired_key_status(monkeypatch, tmp_path):
    import sqlite3

    storage = tmp_path / "full_schema"
    storage.mkdir(parents=True, exist_ok=True)
    db_path = storage / "timetable_analyzer.sqlite3"
    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "DATABASE_PATH", db_path)
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()

    with sqlite3.connect(db_path) as conn:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'schema_migrations'"
            ).fetchall()
        ]
        assert len(tables) == 19
        for table in tables:
            cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            assert "created_by" in cols, f"{table} missing created_by"
            assert "updated_by" in cols, f"{table} missing updated_by"
        key_cols = {row[1] for row in conn.execute("PRAGMA table_info(api_keys)")}
        assert "updated_at" in key_cols

        conn.execute(
            "INSERT INTO api_users(id, name, email) VALUES ('u1', 'Test User', 'u1@example.com')"
        )
        conn.execute(
            """INSERT INTO api_keys(id, user_id, name, key_prefix, key_hash, status, expires_at)
               VALUES ('k1', 'u1', 'Old Key', 'tt_1234', 'hash1', 'expired', '2020-01-01 00:00:00')"""
        )
        status = conn.execute("SELECT status FROM api_keys WHERE id = 'k1'").fetchone()[0]
        assert status == "expired"


def test_initialize_database_upgrades_legacy_api_keys_check_constraint(monkeypatch, tmp_path):
    import sqlite3

    storage = tmp_path / "legacy_keys"
    storage.mkdir(parents=True, exist_ok=True)
    db_path = storage / "timetable_analyzer.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
        conn.execute("CREATE TABLE api_users (id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE)")
        conn.execute(
            """CREATE TABLE api_keys (
                   id TEXT PRIMARY KEY,
                   user_id TEXT NOT NULL REFERENCES api_users(id) ON DELETE CASCADE,
                   name TEXT NOT NULL,
                   key_prefix TEXT NOT NULL,
                   key_hash TEXT NOT NULL UNIQUE,
                   status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
                   expires_at TEXT,
                   last_used_at TEXT,
                   usage_count INTEGER NOT NULL DEFAULT 0,
                   created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                   revoked_at TEXT
               )"""
        )
        conn.execute("INSERT INTO api_users(id, name, email) VALUES ('u-leg', 'Legacy', 'leg@example.com')")
        conn.execute(
            "INSERT INTO api_keys(id, user_id, name, key_prefix, key_hash, status) VALUES ('k-leg', 'u-leg', 'LegacyKey', 'tt_leg', 'h-leg', 'active')"
        )
        for name in sorted(p.name for p in database_module.MIGRATIONS_PATH.glob("*.sql")):
            conn.execute("INSERT INTO schema_migrations(version) VALUES (?)", (name,))

    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "DATABASE_PATH", db_path)
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    database_module.initialize_database()

    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(api_keys)")}
        assert {"created_by", "updated_by", "updated_at"}.issubset(cols)
        conn.execute("UPDATE api_keys SET status = 'expired', updated_by = 'system' WHERE id = 'k-leg'")
        row = conn.execute("SELECT status, created_by, updated_by FROM api_keys WHERE id = 'k-leg'").fetchone()
        assert row == ("expired", "system", "system")
