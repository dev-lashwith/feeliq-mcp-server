from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


RoutingMode = Literal["auto", "local_only", "cloud_only", "local_first", "cloud_first"]
TaskTypeLiteral = Literal[
    "text",
    "vision",
    "document",
    "ocr",
    "table_extraction",
    "reasoning",
    "embedding",
    "classification",
]
PreferredCategory = Literal["auto", "local", "cloud", "local_only", "cloud_only"]
PiiMode = Literal["none", "redact_sensitive", "block_external"]
GuardrailScope = Literal["system", "ai", "output"]


class AISettingsPayload(BaseModel):
    """Global AI routing, privacy, and spending cap configuration."""

    config_version: int | None = None
    default_routing_mode: RoutingMode = "auto"
    default_timeout_seconds: int = Field(default=120, ge=5, le=600)
    monthly_budget_usd: float | None = Field(default=None, ge=0.0)
    daily_budget_usd: float | None = Field(default=None, ge=0.0)
    require_zdr_for_cloud: bool = True
    deny_training_providers: bool = True
    enable_pii_protection: bool = True
    updated_by: str | None = None
    updated_at: str | None = None


class RoutingProfilePayload(BaseModel):
    """Per-task routing policy and privacy configuration."""

    task_type: TaskTypeLiteral
    preferred_category: PreferredCategory = "auto"
    preferred_provider_id: str | None = None
    preferred_model_id: str | None = None
    allow_paid_fallback: bool = False
    max_retries: int = Field(default=2, ge=0, le=10)
    pii_mode: PiiMode = "redact_sensitive"
    require_output_validation: bool = False
    is_active: bool = True
    updated_by: str | None = None
    updated_at: str | None = None


class GuardrailPayload(BaseModel):
    """Named guardrail rule payload across system, ai, or output scopes."""

    policy_key: str = Field(min_length=1, max_length=100)
    scope: GuardrailScope
    config_json: dict[str, Any] = Field(default_factory=dict)
    is_enabled: bool = True
    updated_by: str | None = None
    updated_at: str | None = None


class ConfigVersionSummary(BaseModel):
    """Snapshot metadata for configuration history and rollback."""

    version_number: int
    summary: str = ""
    created_by: str = "system"
    created_at: str | None = None
    snapshot_json: dict[str, Any] | None = None


class AIAnalyticsResponse(BaseModel):
    """Aggregated AI usage, cost, latency, and failure telemetry response."""

    window: str = "24h"
    total_requests: int = 0
    local_requests: int = 0
    cloud_requests: int = 0
    free_requests: int = 0
    paid_requests: int = 0
    failed_requests: int = 0
    failure_rate: float = 0.0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    reported_cost_usd: float = 0.0
    total_cost_usd: float = 0.0
    avg_latency_ms: float = 0.0
    by_model: list[dict[str, Any]] = Field(default_factory=list)
    recent_failures: list[dict[str, Any]] = Field(default_factory=list)
