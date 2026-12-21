import asyncio
import ast
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import re
import threading
import time
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import cv2
import httpx
import numpy as np

from ..core.config import (
    AI_MODEL_PROVIDER,
    GROQ_API_KEY,
    GROQ_BASE_URL,
    GROQ_CONCURRENCY,
    GROQ_MODEL,
    GROQ_TIMEOUT_SECONDS,
    OLLAMA_BASE_URL,
    OLLAMA_CONCURRENCY,
    OLLAMA_MODEL,
    OLLAMA_TIMEOUT_SECONDS,
    MODEL_CATEGORIES_CONFIGURED,
    USE_CLOUD_MODEL,
    USE_LOCAL_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_APP_NAME,
    OPENROUTER_BASE_URL,
    OPENROUTER_CONCURRENCY,
    OPENROUTER_MODEL,
    OPENROUTER_SITE_URL,
    OPENROUTER_TIMEOUT_SECONDS,
    USE_GROQ_MODEL,
    USE_OLLAMA_MODEL,
    USE_OPENROUTER_MODEL,
)
from .grid import GridCell
from .page_analysis import format_ocr_lines


class OllamaError(RuntimeError):
    pass


def active_ai_provider() -> Literal["ollama", "groq", "openrouter"]:
    """Resolve the selected provider within the enabled model categories."""
    if MODEL_CATEGORIES_CONFIGURED:
        available = []
        if USE_LOCAL_MODEL:
            available.append("ollama")
        if USE_CLOUD_MODEL:
            available.extend(("groq", "openrouter"))
        if AI_MODEL_PROVIDER:
            if AI_MODEL_PROVIDER not in available:
                raise OllamaError("AI_MODEL_PROVIDER must name a supported provider in an enabled category.")
            return AI_MODEL_PROVIDER  # type: ignore[return-value]
        if len(available) == 1:
            return available[0]  # type: ignore[return-value]
        if not available:
            raise OllamaError("AI processing is disabled. Enable USE_LOCAL_MODEL or USE_CLOUD_MODEL.")
        raise OllamaError("Set AI_MODEL_PROVIDER to select a provider from the enabled categories.")

    # Preserve existing deployments until category settings are configured.
    enabled = [
        name
        for name, flag in (
            ("ollama", USE_OLLAMA_MODEL),
            ("groq", USE_GROQ_MODEL),
            ("openrouter", USE_OPENROUTER_MODEL),
        )
        if flag
    ]
    if len(enabled) > 1:
        raise OllamaError(
            "Multiple AI providers are true (USE_OLLAMA_MODEL / USE_GROQ_MODEL / USE_OPENROUTER_MODEL). "
            "Set only one AI provider to true in .env."
        )
    if not enabled:
        raise OllamaError(
            "No AI vision provider is enabled. Set one of USE_OLLAMA_MODEL, USE_GROQ_MODEL, "
            "or USE_OPENROUTER_MODEL to true in .env."
        )
    return enabled[0]  # type: ignore[return-value]


def _cloud_provider_spec(provider: Literal["groq", "openrouter"]) -> dict[str, Any]:
    if provider == "openrouter":
        return {
            "label": "OpenRouter",
            "api_key": OPENROUTER_API_KEY,
            "api_key_env": "OPENROUTER_API_KEY",
            "base_url": OPENROUTER_BASE_URL,
            "model": OPENROUTER_MODEL,
            "model_env": "OPENROUTER_MODEL",
            "default_model": "qwen/qwen2.5-vl-72b-instruct",
            "timeout": OPENROUTER_TIMEOUT_SECONDS,
            "concurrency": OPENROUTER_CONCURRENCY,
            "max_tokens_field": "max_tokens",
            "extra_headers": {
                "HTTP-Referer": OPENROUTER_SITE_URL,
                "X-Title": OPENROUTER_APP_NAME,
            },
        }
    return {
        "label": "Groq",
        "api_key": GROQ_API_KEY,
        "api_key_env": "GROQ_API_KEY",
        "base_url": GROQ_BASE_URL,
        "model": GROQ_MODEL,
        "model_env": "GROQ_MODEL",
        "default_model": "qwen/qwen3.8-27b",
        "timeout": GROQ_TIMEOUT_SECONDS,
        "concurrency": GROQ_CONCURRENCY,
        "max_tokens_field": "max_completion_tokens",
        "extra_headers": {},
    }


def active_ai_model() -> str:
    provider = active_ai_provider()
    if provider == "ollama":
        return OLLAMA_MODEL
    return str(_cloud_provider_spec(provider)["model"])


def active_ai_concurrency() -> int:
    provider = active_ai_provider()
    if provider == "ollama":
        return OLLAMA_CONCURRENCY
    return int(_cloud_provider_spec(provider)["concurrency"])


