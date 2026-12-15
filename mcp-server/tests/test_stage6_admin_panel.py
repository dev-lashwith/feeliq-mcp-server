import json
from pathlib import Path
from typing import cast

from fastapi import HTTPException, Request
import pytest

import app.admin.admin_api as admin_api
import app.admin.admin_main as admin_main
import app.security.admin_security as admin_security
import app.core.database as database_module


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly")


class _FakeURL:
    def __init__(self, path: str) -> None:
        self.path = path


class _FakeClient:
    def __init__(self, host: str) -> None:
        self.host = host


class _FakeRequestObj:
    def __init__(self, path: str = "/admin/login", method: str = "POST", headers=None, client_host: str = "127.0.0.1") -> None:
        self.url = _FakeURL(path)
        self.method = method
        self.headers = headers or {"user-agent": "pytest-admin"}
        self.client = _FakeClient(client_host)


def _FakeRequest(
    path: str = "/admin/login",
    method: str = "POST",
    headers=None,
    client_host: str = "127.0.0.1",
) -> Request:
    return cast(Request, _FakeRequestObj(path=path, method=method, headers=headers, client_host=client_host))


def _setup_db(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    with admin_security._cache_lock:
        admin_security._auth_cache.clear()
    database_module.initialize_database()
    with database_module.database() as connection:
        connection.execute(
            "INSERT INTO admin_users(email, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
            ("root@localhost", "Root Admin", admin_security.hash_password("SuperAdminPass123!"), "superadmin"),
        )
        row = connection.execute("SELECT id, email, display_name, role FROM admin_users WHERE email = ?", ("root@localhost",)).fetchone()
    return {**(database_module.row_dict(row) or {}), "token_hash": "root-token"}


def test_paginated_users_keys_and_user_edit(monkeypatch, tmp_path):
    admin_ctx = _setup_db(monkeypatch, tmp_path)
    u1 = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Alpha Team", email="alpha@example.com", notes="CSE"), admin=admin_ctx))
    assert u1["created_by"] == "root@localhost"
    assert u1["updated_by"] == "root@localhost"
    u2 = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Beta Team", email="beta@example.com", notes="ISE"), admin=admin_ctx))
    u3 = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Gamma Team", email="gamma@example.com"), admin=admin_ctx))

    page1 = _run_coro(admin_api.list_users(q="", status="active", limit=2, offset=0, admin=admin_ctx))
    assert page1["total"] == 3
    assert len(page1["users"]) == 2
    page2 = _run_coro(admin_api.list_users(q="", status="active", limit=2, offset=2, admin=admin_ctx))
    assert len(page2["users"]) == 1

    filtered = _run_coro(admin_api.list_users(q="ise", status=None, limit=50, offset=0, admin=admin_ctx))
    assert filtered["total"] == 1
    assert filtered["users"][0]["id"] == u2["id"]

    edited = _run_coro(admin_api.update_user(u3["id"], admin_api.UserUpdate(name="Gamma Updated", notes="AIML"), admin=admin_ctx))
    assert edited["name"] == "Gamma Updated"
    assert edited["notes"] == "AIML"
    assert edited["is_active"] == 1
    assert edited["created_by"] == "root@localhost"
    assert edited["updated_by"] == "root@localhost"

    _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=u1["id"], name="ReadKey", scope="read"), admin=admin_ctx))
    _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=u1["id"], name="ExtractKey", scope="extract", allowed_cidrs="10.1.0.0/16"), admin=admin_ctx))
    _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=u2["id"], name="ApproveKey", scope="approve"), admin=admin_ctx))

    scoped = _run_coro(admin_api.list_keys(user_id=None, status="active", scope="extract", q="10.1.0", limit=10, offset=0, admin=admin_ctx))
    assert scoped["total"] == 1
    assert scoped["keys"][0]["name"] == "ExtractKey"


