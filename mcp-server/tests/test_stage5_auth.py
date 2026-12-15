import hashlib
import os
from typing import cast

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
import pytest

import app.admin.admin_api as admin_api
import app.security.admin_security as admin_security
import app.core.database as database_module
from app.mcp.mcp_api_main import require_mcp_api_key, whoami


async def _inline_to_thread(fn, *args, **kwargs):
    return fn(*args, **kwargs)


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
    def __init__(
        self,
        path: str = "/mcp/whoami",
        method: str = "GET",
        headers: dict[str, str] | None = None,
        client_host: str = "127.0.0.1",
    ) -> None:
        self.url = _FakeURL(path)
        self.method = method
        self.headers = headers or {}
        self.client = _FakeClient(client_host)


def _FakeRequest(
    path: str = "/mcp/whoami",
    method: str = "GET",
    headers: dict[str, str] | None = None,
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
    return storage


def _seed_admin(email: str = "admin@localhost", password: str = "StrongPass1234!") -> dict:
    with database_module.database() as connection:
        connection.execute(
            "INSERT INTO admin_users(email, display_name, password_hash) VALUES (?, ?, ?)",
            (email, "Administrator", admin_security.hash_password(password)),
        )
        row = connection.execute("SELECT id, email, display_name FROM admin_users WHERE email = ?", (email,)).fetchone()
    return database_module.row_dict(row) or {}


def test_password_600k_and_transparent_rehash(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    secret = "CorrectHorseBattery1!"
    modern = admin_security.hash_password(secret)
    assert modern.startswith(f"pbkdf2_sha256${admin_security.PASSWORD_HASH_ROUNDS}$")
    assert admin_security.verify_password(secret, modern)
    assert not admin_security.needs_password_rehash(modern)

    salt = os.urandom(16)
    legacy_digest = hashlib.pbkdf2_hmac("sha256", secret.encode("utf-8"), salt, 310_000)
    legacy_hash = f"pbkdf2_sha256$310000${salt.hex()}${legacy_digest.hex()}"
    assert admin_security.verify_password(secret, legacy_hash)
    assert admin_security.needs_password_rehash(legacy_hash)

    with database_module.database() as connection:
        connection.execute(
            "INSERT INTO admin_users(email, display_name, password_hash) VALUES (?, ?, ?)",
            ("legacy@localhost", "Legacy Admin", legacy_hash),
        )

    resp = _run_coro(
        admin_api.login(
            _FakeRequest(path="/admin/login", method="POST", headers={"user-agent": "pytest"}),
            admin_api.LoginRequest(email="legacy@localhost", password=secret),
        )
    )
    assert resp["access_token"]
    with database_module.database() as connection:
        upgraded_row = connection.execute(
            "SELECT password_hash FROM admin_users WHERE email = ?", ("legacy@localhost",)
        ).fetchone()
    assert upgraded_row is not None
    upgraded = upgraded_row["password_hash"]
    assert upgraded.startswith(f"pbkdf2_sha256${admin_security.PASSWORD_HASH_ROUNDS}$")
    assert admin_security.verify_password(secret, upgraded)


def test_key_pepper_and_legacy_fallback(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    admin = _seed_admin()
    user = _run_coro(
        admin_api.create_user(admin_api.UserCreate(name="Service A", email="svc@example.com"), admin={**admin, "token_hash": "t"})
    )

    legacy_secret = f"{admin_security.MCP_KEY_PREFIX}legacy_unpeppered_secret"
    with database_module.database() as connection:
        connection.execute(
            """INSERT INTO api_keys(id, user_id, name, key_prefix, key_hash, scope)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("legacy-key-1", user["id"], "Legacy", legacy_secret[:24], admin_security.token_hash(legacy_secret), "read"),
        )

    monkeypatch.setattr(admin_security, "MCP_KEY_PEPPER", "prod-pepper-xyz")
    assert admin_security.key_digest(legacy_secret) != admin_security.token_hash(legacy_secret)

    # Legacy unpeppered key still authenticates when pepper is enabled.
    legacy_auth = admin_security.authenticate_mcp_key(legacy_secret)
    assert legacy_auth is not None
    assert legacy_auth["key_id"] == "legacy-key-1"

    # Newly created key uses peppered HMAC digest (raw SHA-256 differs from stored key_hash).
    created = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(user_id=user["id"], name="Peppered", scope="extract"),
            admin={**admin, "token_hash": "t"},
        )
    )
    with database_module.database() as connection:
        stored_row = connection.execute("SELECT key_hash FROM api_keys WHERE id = ?", (created["id"],)).fetchone()
    assert stored_row is not None
    stored_hash = stored_row["key_hash"]
    assert stored_hash == admin_security.key_digest(created["api_key"])
    assert stored_hash != admin_security.token_hash(created["api_key"])
    peppered_auth = admin_security.authenticate_mcp_key(created["api_key"])
    assert peppered_auth is not None
    assert peppered_auth["key_id"] == created["id"]


def test_auth_cache_and_immediate_invalidation(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr(admin_security, "AUTH_CACHE_TTL_SECONDS", 60)
    admin = _seed_admin()
    admin_ctx = {**admin, "token_hash": "t"}
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Cached User", email="cache@example.com"), admin=admin_ctx))
    k1 = _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=user["id"], name="K1", scope="read"), admin=admin_ctx))

    assert admin_security.authenticate_mcp_key(k1["api_key"]) is not None
    assert len(admin_security._auth_cache) == 1

    # Revoke immediately clears cache and blocks further use.
    _run_coro(admin_api.revoke_key(k1["id"], admin=admin_ctx))
    assert admin_security.authenticate_mcp_key(k1["api_key"]) is None

    # Issuing another key and suspending the user also clears all user keys immediately.
    k2 = _run_coro(admin_api.create_key(admin_api.KeyCreate(user_id=user["id"], name="K2", scope="read"), admin=admin_ctx))
    assert admin_security.authenticate_mcp_key(k2["api_key"]) is not None
    _run_coro(admin_api.update_user(user["id"], admin_api.UserStatusUpdate(is_active=False), admin=admin_ctx))
    assert admin_security.authenticate_mcp_key(k2["api_key"]) is None


def test_cidr_allowlist_and_proxy_headers(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr("asyncio.to_thread", _inline_to_thread)
    admin = _seed_admin()
    admin_ctx = {**admin, "token_hash": "t"}
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="CIDR User", email="cidr@example.com"), admin=admin_ctx))
    key = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(user_id=user["id"], name="Restricted", allowed_cidrs="10.20.0.0/16, 127.0.0.1"),
            admin=admin_ctx,
        )
    )
    assert key["allowed_cidrs"] == "10.20.0.0/16, 127.0.0.1/32"

    async def _ok(_req):
        return JSONResponse({"ok": True})

    # Disallowed IP -> 403 + security headers.
    blocked = _run_coro(
        require_mcp_api_key(
            _FakeRequest(headers={"authorization": f"Bearer {key['api_key']}"}, client_host="192.168.1.50"),
            _ok,
        )
    )
    assert blocked.status_code == 403
    assert blocked.headers["X-Content-Type-Options"] == "nosniff"

    # Allowed subnet IP -> 200 + rate limit headers.
    allowed = _run_coro(
        require_mcp_api_key(
            _FakeRequest(headers={"authorization": f"Bearer {key['api_key']}"}, client_host="10.20.4.9"),
            _ok,
        )
    )
    assert allowed.status_code == 200
    assert int(allowed.headers["X-RateLimit-Limit"]) > 0

    # Proxy header ignored when TRUST_PROXY_HEADERS is False, honored when True.
    proxy_req = _FakeRequest(
        headers={"authorization": f"Bearer {key['api_key']}", "x-forwarded-for": "10.20.9.9, 172.16.0.1"},
        client_host="172.16.0.1",
    )
    monkeypatch.setattr(admin_security, "TRUST_PROXY_HEADERS", False)
    assert _run_coro(require_mcp_api_key(proxy_req, _ok)).status_code == 403
    monkeypatch.setattr(admin_security, "TRUST_PROXY_HEADERS", True)
    assert _run_coro(require_mcp_api_key(proxy_req, _ok)).status_code == 200


def test_key_rotation_immediate_and_grace(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    admin = _seed_admin()
    admin_ctx = {**admin, "token_hash": "t"}
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Rotate User", email="rot@example.com"), admin=admin_ctx))

    k1 = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(user_id=user["id"], name="Primary", scope="extract", rate_limit_per_min=55, allowed_cidrs="127.0.0.1"),
            admin=admin_ctx,
        )
    )
    assert admin_security.authenticate_mcp_key(k1["api_key"]) is not None

    rotated = _run_coro(admin_api.rotate_key(k1["id"], admin_api.KeyRotateRequest(grace_minutes=0), admin=admin_ctx))
    assert rotated["rotated_from_id"] == k1["id"]
    assert rotated["previous_key_status"] == "revoked"
    assert rotated["scope"] == "extract"
    assert rotated["rate_limit_per_min"] == 55
    assert rotated["allowed_cidrs"] == "127.0.0.1/32"
    assert admin_security.authenticate_mcp_key(k1["api_key"]) is None
    rotated_auth = admin_security.authenticate_mcp_key(rotated["api_key"])
    assert rotated_auth is not None
    assert rotated_auth["key_id"] == rotated["id"]

    # Grace rotation leaves previous key active with bounded expiry while issuing new key.
    rotated_grace = _run_coro(
        admin_api.rotate_key(rotated["id"], admin_api.KeyRotateRequest(name="Primary v3", grace_minutes=5), admin=admin_ctx)
    )
    assert rotated_grace["previous_key_status"] == "active"
    assert rotated_grace["previous_key_expires_at"] is not None
    assert admin_security.authenticate_mcp_key(rotated["api_key"]) is not None
    assert admin_security.authenticate_mcp_key(rotated_grace["api_key"]) is not None


def test_admin_brute_force_lockout_and_session_management(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr(admin_security, "ADMIN_LOGIN_MAX_ATTEMPTS", 3)
    monkeypatch.setattr(admin_security, "ADMIN_LOGIN_LOCKOUT_MINUTES", 10)
    _seed_admin("sec@localhost", "TopSecretAdmin1!")

    bad_payload = admin_api.LoginRequest(email="sec@localhost", password="wrong")
    req = _FakeRequest(path="/admin/login", method="POST", headers={"user-agent": "pytest-ua"}, client_host="10.0.0.5")

    for _ in range(2):
        with pytest.raises(HTTPException) as exc:
            _run_coro(admin_api.login(req, bad_payload))
        assert exc.value.status_code == 401

    with pytest.raises(HTTPException) as locked_exc:
        _run_coro(admin_api.login(req, bad_payload))
    assert locked_exc.value.status_code == 429
    assert locked_exc.value.headers is not None
    assert int(locked_exc.value.headers["Retry-After"]) > 0

    # Valid credentials are also blocked while locked out.
    good_payload = admin_api.LoginRequest(email="sec@localhost", password="TopSecretAdmin1!")
    with pytest.raises(HTTPException) as still_locked:
        _run_coro(admin_api.login(req, good_payload))
    assert still_locked.value.status_code == 429

    # Clear lockout, sign in from two sessions, list sessions, then logout-all.
    admin_security.clear_login_failures("sec@localhost", "10.0.0.5")
    s1 = _run_coro(admin_api.login(req, good_payload))
    s2 = _run_coro(admin_api.login(req, good_payload))

    from fastapi.security import HTTPAuthorizationCredentials

    admin_obj = admin_api._require_admin(HTTPAuthorizationCredentials(scheme="Bearer", credentials=s2["access_token"]))
    sessions_resp = _run_coro(admin_api.list_sessions(admin=admin_obj))
    assert len(sessions_resp["sessions"]) == 2
    assert sum(1 for item in sessions_resp["sessions"] if item["is_current"]) == 1
    assert sessions_resp["sessions"][0]["ip_address"] == "10.0.0.5"

    out = _run_coro(admin_api.logout_all(admin=admin_obj))
    assert out == {"signed_out_all": True, "revoked_sessions": 2}
    with pytest.raises(HTTPException) as after_logout:
        admin_api._require_admin(HTTPAuthorizationCredentials(scheme="Bearer", credentials=s1["access_token"]))
    assert after_logout.value.status_code == 401


def test_mcp_whoami_returns_key_metadata(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    monkeypatch.setattr("asyncio.to_thread", _inline_to_thread)
    admin = _seed_admin()
    admin_ctx = {**admin, "token_hash": "t"}
    user = _run_coro(admin_api.create_user(admin_api.UserCreate(name="Who User", email="who@example.com"), admin=admin_ctx))
    key = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(
                user_id=user["id"],
                name="Inspector",
                scope="extract",
                rate_limit_per_min=45,
                allowed_cidrs="127.0.0.1/32",
            ),
            admin=admin_ctx,
        )
    )

    async def _call_whoami(_req):
        return JSONResponse(await whoami())

    resp = _run_coro(
        require_mcp_api_key(
            _FakeRequest(path="/mcp/whoami", headers={"authorization": f"Bearer {key['api_key']}"}, client_host="127.0.0.1"),
            _call_whoami,
        )
    )
    assert resp.status_code == 200
    import json

    body = json.loads(resp.body.decode("utf-8"))
    assert body["authenticated"] is True
    assert body["key_id"] == key["id"]
    assert body["key_name"] == "Inspector"
    assert body["scope"] == "extract"
    assert body["rate_limit_per_min"] == 45
    assert body["allowed_cidrs"] == "127.0.0.1/32"
    assert body["user_email"] == "who@example.com"


def test_api_key_default_expiry_auto_expires_and_blocks_auth_and_mutations(monkeypatch, tmp_path):
    _setup_db(monkeypatch, tmp_path)
    admin = _seed_admin("expiry@localhost", "TopSecretAdmin1!")
    admin_ctx = {**admin, "token_hash": "t"}
    user = _run_coro(
        admin_api.create_user(
            admin_api.UserCreate(name="Expiry User", email="expiry-user@example.com"),
            admin=admin_ctx,
        )
    )
    created = _run_coro(
        admin_api.create_key(
            admin_api.KeyCreate(user_id=user["id"], name="Timed Key", scope="read"),
            admin=admin_ctx,
        )
    )
    assert created["expires_at"] is not None
    assert created["created_by"] == "expiry@localhost"
    assert created["updated_by"] == "expiry@localhost"
    assert admin_security.authenticate_mcp_key(created["api_key"]) is not None

    with database_module.database() as connection:
        connection.execute(
            "UPDATE access.api_keys SET expires_at = '2020-01-01 00:00:00' WHERE id = %s",
            (created["id"],),
        )
        connection.commit()
    admin_security.invalidate_auth_cache(key_id=created["id"])

    assert admin_security.authenticate_mcp_key(created["api_key"]) is None

    with database_module.database() as connection:
        row = connection.execute(
            "SELECT status, updated_by FROM access.api_keys WHERE id = %s",
            (created["id"],),
        ).fetchone()
    assert row is not None
    assert row["status"] == "expired"
    assert row["updated_by"] == "system"

    expired_list = _run_coro(
        admin_api.list_keys(user_id=user["id"], status="expired", scope=None, q="", limit=20, offset=0, admin=admin_ctx)
    )
    assert expired_list["total"] == 1
    assert expired_list["keys"][0]["status"] == "expired"
    assert expired_list["keys"][0]["created_by"] == "expiry@localhost"
    assert expired_list["keys"][0]["updated_by"] == "system"

    for blocked in (
        admin_api.rotate_key(created["id"], admin_api.KeyRotateRequest(), admin=admin_ctx),
        admin_api.update_key(created["id"], admin_api.KeyUpdate(name="Should Fail"), admin=admin_ctx),
    ):
        with pytest.raises(HTTPException) as exc:
            _run_coro(blocked)
        assert exc.value.status_code == 409
