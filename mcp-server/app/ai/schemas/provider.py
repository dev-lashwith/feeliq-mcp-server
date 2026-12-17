from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


ProviderType = Literal[
    "ollama",
    "lmstudio",
    "vllm",
    "custom_local",
    "openrouter",
    "gemini",
    "sarvam",
    "openai",
    "groq",
    "custom_cloud",
]
ProviderCategory = Literal["local", "cloud"]
ProviderStatus = Literal["untested", "connected", "error", "disabled"]


class ProviderCreate(BaseModel):
    """Payload for creating a new AI provider configuration."""

    name: str = Field(min_length=1, max_length=100)
    provider_type: ProviderType
    category: ProviderCategory
    base_url: str = Field(default="", max_length=500)
    api_key: str | None = Field(default=None, max_length=2000)
    selected_model: str = Field(default="", max_length=255)
    extra_headers_json: dict[str, str] = Field(default_factory=dict)
    settings_json: dict[str, Any] = Field(default_factory=dict)
    zdr_attested: bool = False
    no_training_attested: bool = False
    privacy_notes: str = Field(default="", max_length=1000)
    is_active: bool = True
    is_default: bool = False
    priority: int = Field(default=100, ge=0, le=10000)


class ProviderUpdate(BaseModel):
    """Partial update payload for an existing AI provider."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=2000)
    clear_api_key: bool = False
    selected_model: str | None = Field(default=None, max_length=255)
    extra_headers_json: dict[str, str] | None = None
    settings_json: dict[str, Any] | None = None
    zdr_attested: bool | None = None
    no_training_attested: bool | None = None
    privacy_notes: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None
    is_default: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=10000)


class ProviderProbeRequest(BaseModel):
    """Pre-save connection test and model discovery payload for the onboarding wizard."""

    provider_type: ProviderType
    category: ProviderCategory
    base_url: str = Field(default="", max_length=500)
    api_key: str | None = Field(default=None, max_length=2000)
    provider_id: str | None = None
    selected_model: str = Field(default="", max_length=255)
    extra_headers_json: dict[str, str] = Field(default_factory=dict)
    settings_json: dict[str, Any] = Field(default_factory=dict)


class ProviderSummary(BaseModel):
    """Public provider representation; never contains raw or encrypted secrets."""

    id: str
    name: str
    provider_type: ProviderType
    category: ProviderCategory
    base_url: str = ""
    has_api_key: bool = False
    key_hint: str = ""
    selected_model: str = ""
    extra_headers_json: dict[str, str] = Field(default_factory=dict)
    settings_json: dict[str, Any] = Field(default_factory=dict)
    zdr_attested: bool = False
    no_training_attested: bool = False
    privacy_notes: str = ""
    attested_by: str | None = None
    attested_at: str | None = None
    is_active: bool = True
    is_default: bool = False
    priority: int = 100
    status: ProviderStatus = "untested"
    last_error: str | None = None
    last_tested_at: str | None = None
    created_by: str = "system"
    updated_by: str = "system"
    created_at: str | None = None
    updated_at: str | None = None


class ConnectionTestResult(BaseModel):
    """Result returned when probing or testing an AI provider connection."""

    ok: bool
    status: str
    message: str = ""
    latency_ms: int = 0
    discovered_models: int = 0
    models: list[dict[str, Any]] = Field(default_factory=list)