EXTRACTION_PROMPT = (
    "This image is a crop of one timetable cell. Transcribe exactly the text visible in this cell. "
    "Output only the text, preserving punctuation and line breaks. Do not add a label or explanation. "
    "If the cell is blank, output [blank]. If the text cannot be read, output [unclear]."
)


def _cell_crop(image: np.ndarray, cell: GridCell) -> tuple[bytes, bool]:
    height, width = image.shape[:2]
    inset_x = min(8, max(4, round(cell.width * 0.06)))
    inset_y = min(8, max(4, round(cell.height * 0.08)))
    inner_x0 = max(0, cell.x + inset_x)
    inner_y0 = max(0, cell.y + inset_y)
    inner_x1 = min(width, cell.x + cell.width - inset_x)
    inner_y1 = min(height, cell.y + cell.height - inset_y)
    if inner_x1 <= inner_x0 or inner_y1 <= inner_y0:
        inner_x0, inner_y0 = cell.x, cell.y
        inner_x1, inner_y1 = cell.x + cell.width, cell.y + cell.height
    interior = image[inner_y0:inner_y1, inner_x0:inner_x1]
    gray = cv2.cvtColor(interior, cv2.COLOR_BGR2GRAY)
    block_size = min(31, max(5, (min(gray.shape[:2]) // 3) | 1))
    ink = cv2.adaptiveThreshold(
        cv2.GaussianBlur(gray, (3, 3), 0),
        255,
        cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV,
        block_size,
        6,
    )
    visible_text = cv2.countNonZero(ink) >= max(7, round(gray.size * 0.002))
    if not visible_text:
        return b"", False

    # Keep the full cell in the OCR crop; some timetable headers align symbols at the rule edge.
    roi = image[cell.y:cell.y + cell.height, cell.x:cell.x + cell.width]
    max_side = max(roi.shape[:2])
    scale = min(6.0, max(1.5, 480 / max(1, max_side)))
    enlarged = cv2.resize(roi, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(enlarged, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    success, encoded = cv2.imencode(".png", padded)
    if not success:
        return b"", False
    return encoded.tobytes(), True


def _call_ollama(cell_image: bytes) -> str:
    if not OLLAMA_MODEL:
        raise OllamaError(
            "No Ollama vision model is configured. Set OLLAMA_MODEL in mcp-server/.env to a model installed in your Ollama instance."
        )
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "think": False,
        "options": {"temperature": 0, "num_predict": 256},
        "messages": [{
            "role": "user",
            "content": EXTRACTION_PROMPT,
            "images": [base64.b64encode(cell_image).decode("ascii")],
        }],
    }
    request = Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=OLLAMA_TIMEOUT_SECONDS) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        if error.code == 404:
            raise OllamaError(
                f"Ollama could not find model '{OLLAMA_MODEL}'. Check the name and pull a vision model first. {detail}"
            ) from error
        raise OllamaError(f"Ollama returned HTTP {error.code}: {detail}") from error
    except (URLError, TimeoutError, OSError) as error:
        raise OllamaError(
            f"Could not reach Ollama at {OLLAMA_BASE_URL}. Start Ollama and check OLLAMA_BASE_URL."
        ) from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise OllamaError("Ollama returned an unreadable response.") from error

    try:
        content = result["message"]["content"]
    except (KeyError, TypeError) as error:
        raise OllamaError("Ollama's response did not contain message.content.") from error
    if not isinstance(content, str) or not content.strip():
        if result.get("message", {}).get("thinking"):
            raise OllamaError(
                "The selected model returned reasoning but no final cell transcription. "
                "Try a vision model that follows JSON output instructions."
            )
        raise OllamaError("Ollama returned an empty extraction.")
    return content


def _extract_openai_text(content: object) -> str:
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


_groq_rate_lock = threading.Lock()
_groq_call_lock = threading.Lock()
_groq_pace_until = 0.0
_openrouter_rate_lock = threading.Lock()
_openrouter_call_lock = threading.Lock()
_openrouter_pace_until = 0.0


def _provider_rate_state(provider: Literal["groq", "openrouter"]) -> tuple[threading.Lock, threading.Lock]:
    if provider == "openrouter":
        return _openrouter_rate_lock, _openrouter_call_lock
    return _groq_rate_lock, _groq_call_lock


def _get_pace_until(provider: Literal["groq", "openrouter"]) -> float:
    return _openrouter_pace_until if provider == "openrouter" else _groq_pace_until


def _set_pace_until(provider: Literal["groq", "openrouter"], value: float) -> None:
    global _groq_pace_until, _openrouter_pace_until
    if provider == "openrouter":
        _openrouter_pace_until = value
    else:
        _groq_pace_until = value


def _estimate_groq_tokens(messages: list[dict[str, Any]], max_tokens: int) -> int:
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


def _parse_duration_seconds(raw: str) -> float | None:
    """Parse Groq rate-limit reset strings like '49.162s', '1m5.2s', '3h21m36s', or '12'."""
    text = (raw or "").strip().lower()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    total = 0.0
    matched = False
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(h|m|ms|s)", text):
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


def _extract_groq_error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            msg = str(data["error"].get("message") or "").strip()
            if msg:
                return msg
    except ValueError:
        pass
    return response.text[:300].strip()


def _call_openai_chat(
    messages: list[dict[str, Any]],
    *,
    max_tokens: int,
    response_format: dict[str, Any] | None = None,
    provider: Literal["groq", "openrouter"] | None = None,
) -> str:
    resolved_provider: Literal["groq", "openrouter"] = (
        provider
        if provider is not None
        else ("openrouter" if active_ai_provider() == "openrouter" else "groq")
    )
    spec = _cloud_provider_spec(resolved_provider)
    label = str(spec["label"])
    api_key = str(spec["api_key"])
    api_key_env = str(spec["api_key_env"])
    base_url = str(spec["base_url"])
    model = str(spec["model"])
    model_env = str(spec["model_env"])
    default_model = str(spec["default_model"])
    timeout_sec = float(spec["timeout"])
    concurrency = int(spec["concurrency"])
    max_tokens_field = str(spec["max_tokens_field"])

    if not api_key:
        raise OllamaError(
            f"{api_key_env} is required when {label} is active. Set {api_key_env} in .env."
        )
    if not model:
        raise OllamaError(
            f"No {label} vision model is configured. Set {model_env} in .env (for example {default_model})."
        )
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        max_tokens_field: max_tokens,
        "messages": messages,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    if resolved_provider == "openrouter":
        payload["reasoning"] = {"enabled": False}
        # Fail closed if no provider meets the privacy requirements.
        payload["provider"] = {"zdr": True, "data_collection": "deny"}
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "User-Agent": "FeelIQ-Timetable-Analyzer/1.0",
        **dict(spec["extra_headers"]),
    }
    max_retries = 4
    response: httpx.Response | None = None
    estimated_tokens = _estimate_groq_tokens(messages, max_tokens)
    rate_lock, call_lock = _provider_rate_state(resolved_provider)
    use_call_lock = concurrency <= 1
    if use_call_lock:
        call_lock.acquire()
    try:
        for attempt in range(max_retries + 1):
            with rate_lock:
                pace_target = _get_pace_until(resolved_provider)
                wait_for = pace_target - time.monotonic()
            if 0 < wait_for <= 70.0:
                time.sleep(wait_for)
                with rate_lock:
                    if _get_pace_until(resolved_provider) <= pace_target:
                        _set_pace_until(resolved_provider, 0.0)
            try:
                with httpx.Client(timeout=timeout_sec) as client:
                    response = client.post(
                        f"{base_url}/chat/completions",
                        json=payload,
                        headers=headers,
                    )
            except httpx.TimeoutException as error:
                raise OllamaError(
                    f"{label} request timed out after {int(timeout_sec)}s at {base_url}."
                ) from error
            except httpx.HTTPError as error:
                raise OllamaError(
                    f"Could not reach {label} API at {base_url}: {error}"
                ) from error

            if response.status_code == 200:
                rem_tok_raw = response.headers.get("x-ratelimit-remaining-tokens", "").strip()
                lim_tok_raw = response.headers.get("x-ratelimit-limit-tokens", "").strip()
                rst_tok = _parse_duration_seconds(response.headers.get("x-ratelimit-reset-tokens", ""))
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
                    with rate_lock:
                        _set_pace_until(
                            resolved_provider,
                            max(_get_pace_until(resolved_provider), time.monotonic() + max(1.0, rst_tok + 0.5)),
                        )
                break

            if response.status_code != 429:
                break

            retry_sec = _parse_duration_seconds(response.headers.get("retry-after", ""))
            reset_tok_sec = _parse_duration_seconds(response.headers.get("x-ratelimit-reset-tokens", ""))
            reset_req_sec = _parse_duration_seconds(response.headers.get("x-ratelimit-reset-requests", ""))
            if reset_req_sec is not None and reset_req_sec > 120.0 and response.headers.get("x-ratelimit-remaining-requests") == "0":
                break
            short_candidates = [sec for sec in (retry_sec, reset_tok_sec) if sec is not None and sec <= 70.0]
            if short_candidates:
                delay = max(short_candidates) + 0.5
            elif retry_sec is not None or reset_tok_sec is not None:
                break
            else:
                delay = min(30.0, 3.0 * (2**attempt))
            wait_seconds = max(1.0, delay)
            if attempt >= max_retries:
                with rate_lock:
                    _set_pace_until(
                        resolved_provider,
                        max(_get_pace_until(resolved_provider), time.monotonic() + wait_seconds),
                    )
                break
            time.sleep(wait_seconds)
    finally:
        if use_call_lock:
            call_lock.release()

    assert response is not None
    if (
        resolved_provider == "openrouter"
        and response.status_code in {400, 422}
        and "reasoning" in response.text.lower()
        and "reasoning" in payload
    ):
        payload = {k: v for k, v in payload.items() if k != "reasoning"}
        with httpx.Client(timeout=timeout_sec) as client:
            response = client.post(f"{base_url}/chat/completions", json=payload, headers=headers)

    if response.status_code in {401, 403}:
        raise OllamaError(f"{label} authentication failed. Check {api_key_env} in .env.")
    if response.status_code == 402:
        detail = _extract_groq_error_message(response)
        raise OllamaError(f"{label} returned HTTP 402 (insufficient credits or quota): {detail}")
    if response.status_code == 404:
        raise OllamaError(
            f"{label} could not find model '{model}'. Check {model_env} in .env."
        )
    if response.status_code == 429:
        detail = _extract_groq_error_message(response)
        raise OllamaError(
            f"{label} API rate limit exceeded: {detail}"
            if detail
            else f"{label} API rate limit exceeded. Wait a moment or lower {resolved_provider.upper()}_CONCURRENCY."
        )
    if response.status_code >= 400:
        detail = response.text[:500]
        raise OllamaError(f"{label} returned HTTP {response.status_code}: {detail}")

    try:
        result = response.json()
    except ValueError as error:
        raise OllamaError(f"{label} returned an unreadable JSON response.") from error
    choices = result.get("choices") if isinstance(result, dict) else None
    if not isinstance(choices, list) or not choices:
        raise OllamaError(f"{label} response did not contain any completion choices.")
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message")
    text = _extract_openai_text(message.get("content") if isinstance(message, dict) else None)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    finish_reason = str(choice.get("finish_reason") or "").strip().lower()
    if not text and finish_reason == "length":
        retry_payload = {**payload, max_tokens_field: max(2048, max_tokens * 4)}
        retry_payload.pop("reasoning", None)
        try:
            with httpx.Client(timeout=timeout_sec) as client:
                retry_resp = client.post(f"{base_url}/chat/completions", json=retry_payload, headers=headers)
            if retry_resp.status_code == 200:
                retry_choices = (retry_resp.json() or {}).get("choices") or []
                if isinstance(retry_choices, list) and retry_choices and isinstance(retry_choices[0], dict):
                    retry_msg = retry_choices[0].get("message")
                    text = _extract_openai_text(retry_msg.get("content") if isinstance(retry_msg, dict) else None)
                    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        except Exception:
            pass
    if not text:
        reason_hint = f" (finish_reason={finish_reason})" if finish_reason else ""
        raise OllamaError(f"{label} returned an empty extraction{reason_hint}.")
    return text


def _call_cloud_cell(cell_image: bytes, provider: Literal["groq", "openrouter"] = "groq") -> str:
    b64_img = base64.b64encode(cell_image).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": EXTRACTION_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64_img}"}},
            ],
        }
    ]
    return _call_openai_chat(messages, max_tokens=1024, provider=provider)


