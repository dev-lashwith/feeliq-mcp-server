from __future__ import annotations

from typing import Literal

from ..openai_compat import OpenAICompatibleProvider


class VLLMProvider(OpenAICompatibleProvider):
    """Local provider adapter for vLLM's OpenAI-compatible HTTP server."""

    provider_type: str = "vllm"
    category: Literal["local", "cloud"] = "local"
    default_base_url: str = "http://localhost:8000/v1"
