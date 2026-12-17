from __future__ import annotations

from typing import Any

import httpx

from ..core.registry import ProviderRecord
from .base import AIProvider
from .cloud import (
    CustomCloudProvider,
    GeminiProvider,
    GroqProvider,
    OpenAIProvider,
    OpenRouterProvider,
    SarvamProvider,
)
from .local import (
    CustomLocalProvider,
    LMStudioProvider,
    OllamaProvider,
    VLLMProvider,
)


_PROVIDER_CLASSES: dict[str, type[Any]] = {
    "ollama": OllamaProvider,
    "lmstudio": LMStudioProvider,
    "vllm": VLLMProvider,
    "custom_local": CustomLocalProvider,
    "openrouter": OpenRouterProvider,
    "gemini": GeminiProvider,
    "sarvam": SarvamProvider,
    "openai": OpenAIProvider,
    "groq": GroqProvider,
    "custom_cloud": CustomCloudProvider,
}


def build_provider(
    record: ProviderRecord,
    decrypted_key: str = "",
    *,
    transport: httpx.BaseTransport | None = None,
) -> AIProvider:
    """Instantiate the concrete AIProvider adapter for a stored ProviderRecord."""
    ptype = (record.provider_type or "").strip().lower()
    provider_cls = _PROVIDER_CLASSES.get(ptype)
    if provider_cls is None:
        raise ValueError(f"Unsupported AI provider_type: {record.provider_type!r}")

    resolved_key: str | None = decrypted_key if decrypted_key else None
    return provider_cls(
        record,
        api_key=resolved_key,
        transport=transport,
    )
