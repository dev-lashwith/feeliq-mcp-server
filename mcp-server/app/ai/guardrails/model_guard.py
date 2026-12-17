from __future__ import annotations

from typing import Literal

from ...core import config as core_config
from ..core.registry import ModelRecord, ProviderRecord, RegistrySnapshot
from ..providers.base import ProviderError, TaskType


def _default_required_capabilities(task_type: TaskType, model: ModelRecord | None) -> set[str]:
    if task_type in {"vision", "table_extraction"}:
        return {"vision"}
    if task_type == "embedding":
        return {"embeddings"}
    if task_type == "ocr":
        return {"ocr"}
    if model is not None and model.capabilities.get("embeddings") is True and model.capabilities.get("text") is False:
        return {"text"}
    return set()


def _model_has_capability(model: ModelRecord, capability: str) -> bool:
    if capability == "ocr":
        return bool(model.capabilities.get("ocr") or model.capabilities.get("vision"))
    return bool(model.capabilities.get(capability))


class ModelGuard:
    """Enforces master switches, category locks, active flags, allowlists, and capabilities."""

    @staticmethod
    def assert_eligible(
        provider: ProviderRecord,
        model: ModelRecord | None,
        task_type: TaskType,
        snapshot: RegistrySnapshot,
        *,
        category_lock: Literal["any", "local_only", "cloud_only"] = "any",
        required_capabilities: set[str] | None = None,
    ) -> None:
        """Raise ProviderError if the provider/model pair cannot legally serve `task_type`."""
        if provider.category == "local" and not core_config.LOCAL_MODELS:
            raise ProviderError(
                "Local AI models are disabled by LOCAL_MODELS master switch.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )
        if provider.category == "cloud" and not core_config.CLOUD_MODELS:
            raise ProviderError(
                "Cloud AI models are disabled by CLOUD_MODELS master switch.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )

        if category_lock == "local_only" and provider.category != "local":
            raise ProviderError(
                f"Provider '{provider.name}' is cloud but task requires local_only.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )
        if category_lock == "cloud_only" and provider.category != "cloud":
            raise ProviderError(
                f"Provider '{provider.name}' is local but task requires cloud_only.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )

        if not provider.is_active or provider.status == "disabled":
            raise ProviderError(
                f"Provider '{provider.name}' is inactive or disabled.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )

        if model is not None and not model.is_enabled:
            raise ProviderError(
                f"Model '{model.model_id}' is disabled.",
                failure_kind="unavailable",
                provider_type=provider.provider_type,
            )

        effective_model_id = model.model_id if model is not None else provider.selected_model
        for guardrail in snapshot.guardrails.values():
            if not guardrail.is_enabled or guardrail.scope != "ai":
                continue
            allowed_providers = guardrail.config.get("allowed_providers")
            if isinstance(allowed_providers, (list, tuple, set)) and len(allowed_providers) > 0:
                allowed_prov_set = {str(item) for item in allowed_providers if item is not None}
                provider_keys = {provider.id, provider.provider_type, provider.name}
                if not (provider_keys & allowed_prov_set):
                    raise ProviderError(
                        f"Provider '{provider.name}' is not in the allowed_providers guardrail list.",
                        failure_kind="unavailable",
                        provider_type=provider.provider_type,
                    )

            allowed_models = guardrail.config.get("allowed_models")
            if isinstance(allowed_models, (list, tuple, set)) and len(allowed_models) > 0:
                allowed_model_set = {str(item) for item in allowed_models if item is not None}
                model_keys = {effective_model_id}
                if model is not None:
                    model_keys.add(model.id)
                if not (model_keys & allowed_model_set):
                    raise ProviderError(
                        f"Model '{effective_model_id}' is not in the allowed_models guardrail list.",
                        failure_kind="unavailable",
                        provider_type=provider.provider_type,
                    )

        caps_needed = (
            set(required_capabilities)
            if required_capabilities is not None
            else _default_required_capabilities(task_type, model)
        )
        if model is not None and caps_needed:
            for cap in sorted(caps_needed):
                if not _model_has_capability(model, cap):
                    failure_kind = "unsupported_vision" if cap == "vision" else "unavailable"
                    raise ProviderError(
                        f"Model '{model.model_id}' lacks required capability '{cap}'.",
                        failure_kind=failure_kind,
                        provider_type=provider.provider_type,
                    )
