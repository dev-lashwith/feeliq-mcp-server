from __future__ import annotations

from typing import Any, Literal

from ..openai_compat import OpenAICompatibleProvider


class LMStudioProvider(OpenAICompatibleProvider):
    """Local provider adapter for LM Studio's OpenAI-compatible HTTP server."""

    provider_type: str = "lmstudio"
    category: Literal["local", "cloud"] = "local"
    default_base_url: str = "http://localhost:1234/v1"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["category"] = "local"
        super().__init__(*args, **kwargs)
        self.category = "local"
