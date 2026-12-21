from __future__ import annotations

from typing import Any, Literal

import httpx

from ..openai_compat import OpenAICompatibleProvider


class CustomCloudProvider(OpenAICompatibleProvider):
    """Cloud provider adapter for a user-configured OpenAI-compatible remote endpoint."""

    provider_type: str = "custom_cloud"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = ""

    def __init__(
        self,
        provider_record: Any | None = None,
        *,
        provider_id: str = "",
        provider_type: str = "",
        category: Literal["local", "cloud"] | None = None,
        base_url: str = "",
        api_key: str | None = None,
        bearer_token: str | None = None,
        selected_model: str = "",
        extra_headers: dict[str, str] | None = None,
        settings: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        max_tokens_field: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        resolved_key = api_key if api_key is not None else bearer_token
        super().__init__(
            provider_record,
            provider_id=provider_id,
            provider_type=provider_type or self.provider_type,
            category="cloud",
            base_url=base_url,
            api_key=resolved_key,
            selected_model=selected_model,
            extra_headers=extra_headers,
            settings=settings,
            timeout_seconds=timeout_seconds,
            max_tokens_field=max_tokens_field,
            transport=transport,
        )
        self.category = "cloud"
