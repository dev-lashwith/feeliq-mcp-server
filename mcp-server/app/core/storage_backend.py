from __future__ import annotations

import shutil
from pathlib import Path, PurePosixPath
from typing import Literal

import cv2
import httpx
import numpy as np

from .config import (
    STORAGE_ROOT,
    SUPABASE_SECRET_KEY,
    SUPABASE_STORAGE_BUCKET,
    SUPABASE_URL,
)


def storage_mode() -> Literal["supabase", "local"]:
    if (SUPABASE_URL or "").strip() and (SUPABASE_SECRET_KEY or "").strip():
        return "supabase"
    return "local"


def _clean_key(key: str) -> str:
    raw = str(key or "").replace("\\", "/").lstrip("/")
    pure = PurePosixPath(raw)
    if not raw or pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"Unsafe storage object key: {key!r}")
    return str(pure)


def object_key(document_id: str, *parts: str) -> str:
    cleaned = [str(document_id).strip("/\\")] + [str(part).strip("/\\") for part in parts if part]
    return _clean_key("/".join(cleaned))


def _supabase_headers(content_type: str | None = None, upsert: bool = False) -> dict[str, str]:
    secret = (SUPABASE_SECRET_KEY or "").strip()
    headers = {
        "apikey": secret,
        "Authorization": f"Bearer {secret}",
    }
    if content_type:
        headers["Content-Type"] = content_type
    if upsert:
        headers["x-upsert"] = "true"
    return headers


def _object_url(key: str) -> str:
    base = (SUPABASE_URL or "").strip().rstrip("/")
    bucket = (SUPABASE_STORAGE_BUCKET or "timetable-files").strip()
    return f"{base}/storage/v1/object/{bucket}/{_clean_key(key)}"


def _local_path(key_or_path: str, storage_root: Path | None = None) -> Path | None:
    text = str(key_or_path or "").strip()
    if not text:
        return None
    root = (storage_root or STORAGE_ROOT).resolve()
    candidate = Path(text)
    if candidate.is_absolute():
        resolved = candidate.resolve()
        if resolved == root or root in resolved.parents:
            return resolved
        return None
    try:
        clean = _clean_key(text)
    except ValueError:
        return None
    resolved = (root / clean).resolve()
    if resolved == root or root in resolved.parents:
        return resolved
    return None


def _to_relative_key(path_or_key: str, storage_root: Path | None = None) -> str | None:
    text = str(path_or_key or "").strip()
    if not text:
        return None
    candidate = Path(text)
    if candidate.is_absolute():
        root = (storage_root or STORAGE_ROOT).resolve()
        try:
            return candidate.resolve().relative_to(root).as_posix()
        except ValueError:
            return None
    try:
        return _clean_key(text)
    except ValueError:
        return None


def save_bytes(
    key: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    *,
    storage_root: Path | None = None,
) -> str:
    clean = _clean_key(key)
    if storage_mode() == "supabase":
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                _object_url(clean),
                content=data,
                headers=_supabase_headers(content_type=content_type, upsert=True),
            )
        if resp.status_code >= 400:
            raise RuntimeError(f"Supabase Storage upload failed ({resp.status_code}): {resp.text[:200]}")
        return clean

    dest = _local_path(clean, storage_root=storage_root)
    if dest is None:
        raise ValueError(f"Invalid local storage path for key: {key!r}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return clean


def save_cv_image(key: str, image: np.ndarray, *, storage_root: Path | None = None) -> str:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("Could not encode PNG image.")
    return save_bytes(key, encoded.tobytes(), content_type="image/png", storage_root=storage_root)


def read_bytes(path_or_key: str, *, storage_root: Path | None = None) -> bytes | None:
    if not path_or_key:
        return None
    local = _local_path(path_or_key, storage_root=storage_root)
    if local is not None and local.is_file():
        try:
            return local.read_bytes()
        except OSError:
            return None

    if storage_mode() == "supabase":
        rel = _to_relative_key(path_or_key, storage_root=storage_root)
        if not rel:
            return None
        with httpx.Client(timeout=30.0) as client:
            resp = client.get(_object_url(rel), headers=_supabase_headers())
        if resp.status_code == 200:
            return resp.content
    return None


def read_cv_image(path_or_key: str, *, storage_root: Path | None = None) -> np.ndarray | None:
    data = read_bytes(path_or_key, storage_root=storage_root)
    if not data:
        return None
    arr = np.frombuffer(data, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _delete_supabase_prefixes(prefixes: list[str]) -> None:
    if not prefixes:
        return
    base = (SUPABASE_URL or "").strip().rstrip("/")
    bucket = (SUPABASE_STORAGE_BUCKET or "timetable-files").strip()
    with httpx.Client(timeout=30.0) as client:
        client.request(
            "DELETE",
            f"{base}/storage/v1/object/{bucket}",
            json={"prefixes": prefixes},
            headers=_supabase_headers(content_type="application/json"),
        )


def delete_object(path_or_key: str, *, storage_root: Path | None = None) -> None:
    if not path_or_key:
        return
    local = _local_path(path_or_key, storage_root=storage_root)
    if local is not None and local.is_file():
        local.unlink(missing_ok=True)

    if storage_mode() == "supabase":
        rel = _to_relative_key(path_or_key, storage_root=storage_root)
        if rel:
            _delete_supabase_prefixes([rel])


def _list_supabase_keys(prefix: str) -> list[str]:
    base = (SUPABASE_URL or "").strip().rstrip("/")
    bucket = (SUPABASE_STORAGE_BUCKET or "timetable-files").strip()
    found: list[str] = []
    queue = [prefix.strip("/")]
    visited: set[str] = set()
    with httpx.Client(timeout=30.0) as client:
        while queue:
            current = queue.pop(0)
            if current in visited:
                continue
            visited.add(current)
            resp = client.post(
                f"{base}/storage/v1/object/list/{bucket}",
                json={"prefix": current, "limit": 1000},
                headers=_supabase_headers(content_type="application/json"),
            )
            if resp.status_code >= 400:
                break
            items = resp.json() or []
            for entry in items:
                name = str(entry.get("name") or "")
                if not name:
                    continue
                full = f"{current}/{name}" if current else name
                if entry.get("id") is None:
                    queue.append(full)
                else:
                    found.append(full)
    return found


def delete_document_assets(
    document_id: str,
    storage_dir: str | None = None,
    *,
    storage_root: Path | None = None,
) -> None:
    root = (storage_root or STORAGE_ROOT).resolve()
    candidates = [root / document_id]
    if storage_dir:
        local = _local_path(storage_dir, storage_root=root)
        if local is not None:
            candidates.append(local)
    for target in candidates:
        resolved = target.resolve()
        if resolved != root and root in resolved.parents and resolved.exists():
            shutil.rmtree(resolved, ignore_errors=True)

    if storage_mode() == "supabase":
        keys = _list_supabase_keys(document_id)
        _delete_supabase_prefixes(keys)