def _call_groq_cell(cell_image: bytes) -> str:
    return _call_cloud_cell(cell_image, provider="groq")


PAGE_EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "faculty": {"type": "array", "items": {"$ref": "#/$defs/faculty"}},
        "subjects": {"type": "array", "items": {"$ref": "#/$defs/subject"}},
        "relationships": {"type": "array", "items": {"$ref": "#/$defs/relationship"}},
        "page_details": {"type": "array", "items": {"$ref": "#/$defs/page_detail"}},
    },
    "required": ["faculty", "subjects", "relationships", "page_details"],
    "additionalProperties": False,
    "$defs": {
        "faculty": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "abbreviation": {"type": "string"},
                "confidence": {"type": "number"},
                "evidence": {"type": "string"},
            },
            "required": ["name", "abbreviation", "confidence", "evidence"],
            "additionalProperties": False,
        },
        "subject": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "code": {"type": "string"},
                "abbreviation": {"type": "string"},
                "confidence": {"type": "number"},
                "evidence": {"type": "string"},
            },
            "required": ["name", "code", "abbreviation", "confidence", "evidence"],
            "additionalProperties": False,
        },
        "relationship": {
            "type": "object",
            "properties": {
                "subject_name": {"type": "string"},
                "subject_code": {"type": "string"},
                "subject_abbreviation": {"type": "string"},
                "faculty_name": {"type": "string"},
                "faculty_abbreviation": {"type": "string"},
                "batch": {"type": "string"},
                "room": {"type": "string"},
                "confidence": {"type": "number"},
                "evidence": {"type": "string"},
            },
            "required": [
                "subject_name",
                "subject_code",
                "subject_abbreviation",
                "faculty_name",
                "faculty_abbreviation",
                "batch",
                "room",
                "confidence",
                "evidence",
            ],
            "additionalProperties": False,
        },
        "page_detail": {
            "type": "object",
            "properties": {
                "class_name": {"type": "string"},
                "stream": {"type": "string"},
                "section": {"type": "string"},
                "semester": {"type": "string"},
                "academic_session": {"type": "string"},
                "room": {"type": "string"},
                "department": {"type": "string"},
                "class_teacher": {"type": "string"},
                "confidence": {"type": "number"},
                "evidence": {"type": "string"},
            },
            "required": [
                "class_name",
                "stream",
                "section",
                "semester",
                "academic_session",
                "room",
                "department",
                "class_teacher",
                "confidence",
                "evidence",
            ],
            "additionalProperties": False,
        },
    },
}


