from __future__ import annotations

import json
import re
from typing import Any

from ..providers.base import StandardizedResponse, TaskType


_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_FENCED_BLOCK_RE = re.compile(r"^```(?:json)?\s*([\s\S]*?)\s*```$", re.IGNORECASE)
_GARBLED_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _strip_think_and_fences(text: str) -> str:
    cleaned = _THINK_TAG_RE.sub("", text or "").strip()
    match = _FENCED_BLOCK_RE.match(cleaned)
    if match:
        return match.group(1).strip()
    return cleaned


def _looks_garbled(text: str) -> bool:
    if "\ufffd\ufffd\ufffd" in text or "\x00" in text:
        return True
    bad_count = text.count("\ufffd") + len(_GARBLED_CTRL_RE.findall(text))
    return len(text) > 0 and (bad_count / len(text)) > 0.2


def _parse_json_payload(cleaned: str) -> tuple[Any | None, str]:
    try:
        return json.loads(cleaned), ""
    except ValueError as exc:
        return None, f"Invalid JSON output: {exc}"


def _extract_entry_ids(entries: list[Any]) -> set[int]:
    ids: set[int] = set()
    for item in entries:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, bool) or raw_id is None:
            continue
        try:
            ids.add(int(raw_id))
        except (TypeError, ValueError):
            continue
    return ids


def _validate_table_extraction(
    parsed: Any,
    expected_ids: set[int] | None,
) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Table extraction output must be a JSON object."

    for key in ("texts", "cells", "items"):
        if key in parsed:
            entries = parsed[key]
            if not isinstance(entries, list):
                return False, f"Table extraction '{key}' field must be a list."
            if len(entries) == 0 and (expected_ids is None or len(expected_ids) > 0):
                return False, f"Table extraction '{key}' list is empty."
            if expected_ids:
                found_ids = _extract_entry_ids(entries)
                if found_ids and not (found_ids & expected_ids):
                    return False, "Table extraction response did not cover any expected cell IDs."
                if key in {"texts", "items"} and not found_ids:
                    return False, "Table extraction response entries are missing expected cell IDs."
            return True, ""

    single_text = parsed.get("text")
    if isinstance(single_text, str) and single_text.strip():
        return True, ""

    return False, "Table extraction JSON missing 'cells', 'items', 'texts', or non-empty 'text'."


def _validate_document(parsed: Any) -> tuple[bool, str]:
    if not isinstance(parsed, dict):
        return False, "Document output must be a JSON object."

    faculty = parsed.get("faculty")
    if not isinstance(faculty, list):
        return False, "Document JSON must contain a 'faculty' list."

    for key in ("subjects", "relationships", "page_details"):
        if key in parsed and not isinstance(parsed[key], list):
            return False, f"Document JSON field '{key}' must be a list when present."

    return True, ""


class OutputGuard:
    """Validates model outputs per task type after stripping reasoning tags and code fences."""

    @staticmethod
    def validate(
        response: StandardizedResponse,
        task_type: TaskType,
        *,
        expected_ids: set[int] | None = None,
        require_validation: bool = True,
        expect_json: bool = False,
    ) -> tuple[bool, str]:
        """Validate response text structure and return `(is_valid, reason)`."""
        cleaned = _strip_think_and_fences(response.text)
        if not cleaned:
            return False, "Model response is empty."
        if _looks_garbled(cleaned):
            return False, "Model response appears garbled or corrupted."

        needs_json = (
            expect_json
            or bool(response.raw_metadata.get("response_format"))
            or bool(response.raw_metadata.get("structured"))
        )

        if not require_validation:
            if needs_json:
                parsed, err = _parse_json_payload(cleaned)
                if parsed is None:
                    return False, err
            return True, ""

        if task_type == "table_extraction":
            parsed, err = _parse_json_payload(cleaned)
            if parsed is None:
                return False, err
            return _validate_table_extraction(parsed, expected_ids)

        if task_type == "document":
            parsed, err = _parse_json_payload(cleaned)
            if parsed is None:
                return False, err
            return _validate_document(parsed)

        if needs_json:
            parsed, err = _parse_json_payload(cleaned)
            if parsed is None:
                return False, err

        return True, ""
