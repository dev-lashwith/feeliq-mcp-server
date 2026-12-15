import base64
import json
from typing import cast
from unittest.mock import AsyncMock, patch

import cv2
from fastapi import Request
import numpy as np

import app.core.database as database_module
import app.documents.document_api as document_api
import app.vision.ollama_client as ollama_client
from app.vision.crop import detect_timetable_crop
from app.vision.grid import GridCell
from app.mcp.mcp_api_main import app as mcp_api_app
from app.mcp.mcp_api_main import openapi_document, require_mcp_api_key
from app.mcp.mcp_server import (
    analyze_faculty_table,
    delete_document,
    delete_timetable,
    get_timetable,
    list_documents,
    list_timetables,
    upload_image,
)


async def _inline_threadpool(fn, *args):
    return fn(*args)


def _run_coro(coro):
    try:
        coro.send(None)
    except StopIteration as exc:
        return exc.value
    raise AssertionError("Coroutine yielded unexpectedly in synchronous test")


def _make_bordered_table_image(width: int = 800, height: int = 600, margin: int = 2) -> np.ndarray:
    image = np.full((height, width, 3), 255, dtype=np.uint8)
    x0, y0, x1, y1 = margin, margin, width - 1 - margin, height - 1 - margin
    for x in np.linspace(x0, x1, 6, dtype=int):
        cv2.line(image, (int(x), y0), (int(x), y1), (0, 0, 0), 2)
    for y in np.linspace(y0, y1, 6, dtype=int):
        cv2.line(image, (x0, int(y)), (x1, int(y)), (0, 0, 0), 2)
    return image


def _encode_png(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    assert ok
    return encoded.tobytes()


def test_tight_crop_image_falls_back_to_full_grid():
    tight = _make_bordered_table_image(margin=1)
    result = detect_timetable_crop(tight)
    assert result.x == 0
    assert result.y == 0
    assert result.width == tight.shape[1]
    assert result.height == tight.shape[0]


def test_concurrent_cell_transcription_preserves_order_and_blank_filtering(monkeypatch):
    image = np.full((120, 240, 3), 255, dtype=np.uint8)
    cv2.putText(image, "DSA", (18, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cv2.putText(image, "OS", (138, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
    cells = [
        GridCell(row=0, column=0, rowspan=1, colspan=1, x=0, y=0, width=120, height=60),
        GridCell(row=0, column=1, rowspan=1, colspan=1, x=120, y=0, width=120, height=60),
        GridCell(row=1, column=0, rowspan=1, colspan=1, x=0, y=60, width=120, height=60),
    ]
    calls: list[int] = []

    def fake_call(_cell_bytes: bytes) -> str:
        idx = len(calls)
        calls.append(idx)
        return "[blank]" if idx == 1 else f"Cell-{idx}"

    monkeypatch.setattr(ollama_client, "OLLAMA_CONCURRENCY", 3)
    monkeypatch.setattr(ollama_client, "_call_ollama", fake_call)

    payload = json.loads(ollama_client._transcribe_cells(image, cells))
    assert payload["visible_ids"] == [0, 1]
    assert len(payload["texts"]) == 3
    assert payload["texts"][2] == {"id": 2, "text": ""}
    assert sorted(item["text"] for item in payload["texts"]) == ["", "", "Cell-0"]


def test_upload_image_duplicate_detection_faculty_reuse_and_delete_lifecycle(monkeypatch, tmp_path):
    storage = tmp_path / "store"
    monkeypatch.setattr(database_module, "DATABASE_PATH", storage / "timetable_analyzer.sqlite3")
    monkeypatch.setattr(database_module, "STORAGE_ROOT", storage)
    monkeypatch.setattr(database_module, "_initialized", False)
    monkeypatch.setattr(document_api, "STORAGE_ROOT", storage)

    image_bytes = _encode_png(_make_bordered_table_image(margin=60))
    image_b64 = base64.b64encode(image_bytes).decode("ascii")

    with patch("starlette.datastructures.run_in_threadpool", _inline_threadpool):
        first = _run_coro(
            upload_image(
                image_base64=image_b64,
                filename="sem3.png",
                class_name="BE",
                stream="AI&DS",
                section="A",
                semester="3",
                room="CV 301",
            )
        )
        second = _run_coro(upload_image(image_base64=image_b64, filename="sem3-copy.png"))
    assert first["original_pdf_stored"] is False
    assert first["duplicate_of"] is None
    doc_id = first["id"]
    timetable_id = first["pages"][0]["timetable_id"]
    assert timetable_id
    assert second["duplicate_of"] == doc_id

    with patch("app.documents.document_api.extract_page_entities", new_callable=AsyncMock) as mock_extract:
        mock_extract.return_value = {
            "subjects": [],
            "faculty": [{"name": "Prof. Ananya Rao", "abbreviation": "AR", "confidence": 0.95, "evidence": "AR"}],
            "relationships": [],
            "page_details": [],
        }
        faculty = _run_coro(analyze_faculty_table(timetable_id))
    assert faculty["data"]["faculty"][0]["name"] == "Prof. Ananya Rao"

    snapshot = _run_coro(get_timetable(timetable_id))
    assert snapshot["page"]["crop_url"] == f"/api/pages/{first['pages'][0]['id']}/crop"

    deleted_tt = _run_coro(delete_timetable(timetable_id))
    assert deleted_tt["deleted"] is True
    assert deleted_tt["deleted_extractions"] == 1

    deleted_doc = _run_coro(delete_document(doc_id))
    assert deleted_doc["deleted"] is True
    assert not (storage / doc_id).exists()

    docs = _run_coro(list_documents())["documents"]
    assert len(docs) == 1
    assert docs[0]["id"] == second["id"]

    _run_coro(delete_document(second["id"]))
    assert _run_coro(list_documents())["documents"] == []
    assert _run_coro(list_timetables())["timetables"] == []


def test_mcp_api_main_exposes_page_image_routes_and_new_tools():
    route_paths = {getattr(route, "path", "") for route in mcp_api_app.routes}
    assert "/api/pages/{page_id}/image" in route_paths
    assert "/api/pages/{page_id}/crop" in route_paths

    class _DummyURL:
        base = "http://localhost:8000/"
        path = "/api/pages/test-id/image"

    class _DummyRequest:
        url = _DummyURL()
        base_url = "http://localhost:8000/"
        method = "GET"
        headers = {}

    async def _noop(_req):
        raise AssertionError("Should not bypass auth")

    dummy_request = cast(Request, _DummyRequest())
    auth_resp = _run_coro(require_mcp_api_key(dummy_request, _noop))
    assert auth_resp.status_code == 401

    schema_resp = _run_coro(openapi_document(dummy_request))
    schema = json.loads(schema_resp.body.decode("utf-8"))
    for tool_name in ("upload_image", "delete_document", "delete_timetable"):
        assert f"/mcp/tools/{tool_name}" in schema["paths"]