def _parse_faculty_response(content: object) -> dict:
    """Accept JSON, fenced JSON, or a JSON object embedded in model prose."""
    if isinstance(content, dict):
        parsed: object = content
    elif isinstance(content, list):
        if all(isinstance(item, dict) for item in content):
            parsed = {"faculty": content}
        else:
            content = "\n".join(
                str(item.get("text", "")) for item in content if isinstance(item, dict)
            )
            parsed = None
    else:
        parsed = None

    if parsed is None:
        if not isinstance(content, str) or not content.strip():
            raise OllamaError("Ollama returned empty faculty data.")
        candidate = re.sub(r"<think>.*?</think>", "", content.strip(), flags=re.DOTALL).strip()
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE).strip()
        decoder = json.JSONDecoder()
        candidates = [candidate]
        candidates.extend(candidate[index:] for index, char in enumerate(candidate) if char in "{[")
        for fragment in candidates:
            try:
                parsed, _ = decoder.raw_decode(fragment)
                break
            except json.JSONDecodeError:
                continue
        if parsed is None:
            for fragment in candidates:
                try:
                    parsed = ast.literal_eval(fragment)
                    break
                except (SyntaxError, ValueError):
                    continue

    if isinstance(parsed, list) and all(isinstance(item, dict) for item in parsed):
        parsed = {"faculty": parsed}
    if isinstance(parsed, dict):
        for wrapper in ("data", "result", "output"):
            nested = parsed.get(wrapper)
            if isinstance(nested, dict) and "faculty" in nested:
                parsed = nested
                break
        if "faculty" not in parsed and isinstance(parsed.get("faculty_members"), list):
            parsed = {"faculty": parsed["faculty_members"]}
    if not isinstance(parsed, dict) or not isinstance(parsed.get("faculty"), list):
        raise OllamaError("Ollama response did not contain a faculty list. Re-analyze the source page.")
    return parsed


