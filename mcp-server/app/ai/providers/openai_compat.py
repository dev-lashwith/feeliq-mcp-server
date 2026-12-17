from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Literal, cast

import httpx

from ..services.crypto import decrypt_secret
from .base import (
    AIProvider,
    ConnectionTestResult,
    FailureKind,
    ModelDescriptor,
    ProviderError,
    ProviderUsage,
    StandardizedRequest,
    StandardizedResponse,
)


_THINK_PATTERN = re.compile(r"<think>.*?</think>", flags=re.DOTALL)
_VISION_MODEL_HINTS = (
    "vl",
    "vision",
    "minicpm-v",
    "llava",
    "pixtral",
    "gpt-4o",
    "gpt-4.1",
    "gpt-4-turbo",
    "gemini",
    "claude-3",
    "claude-sonnet-4",
    "claude-opus-4",
    "llama-3.2-11b",
    "llama-3.2-90b",
    "llama-4",
    "internvl",
    "molmo",
    "cogvlm",
    "paligemma",
    "bakllava",
)
_EMBEDDING_MODEL_HINTS = ("embed", "bge-", "text-embedding", "e5-", "gte-")
_REASONING_MODEL_HINTS = ("deepseek-r1", "qwq", "o4-mini", "thinking", "reasoner", "qwen3")
_REASONING_WORD_PATTERN = re.compile(r"(?:^|[^a-z0-9])(?:o1|o3)(?:$|[^a-z0-9])")
_OCR_MODEL_HINTS = ("ocr", "paddleocr", "got-ocr", "sarvam", "document")


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def infer_model_capabilities(
    model_id: str,
    raw_entry: dict[str, Any] | None = None,
) -> dict[str, bool]:
    """Infer normalized capability flags from a model ID and optional provider metadata."""
    lowered = (model_id or "").strip().lower()
    entry = _as_dict(raw_entry)

    architecture = _as_dict(entry.get("architecture"))
    modality = str(architecture.get("modality") or "").lower()
    input_modalities = [
        str(m).lower()
        for m in (
            architecture.get("input_modalities")
            or entry.get("input_modalities")
            or entry.get("modalities")
            or []
        )
        if m is not None
    ]
    raw_caps = _as_dict(entry.get("capabilities"))

    is_embedding = bool(raw_caps.get("embeddings")) or any(
        hint in lowered for hint in _EMBEDDING_MODEL_HINTS
    )
    has_vision = (
        bool(raw_caps.get("vision"))
        or "image" in input_modalities
        or "image->" in modality
        or "+image" in modality
        or "multimodal" in modality
        or any(hint in lowered for hint in _VISION_MODEL_HINTS)
    )
    has_pdf = (
        bool(raw_caps.get("pdf"))
        or "file" in input_modalities
        or "pdf" in input_modalities
        or "pdf" in lowered
    )
    has_reasoning = (
        bool(raw_caps.get("reasoning"))
        or any(hint in lowered for hint in _REASONING_MODEL_HINTS)
        or (_REASONING_WORD_PATTERN.search(lowered) is not None)
        or "reasoning" in (
            [str(p).lower() for p in entry.get("supported_parameters", [])]
            if isinstance(entry.get("supported_parameters"), list)
            else []
        )
    )
    has_ocr = bool(raw_caps.get("ocr")) or has_vision or any(
        hint in lowered for hint in _OCR_MODEL_HINTS
    )
    has_json = (
        bool(raw_caps.get("json_output"))
        if "json_output" in raw_caps
        else not is_embedding
    )
    has_tools = bool(raw_caps.get("function_calling")) or (
        "tools" in [str(p).lower() for p in entry.get("supported_parameters", [])]
        if isinstance(entry.get("supported_parameters"), list)
        else False
    )

    return {
        "text": not is_embedding,
        "vision": has_vision,
        "pdf": has_pdf,
        "json_output": has_json,
        "function_calling": has_tools,
        "embeddings": is_embedding,
        "reasoning": has_reasoning,
        "ocr": has_ocr,
    }