def test_key_live_policy_update_and_cache_invalidation(monkeypatch, tmp_path):
    admin_ctx = _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr(admin_security, "AUTH_CACHE_TTL_SECONDS", 60)
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Svc", email="svc@example.com"), admin=admin_ctx))
    key = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(user_id=user["id"], name="OldLabel", scope="read", rate_limit_per_min=10, allowed_cidrs="127.0.0.1"),
            admin=admin_ctx,
        )
    )
    first_auth = admin_security.authenticate_mcp_key(key["api_key"])
    assert first_auth is not None
    assert first_auth["scope"] == "read"
    assert first_auth["rate_limit_per_min"] == 10

    updated = _run_coro(
        admin_api.update_key(
            key["id"],
            admin_api.KeyUpdate(name="NewLabel", scope="extract", rate_limit_per_min=55, allowed_cidrs="10.5.0.0/16"),
            admin=admin_ctx,
        )
    )
    assert updated["name"] == "NewLabel"
    assert updated["scope"] == "extract"
    assert updated["rate_limit_per_min"] == 55
    assert updated["allowed_cidrs"] == "10.5.0.0/16"

    refreshed_auth = admin_security.authenticate_mcp_key(key["api_key"])
    assert refreshed_auth is not None
    assert refreshed_auth["scope"] == "extract"
    assert refreshed_auth["rate_limit_per_min"] == 55
    assert refreshed_auth["allowed_cidrs"] == "10.5.0.0/16"

    cleared = _run_coro(admin_api.update_key(key["id"], admin_api.KeyUpdate(clear_rate_limit=True), admin=admin_ctx))
    assert cleared["rate_limit_per_min"] is None


def test_usage_filtering_and_csv_export(monkeypatch, tmp_path):
    admin_ctx = _setup_db(monkeypatch, tmp_path)
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="=EvilFormulaUser", email="csv@example.com"), admin=admin_ctx))
    key = _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=user["id"], name="CSVKey"), admin=admin_ctx))
    admin_security.record_mcp_usage(key["id"], "find_free_faculty", True, 18)
    admin_security.record_mcp_usage(key["id"], "upload_pdf", False, 120)

    api_only = _run_coro(admin_api.usage(q="find_free", kind="api", success=1, limit=50, offset=0, admin=admin_ctx))
    assert api_only["total"] == 1
    assert api_only["activities"][0]["action"] == "find_free_faculty"

    resp = _run_coro(admin_api.export_usage_csv(q="", kind="api", success=None, admin=admin_ctx))
    csv_text = resp.body.decode("utf-8")
    assert "created_at,event_id,event_kind,actor,key_prefix,action,success,duration_ms" in csv_text
    assert "'=EvilFormulaUser" in csv_text
    assert "find_free_faculty" in csv_text


def test_admin_directory_lockouts_metrics_and_system_status(monkeypatch, tmp_path):
    admin_ctx = _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr(admin_security, "ADMIN_LOGIN_MAX_ATTEMPTS", 3)

    secondary = _run_coro(
        admin_api.create_admin(
            admin_api.AdminUserCreate(email="ops@localhost", display_name="Ops Lead", password="OpsStrongPass123!", role="admin"),
            admin=admin_ctx,
        )
    )
    assert secondary["role"] == "admin"
    admins_resp = _run_coro(admin_api.list_admins(admin=admin_ctx))
    assert len(admins_resp["admins"]) == 2

    # Cannot deactivate self.
    with pytest.raises(HTTPException) as self_exc:
        _run_coro(admin_api.update_admin(admin_ctx["id"], admin_api.AdminUserUpdate(is_active=False), admin=admin_ctx))
    assert self_exc.value.status_code == 409

    # Deactivate secondary admin cleanly.
    deactivated = _run_coro(admin_api.update_admin(secondary["id"], admin_api.AdminUserUpdate(is_active=False), admin=admin_ctx))
    assert deactivated["is_active"] == 0

    # Trigger lockout and unlock via security API.
    bad = admin_api.LoginRequest(email="root@localhost", password="wrong")
    req = _FakeRequest(client_host="10.8.8.8")
    for _ in range(2):
        with pytest.raises(HTTPException):
            _run_coro(admin_api.login(req, bad))
    with pytest.raises(HTTPException) as lock_exc:
        _run_coro(admin_api.login(req, bad))
    assert lock_exc.value.status_code == 429

    locks = _run_coro(admin_api.list_lockouts(admin=admin_ctx))["lockouts"]
    assert any(item["attempt_key"] == "email:root@localhost" for item in locks)
    _run_coro(admin_api.unlock_attempt("email:root@localhost", admin=admin_ctx))
    _run_coro(admin_api.unlock_attempt("ip:10.8.8.8", admin=admin_ctx))
    assert _run_coro(admin_api.list_lockouts(admin=admin_ctx))["lockouts"] == []

    status = _run_coro(admin_api.system_status(admin=admin_ctx))
    assert status["database"]["journal_mode"] == "wal"
    assert status["database"]["migrations_applied"] >= 6
    assert status["security"]["password_pbkdf2_rounds"] == 600000

    metrics_data = _run_coro(admin_api.metrics(admin=admin_ctx))
    assert "top_tools" in metrics_data and "expiring_soon_keys" in metrics_data and "active_sessions" in metrics_data

    health = _run_coro(admin_main.admin_health())
    assert health == {"status": "ok", "service": "admin"}

    # Legacy monolithic admin_dashboard.html is removed; root returns JSON service metadata.
    dash_resp = _run_coro(admin_main.dashboard())
    assert dash_resp.status_code == 200
    assert json.loads(dash_resp.body.decode("utf-8")) == {
        "service": "timetable-analyzer-admin-api",
        "ui": "nextjs-admin-web",
        "health": "/admin/health",
    }
    assert not (Path(__file__).resolve().parents[1] / "app" / "admin_dashboard.html").exists()