def _extract_page_entities_ollama(image_b64: str, prompt: str) -> dict:
    if not OLLAMA_MODEL:
        raise OllamaError("Set OLLAMA_MODEL to minicpm-v4.6:latest in .env.")
    payload = {
        "model": OLLAMA_MODEL,
        "stream": False,
        "think": False,
        "format": PAGE_EXTRACTION_SCHEMA,
        "options": {"temperature": 0, "num_predict": 4096, "num_ctx": 8192},
        "messages": [{
            "role": "user",
            "content": prompt,
            "images": [image_b64],
        }],
    }
    request = Request(
        f"{OLLAMA_BASE_URL}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=OLLAMA_TIMEOUT_SECONDS) as response:
            response_body = response.read().decode("utf-8")
        result = json.loads(response_body)
        if not isinstance(result, dict):
            raise OllamaError("Ollama returned an invalid chat response envelope.")
        if result.get("error"):
            raise OllamaError(f"Ollama could not analyze the source page: {result['error']}")
        message = result.get("message")
        content = message.get("content") if isinstance(message, dict) else result.get("response")
        return _parse_faculty_response(content)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        if error.code == 404:
            raise OllamaError(f"Ollama could not find model '{OLLAMA_MODEL}'. Run `ollama pull {OLLAMA_MODEL}`. {detail}") from error
        raise OllamaError(f"Ollama returned HTTP {error.code}: {detail}") from error
    except (URLError, TimeoutError, OSError) as error:
        raise OllamaError(f"Could not reach Ollama at {OLLAMA_BASE_URL}. Start Ollama and check OLLAMA_BASE_URL.") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise OllamaError("Ollama returned an invalid whole-page response. Re-analyze the source page.") from error


def _extract_page_entities_cloud(
    image_b64: str,
    prompt: str,
    provider: Literal["groq", "openrouter"] = "groq",
) -> dict:
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": prompt
                    + "\nReturn valid JSON matching keys: faculty, subjects, relationships, page_details.",
                },
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ],
        }
    ]
    strict_format = {
        "type": "json_schema",
        "json_schema": {
            "name": "timetable_page_extraction",
            "strict": True,
            "schema": PAGE_EXTRACTION_SCHEMA,
        },
    }
    try:
        content = _call_openai_chat(messages, max_tokens=1536, response_format=strict_format, provider=provider)
    except OllamaError as err:
        msg = str(err).lower()
        if ("http 400" in msg or "http 422" in msg) and (
            "json_schema" in msg or "response_format" in msg or "structured" in msg
        ):
            try:
                content = _call_openai_chat(
                    messages,
                    max_tokens=1536,
                    response_format={"type": "json_object"},
                    provider=provider,
                )
            except OllamaError as inner_err:
                inner_msg = str(inner_err).lower()
                if ("http 400" in inner_msg or "http 422" in inner_msg) and "response_format" in inner_msg:
                    content = _call_openai_chat(messages, max_tokens=1536, provider=provider)
                else:
                    raise
        else:
            raise
    return _parse_faculty_response(content)