class OpenAICompatibleMixin:
    """Shared HTTP, payload, image encoding, text extraction, and error-mapping helpers."""

    @staticmethod
    def detect_image_mime(image_bytes: bytes) -> str:
        """Detect common image MIME types from magic bytes, defaulting to image/png."""
        if image_bytes.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if image_bytes.startswith(b"RIFF") and b"WEBP" in image_bytes[:16]:
            return "image/webp"
        if image_bytes.startswith(b"GIF8"):
            return "image/gif"
        return "image/png"

    @classmethod
    def encode_image_data_url(cls, image_bytes: bytes) -> str:
        """Encode raw image bytes as a base64 data URL suitable for OpenAI `image_url` blocks."""
        mime = cls.detect_image_mime(image_bytes)
        encoded = base64.b64encode(image_bytes).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    @staticmethod
    def strip_think_tags(text: str) -> str:
        """Remove `<think>...</think>` reasoning blocks and surrounding whitespace."""
        return _THINK_PATTERN.sub("", text or "").strip()

    @staticmethod
    def extract_openai_text(content: object) -> str:
        """Extract plain text from string or structured OpenAI message content blocks."""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                str(item.get("text", ""))
                for item in content
                if isinstance(item, dict) and item.get("type") in {"text", "output_text"}
            ]
            return "\n".join(part for part in parts if part)
        return ""

    @staticmethod
    def parse_duration_seconds(raw: str) -> float | None:
        """Parse Retry-After or rate-limit reset strings like '12.5', '49.16s', '1m5s', or '500ms'."""
        text = (raw or "").strip().lower()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            pass
        total = 0.0
        matched = False
        for val, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|h|m|s)", text):
            matched = True
            num = float(val)
            if unit == "h":
                total += num * 3600.0
            elif unit == "m":
                total += num * 60.0
            elif unit == "ms":
                total += num / 1000.0
            else:
                total += num
        return total if matched else None

    @staticmethod
    def extract_error_message(response: httpx.Response) -> str:
        """Extract a concise human-readable error message from an HTTP error response."""
        try:
            data = response.json()
            if isinstance(data, dict):
                err = data.get("error")
                if isinstance(err, dict):
                    msg = str(err.get("message") or "").strip()
                    if msg:
                        return msg
                for key in ("message", "detail", "error"):
                    val = data.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        except ValueError:
            pass
        return response.text[:300].strip()

    @staticmethod
    def build_headers(
        api_key: str = "",
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """Build JSON request headers with optional Bearer authorization and custom headers."""
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "User-Agent": "FeelIQ-Timetable-Analyzer/1.0",
        }
        cleaned_key = (api_key or "").strip()
        if cleaned_key:
            headers["Authorization"] = f"Bearer {cleaned_key}"
        if extra_headers:
            for key, value in extra_headers.items():
                if key:
                    headers[str(key)] = str(value)
        return headers

    @classmethod
    def build_chat_messages(cls, request: StandardizedRequest) -> list[dict[str, Any]]:
        """Convert a StandardizedRequest into OpenAI chat messages with image_url data URLs."""
        messages: list[dict[str, Any]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})

        if request.images:
            content: list[dict[str, Any]] = [{"type": "text", "text": request.prompt}]
            for image_bytes in request.images:
                content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": cls.encode_image_data_url(image_bytes)},
                    }
                )
            messages.append({"role": "user", "content": content})
        else:
            messages.append({"role": "user", "content": request.prompt})
        return messages

    @classmethod
    def map_http_error(
        cls,
        response: httpx.Response,
        *,
        provider_type: str,
        model: str = "",
    ) -> ProviderError:
        """Map an HTTP error response from an OpenAI-compatible API to ProviderError."""
        status = response.status_code
        detail = cls.extract_error_message(response)
        lowered = detail.lower()
        retry_after: float | None = None
        failure_kind: FailureKind = "unknown"

        if status in {401, 403}:
            failure_kind = "auth_error"
        elif status == 402:
            failure_kind = "budget_exceeded"
        elif status == 429:
            failure_kind = "rate_limit"
            candidates = [
                cls.parse_duration_seconds(response.headers.get(header, ""))
                for header in (
                    "retry-after",
                    "x-ratelimit-reset-tokens",
                    "x-ratelimit-reset-requests",
                )
            ]
            parsed = [val for val in candidates if val is not None]
            if parsed:
                retry_after = max(parsed)
        elif status in {408, 504}:
            failure_kind = "timeout"
        elif status in {400, 422}:
            if any(
                token in lowered
                for token in ("context length", "maximum context", "too many tokens", "token limit")
            ):
                failure_kind = "context_exceeded"
            elif any(
                token in lowered
                for token in ("does not support image", "image_url", "vision is not", "multimodal")
            ):
                failure_kind = "unsupported_vision"
            else:
                failure_kind = "invalid_response"
        elif status == 404 or status >= 500:
            failure_kind = "unavailable"

        model_note = f" (model={model})" if model else ""
        message = (
            f"{provider_type} HTTP {status}{model_note}: {detail}"
            if detail
            else f"{provider_type} returned HTTP {status}{model_note}"
        )
        return ProviderError(
            message,
            failure_kind=failure_kind,
            provider_type=provider_type,
            status_code=status,
            retry_after_seconds=retry_after,
        )

    @staticmethod
    def map_transport_exception(
        exc: Exception,
        *,
        provider_type: str,
        base_url: str,
        timeout_seconds: float,
    ) -> ProviderError:
        """Map httpx transport/timeout exceptions to a structured ProviderError."""
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError(
                f"{provider_type} request timed out after {int(timeout_seconds)}s at {base_url}.",
                failure_kind="timeout",
                provider_type=provider_type,
            )
        return ProviderError(
            f"Could not reach {provider_type} at {base_url}: {exc}",
            failure_kind="unavailable",
            provider_type=provider_type,
        )


