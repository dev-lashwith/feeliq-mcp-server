from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal


TaskType = Literal[
    "text",
    "vision",
    "document",
    "ocr",
    "table_extraction",
    "reasoning",
    "embedding",
    "classification",
]

FailureKind = Literal[
    "unavailable",
    "timeout",
    "rate_limit",
    "invalid_response",
    "context_exceeded",
    "unsupported_vision",
    "privacy_rejected",
    "budget_exceeded",
    "auth_error",
    "unknown",
]


class ProviderError(RuntimeError):
    """Normalized exception raised by AI provider adapters with structured failure metadata."""

    def __init__(
        self,
        message: str,
        *,
        failure_kind: FailureKind = "unknown",
        provider_type: str = "",
        status_code: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.failure_kind: FailureKind = failure_kind
        self.provider_type: str = provider_type
        self.status_code: int | None = status_code
        self.retry_after_seconds: float | None = retry_after_seconds


@dataclass(slots=True)
class ProviderUsage:
    """Token and cost telemetry reported by a provider call."""

    input_tokens: int = 0
    output_tokens: int = 0
    reported_cost_usd: float | None = None


@dataclass(slots=True)
class StandardizedRequest:
    """Provider-agnostic inference request payload."""

    task_type: TaskType
    prompt: str
    system_prompt: str = ""
    images: list[bytes] = field(default_factory=list)
    image_arrays: list[Any] | None = None
    ocr_layout: dict[str, Any] | None = None
    response_format: dict[str, Any] | None = None
    max_tokens: int = 1024
    temperature: float = 0.0
    timeout_seconds: float | None = None
    model_override: str | None = None
    validation_task_type: TaskType | None = None
    required_capabilities: set[str] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class StandardizedResponse:
    """Provider-agnostic inference response payload."""

    text: str
    provider_id: str
    provider_type: str
    requested_model: str
    resolved_model: str
    resolved_upstream_provider: str = ""
    usage: ProviderUsage = field(default_factory=ProviderUsage)
    is_free: bool = False
    latency_ms: int = 0
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelDescriptor:
    """Normalized model metadata discovered from a provider API."""

    model_id: str
    display_name: str = ""
    capabilities: dict[str, bool] = field(default_factory=dict)
    context_length: int | None = None
    pricing: dict[str, Any] = field(default_factory=dict)
    zdr_eligible: bool | None = None


@dataclass(slots=True)
class ConnectionTestResult:
    """Result returned by probing a provider connection and discovering models."""

    ok: bool
    status: str
    message: str = ""
    latency_ms: int = 0
    discovered_models: int = 0
    models: list[ModelDescriptor] | None = None


class AIProvider(ABC):
    """Abstract base protocol implemented by all local and cloud AI provider adapters."""

    provider_type: str = ""
    category: Literal["local", "cloud"] = "local"

    @abstractmethod
    def test_connection(self) -> ConnectionTestResult:
        """Verify provider reachability and credentials without throwing on transport errors."""

    @abstractmethod
    def list_models(self) -> list[ModelDescriptor]:
        """Discover available models and infer normalized capability flags."""

    @abstractmethod
    def get_capabilities(self, model_id: str) -> dict[str, bool]:
        """Return capability flags for the given model identifier."""

    @abstractmethod
    def infer(self, request: StandardizedRequest) -> StandardizedResponse:
        """Execute inference for a standardized request and return a normalized response."""

    def parse_document(
        self,
        file_bytes: bytes,
        *,
        mime_type: str = "application/pdf",
        filename: str = "document.pdf",
    ) -> dict[str, Any]:
        """Optional native document/OCR parsing hook for providers with document endpoints."""
        raise NotImplementedError(
            f"Provider '{self.provider_type}' does not implement native document parsing."
        )