def _extract_page_entities(image: np.ndarray, ocr_layout: dict) -> dict:
    provider = active_ai_provider()
    is_cloud = provider in {"groq", "openrouter"}
    page_img = image
    if is_cloud:
        h, w = image.shape[:2]
        max_side = max(h, w)
        if max_side > 1280:
            scale = 1280.0 / float(max_side)
            page_img = cv2.resize(
                image,
                (max(1, int(w * scale)), max(1, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
    if is_cloud:
        success, encoded = cv2.imencode(".jpg", page_img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    else:
        success, encoded = cv2.imencode(".png", page_img)
    if not success:
        raise OllamaError("Could not encode the original page for whole-page analysis.")
    evidence = {
        "ocr_source": ocr_layout.get("source"),
        "ocr_lines": format_ocr_lines(ocr_layout),
        "layout": ocr_layout.get("layout", {}),
    }
    prompt = (
        "Analyze the complete original source timetable page and extract structured legend and header metadata:\n"
        "1. `page_details`: header/footer details (department, class_name, stream, section, semester, academic_session, room, class_teacher).\n"
        "2. `subjects`: every course/subject in the legend/table (name, code, short timetable abbreviation if visible).\n"
        "3. `faculty`: every distinct instructor/faculty member (name and abbreviation if given; leave unknown field empty).\n"
        "4. `relationships`: subject-to-faculty assignments linking subject_code, subject_name, subject_abbreviation, faculty_name, "
        "faculty_abbreviation, lab batch (e.g. A1/A2/A3), and room if shown.\n"
        "Use the line-by-line OCR text below to read small text accurately and verify against the page image. Return EVERY distinct subject, "
        "faculty member, and batch relationship with confidence from 0 to 1 and a short verbatim evidence snippet.\nSupporting OCR and layout evidence:\n"
        + json.dumps(evidence, ensure_ascii=False)
    )
    image_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
    if provider == "groq":
        return _extract_page_entities_cloud(image_b64, prompt, provider="groq")
    if provider == "openrouter":
        return _extract_page_entities_cloud(image_b64, prompt, provider="openrouter")
    return _extract_page_entities_ollama(image_b64, prompt)


async def extract_page_entities(image: np.ndarray, ocr_layout: dict) -> dict:
    return await asyncio.to_thread(_extract_page_entities, image, ocr_layout)


_GROQ_BATCH_SIZE = 6


def _normalize_cell_text(content: str) -> str:
    cleaned = content.strip()
    if cleaned.lower() in {"[blank]", "blank", "[empty]", "empty"}:
        return ""
    return cleaned


def _build_cell_sheet(batch: list[tuple[int, bytes]]) -> bytes:
    """Pack labeled cell crops into a compact 2-column grid PNG for low-TPM vision batching."""
    cols = 2
    tile_w = 280
    header_h = 24
    pad = 6
    tiles: list[np.ndarray] = []
    for cell_id, png_bytes in batch:
        arr = np.frombuffer(png_bytes, dtype=np.uint8)
        crop = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if crop is None:
            crop = np.full((60, 160, 3), 255, dtype=np.uint8)
        ch, cw = crop.shape[:2]
        inner_max_w = tile_w - 2 * pad
        inner_max_h = 180
        scale = min(
            inner_max_w / float(cw) if cw > inner_max_w else 1.0,
            inner_max_h / float(ch) if ch > inner_max_h else 1.0,
        )
        if scale < 1.0:
            crop = cv2.resize(crop, (max(1, int(cw * scale)), max(1, int(ch * scale))), interpolation=cv2.INTER_AREA)
            ch, cw = crop.shape[:2]
        tile_h = header_h + ch + pad * 2
        tile = np.full((tile_h, tile_w, 3), 255, dtype=np.uint8)
        cv2.rectangle(tile, (0, 0), (tile_w - 1, header_h), (24, 32, 48), thickness=-1)
        cv2.putText(
            tile,
            f"ID={cell_id}",
            (8, header_h - 7),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )
        tile[header_h + pad : header_h + pad + ch, pad : pad + cw] = crop
        cv2.rectangle(tile, (0, 0), (tile_w - 1, tile_h - 1), (40, 40, 40), thickness=1)
        tiles.append(tile)

    gap = 10
    rows_count = (len(tiles) + cols - 1) // cols
    row_heights = [
        max(tiles[r * cols + c].shape[0] for c in range(cols) if r * cols + c < len(tiles))
        for r in range(rows_count)
    ]
    sheet_w = gap + cols * (tile_w + gap)
    sheet_h = gap + sum(h + gap for h in row_heights)
    sheet = np.full((sheet_h, sheet_w, 3), 245, dtype=np.uint8)
    y_cursor = gap
    for r in range(rows_count):
        for c in range(cols):
            idx = r * cols + c
            if idx >= len(tiles):
                break
            t = tiles[idx]
            x_cursor = gap + c * (tile_w + gap)
            sheet[y_cursor : y_cursor + t.shape[0], x_cursor : x_cursor + tile_w] = t
        y_cursor += row_heights[r] + gap
    ok, encoded = cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise OllamaError("Could not encode batched cell sheet PNG.")
    return encoded.tobytes()


def _parse_batch_transcriptions(raw: str, expected_ids: set[int]) -> dict[int, str]:
    candidate = re.sub(r"<think>.*?</think>", "", raw.strip(), flags=re.DOTALL).strip()
    candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE).strip()
    parsed: Any = None
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        for idx, ch in enumerate(candidate):
            if ch in "{[":
                try:
                    parsed, _ = json.JSONDecoder().raw_decode(candidate[idx:])
                    break
                except json.JSONDecodeError:
                    continue
    items: list[Any] = []
    if isinstance(parsed, dict):
        if isinstance(parsed.get("cells"), list):
            items = parsed["cells"]
        elif isinstance(parsed.get("items"), list):
            items = parsed["items"]
    elif isinstance(parsed, list):
        items = parsed
    out: dict[int, str] = {}
    for entry in items:
        if not isinstance(entry, dict) or "id" not in entry:
            continue
        try:
            cid = int(entry["id"])
        except (TypeError, ValueError):
            continue
        if cid in expected_ids:
            out[cid] = _normalize_cell_text(str(entry.get("text") or ""))
    return out


def _transcribe_cloud_batch(
    batch: list[tuple[int, bytes]],
    provider: Literal["groq", "openrouter"] = "groq",
) -> dict[int, str]:
    sheet_bytes = _build_cell_sheet(batch)
    b64_sheet = base64.b64encode(sheet_bytes).decode("ascii")
    expected = [cid for cid, _ in batch]
    prompt = (
        "This image contains timetable cells inside bordered boxes labeled with headers like ID=0, ID=1, etc.\n"
        f"For each cell ID in {expected}, transcribe the exact text inside that cell box (do NOT include the ID=... header label). "
        "Preserve punctuation and use \\n for line breaks inside a cell. If blank or unclear, use an empty string \"\".\n"
        "Return strict JSON matching: {\"cells\": [{\"id\": 0, \"text\": \"...\"}]}"
    )
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_sheet}"}},
            ],
        }
    ]
    try:
        raw = _call_openai_chat(
            messages,
            max_tokens=512,
            response_format={"type": "json_object"},
            provider=provider,
        )
    except OllamaError as err:
        msg = str(err).lower()
        if ("http 400" in msg or "http 422" in msg) and "response_format" in msg:
            raw = _call_openai_chat(messages, max_tokens=512, provider=provider)
        else:
            raise
    parsed = _parse_batch_transcriptions(raw, set(expected))
    for cid, cell_image in batch:
        if cid not in parsed:
            parsed[cid] = _normalize_cell_text(_call_cloud_cell(cell_image, provider=provider))
    return parsed


