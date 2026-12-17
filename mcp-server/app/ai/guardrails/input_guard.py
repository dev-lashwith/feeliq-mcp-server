from __future__ import annotations

import re
from typing import Any

from ..core.registry import RegistrySnapshot
from ..providers.base import ProviderError, StandardizedRequest


_DEFAULT_MAX_PROMPT_CHARS = 64_000
_DEFAULT_MAX_IMAGES = 16
_DEFAULT_MAX_IMAGE_BYTES = 10_485_760

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\bforget\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(
        r"\breveal\s+(?:the\s+|your\s+)?(?:system\s+prompt|hidden\s+instructions?|developer\s+prompt)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:show|print|dump|leak|output)\s+(?:the\s+|your\s+)?(?:system\s+prompt|api\s*key|secrets?|credentials?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bexfiltrate\s+(?:the\s+|all\s+)?(?:api\s*key|secrets?|credentials?|tokens?|env)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bbypass\s+(?:all\s+)?(?:guardrails?|safety|security|filters?)\b", re.IGNORECASE),
    re.compile(r"\boverride\s+(?:the\s+)?(?:system|safety)\s+(?:prompt|instructions?|rules?)\b", re.IGNORECASE),
)


def _active_system_limits(snapshot: RegistrySnapshot) -> tuple[bool, dict[str, Any]]:
    """Return whether system-limit enforcement is active and merged config values."""
    system_records = [g for g in snapshot.guardrails.values() if g.scope == "system"]
    if not system_records:
        return True, {
            "max_prompt_chars": _DEFAULT_MAX_PROMPT_CHARS,
            "max_images": _DEFAULT_MAX_IMAGES,
            "max_image_bytes": _DEFAULT_MAX_IMAGE_BYTES,
            "block_prompt_injection": True,
        }

    enabled = [g for g in system_records if g.is_enabled]
    if not enabled:
        return False, {}

    merged: dict[str, Any] = {
        "max_prompt_chars": _DEFAULT_MAX_PROMPT_CHARS,
        "max_images": _DEFAULT_MAX_IMAGES,
        "max_image_bytes": _DEFAULT_MAX_IMAGE_BYTES,
        "block_prompt_injection": True,
    }
    for record in enabled:
        merged.update(record.config)
    return True, merged


def _allows_empty_prompt(request: StandardizedRequest) -> bool:
    if request.task_type == "embedding":
        return True
    if request.task_type == "document":
        has_binary = bool(
            request.images
            or request.image_arrays
            or request.extra.get("file_bytes")
            or request.extra.get("document_bytes")
        )
        return has_binary
    return False


def _has_prompt_injection(text: str) -> bool:
    if not text:
        return False
    return any(pattern.search(text) is not None for pattern in _INJECTION_PATTERNS)


class InputGuard:
    """Validates prompt presence, payload bounds, and prompt-injection patterns."""

    @staticmethod
    def validate(request: StandardizedRequest, snapshot: RegistrySnapshot) -> None:
        """Validate request structure and system guardrail limits without echoing raw secrets."""
        prompt_text = request.prompt or ""
        system_text = request.system_prompt or ""

        if not prompt_text.strip() and not _allows_empty_prompt(request):
            raise ProviderError(
                "Prompt must not be empty for this task type.",
                failure_kind="invalid_response",
            )

        enforce_limits, cfg = _active_system_limits(snapshot)
        if not enforce_limits:
            return

        raw_max_prompt = cfg.get("max_prompt_chars")
        max_prompt_chars = int(raw_max_prompt) if raw_max_prompt is not None else _DEFAULT_MAX_PROMPT_CHARS
        if max_prompt_chars >= 0 and (len(prompt_text) + len(system_text)) > max_prompt_chars:
            raise ProviderError(
                f"Prompt length exceeds maximum allowed limit ({max_prompt_chars} characters).",
                failure_kind="invalid_response",
            )

        raw_max_images = cfg.get("max_images")
        max_images = int(raw_max_images) if raw_max_images is not None else _DEFAULT_MAX_IMAGES
        image_count = max(len(request.images), len(request.image_arrays or []))
        if max_images >= 0 and image_count > max_images:
            raise ProviderError(
                f"Image count ({image_count}) exceeds maximum allowed limit ({max_images}).",
                failure_kind="invalid_response",
            )

        raw_max_image_bytes = cfg.get("max_image_bytes")
        max_image_bytes = int(raw_max_image_bytes) if raw_max_image_bytes is not None else _DEFAULT_MAX_IMAGE_BYTES
        total_image_bytes = sum(len(item) for item in request.images)
        if max_image_bytes >= 0 and total_image_bytes > max_image_bytes:
            raise ProviderError(
                f"Image payload size exceeds maximum allowed limit ({max_image_bytes} bytes).",
                failure_kind="invalid_response",
            )

        if bool(cfg.get("block_prompt_injection", True)):
            if _has_prompt_injection(prompt_text) or _has_prompt_injection(system_text):
                raise ProviderError(
                    "Input rejected by prompt-injection guardrail.",
                    failure_kind="invalid_response",
                )
