from __future__ import annotations

import base64
import json
import time
from typing import Any, Literal

import httpx

from ..base import (
    ConnectionTestResult,
    ModelDescriptor,
    ProviderError,
    ProviderUsage,
    StandardizedRequest,
    StandardizedResponse,
)
from ..openai_compat import OpenAICompatibleProvider, infer_model_capabilities


_OLLAMA_VISION_FAMILIES = {"clip", "mllama", "qwen2vl", "qwen25vl", "minicpmv", "vision"}


def _normalize_ollama_format(response_format: dict[str, Any]) -> str | dict[str, Any]:
    """Translate OpenAI-style response_format payloads into Ollama's `format` value."""
    fmt_type = str(response_format.get("type") or "").strip().lower()
    if fmt_type == "json_object":
        return "json"
    if fmt_type == "json_schema" and isinstance(response_format.get("json_schema"), dict):
        inner = response_format["json_schema"]
        schema = inner.get("schema")
        return schema if isinstance(schema, dict) else "json"
    return response_format


def _extract_ollama_context_length(
    tag_entry: dict[str, Any],
    show_entry: dict[str, Any],
) -> int | None:
    """Extract context length from Ollama `/api/show` `model_info` or fallback metadata."""
    model_info = show_entry.get("model_info")
    if isinstance(model_info, dict):
        for key, value in model_info.items():
            if str(key).endswith(".context_length") and isinstance(value, (int, float)):
                return int(value)
    for source in (show_entry, tag_entry):
        ctx = source.get("context_length")
        if isinstance(ctx, (int, float)):
            return int(ctx)
    return None


def _normalize_ollama_capabilities(
    model_id: str,
    tag_entry: dict[str, Any],
    show_entry: dict[str, Any],
) -> dict[str, bool]:
    """Combine `/api/show` metadata, `/api/tags` families, and model-ID heuristics."""
    raw_caps: dict[str, bool] = {}

    show_caps = show_entry.get("capabilities")
    if isinstance(show_caps, list):
        lowered_caps = {str(item).strip().lower() for item in show_caps if item is not None}
        if "vision" in lowered_caps:
            raw_caps["vision"] = True
        if "embedding" in lowered_caps or "embeddings" in lowered_caps:
            raw_caps["embeddings"] = True
        if "tools" in lowered_caps or "function_calling" in lowered_caps:
            raw_caps["function_calling"] = True
        if "thinking" in lowered_caps or "reasoning" in lowered_caps:
            raw_caps["reasoning"] = True
        if "ocr" in lowered_caps:
            raw_caps["ocr"] = True
    elif isinstance(show_caps, dict):
        for key, val in show_caps.items():
            raw_caps[str(key)] = bool(val)

    for source in (tag_entry, show_entry):
        details = source.get("details")
        if not isinstance(details, dict):
            continue
        families: list[str] = []
        raw_families = details.get("families")
        if isinstance(raw_families, list):
            families.extend(str(f).strip().lower() for f in raw_families if f is not None)
        if details.get("family"):
            families.append(str(details["family"]).strip().lower())
        if any(fam in _OLLAMA_VISION_FAMILIES or "vl" in fam for fam in families):
            raw_caps["vision"] = True

    model_info = show_entry.get("model_info")
    if isinstance(model_info, dict):
        arch = str(model_info.get("general.architecture") or "").lower()
        if "vl" in arch or "vision" in arch:
            raw_caps["vision"] = True
        if "bert" in arch or "embed" in arch:
            raw_caps["embeddings"] = True
        for key in model_info:
            lowered_key = str(key).lower()
            if "vision." in lowered_key or "clip." in lowered_key or "projector" in lowered_key:
                raw_caps["vision"] = True
                break

    return infer_model_capabilities(model_id, {"capabilities": raw_caps})