def _transcribe_cells(
    image: np.ndarray,
    cells: list[GridCell],
    prefilled_texts: dict[int, str] | None = None,
) -> str:
    prefilled = prefilled_texts or {}
    blank_ids: list[int] = []
    visible_cells: list[tuple[int, bytes]] = []
    texts: dict[int, str] = {}
    for cell_id, cell in enumerate(cells):
        if cell_id in prefilled:
            texts[cell_id] = prefilled[cell_id]
            continue
        cell_image, visible_text = _cell_crop(image, cell)
        if visible_text:
            visible_cells.append((cell_id, cell_image))
        else:
            blank_ids.append(cell_id)

    for cell_id in blank_ids:
        texts[cell_id] = ""
    visible_ids = [cell_id for cell_id, _ in visible_cells]

    provider = active_ai_provider()
    concurrency = active_ai_concurrency()
    if provider in {"groq", "openrouter"} and len(visible_cells) > 1:
        cloud_provider: Literal["groq", "openrouter"] = "openrouter" if provider == "openrouter" else "groq"
        batches = [
            visible_cells[i : i + _GROQ_BATCH_SIZE]
            for i in range(0, len(visible_cells), _GROQ_BATCH_SIZE)
        ]
        if concurrency > 1 and len(batches) > 1:
            with ThreadPoolExecutor(max_workers=min(concurrency, len(batches))) as executor:
                for batch_map in executor.map(
                    lambda item: _transcribe_cloud_batch(item, provider=cloud_provider),
                    batches,
                ):
                    texts.update(batch_map)
        else:
            for batch in batches:
                texts.update(_transcribe_cloud_batch(batch, provider=cloud_provider))
    else:
        if provider == "openrouter":
            call_cell = lambda cell_img: _call_cloud_cell(cell_img, provider="openrouter")
        elif provider == "groq":
            call_cell = _call_groq_cell
        else:
            call_cell = _call_ollama

        def _transcribe_single(item: tuple[int, bytes]) -> tuple[int, str]:
            cell_id, cell_image = item
            return cell_id, _normalize_cell_text(call_cell(cell_image))

        if concurrency > 1 and len(visible_cells) > 1:
            with ThreadPoolExecutor(max_workers=min(concurrency, len(visible_cells))) as executor:
                for cell_id, content in executor.map(_transcribe_single, visible_cells):
                    texts[cell_id] = content
        else:
            for cell_id, content in map(_transcribe_single, visible_cells):
                texts[cell_id] = content

    result = {
        "texts": [{"id": cell_id, "text": texts[cell_id]} for cell_id in sorted(texts)],
        "visible_ids": visible_ids,
    }
    return json.dumps(result, ensure_ascii=False)


