from __future__ import annotations

from typing import Any, Literal

import httpx

from ..base import ModelDescriptor, StandardizedRequest, StandardizedResponse
from ..openai_compat import OpenAICompatibleProvider


# Approximate reference pricing (USD per 1M tokens) for common OpenAI models
_OPENAI_REFERENCE_PRICING: tuple[tuple[str, float, float], ...] = (
    ("gpt-4o-mini", 0.15, 0.60),
    ("gpt-4o", 2.50, 10.00),
    ("gpt-4.1-nano", 0.10, 0.40),
    ("gpt-4.1-mini", 0.40, 1.60),
    ("gpt-4.1", 2.00, 8.00),
    ("o4-mini", 1.10, 4.40),
    ("o3-mini", 1.10, 4.40),
    ("o3", 2.00, 8.00),
    ("o1", 15.00, 60.00),
    ("text-embedding-3-small", 0.02, 0.0),
    ("text-embedding-3-large", 0.13, 0.0),
)


def _lookup_openai_pricing(model_id: str) -> dict[str, Any]:
    lowered = (model_id or "").strip().lower()
    for prefix, prompt_per_1m, completion_per_1m in _OPENAI_REFERENCE_PRICING:
        if lowered == prefix or lowered.startswith(f"{prefix}-"):
            return {
                "prompt_per_1m": prompt_per_1m,
                "completion_per_1m": completion_per_1m,
                "is_free": False,
            }
    return {"is_free": False}


class OpenAIProvider(OpenAICompatibleProvider):
    """Cloud provider adapter for OpenAI's `/v1/models`, `/v1/chat/completions`, and `/v1/embeddings`."""

    provider_type: str = "openai"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = "https://api.openai.com/v1"

    def __init__(
        self,
        provider_record: Any | None = None,
        *,
        provider_id: str = "",
        provider_type: str = "",
        category: Literal["local", "cloud"] | None = None,
        base_url: str = "",
        api_key: str | None = None,
        selected_model: str = "",
        extra_headers: dict[str, str] | None = None,
        settings: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        max_tokens_field: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(
            provider_record,
            provider_id=provider_id,
            provider_type=provider_type or self.provider_type,
            category="cloud",
            base_url=base_url,
            api_key=api_key,
            selected_model=selected_model,
            extra_headers=extra_headers,
            settings=settings,
            timeout_seconds=timeout_seconds,
            max_tokens_field=max_tokens_field,
            transport=transport,
        )
        self.category = "cloud"

    def list_models(self) -> list[ModelDescriptor]:
        descriptors = super().list_models()
        for desc in descriptors:
            if not desc.pricing:
                desc.pricing = _lookup_openai_pricing(desc.model_id)
            else:
                desc.pricing["is_free"] = False
        return descriptors

    def infer(self, request: StandardizedRequest) -> StandardizedResponse:
        response = super().infer(request)
        response.is_free = False
        return response
