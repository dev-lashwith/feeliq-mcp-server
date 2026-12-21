from __future__ import annotations

from ..providers.base import StandardizedRequest
from .registry import ModelRecord


class CapabilityManager:
    """Computes required and preferred model capabilities for a StandardizedRequest."""

    @staticmethod
    def required_capabilities(request: StandardizedRequest) -> set[str]:
        """Return the full set of required/preferred capabilities for `request`."""
        caps: set[str] = set(request.required_capabilities or ())
        if (
            request.task_type in {"vision", "table_extraction"}
            or bool(request.images)
            or bool(request.image_arrays)
        ):
            caps.add("vision")
        if request.response_format is not None or request.task_type in {"table_extraction", "document"}:
            caps.add("json_output")
        if request.task_type == "embedding":
            caps.add("embeddings")
        if request.task_type == "ocr":
            caps.add("ocr")
        if request.task_type == "reasoning":
            caps.add("reasoning")
        if request.task_type in {"text", "classification", "document"}:
            caps.add("text")
        return caps

    @staticmethod
    def hard_capabilities(
        request: StandardizedRequest,
        model: ModelRecord | None = None,
    ) -> set[str]:
        """Return strict capability gates that cannot be satisfied by prompt/adapter fallback."""
        hard: set[str] = set(request.required_capabilities or ())
        if (
            request.task_type in {"vision", "table_extraction"}
            or bool(request.images)
            or bool(request.image_arrays)
        ):
            hard.add("vision")
        if request.task_type == "embedding":
            hard.add("embeddings")
        if request.task_type == "ocr":
            hard.add("ocr")
        if (
            request.task_type != "embedding"
            and model is not None
            and model.capabilities.get("embeddings") is True
            and model.capabilities.get("text") is False
        ):
            hard.add("text")
        return hard

    @staticmethod
    def model_supports_capabilities(model: ModelRecord | None, required: set[str]) -> bool:
        """Return True if `model` supports every capability in `required` (or `model` is None)."""
        if model is None or not required:
            return True
        for cap in required:
            if cap == "ocr":
                if not (model.capabilities.get("ocr") or model.capabilities.get("vision")):
                    return False
            elif not model.capabilities.get(cap):
                return False
        return True

    @staticmethod
    def capability_match_score(model: ModelRecord | None, required: set[str]) -> float:
        """Return a [0.0, 1.0] capability satisfaction ratio for ranking route candidates."""
        if model is None or not required:
            return 0.5
        matched = 0
        for cap in required:
            if cap == "ocr":
                if model.capabilities.get("ocr") or model.capabilities.get("vision"):
                    matched += 1
            elif model.capabilities.get(cap):
                matched += 1
        return matched / len(required)
