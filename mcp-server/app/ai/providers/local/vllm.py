from __future__ import annotations

from typing import Any, Literal

from ..openai_compat import OpenAICompatibleProvider


class VLLMProvider(OpenAICompatibleProvider):
    """Local provider adapter for vLLM's OpenAI-compatible HTTP server."""

    provider_type: str = "vllm"
    category: Literal["local", "cloud"] = "local"
    default_base_url: str = "http://localhost:8000/v1"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["category"] = "local"
        super().__init__(*args, **kwargs)
        self.category = "local"