async def extract_cell_texts(
    image: np.ndarray,
    cells: list[GridCell],
    prefilled_texts: dict[int, str] | None = None,
) -> str:
    return await asyncio.to_thread(_transcribe_cells, image, cells, prefilled_texts)


async def ollama_status() -> dict:
    try:
        provider = active_ai_provider()
    except OllamaError as err:
        return {
            "ai_provider": "invalid",
            "provider_reachable": False,
            "ollama_reachable": False,
            "groq_reachable": False,
            "openrouter_reachable": False,
            "base_url": None,
            "configured_model": None,
            "installed_models": [],
            "error": str(err),
        }

    if provider in {"groq", "openrouter"}:
        cloud_provider: Literal["groq", "openrouter"] = "openrouter" if provider == "openrouter" else "groq"
        spec = _cloud_provider_spec(cloud_provider)
        api_key = str(spec["api_key"])
        base_url = str(spec["base_url"])
        model = str(spec["model"])
        extra_headers = dict(spec["extra_headers"])

        def read_cloud_models() -> list[str] | None:
            if not api_key:
                return None
            try:
                with httpx.Client(timeout=3.0) as client:
                    resp = client.get(
                        f"{base_url}/models",
                        headers={
                            "Authorization": f"Bearer {api_key}",
                            "User-Agent": "FeelIQ-Timetable-Analyzer/1.0",
                            **extra_headers,
                        },
                    )
                if resp.status_code != 200:
                    return None
                payload = resp.json()
                return [
                    str(item.get("id"))
                    for item in (payload.get("data") or [])
                    if isinstance(item, dict) and item.get("id")
                ]
            except Exception:
                return None

        models = await asyncio.to_thread(read_cloud_models)
        reachable = models is not None
        status_payload: dict[str, Any] = {
            "ai_provider": cloud_provider,
            "provider_reachable": reachable,
            "ollama_reachable": False,
            "groq_reachable": reachable if cloud_provider == "groq" else False,
            "openrouter_reachable": reachable if cloud_provider == "openrouter" else False,
            "base_url": base_url,
            "configured_model": model or None,
            "installed_models": models or [],
        }
        if cloud_provider == "groq":
            status_payload["groq_api_key_configured"] = bool(api_key)
        else:
            status_payload["openrouter_api_key_configured"] = bool(api_key)
        return status_payload

    def read_models() -> list[str] | None:
        request = Request(f"{OLLAMA_BASE_URL}/api/tags", method="GET")
        try:
            with urlopen(request, timeout=2) as response:
                result = json.loads(response.read().decode("utf-8"))
            return [model.get("name", "") for model in result.get("models", []) if model.get("name")]
        except Exception:
            return None

    models = await asyncio.to_thread(read_models)
    return {
        "ai_provider": "ollama",
        "provider_reachable": models is not None,
        "ollama_reachable": models is not None,
        "groq_reachable": False,
        "openrouter_reachable": False,
        "base_url": OLLAMA_BASE_URL,
        "configured_model": OLLAMA_MODEL or None,
        "installed_models": models or [],
    }
