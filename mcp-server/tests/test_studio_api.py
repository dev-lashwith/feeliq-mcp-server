from typing import cast

from fastapi import HTTPException, Request
import pytest

import app.security.admin_security as admin_security
import app.core.database as database_module
import app.studio.studio_api as studio_api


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
    def __init__(self, host: str = "127.0.0.1") -> None:
        self.host = host


class _FakeRequestObj:
    def __init__(self, path: str = "/studio/api/login", method: str = "POST", headers=None, cookies=None) -> None:
        self.url = _FakeURL(path)
        self.method = method
        self.headers = headers or {"user-agent": "pytest-studio"}
        self.cookies = cookies or {}
        self.client = _FakeClient("127.0.0.1")


def _FakeRequest(
    path: str = "/studio/api/login",
    method: str = "POST",
    headers=None,
    cookies=None,
) -> Request:
    return cast(Request, _FakeRequestObj(path=path, method=method, headers=headers, cookies=cookies))


def _setup_db(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_URL", "")
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    with admin_security._cache_lock:
        admin_security._auth_cache.clear()
    admin_security.invalidate_platform_settings_cache()
    database_module.initialize_database()


def test_studio_signup_approval_gate_and_toggle(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)

    # Disabled public signup blocks registration.
    admin_security.update_platform_settings({"allow_public_signup": False}, "root@localhost")
    with pytest.raises(HTTPException) as disabled_exc:
        _run_coro(
            studio_api.signup(
                _FakeRequest("/studio/api/signup"),
                studio_api.StudioSignup(name="Blocked Dev", email="blocked@example.com", password="StrongPassword123!"),
            )
        )
    assert disabled_exc.value.status_code == 403

    # Re-enable signup, enable approval requirement -> user created as pending & cannot login.
    admin_security.update_platform_settings(
        {"allow_public_signup": True, "require_signup_approval": True},
        "root@localhost",
    )
    pending_resp = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Pending Dev", email="pending@example.com", password="StrongPassword123!"),
        )
    )
    assert pending_resp["approval_status"] == "pending"
    assert pending_resp["authenticated"] is False

    with pytest.raises(HTTPException) as wait_exc:
        _run_coro(
            studio_api.login(
                _FakeRequest("/studio/api/login"),
                studio_api.StudioLogin(email="pending@example.com", password="StrongPassword123!"),
            )
        )
    assert wait_exc.value.status_code == 403