def test_platform_controls_signup_approvals_quotas_and_doc_moderation(monkeypatch, tmp_path):
    import uuid
    import app.studio.studio_api as studio_api

    admin_ctx = _setup_db(monkeypatch, tmp_path)
    admin_security.invalidate_platform_settings_cache()

    # Admin enables approval gate + lowers default quota.
    saved = _run_coro(
        admin_api.update_platform_settings_endpoint(
            admin_api.PlatformSettingsUpdate(
                allow_public_signup=True,
                require_signup_approval=True,
                default_user_max_keys=3,
                default_rate_limit_per_min=90,
                maintenance_mode=False,
                platform_announcement="Semester 5 timetables open.",
            ),
            admin=admin_ctx,
        )
    )
    assert saved["settings"]["require_signup_approval"] is True
    assert saved["settings"]["default_user_max_keys"] == 3

    # Developer signs up -> lands in pending queue.
    signup_res = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Faculty Lead", email="lead@college.edu", password="StrongPassword123!"),
        )
    )
    assert signup_res["approval_status"] == "pending"

    pending_list = _run_coro(
        admin_api.list_users(q="", status=None, approval_status="pending", limit=50, offset=0, admin=admin_ctx)
    )
    assert pending_list["total"] == 1
    uid = pending_list["users"][0]["id"]

    # Admin approves user & sets custom max_keys=1 + max_rate_limit_per_min=30.
    approved = _run_coro(admin_api.approve_user(uid, admin=admin_ctx))
    assert approved["approval_status"] == "approved"
    assert approved["created_by"] == "lead@college.edu"
    assert approved["updated_by"] == "root@localhost"
    quota_upd = _run_coro(
        admin_api.update_user(
            uid,
            admin_api.UserUpdate(max_keys=1, max_rate_limit_per_min=30),
            admin=admin_ctx,
        )
    )
    assert quota_upd["max_keys"] == 1
    assert quota_upd["max_rate_limit_per_min"] == 30

    # Document moderation: list + delete stored document cleanly.
    doc_id = str(uuid.uuid4())
    page_id = str(uuid.uuid4())
    tt_id = str(uuid.uuid4())
    doc_dir = tmp_path / "store" / doc_id
    doc_dir.mkdir(parents=True, exist_ok=True)
    with database_module.database() as connection:
        connection.execute(
            "INSERT INTO core.documents(id, owner_user_id, filename, storage_dir, sha256, page_count) VALUES (%s, %s, %s, %s, %s, 1)",
            (doc_id, uid, "sem5_cse.pdf", doc_id, "a" * 64),
        )
        connection.execute(
            "INSERT INTO core.pages(id, document_id, page_number, image_path, width, height, crop_status) VALUES (%s, %s, 1, %s, 800, 600, 'detected')",
            (page_id, doc_id, f"{doc_id}/pages/page_0001.png"),
        )
        connection.execute(
            "INSERT INTO core.timetables(id, page_id, owner_user_id, metadata_json) VALUES (%s, %s, %s, %s)",
            (tt_id, page_id, uid, '{"semester": "5"}'),
        )

    docs = _run_coro(admin_api.list_admin_documents(q="sem5", limit=50, offset=0, admin=admin_ctx))
    assert docs["total"] == 1
    assert docs["documents"][0]["owner_email"] == "lead@college.edu"

    deleted = _run_coro(admin_api.delete_admin_document(doc_id, admin=admin_ctx))
    assert deleted["deleted"] is True
    assert _run_coro(admin_api.list_admin_documents(q="", limit=50, offset=0, admin=admin_ctx))["total"] == 0

    # Admin permanent API key deletion invalidates auth cache and removes key row.
    k_del = _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=uid, name="TempKey"), admin=admin_ctx))
    assert admin_security.authenticate_mcp_key(k_del["api_key"]) is not None
    del_key_res = _run_coro(admin_api.delete_key(k_del["id"], admin=admin_ctx))
    assert del_key_res == {"deleted": True, "id": k_del["id"]}
    assert admin_security.authenticate_mcp_key(k_del["api_key"]) is None
    assert _run_coro(admin_api.list_keys(user_id=uid, status=None, scope=None, q="", limit=50, offset=0, admin=admin_ctx))["total"] == 0
