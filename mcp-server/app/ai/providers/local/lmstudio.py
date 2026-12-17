from __future__ import annotations

from typing import Literal

from ..openai_compat import OpenAICompatibleProvider


class LMStudioProvider(OpenAICompatibleProvider):
    """Local provider adapter for LM Studio's OpenAI-compatible HTTP server."""

    provider_type: str = "lmstudio"
    category: Literal["local", "cloud"] = "local"
    default_base_url: str = "http://localhost:1234/v1"