def test_studio_key_lifecycle_quota_and_idor_isolation(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    admin_security.update_platform_settings(
        {"allow_public_signup": True, "require_signup_approval": False, "default_user_max_keys": 2},
        "root@localhost",
    )

    resp_a = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Alice Dev", email="alice@example.com", password="AlicePassword123!"),
        )
    )
    token_a = resp_a.headers["set-cookie"] if hasattr(resp_a, "headers") else None
    assert token_a is not None
    import json

    body_a = json.loads(resp_a.body.decode("utf-8"))
    assert body_a["authenticated"] is True
    user_a = body_a["user"]

    # Duplicate email fails cleanly with 409.
    with pytest.raises(HTTPException) as dup_exc:
        _run_coro(
            studio_api.signup(
                _FakeRequest("/studio/api/signup"),
                studio_api.StudioSignup(name="Alice 2", email="ALICE@example.com", password="AlicePassword123!"),
            )
        )
    assert dup_exc.value.status_code == 409

    # Create User B.
    resp_b = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Bob Dev", email="bob@example.com", password="BobPassword123!"),
        )
    )
    user_b = json.loads(resp_b.body.decode("utf-8"))["user"]

    # User A creates 2 keys up to quota=2; 3rd key blocked with 403.
    k1 = _run_coro(
        studio_api.create_studio_key(
            studio_api.StudioKeyCreate(name="CLI Key", scope="read", rate_limit_per_min=45),
            user=user_a,
        )
    )
    assert k1["api_key"].startswith("timetable_live_")
    _run_coro(
        studio_api.create_studio_key(
            studio_api.StudioKeyCreate(name="CI Key", scope="extract"),
            user=user_a,
        )
    )
    with pytest.raises(HTTPException) as quota_exc:
        _run_coro(
            studio_api.create_studio_key(
                studio_api.StudioKeyCreate(name="Overflow Key", scope="read"),
                user=user_a,
            )
        )
    assert quota_exc.value.status_code == 403

    # IDOR: User B cannot inspect, update, rotate, revoke, or delete User A's key.
    for action in (
        studio_api.update_studio_key(k1["id"], studio_api.StudioKeyUpdate(name="Hijack"), user=user_b),
        studio_api.rotate_studio_key(k1["id"], studio_api.StudioKeyRotate(grace_hours=0), user=user_b),
        studio_api.revoke_studio_key(k1["id"], user=user_b),
        studio_api.delete_studio_key(k1["id"], user=user_b),
    ):
        with pytest.raises(HTTPException) as idor_exc:
            _run_coro(action)
        assert idor_exc.value.status_code == 404

    # User A rotates & revokes cleanly and records analytics strictly scoped to User A.
    rotated = _run_coro(
        studio_api.rotate_studio_key(k1["id"], studio_api.StudioKeyRotate(grace_hours=0), user=user_a)
    )
    assert rotated["api_key"] != k1["api_key"]
    admin_security.record_mcp_usage(rotated["id"], "find_free_faculty", True, 24)
    admin_security.record_mcp_usage(rotated["id"], "list_timetables", False, 15)

    overview_a = _run_coro(studio_api.studio_overview(user=user_a))
    overview_b = _run_coro(studio_api.studio_overview(user=user_b))
    assert overview_a["summary"]["calls_24h"] == 2
    assert overview_a["summary"]["failed_24h"] == 1
    assert overview_b["summary"]["calls_24h"] == 0

    usage_a = _run_coro(
        studio_api.studio_usage(key_id=rotated["id"], status="failed", tool="list", limit=50, offset=0, user=user_a)
    )
    assert usage_a["total"] == 1
    assert usage_a["events"][0]["tool_name"] == "list_timetables"

    # User A can delete their key permanently and frees up quota.
    deleted = _run_coro(studio_api.delete_studio_key(rotated["id"], user=user_a))
    assert deleted == {"deleted": True, "id": rotated["id"]}
    remaining = _run_coro(studio_api.list_studio_keys(user=user_a))
    assert all(k["id"] != rotated["id"] for k in remaining["keys"])
    assert admin_security.authenticate_mcp_key(rotated["api_key"]) is None


def test_studio_session_csrf_account_update_and_playground(monkeypatch, tmp_path):
    import json

    _setup_db(monkeypatch, tmp_path)
    resp = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Playground Dev", email="pg@example.com", password="PlayPassword123!"),
        )
    )
    user = json.loads(resp.body.decode("utf-8"))["user"]
    set_cookies = [v for k, v in resp.raw_headers if k.lower() == b"set-cookie"]
    raw_cookie = b"; ".join(c.split(b";", 1)[0] for c in set_cookies).decode("utf-8")
    cookie_map = dict(part.split("=", 1) for part in raw_cookie.split("; "))

    # Cookie POST without X-CSRF-Token must fail with 403.
    with pytest.raises(HTTPException) as csrf_exc:
        studio_api._require_studio_user(
            _FakeRequest("/studio/api/keys", method="POST", cookies=cookie_map)
        )
    assert csrf_exc.value.status_code == 403

    # Cookie POST with matching X-CSRF-Token succeeds cleanly.
    authed = studio_api._require_studio_user(
        _FakeRequest(
            "/studio/api/keys",
            method="POST",
            headers={"user-agent": "pytest", "x-csrf-token": cookie_map[studio_api.STUDIO_CSRF_COOKIE]},
            cookies=cookie_map,
        )
    )
    assert authed["id"] == user["id"]

    # Password rotation requires valid current password.
    with pytest.raises(HTTPException) as bad_pw:
        _run_coro(
            studio_api.studio_update_account(
                studio_api.StudioAccountUpdate(current_password="WrongPassword1", new_password="NewPassword123!"),
                user=authed,
            )
        )
    assert bad_pw.value.status_code == 403
    updated_res = _run_coro(
        studio_api.studio_update_account(
            studio_api.StudioAccountUpdate(name="Playground Lead", current_password="PlayPassword123!", new_password="NewPassword123!"),
            user=authed,
        )
    )
    assert updated_res["user"]["created_by"] == "pg@example.com"
    assert updated_res["user"]["updated_by"] == "pg@example.com"
    relogin = _run_coro(
        studio_api.login(
            _FakeRequest("/studio/api/login"),
            studio_api.StudioLogin(email="pg@example.com", password="NewPassword123!"),
        )
    )
    relogin_user = json.loads(relogin.body.decode("utf-8"))["user"]
    assert relogin_user["name"] == "Playground Lead"
    assert relogin_user["created_by"] == "pg@example.com"
    assert relogin_user["updated_by"] == "pg@example.com"

    # Playground executes allowed read tool and blocks mutating tool.
    pg_res = _run_coro(
        studio_api.studio_playground_run(
            studio_api.StudioPlaygroundRun(tool_name="list_timetables", arguments={}),
            user=authed,
        )
    )
    assert pg_res["ok"] is True
    assert "timetables" in str(pg_res["result"])

    with pytest.raises(HTTPException) as forbidden_tool:
        _run_coro(
            studio_api.studio_playground_run(
                studio_api.StudioPlaygroundRun(tool_name="delete_document", arguments={"document_id": "x"}),
                user=authed,
            )
        )
    assert forbidden_tool.value.status_code == 403