class OllamaProvider(OpenAICompatibleProvider):
    """Local provider adapter for Ollama's native `/api/*` HTTP endpoints."""

    provider_type: str = "ollama"
    category: Literal["local", "cloud"] = "local"
    default_base_url: str = "http://localhost:11434"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["category"] = "local"
        super().__init__(*args, **kwargs)
        self.category = "local"

    def _fetch_tags(self, client: httpx.Client) -> list[dict[str, Any]]:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        try:
            response = client.get(f"{self.base_url}/api/tags", headers=self._headers())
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
                f"{self.provider_type} returned invalid JSON from /api/tags.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        raw_models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(raw_models, list):
            raise ProviderError(
                f"{self.provider_type} /api/tags payload did not contain a models list.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )
        return [item for item in raw_models if isinstance(item, dict)]

    def _fetch_show_metadata(self, client: httpx.Client, model_id: str) -> dict[str, Any]:
        """Best-effort `/api/show` lookup; falls back cleanly to empty metadata on failure."""
        try:
            response = client.post(
                f"{self.base_url}/api/show",
                json={"model": model_id},
                headers=self._headers(),
                timeout=min(5.0, self.timeout_seconds),
            )
            if response.status_code >= 400:
                return {}
            data = response.json()
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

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
            with self._build_client() as client:
                raw_models = self._fetch_tags(client)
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
            message=f"Connected to {self.provider_type} ({len(raw_models)} models discovered).",
            latency_ms=elapsed_ms,
            discovered_models=len(raw_models),
        )

    def list_models(self) -> list[ModelDescriptor]:
        with self._build_client() as client:
            raw_models = self._fetch_tags(client)
            descriptors: list[ModelDescriptor] = []
            for item in raw_models:
                model_id = str(item.get("name") or item.get("model") or "").strip()
                if not model_id:
                    continue
                show_entry = self._fetch_show_metadata(client, model_id)
                caps = _normalize_ollama_capabilities(model_id, item, show_entry)
                self._capabilities_cache[model_id] = caps
                descriptors.append(
                    ModelDescriptor(
                        model_id=model_id,
                        display_name=model_id,
                        capabilities=caps,
                        context_length=_extract_ollama_context_length(item, show_entry),
                    )
                )
            return descriptors

    def get_capabilities(self, model_id: str) -> dict[str, bool]:
        if model_id in self._capabilities_cache:
            return dict(self._capabilities_cache[model_id])
        show_entry: dict[str, Any] = {}
        if self.base_url:
            with self._build_client() as client:
                show_entry = self._fetch_show_metadata(client, model_id)
        caps = _normalize_ollama_capabilities(model_id, {}, show_entry)
        self._capabilities_cache[model_id] = caps
        return dict(caps)

    def _infer_embedding(self, request: StandardizedRequest, model: str, started: float) -> StandardizedResponse:
        response = self._post_json(
            "/api/embeddings",
            {"model": model, "prompt": request.prompt},
            timeout_seconds=request.timeout_seconds,
            model=model,
        )
        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type, model=model)
        try:
            result = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{self.provider_type} returned unreadable JSON from /api/embeddings.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        if not isinstance(result, dict):
            raise ProviderError(
                f"{self.provider_type} /api/embeddings returned a non-object payload.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        embedding = result.get("embedding")
        if not isinstance(embedding, list):
            embeddings = result.get("embeddings")
            if isinstance(embeddings, list) and embeddings and isinstance(embeddings[0], list):
                embedding = embeddings[0]
        if not isinstance(embedding, list):
            raise ProviderError(
                f"{self.provider_type} /api/embeddings response missing embedding vector.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        input_tokens = int(result.get("prompt_eval_count") or 0)
        latency_ms = int((time.perf_counter() - started) * 1000)
        return StandardizedResponse(
            text=json.dumps(embedding),
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=str(result.get("model") or model),
            usage=ProviderUsage(input_tokens=input_tokens, output_tokens=0, reported_cost_usd=0.0),
            is_free=True,
            latency_ms=latency_ms,
            raw_metadata={"embedding_dimensions": len(embedding)},
        )

    def _build_ollama_messages(self, request: StandardizedRequest) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        user_message: dict[str, Any] = {"role": "user", "content": request.prompt}
        if request.images:
            user_message["images"] = [
                base64.b64encode(img).decode("ascii") for img in request.images
            ]
        messages.append(user_message)
        return messages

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

        options: dict[str, Any] = {
            "temperature": request.temperature,
            "num_predict": request.max_tokens,
        }
        if isinstance(self.settings.get("num_ctx"), (int, float)):
            options["num_ctx"] = int(self.settings["num_ctx"])
        if isinstance(request.extra.get("options"), dict):
            options.update(request.extra["options"])

        think_flag = bool(request.extra["think"]) if "think" in request.extra else False
        payload: dict[str, Any] = {
            "model": model,
            "stream": False,
            "think": think_flag,
            "options": options,
            "messages": self._build_ollama_messages(request),
        }
        if request.response_format is not None:
            payload["format"] = _normalize_ollama_format(request.response_format)
        if request.extra:
            for key, value in request.extra.items():
                if key not in {"options", "think"} and key not in payload:
                    payload[key] = value

        response = self._post_json(
            "/api/chat",
            payload,
            timeout_seconds=request.timeout_seconds,
            model=model,
        )

        # Fallback when an older Ollama server rejects `think` or schema `format`
        for _ in range(2):
            if response.status_code not in {400, 422}:
                break
            err_lower = response.text.lower()
            drop_keys: set[str] = set()
            if "format" in payload and ("format" in err_lower or "schema" in err_lower):
                drop_keys.add("format")
            if "think" in payload and "think" in err_lower:
                drop_keys.add("think")
            if not drop_keys:
                break
            payload = {k: v for k, v in payload.items() if k not in drop_keys}
            response = self._post_json(
                "/api/chat",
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
                f"{self.provider_type} returned unreadable JSON from /api/chat.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            ) from exc

        if not isinstance(result, dict):
            raise ProviderError(
                f"{self.provider_type} returned an invalid /api/chat envelope.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )
        if result.get("error"):
            err_text = str(result["error"])
            kind = "unavailable" if "not found" in err_text.lower() else "invalid_response"
            raise ProviderError(
                f"{self.provider_type} error (model={model}): {err_text}",
                failure_kind=kind,
                provider_type=self.provider_type,
            )

        message = result.get("message")
        raw_content = message.get("content") if isinstance(message, dict) else result.get("response")
        text = self.strip_think_tags(str(raw_content or ""))
        if not text:
            raise ProviderError(
                f"{self.provider_type} returned an empty response.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        input_tokens = int(result.get("prompt_eval_count") or 0)
        output_tokens = int(result.get("eval_count") or 0)
        latency_ms = int((time.perf_counter() - started) * 1000)

        return StandardizedResponse(
            text=text,
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=str(result.get("model") or model),
            usage=ProviderUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reported_cost_usd=0.0,
            ),
            is_free=True,
            latency_ms=latency_ms,
            raw_metadata={
                "done_reason": result.get("done_reason"),
                "total_duration": result.get("total_duration"),
                "load_duration": result.get("load_duration"),
            },
        )
