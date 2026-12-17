from __future__ import annotations

import time
from typing import Any, Literal

import httpx

from ....core import config as core_config
from ..base import (
    ModelDescriptor,
    ProviderError,
    ProviderUsage,
    StandardizedRequest,
    StandardizedResponse,
)
from ..openai_compat import OpenAICompatibleProvider, infer_model_capabilities


_PRIVACY_ERROR_TOKENS = (
    "no matching endpoints",
    "no endpoints found",
    "data policy",
    "zero data retention",
    "zdr",
)


def _parse_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def _extract_endpoints(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("endpoints"), list):
            return [ep for ep in data["endpoints"] if isinstance(ep, dict)]
        if isinstance(data, list):
            return [ep for ep in data if isinstance(ep, dict)]
        if isinstance(payload.get("endpoints"), list):
            return [ep for ep in payload["endpoints"] if isinstance(ep, dict)]
    return []


class OpenRouterProvider(OpenAICompatibleProvider):
    """Cloud provider adapter for OpenRouter with ZDR routing, pricing discovery, and free/auto telemetry."""

    provider_type: str = "openrouter"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = "https://openrouter.ai/api/v1"

    def __init__(
        self,
        provider_record: Any | None = None,
        *,
        provider_id: str = "",
        provider_type: str = "",
        category: Literal["local", "cloud"] | None = None,
        base_url: str = "",
        api_key: str | None = None,
        selected_model: str = "",
        extra_headers: dict[str, str] | None = None,
        settings: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
        max_tokens_field: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        rec_base = str(getattr(provider_record, "base_url", "")) if provider_record is not None else ""
        resolved_base = base_url or rec_base or core_config.OPENROUTER_BASE_URL or self.default_base_url
        default_headers = {
            "HTTP-Referer": core_config.OPENROUTER_SITE_URL,
            "X-Title": core_config.OPENROUTER_APP_NAME,
        }
        rec_headers = (
            dict(getattr(provider_record, "extra_headers_json", {}) or {})
            if provider_record is not None
            else {}
        )
        merged_headers = {**default_headers, **rec_headers, **(extra_headers or {})}

        super().__init__(
            provider_record,
            provider_id=provider_id,
            provider_type=provider_type or self.provider_type,
            category="cloud",
            base_url=resolved_base,
            api_key=api_key,
            selected_model=selected_model,
            extra_headers=merged_headers,
            settings=settings,
            timeout_seconds=timeout_seconds,
            max_tokens_field=max_tokens_field,
            transport=transport,
        )
        self.category = "cloud"

    @classmethod
    def map_http_error(
        cls,
        response: httpx.Response,
        *,
        provider_type: str,
        model: str = "",
    ) -> ProviderError:
        detail = cls.extract_error_message(response)
        lowered = detail.lower()
        if response.status_code in {401, 403}:
            return super().map_http_error(response, provider_type=provider_type, model=model)
        if response.status_code == 402:
            model_note = f" (model={model})" if model else ""
            return ProviderError(
                f"{provider_type} HTTP 402{model_note}: {detail or 'Insufficient credits'}",
                failure_kind="budget_exceeded",
                provider_type=provider_type,
                status_code=402,
            )
        if any(token in lowered for token in _PRIVACY_ERROR_TOKENS):
            model_note = f" (model={model})" if model else ""
            return ProviderError(
                f"{provider_type} HTTP {response.status_code}{model_note}: {detail}",
                failure_kind="privacy_rejected",
                provider_type=provider_type,
                status_code=response.status_code,
            )
        return super().map_http_error(response, provider_type=provider_type, model=model)

    def list_models(self) -> list[ModelDescriptor]:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        try:
            with self._build_client() as client:
                response = client.get(f"{self.base_url}/models", headers=self._headers())
        except Exception as exc:
            raise self.map_transport_exception(
                exc,
                provider_type=self.provider_type,
                base_url=self.base_url,
                timeout_seconds=self.timeout_seconds,
            ) from exc

        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type)

        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned invalid JSON from /models.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        raw_models = data.get("data") if isinstance(data, dict) else data
        if not isinstance(raw_models, list):
            raise ProviderError(
                f"{self.provider_type} /models payload did not contain a model list.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        descriptors: list[ModelDescriptor] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if not model_id:
                continue
            display_name = str(item.get("name") or model_id).strip()
            caps = infer_model_capabilities(model_id, item)

            raw_params = item.get("supported_parameters")
            if isinstance(raw_params, list):
                params = {str(p).strip().lower() for p in raw_params if p is not None}
                if params:
                    caps["json_output"] = ("structured_outputs" in params) or ("response_format" in params)
                    caps["function_calling"] = caps["function_calling"] or ("tools" in params)
                    caps["reasoning"] = caps["reasoning"] or (
                        "reasoning" in params or "include_reasoning" in params
                    )

            self._capabilities_cache[model_id] = caps

            raw_pricing = item.get("pricing")
            pricing_raw = raw_pricing if isinstance(raw_pricing, dict) else {}
            prompt_tok = _parse_float(pricing_raw.get("prompt"))
            completion_tok = _parse_float(pricing_raw.get("completion"))
            request_fee = _parse_float(pricing_raw.get("request"))
            image_fee = _parse_float(pricing_raw.get("image"))

            prompt_per_1m = (
                round(prompt_tok * 1_000_000.0, 6)
                if prompt_tok is not None and prompt_tok >= 0.0
                else None
            )
            completion_per_1m = (
                round(completion_tok * 1_000_000.0, 6)
                if completion_tok is not None and completion_tok >= 0.0
                else None
            )
            is_free = (
                model_id == "openrouter/free"
                or model_id.endswith(":free")
                or (
                    prompt_tok is not None
                    and completion_tok is not None
                    and prompt_tok == 0.0
                    and completion_tok == 0.0
                    and (request_fee is None or request_fee <= 0.0)
                    and (image_fee is None or image_fee <= 0.0)
                )
            )
            pricing: dict[str, Any] = {
                "prompt_per_1m": prompt_per_1m,
                "completion_per_1m": completion_per_1m,
                "is_free": is_free,
            }

            context_len = item.get("context_length")
            zdr_eligible: bool | None = None
            if isinstance(item.get("zdr_eligible"), bool):
                zdr_eligible = item["zdr_eligible"]
            elif isinstance(item.get("zdr"), bool):
                zdr_eligible = item["zdr"]

            descriptors.append(
                ModelDescriptor(
                    model_id=model_id,
                    display_name=display_name,
                    capabilities=caps,
                    context_length=int(context_len) if isinstance(context_len, (int, float)) else None,
                    pricing=pricing,
                    zdr_eligible=zdr_eligible,
                )
            )
        return descriptors

    def check_model_zdr(self, model_id: str) -> bool | None:
        """Query OpenRouter `/models/{author}/{slug}/endpoints` to check endpoint ZDR eligibility."""
        cleaned = (model_id or "").strip()
        if not self.base_url or "/" not in cleaned:
            return None
        author, slug = cleaned.split("/", 1)
        candidates = [f"{author}/{slug}"]
        if ":" in slug:
            candidates.append(f"{author}/{slug.split(':', 1)[0]}")

        endpoints: list[dict[str, Any]] = []
        try:
            with self._build_client() as client:
                for path_slug in candidates:
                    resp = client.get(
                        f"{self.base_url}/models/{path_slug}/endpoints",
                        headers=self._headers(),
                    )
                    if resp.status_code == 200:
                        endpoints = _extract_endpoints(resp.json())
                        break
                    if resp.status_code != 404:
                        return None
        except Exception:
            return None

        if not endpoints:
            return None

        saw_explicit_non_zdr = False
        for ep in endpoints:
            zdr_flag = ep.get("zdr")
            supports_zdr = ep.get("supports_zdr")
            retention = ep.get("data_retention")
            if zdr_flag is True or supports_zdr is True:
                return True
            if zdr_flag is None and (
                retention is False
                or (isinstance(retention, str) and retention.strip().lower() in {"false", "none", "deny", "zero"})
            ):
                return True
            if zdr_flag is False or retention is True or (
                isinstance(retention, str) and retention.strip().lower() in {"true", "retain", "allow"}
            ):
                saw_explicit_non_zdr = True

        return False if saw_explicit_non_zdr else None

    def _build_provider_routing(self, request: StandardizedRequest) -> dict[str, Any]:
        extra = request.extra or {}
        if "zdr_required" in extra:
            zdr_required = bool(extra["zdr_required"])
        elif "zdr" in extra:
            zdr_required = bool(extra["zdr"])
        else:
            zdr_required = bool(self.settings.get("zdr_required", True))

        provider_cfg: dict[str, Any] = (
            dict(extra["provider"]) if isinstance(extra.get("provider"), dict) else {}
        )
        if zdr_required:
            provider_cfg["data_collection"] = "deny"
            provider_cfg["zdr"] = True
        else:
            dc = extra.get("data_collection") or self.settings.get("data_collection")
            if dc:
                provider_cfg.setdefault("data_collection", str(dc))

        max_price = extra.get("max_price")
        if max_price is None:
            max_price = extra.get("max_paid_cost_per_request")
        if max_price is None:
            max_price = self.settings.get("max_price")
        if max_price is None:
            max_price = self.settings.get("max_paid_cost_per_request")
        if max_price is not None:
            if isinstance(max_price, dict):
                provider_cfg["max_price"] = dict(max_price)
            else:
                parsed = _parse_float(max_price)
                if parsed is not None:
                    provider_cfg["max_price"] = parsed

        return provider_cfg

    def infer(self, request: StandardizedRequest) -> StandardizedResponse:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        model = (request.model_override or self.selected_model or "").strip()
        if not model:
            raise ProviderError(
                f"No model selected for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )

        started = time.perf_counter()
        if request.task_type == "embedding":
            return self._infer_embedding(request, model, started)

        messages = self.build_chat_messages(request)
        payload: dict[str, Any] = {
            "model": model,
            "temperature": request.temperature,
            self.max_tokens_field: request.max_tokens,
            "messages": messages,
        }
        if request.response_format is not None:
            payload["response_format"] = request.response_format

        provider_cfg = self._build_provider_routing(request)
        if provider_cfg:
            payload["provider"] = provider_cfg

        if request.task_type != "reasoning" and "reasoning" not in request.extra:
            payload["reasoning"] = {"enabled": False}

        skip_extra_keys = {
            "zdr_required",
            "zdr",
            "data_collection",
            "max_price",
            "max_paid_cost_per_request",
            "provider",
        }
        if request.extra:
            for key, value in request.extra.items():
                if key not in skip_extra_keys and key not in payload:
                    payload[key] = value

        response = self._post_json(
            "/chat/completions",
            payload,
            timeout_seconds=request.timeout_seconds,
            model=model,
        )

        # Fallback when an upstream model rejects `response_format` or `reasoning`
        # (skipping fallback if this is a privacy/ZDR rejection).
        for _ in range(2):
            if response.status_code not in {400, 422}:
                break
            err_lower = response.text.lower()
            if any(token in err_lower for token in _PRIVACY_ERROR_TOKENS):
                break
            drop_keys: set[str] = set()
            if "reasoning" in payload and "reasoning" in err_lower:
                drop_keys.add("reasoning")
            if "response_format" in payload and (
                "response_format" in err_lower
                or "json_schema" in err_lower
                or "structured" in err_lower
            ):
                drop_keys.add("response_format")
            if not drop_keys:
                break
            payload = {k: v for k, v in payload.items() if k not in drop_keys}
            response = self._post_json(
                "/chat/completions",
                payload,
                timeout_seconds=request.timeout_seconds,
                model=model,
            )

        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type, model=model)

        result = self._parse_json_response(response)
        choice, text, finish_reason = self._extract_choice_text(result)

        if not text and finish_reason == "length":
            boosted_tokens = max(2048, int(request.max_tokens) * 4)
            retry_payload = {k: v for k, v in payload.items() if k != "reasoning"}
            retry_payload[self.max_tokens_field] = boosted_tokens
            retry_resp = self._post_json(
                "/chat/completions",
                retry_payload,
                timeout_seconds=request.timeout_seconds,
                model=model,
            )
            if retry_resp.status_code >= 400:
                raise self.map_http_error(retry_resp, provider_type=self.provider_type, model=model)
            retry_result = self._parse_json_response(retry_resp)
            retry_choice, retry_text, retry_finish = self._extract_choice_text(retry_result)
            if retry_text:
                result = retry_result
                choice = retry_choice
                text = retry_text
                finish_reason = retry_finish

        if not text:
            hint = f" (finish_reason={finish_reason})" if finish_reason else ""
            raise ProviderError(
                f"{self.provider_type} returned an empty response{hint}.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        raw_usage = result.get("usage")
        usage_raw = raw_usage if isinstance(raw_usage, dict) else {}
        input_tokens = int(usage_raw.get("prompt_tokens") or 0)
        output_tokens = int(usage_raw.get("completion_tokens") or 0)
        reported_cost = _parse_float(usage_raw.get("cost"))
        resolved_model = str(result.get("model") or model)
        resolved_upstream = str(result.get("provider") or "")

        is_free = (
            reported_cost == 0.0
            or (
                reported_cost is None
                and (
                    model == "openrouter/free"
                    or model.endswith(":free")
                    or resolved_model == "openrouter/free"
                    or resolved_model.endswith(":free")
                )
            )
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        return StandardizedResponse(
            text=text,
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=resolved_model,
            resolved_upstream_provider=resolved_upstream,
            usage=ProviderUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reported_cost_usd=reported_cost,
            ),
            is_free=is_free,
            latency_ms=latency_ms,
            raw_metadata={
                "finish_reason": choice.get("finish_reason"),
                "id": result.get("id"),
            },
        )

    def _parse_json_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc
        if not isinstance(result, dict):
            raise ProviderError(
                f"{self.provider_type} response JSON was not an object.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )
        return result

    def _extract_choice_text(self, result: dict[str, Any]) -> tuple[dict[str, Any], str, str]:
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProviderError(
                f"{self.provider_type} response did not contain completion choices.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )
        choice = choices[0]
        raw_message = choice.get("message")
        message = raw_message if isinstance(raw_message, dict) else {}
        text = self.strip_think_tags(self.extract_openai_text(message.get("content")))
        finish_reason = str(choice.get("finish_reason") or "").strip().lower()
        return choice, text, finish_reason
