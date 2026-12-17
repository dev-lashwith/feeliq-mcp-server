from __future__ import annotations

import base64
import json
import time
from typing import Any, Literal

import httpx

from ...services.crypto import decrypt_secret
from ..base import (
    AIProvider,
    ConnectionTestResult,
    ModelDescriptor,
    ProviderError,
    ProviderUsage,
    StandardizedRequest,
    StandardizedResponse,
)
from ..openai_compat import OpenAICompatibleMixin, infer_model_capabilities


def _strip_models_prefix(model_id: str) -> str:
    cleaned = (model_id or "").strip()
    if cleaned.startswith("models/"):
        return cleaned[len("models/") :]
    return cleaned


class GeminiProvider(OpenAICompatibleMixin, AIProvider):
    """Cloud provider adapter for Google Gemini REST API (`/v1beta/models`, `:generateContent`)."""

    provider_type: str = "gemini"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = "https://generativelanguage.googleapis.com/v1beta"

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
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        rec = provider_record
        rec_settings = dict(getattr(rec, "settings_json", {}) or {}) if rec is not None else {}
        merged_settings = {**rec_settings, **(settings or {})}

        self.provider_id = provider_id or (str(getattr(rec, "id", "")) if rec is not None else "")
        self.provider_type = provider_type or (
            str(getattr(rec, "provider_type", "")) if rec is not None else ""
        ) or "gemini"
        self.category = "cloud"

        raw_base = base_url or (str(getattr(rec, "base_url", "")) if rec is not None else "") or self.default_base_url
        self.base_url = raw_base.strip().rstrip("/")
        self.selected_model = selected_model or (
            str(getattr(rec, "selected_model", "")) if rec is not None else ""
        )

        if api_key is not None:
            self.api_key = api_key
        elif rec is not None and getattr(rec, "encrypted_api_key", None):
            self.api_key = decrypt_secret(str(getattr(rec, "encrypted_api_key")))
        else:
            self.api_key = ""

        rec_headers = dict(getattr(rec, "extra_headers_json", {}) or {}) if rec is not None else {}
        self.extra_headers: dict[str, str] = {**rec_headers, **(extra_headers or {})}
        self.settings: dict[str, Any] = merged_settings

        default_timeout = merged_settings.get("timeout_seconds", 120.0)
        self.timeout_seconds = float(timeout_seconds if timeout_seconds is not None else default_timeout)
        self._transport = transport
        self._capabilities_cache: dict[str, dict[str, bool]] = {}

    def _build_client(self, timeout_seconds: float | None = None) -> httpx.Client:
        timeout = float(timeout_seconds if timeout_seconds is not None else self.timeout_seconds)
        if self._transport is not None:
            return httpx.Client(timeout=timeout, transport=self._transport)
        return httpx.Client(timeout=timeout)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "User-Agent": "FeelIQ-Timetable-Analyzer/1.0",
        }
        cleaned_key = (self.api_key or "").strip()
        if cleaned_key:
            headers["x-goog-api-key"] = cleaned_key
        for source in (self.extra_headers, extra or {}):
            for key, value in source.items():
                if key:
                    headers[str(key)] = str(value)
        return headers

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
        if response.status_code == 400 and (
            "api_key" in lowered or "api key" in lowered or "permission_denied" in lowered
        ):
            return ProviderError(
                f"{provider_type} HTTP 400: {detail}",
                failure_kind="auth_error",
                provider_type=provider_type,
                status_code=400,
            )
        return super().map_http_error(response, provider_type=provider_type, model=model)

    def _normalize_gemini_capabilities(
        self,
        model_id: str,
        raw_entry: dict[str, Any] | None = None,
    ) -> dict[str, bool]:
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        methods = {
            str(m).strip()
            for m in (entry.get("supportedGenerationMethods") or [])
            if m is not None
        }
        is_embedding = (
            ("embedContent" in methods or "batchEmbedContents" in methods)
            and "generateContent" not in methods
        ) or ("embedding" in model_id.lower())
        raw_caps: dict[str, bool] = {}
        if is_embedding:
            raw_caps["embeddings"] = True
            raw_caps["vision"] = False
            raw_caps["json_output"] = False
            return {
                "text": False,
                "vision": False,
                "pdf": False,
                "json_output": False,
                "function_calling": False,
                "embeddings": True,
                "reasoning": False,
                "ocr": False,
            }

        caps = infer_model_capabilities(model_id, entry)
        lowered = model_id.lower()
        if "gemini" in lowered:
            caps["vision"] = True
            caps["pdf"] = "1.5" in lowered or "2." in lowered or "2.5" in lowered or "3" in lowered or caps["pdf"]
            caps["ocr"] = True
            caps["function_calling"] = True
        if "thinking" in lowered or "2.5" in lowered or "3" in lowered:
            caps["reasoning"] = True
        return caps

    def test_connection(self) -> ConnectionTestResult:
        if not self.base_url:
            return ConnectionTestResult(
                ok=False,
                status="error",
                message=f"No base_url configured for {self.provider_type}.",
                latency_ms=0,
                discovered_models=0,
            )
        started = time.perf_counter()
        try:
            models = self.list_models()
        except ProviderError as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            return ConnectionTestResult(
                ok=False,
                status="error",
                message=str(exc),
                latency_ms=elapsed_ms,
                discovered_models=0,
            )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        return ConnectionTestResult(
            ok=True,
            status="connected",
            message=f"Connected to {self.provider_type} ({len(models)} models discovered).",
            latency_ms=elapsed_ms,
            discovered_models=len(models),
            models=models,
        )

    def list_models(self) -> list[ModelDescriptor]:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        raw_models: list[Any] = []
        seen_tokens: set[str] = set()
        page_token: str | None = None
        try:
            with self._build_client() as client:
                while True:
                    params = {"pageToken": page_token} if page_token else None
                    response = client.get(f"{self.base_url}/models", headers=self._headers(), params=params)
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
                    page_models = data.get("models") if isinstance(data, dict) else None
                    if not isinstance(page_models, list):
                        raise ProviderError(
                            f"{self.provider_type} /models payload did not contain a models list.",
                            failure_kind="invalid_response",
                            provider_type=self.provider_type,
                        )
                    raw_models.extend(page_models)
                    next_token = str(data.get("nextPageToken") or "").strip() if isinstance(data, dict) else ""
                    if not next_token or next_token in seen_tokens:
                        break
                    seen_tokens.add(next_token)
                    page_token = next_token
        except ProviderError:
            raise
        except Exception as exc:
            raise self.map_transport_exception(
                exc,
                provider_type=self.provider_type,
                base_url=self.base_url,
                timeout_seconds=self.timeout_seconds,
            ) from exc

        descriptors: list[ModelDescriptor] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = _strip_models_prefix(str(item.get("name") or item.get("id") or ""))
            if not model_id:
                continue
            methods = {
                str(m).strip()
                for m in (item.get("supportedGenerationMethods") or [])
                if m is not None
            }
            if methods and not ({"generateContent", "embedContent", "batchEmbedContents"} & methods):
                continue
            display_name = str(item.get("displayName") or model_id).strip()
            caps = self._normalize_gemini_capabilities(model_id, item)
            self._capabilities_cache[model_id] = caps
            ctx = item.get("inputTokenLimit")
            descriptors.append(
                ModelDescriptor(
                    model_id=model_id,
                    display_name=display_name,
                    capabilities=caps,
                    context_length=int(ctx) if isinstance(ctx, (int, float)) else None,
                    pricing={"is_free": False},
                )
            )
        return descriptors

    def get_capabilities(self, model_id: str) -> dict[str, bool]:
        cleaned = _strip_models_prefix(model_id)
        if cleaned in self._capabilities_cache:
            return dict(self._capabilities_cache[cleaned])
        return self._normalize_gemini_capabilities(cleaned)

    def _infer_embedding(self, request: StandardizedRequest, model: str, started: float) -> StandardizedResponse:
        effective_timeout = float(
            request.timeout_seconds if request.timeout_seconds is not None else self.timeout_seconds
        )
        payload = {"content": {"parts": [{"text": request.prompt}]}}
        try:
            with self._build_client(effective_timeout) as client:
                response = client.post(
                    f"{self.base_url}/models/{model}:embedContent",
                    json=payload,
                    headers=self._headers(),
                )
        except Exception as exc:
            raise self.map_transport_exception(
                exc,
                provider_type=self.provider_type,
                base_url=self.base_url,
                timeout_seconds=effective_timeout,
            ) from exc

        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type, model=model)

        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON from :embedContent.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        embedding_obj = result.get("embedding") if isinstance(result, dict) else None
        values = embedding_obj.get("values") if isinstance(embedding_obj, dict) else None
        if not isinstance(values, list):
            raise ProviderError(
                f"{self.provider_type} :embedContent response missing embedding.values.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        latency_ms = int((time.perf_counter() - started) * 1000)
        return StandardizedResponse(
            text=json.dumps(values),
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=model,
            usage=ProviderUsage(input_tokens=0, output_tokens=0, reported_cost_usd=None),
            is_free=False,
            latency_ms=latency_ms,
            raw_metadata={"embedding_dimensions": len(values)},
        )

    def infer(self, request: StandardizedRequest) -> StandardizedResponse:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        model = _strip_models_prefix(request.model_override or self.selected_model or "")
        if not model:
            raise ProviderError(
                f"No model selected for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )

        started = time.perf_counter()
        if request.task_type == "embedding":
            return self._infer_embedding(request, model, started)

        parts: list[dict[str, Any]] = [{"text": request.prompt}]
        for image_bytes in request.images:
            parts.append(
                {
                    "inlineData": {
                        "mimeType": self.detect_image_mime(image_bytes),
                        "data": base64.b64encode(image_bytes).decode("ascii"),
                    }
                }
            )

        generation_config: dict[str, Any] = {
            "temperature": request.temperature,
            "maxOutputTokens": request.max_tokens,
        }
        if request.response_format is not None:
            generation_config["responseMimeType"] = "application/json"
        if isinstance(request.extra.get("generationConfig"), dict):
            generation_config.update(request.extra["generationConfig"])

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }
        if request.system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": request.system_prompt}]}

        effective_timeout = float(
            request.timeout_seconds if request.timeout_seconds is not None else self.timeout_seconds
        )
        try:
            with self._build_client(effective_timeout) as client:
                response = client.post(
                    f"{self.base_url}/models/{model}:generateContent",
                    json=payload,
                    headers=self._headers(),
                )
        except Exception as exc:
            raise self.map_transport_exception(
                exc,
                provider_type=self.provider_type,
                base_url=self.base_url,
                timeout_seconds=effective_timeout,
            ) from exc

        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type, model=model)

        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON from :generateContent.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        if not isinstance(result, dict):
            raise ProviderError(
                f"{self.provider_type} returned a non-object :generateContent response.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        candidates = result.get("candidates")
        if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
            prompt_feedback = result.get("promptFeedback")
            reason = (
                prompt_feedback.get("blockReason")
                if isinstance(prompt_feedback, dict)
                else None
            )
            hint = f" (blockReason={reason})" if reason else ""
            raise ProviderError(
                f"{self.provider_type} response did not contain candidates{hint}.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        candidate = candidates[0]
        raw_content = candidate.get("content")
        content = raw_content if isinstance(raw_content, dict) else {}
        raw_parts_val = content.get("parts")
        raw_parts = raw_parts_val if isinstance(raw_parts_val, list) else []
        text_fragments = [
            str(part.get("text", ""))
            for part in raw_parts
            if isinstance(part, dict) and not part.get("thought") and part.get("text") is not None
        ]
        text = self.strip_think_tags("".join(text_fragments))
        if not text:
            finish_reason = str(candidate.get("finishReason") or "").strip()
            hint = f" (finishReason={finish_reason})" if finish_reason else ""
            raise ProviderError(
                f"{self.provider_type} returned an empty response{hint}.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        raw_usage_meta = result.get("usageMetadata")
        usage_meta = raw_usage_meta if isinstance(raw_usage_meta, dict) else {}
        input_tokens = int(usage_meta.get("promptTokenCount") or 0)
        output_tokens = int(usage_meta.get("candidatesTokenCount") or 0)
        resolved_model = _strip_models_prefix(str(result.get("modelVersion") or model))
        latency_ms = int((time.perf_counter() - started) * 1000)

        return StandardizedResponse(
            text=text,
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=resolved_model,
            usage=ProviderUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reported_cost_usd=None,
            ),
            is_free=False,
            latency_ms=latency_ms,
            raw_metadata={"finish_reason": candidate.get("finishReason")},
        )