def test_mcp_api_metadata_and_legacy_html_removed():
    import json
    from pathlib import Path
    import app.mcp.mcp_api_main as mcp_api_main

    root_resp = _run_coro(mcp_api_main.mcp_landing_page())
    assert root_resp.status_code == 200
    assert json.loads(root_resp.body.decode("utf-8"))["ui"] == "nextjs-web"

    route_paths = {getattr(route, "path", "") for route in mcp_api_main.app.routes}
    for expected in (
        "/studio/api/login",
        "/studio/api/signup",
        "/studio/api/keys",
        "/studio/api/playground/run",
        "/openapi.json",
        "/health",
    ):
        assert expected in route_paths

    app_dir = Path(mcp_api_main.__file__).resolve().parents[1]
    for legacy_file in ("index.html", "studio.html", "mcp_docs.html", "admin_dashboard.html"):
        assert not (app_dir / legacy_file).exists()


def test_studio_key_default_expiry_auto_expire_and_quota_recovery(monkeypatch, tmp_path):
    import json

    _setup_db(monkeypatch, tmp_path)
    admin_security.update_platform_settings(
        {"allow_public_signup": True, "require_signup_approval": False, "default_user_max_keys": 1},
        "root@localhost",
    )
    resp = _run_coro(
        studio_api.signup(
            _FakeRequest("/studio/api/signup"),
            studio_api.StudioSignup(name="Quota User", email="quota@example.com", password="QuotaPassword123!"),
        )
    )
    user = json.loads(resp.body.decode("utf-8"))["user"]

    k1 = _run_coro(
        studio_api.create_studio_key(
            studio_api.StudioKeyCreate(name="First Key", scope="read"),
            user=user,
        )
    )
    assert k1["status"] == "active"
    assert k1["expires_at"] is not None
    assert k1["created_by"] == "quota@example.com"
    assert k1["updated_by"] == "quota@example.com"

    with pytest.raises(HTTPException) as full_exc:
        _run_coro(
            studio_api.create_studio_key(
                studio_api.StudioKeyCreate(name="Blocked Second", scope="read"),
                user=user,
            )
        )
    assert full_exc.value.status_code == 403

    with database_module.database() as connection:
        connection.execute(
            "UPDATE access.api_keys SET expires_at = '2020-01-01 00:00:00' WHERE id = %s",
            (k1["id"],),
        )
        connection.commit()

    listed = _run_coro(studio_api.list_studio_keys(user=user))
    assert listed["quota"] == {"active": 0, "max_keys": 1, "remaining": 1}
    assert listed["keys"][0]["status"] == "expired"
    assert listed["keys"][0]["updated_by"] == "system"

    with pytest.raises(HTTPException) as upd_exc:
        _run_coro(studio_api.update_studio_key(k1["id"], studio_api.StudioKeyUpdate(name="Nope"), user=user))
    assert upd_exc.value.status_code == 409

    with pytest.raises(HTTPException) as rot_exc:
        _run_coro(studio_api.rotate_studio_key(k1["id"], studio_api.StudioKeyRotate(grace_hours=0), user=user))
    assert rot_exc.value.status_code == 400

    revoked_resp = _run_coro(studio_api.revoke_studio_key(k1["id"], user=user))
    assert revoked_resp == {"revoked": False, "status": "expired", "id": k1["id"]}

    # Freed quota lets the user mint a replacement key immediately.
    replacement = _run_coro(
        studio_api.create_studio_key(
            studio_api.StudioKeyCreate(name="Replacement Key", scope="read"),
            user=user,
        )
    )
    assert replacement["status"] == "active"
    assert replacement["expires_at"] is not None
