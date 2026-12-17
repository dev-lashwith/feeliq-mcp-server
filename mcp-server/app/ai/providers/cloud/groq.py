from __future__ import annotations

import threading
import time
from typing import Any, Literal

import httpx

from ....core import config as core_config
from ..base import ProviderError, ProviderUsage, StandardizedRequest, StandardizedResponse
from ..openai_compat import OpenAICompatibleProvider


_groq_rate_lock = threading.Lock()
_groq_call_lock = threading.Lock()
_groq_pace_until = 0.0


def estimate_groq_tokens(messages: list[dict[str, Any]], max_tokens: int) -> int:
    """Estimate total TPM budget (prompt text + vision image tiles + completion reserve) for a Groq call."""
    text_chars = 0
    image_count = 0
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str):
            text_chars += len(content)
        elif isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") in {"text", "output_text"}:
                    text_chars += len(str(item.get("text", "")))
                elif item.get("type") == "image_url":
                    image_count += 1
    return (text_chars // 3) + (image_count * 1500) + max_tokens + 350


class GroqProvider(OpenAICompatibleProvider):
    """Cloud provider adapter for Groq with per-process lock, TPM pacing, and 429 retry floor."""

    provider_type: str = "groq"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = "https://api.groq.com/openai/v1"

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
        resolved_base = base_url or rec_base or core_config.GROQ_BASE_URL or self.default_base_url

        rec_settings = dict(getattr(provider_record, "settings_json", {}) or {}) if provider_record is not None else {}
        merged_settings = {**rec_settings, **(settings or {})}
        resolved_tokens_field = (
            max_tokens_field
            or str(merged_settings.get("max_tokens_field") or "max_completion_tokens")
        )

        super().__init__(
            provider_record,
            provider_id=provider_id,
            provider_type=provider_type or self.provider_type,
            category="cloud",
            base_url=resolved_base,
            api_key=api_key,
            selected_model=selected_model,
            extra_headers=extra_headers,
            settings=settings,
            timeout_seconds=timeout_seconds,
            max_tokens_field=resolved_tokens_field,
            transport=transport,
        )
        self.category = "cloud"
        self.concurrency = max(1, int(self.settings.get("concurrency", core_config.GROQ_CONCURRENCY)))
        self.max_retries = max(0, int(self.settings.get("max_retries", 4)))

    def _update_proactive_pace(
        self,
        response: httpx.Response,
        *,
        estimated_tokens: int,
        max_tokens: int,
    ) -> None:
        global _groq_pace_until
        rem_tok_raw = response.headers.get("x-ratelimit-remaining-tokens", "").strip()
        lim_tok_raw = response.headers.get("x-ratelimit-limit-tokens", "").strip()
        rst_tok = self.parse_duration_seconds(response.headers.get("x-ratelimit-reset-tokens", ""))
        try:
            rem_tok = int(rem_tok_raw) if rem_tok_raw else None
        except ValueError:
            rem_tok = None
        try:
            lim_tok = int(lim_tok_raw) if lim_tok_raw else None
        except ValueError:
            lim_tok = None

        needed_tokens = estimated_tokens
        if lim_tok is not None and lim_tok > 0:
            needed_tokens = min(needed_tokens, max(max_tokens + 400, lim_tok - 200))
        if rem_tok is not None and rst_tok is not None and rem_tok < needed_tokens and rst_tok <= 70.0:
            with _groq_rate_lock:
                _groq_pace_until = max(_groq_pace_until, time.monotonic() + max(1.0, rst_tok + 0.5))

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

        estimated_tokens = estimate_groq_tokens(messages, request.max_tokens)
        response: httpx.Response | None = None
        use_call_lock = self.concurrency <= 1
        if use_call_lock:
            _groq_call_lock.acquire()
        try:
            global _groq_pace_until
            for attempt in range(self.max_retries + 1):
                with _groq_rate_lock:
                    pace_target = _groq_pace_until
                    wait_for = pace_target - time.monotonic()
                if 0 < wait_for <= 70.0:
                    time.sleep(wait_for)
                    with _groq_rate_lock:
                        if _groq_pace_until <= pace_target:
                            _groq_pace_until = 0.0

                response = self._post_json(
                    "/chat/completions",
                    payload,
                    timeout_seconds=request.timeout_seconds,
                    model=model,
                )

                if response.status_code == 200:
                    self._update_proactive_pace(
                        response,
                        estimated_tokens=estimated_tokens,
                        max_tokens=request.max_tokens,
                    )
                    break

                if response.status_code != 429:
                    break

                retry_sec = self.parse_duration_seconds(response.headers.get("retry-after", ""))
                reset_tok_sec = self.parse_duration_seconds(
                    response.headers.get("x-ratelimit-reset-tokens", "")
                )
                reset_req_sec = self.parse_duration_seconds(
                    response.headers.get("x-ratelimit-reset-requests", "")
                )
                if (
                    reset_req_sec is not None
                    and reset_req_sec > 120.0
                    and response.headers.get("x-ratelimit-remaining-requests") == "0"
                ):
                    break

                short_candidates = [
                    sec for sec in (retry_sec, reset_tok_sec) if sec is not None and sec <= 70.0
                ]
                if short_candidates:
                    delay = max(short_candidates) + 0.5
                elif retry_sec is not None or reset_tok_sec is not None:
                    break
                else:
                    delay = min(30.0, 3.0 * (2**attempt))

                wait_seconds = max(1.0, delay)
                if attempt >= self.max_retries:
                    with _groq_rate_lock:
                        _groq_pace_until = max(_groq_pace_until, time.monotonic() + wait_seconds)
                    break
                time.sleep(wait_seconds)

            assert response is not None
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
                if response.status_code == 200:
                    self._update_proactive_pace(
                        response,
                        estimated_tokens=estimated_tokens,
                        max_tokens=request.max_tokens,
                    )
        finally:
            if use_call_lock:
                _groq_call_lock.release()

        assert response is not None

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
        raw_message = choice.get("message")
        message = raw_message if isinstance(raw_message, dict) else {}
        text = self.strip_think_tags(self.extract_openai_text(message.get("content")))
        if not text:
            finish_reason = str(choice.get("finish_reason") or "").strip()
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
        latency_ms = int((time.perf_counter() - started) * 1000)

        return StandardizedResponse(
            text=text,
            provider_id=self.provider_id,
            provider_type=self.provider_type,
            requested_model=model,
            resolved_model=str(result.get("model") or model),
            resolved_upstream_provider=str(result.get("provider") or ""),
            usage=ProviderUsage(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                reported_cost_usd=None,
            ),
            is_free=False,
            latency_ms=latency_ms,
            raw_metadata={
                "finish_reason": choice.get("finish_reason"),
                "id": result.get("id"),
            },
        )
