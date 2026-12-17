from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ModelCapabilities(BaseModel):
    """Normalized capability flags for a provider model."""

    text: bool = True
    vision: bool = False
    pdf: bool = False
    json_output: bool = False
    function_calling: bool = False
    embeddings: bool = False
    reasoning: bool = False
    ocr: bool = False


class ModelSummary(BaseModel):
    """Catalogue entry for a model discovered from an AI provider."""

    id: str
    provider_id: str
    model_id: str
    display_name: str = ""
    capabilities_json: ModelCapabilities = Field(default_factory=ModelCapabilities)
    context_length: int | None = None
    pricing_json: dict[str, Any] = Field(default_factory=dict)
    zdr_eligible: bool | None = None
    privacy_checked_at: str | None = None
    is_enabled: bool = True
    created_by: str = "system"
    updated_by: str = "system"


class ModelToggleUpdate(BaseModel):
    """Enable/disable update for a synced model record."""

    is_enabled: bool