class OpenAICompatibleProvider(OpenAICompatibleMixin, AIProvider):
    """Base adapter for OpenAI-compatible local and cloud endpoints (/models, /chat/completions, /embeddings)."""

    default_base_url: str = ""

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
        rec = provider_record
        rec_settings = dict(getattr(rec, "settings_json", {}) or {}) if rec is not None else {}
        merged_settings = {**rec_settings, **(settings or {})}

        self.provider_id = provider_id or (str(getattr(rec, "id", "")) if rec is not None else "")
        resolved_type = provider_type or (str(getattr(rec, "provider_type", "")) if rec is not None else "")
        if resolved_type:
            self.provider_type = resolved_type
        elif not self.provider_type:
            self.provider_type = "openai"

        if category is not None:
            self.category = category
        elif rec is not None and getattr(rec, "category", None) in {"local", "cloud"}:
            self.category = cast(Literal["local", "cloud"], getattr(rec, "category"))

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
        self.max_tokens_field = max_tokens_field or str(merged_settings.get("max_tokens_field") or "max_tokens")
        self._transport = transport
        self._capabilities_cache: dict[str, dict[str, bool]] = {}

    def _build_client(self, timeout_seconds: float | None = None) -> httpx.Client:
        timeout = float(timeout_seconds if timeout_seconds is not None else self.timeout_seconds)
        if self._transport is not None:
            return httpx.Client(timeout=timeout, transport=self._transport)
        return httpx.Client(timeout=timeout)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        merged_extra = {**self.extra_headers, **(extra or {})}
        return self.build_headers(self.api_key, merged_extra)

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
            self._capabilities_cache[model_id] = caps
            context_len = item.get("context_length") or item.get("max_model_len")
            pricing = _as_dict(item.get("pricing"))
            descriptors.append(
                ModelDescriptor(
                    model_id=model_id,
                    display_name=display_name,
                    capabilities=caps,
                    context_length=int(context_len) if isinstance(context_len, (int, float)) else None,
                    pricing=pricing,
                    zdr_eligible=item.get("zdr_eligible") if isinstance(item.get("zdr_eligible"), bool) else None,
                )
            )
        return descriptors

    def get_capabilities(self, model_id: str) -> dict[str, bool]:
        if model_id in self._capabilities_cache:
            return dict(self._capabilities_cache[model_id])
        return infer_model_capabilities(model_id)

    def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        *,
        timeout_seconds: float | None = None,
        model: str = "",
    ) -> httpx.Response:
        effective_timeout = float(timeout_seconds if timeout_seconds is not None else self.timeout_seconds)
        try:
            with self._build_client(effective_timeout) as client:
                return client.post(
                    f"{self.base_url}{path}",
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

    def _infer_embedding(self, request: StandardizedRequest, model: str, started: float) -> StandardizedResponse:
        payload = {"model": model, "input": request.prompt}
        response = self._post_json(
            "/embeddings",
            payload,
            timeout_seconds=request.timeout_seconds,
            model=model,
        )
        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type, model=model)
        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON from /embeddings.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list) or not data or not isinstance(data[0], dict):
            raise ProviderError(
                f"{self.provider_type} /embeddings response missing data vector.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )
        embedding = data[0].get("embedding", [])
        usage_raw = _as_dict(result.get("usage"))
        input_tokens = int(usage_raw.get("prompt_tokens") or usage_raw.get("total_tokens") or 0)
        latency_ms = int((time.perf_counter() - started) * 1000)
        reported_cost = 0.0 if self.category == "local" else None
        return StandardizedResponse(
            text=json.dumps(embedding),
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=str(result.get("model") or model),
            resolved_upstream_provider=str(result.get("provider") or ""),
            usage=ProviderUsage(input_tokens=input_tokens, output_tokens=0, reported_cost_usd=reported_cost),
            is_free=(self.category == "local"),
            latency_ms=latency_ms,
            raw_metadata={"embedding_dimensions": len(embedding) if isinstance(embedding, list) else 0},
        )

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
        if request.extra:
            for key, value in request.extra.items():
                if key not in payload:
                    payload[key] = value

        response = self._post_json(
            "/chat/completions",
            payload,
            timeout_seconds=request.timeout_seconds,
            model=model,
        )

        # Fallback when an OpenAI-compatible server rejects structured response_format or reasoning flags
        for _ in range(2):
            if response.status_code not in {400, 422}:
                break
            err_lower = response.text.lower()
            drop_keys: set[str] = set()
            if "response_format" in payload and (
                "response_format" in err_lower or "json_schema" in err_lower or "structured" in err_lower
            ):
                drop_keys.add("response_format")
            if "reasoning" in payload and "reasoning" in err_lower:
                drop_keys.add("reasoning")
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

        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        choices = result.get("choices") if isinstance(result, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProviderError(
                f"{self.provider_type} response did not contain completion choices.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        choice = choices[0]
        message = _as_dict(choice.get("message"))
        text = self.strip_think_tags(self.extract_openai_text(message.get("content")))
        if not text:
            finish_reason = str(choice.get("finish_reason") or "").strip()
            hint = f" (finish_reason={finish_reason})" if finish_reason else ""
            raise ProviderError(
                f"{self.provider_type} returned an empty response{hint}.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        usage_raw = _as_dict(result.get("usage"))
        input_tokens = int(usage_raw.get("prompt_tokens") or 0)
        output_tokens = int(usage_raw.get("completion_tokens") or 0)
        raw_cost = usage_raw.get("cost")
        reported_cost: float | None
        if self.category == "local":
            reported_cost = 0.0
        elif isinstance(raw_cost, (int, float)):
            reported_cost = float(raw_cost)
        else:
            reported_cost = None

        resolved_model = str(result.get("model") or model)
        is_free = (
            self.category == "local"
            or reported_cost == 0.0
            or resolved_model.endswith(":free")
            or model.endswith(":free")
        )
        latency_ms = int((time.perf_counter() - started) * 1000)

        return StandardizedResponse(
            text=text,
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=resolved_model,
            resolved_upstream_provider=str(result.get("provider") or ""),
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
