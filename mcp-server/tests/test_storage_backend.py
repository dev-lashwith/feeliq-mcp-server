import numpy as np
import pytest

import app.core.storage_backend as storage_backend


def test_local_storage_roundtrip_and_path_traversal(monkeypatch, tmp_path):
    monkeypatch.setattr(storage_backend, "SUPABASE_URL", "")
    monkeypatch.setattr(storage_backend, "SUPABASE_SECRET_KEY", "")
    monkeypatch.setattr(storage_backend, "STORAGE_ROOT", tmp_path)

    assert storage_backend.storage_mode() == "local"
    key = storage_backend.object_key("doc-1", "pages", "page_0001.png")
    assert key == "doc-1/pages/page_0001.png"

    stored = storage_backend.save_bytes(key, b"png-bytes", "image/png")
    assert storage_backend.read_bytes(stored) == b"png-bytes"

    img = np.zeros((32, 48, 3), dtype=np.uint8)
    img[:, :] = (10, 80, 200)
    crop_key = storage_backend.object_key("doc-1", "crops", "page_0001.png")
    saved_crop = storage_backend.save_cv_image(crop_key, img)
    loaded = storage_backend.read_cv_image(saved_crop)
    assert loaded is not None and loaded.shape == (32, 48, 3)

    storage_backend.delete_object(saved_crop)
    assert storage_backend.read_bytes(saved_crop) is None

    storage_backend.delete_document_assets("doc-1")
    assert storage_backend.read_bytes(stored) is None

    with pytest.raises(ValueError):
        storage_backend.save_bytes("../escape.png", b"bad")


def test_supabase_storage_rest_calls(monkeypatch, tmp_path):
    import json
    import httpx

    monkeypatch.setattr(storage_backend, "SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setattr(storage_backend, "SUPABASE_SECRET_KEY", "sb_secret_test")
    monkeypatch.setattr(storage_backend, "SUPABASE_STORAGE_BUCKET", "timetable-files")
    monkeypatch.setattr(storage_backend, "STORAGE_ROOT", tmp_path)

    assert storage_backend.storage_mode() == "supabase"
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.content
        parsed = None
        if request.headers.get("content-type", "").startswith("application/json") and body:
            parsed = json.loads(body.decode("utf-8"))
        calls.append((request.method, str(request.url), body, parsed, dict(request.headers)))
        url = str(request.url)
        if request.method == "POST" and url.endswith("/object/list/timetable-files"):
            prefix = (parsed or {}).get("prefix", "")
            if prefix == "doc-9":
                return httpx.Response(200, json=[{"name": "original.pdf", "id": "1"}, {"name": "pages", "id": None}])
            if prefix == "doc-9/pages":
                return httpx.Response(200, json=[{"name": "page_0001.png", "id": "2"}])
            return httpx.Response(200, json=[])
        if request.method == "POST":
            return httpx.Response(200, json={"Key": "timetable-files/doc-9/original.pdf"})
        if request.method == "GET":
            return httpx.Response(200, content=b"%PDF-1.7")
        if request.method == "DELETE":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_client_cls = httpx.Client
    monkeypatch.setattr(
        storage_backend.httpx,
        "Client",
        lambda *args, **kwargs: real_client_cls(*args, transport=transport, **kwargs),
    )

    saved = storage_backend.save_bytes("doc-9/original.pdf", b"%PDF-1.7", "application/pdf")
    assert saved == "doc-9/original.pdf"
    assert calls[0][0] == "POST"
    assert "/storage/v1/object/timetable-files/doc-9/original.pdf" in calls[0][1]
    assert calls[0][4]["x-upsert"] == "true"
    assert calls[0][4]["authorization"] == "Bearer sb_secret_test"

    data = storage_backend.read_bytes("doc-9/original.pdf")
    assert data == b"%PDF-1.7"
    assert calls[1][0] == "GET"

    storage_backend.delete_object("doc-9/original.pdf")
    assert calls[2][0] == "DELETE"
    assert calls[2][3] == {"prefixes": ["doc-9/original.pdf"]}

    storage_backend.delete_document_assets("doc-9")
    assert any(c[0] == "POST" and "/object/list/timetable-files" in c[1] for c in calls)
    assert any(c[0] == "DELETE" and c[3] == {"prefixes": ["doc-9/original.pdf", "doc-9/pages/page_0001.png"]} for c in calls)
