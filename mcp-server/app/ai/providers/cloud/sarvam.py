from __future__ import annotations

import time
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from ..base import ModelDescriptor, ProviderError
from ..openai_compat import OpenAICompatibleProvider, infer_model_capabilities


_DOCUMENTED_SARVAM_MODELS: tuple[tuple[str, str, dict[str, bool], int | None], ...] = (
    (
        "sarvam-m",
        "Sarvam M",
        {
            "text": True,
            "vision": False,
            "pdf": False,
            "json_output": True,
            "function_calling": False,
            "embeddings": False,
            "reasoning": True,
            "ocr": False,
        },
        32768,
    ),
    (
        "sarvam-document-intelligence",
        "Sarvam Document Intelligence",
        {
            "text": False,
            "vision": True,
            "pdf": True,
            "json_output": False,
            "function_calling": False,
            "embeddings": False,
            "reasoning": False,
            "ocr": True,
        },
        None,
    ),
)

_COMPLETED_JOB_STATES = {"completed", "succeeded", "done", "partially_completed"}
_FAILED_JOB_STATES = {"failed", "error", "cancelled", "canceled"}


def _is_same_origin(target_url: str, base_url: str) -> bool:
    """Return True only when target_url is an absolute URL sharing exact scheme and netloc with base_url."""
    target = urlsplit(target_url.strip())
    base = urlsplit(base_url.strip())
    if not target.scheme or not target.netloc:
        return False
    return (
        target.scheme.lower() == base.scheme.lower()
        and target.netloc.lower() == base.netloc.lower()
    )


class SarvamProvider(OpenAICompatibleProvider):
    """Cloud provider adapter for Sarvam AI chat completions and Document Intelligence."""

    provider_type: str = "sarvam"
    category: Literal["local", "cloud"] = "cloud"
    default_base_url: str = "https://api.sarvam.ai/v1"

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
        super().__init__(
            provider_record,
            provider_id=provider_id,
            provider_type=provider_type or self.provider_type,
            category="cloud",
            base_url=base_url,
            api_key=api_key,
            selected_model=selected_model,
            extra_headers=extra_headers,
            settings=settings,
            timeout_seconds=timeout_seconds,
            max_tokens_field=max_tokens_field,
            transport=transport,
        )
        self.category = "cloud"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = super()._headers(extra)
        cleaned_key = (self.api_key or "").strip()
        if cleaned_key and "api-subscription-key" not in {k.lower() for k in headers}:
            headers["api-subscription-key"] = cleaned_key
        return headers

    def _multipart_headers(self) -> dict[str, str]:
        return {
            key: value
            for key, value in self._headers().items()
            if key.lower() != "content-type"
        }

    def list_models(self) -> list[ModelDescriptor]:
        if not self.base_url:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )
        if not (self.api_key or "").strip():
            raise ProviderError(
                f"{self.provider_type} API key is required.",
                failure_kind="auth_error",
                provider_type=self.provider_type,
                status_code=401,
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

        if response.status_code in {404, 405}:
            descriptors: list[ModelDescriptor] = []
            for model_id, display_name, caps, ctx in _DOCUMENTED_SARVAM_MODELS:
                self._capabilities_cache[model_id] = dict(caps)
                descriptors.append(
                    ModelDescriptor(
                        model_id=model_id,
                        display_name=display_name,
                        capabilities=dict(caps),
                        context_length=ctx,
                        pricing={"is_free": False},
                    )
                )
            return descriptors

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

        raw_models = (
            data.get("data") or data.get("models")
            if isinstance(data, dict)
            else data
        )
        if not isinstance(raw_models, list):
            raise ProviderError(
                f"{self.provider_type} /models payload did not contain a model list.",
                failure_kind="invalid_response",
                provider_type=self.provider_type,
            )

        descriptors = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or item.get("name") or "").strip()
            if not model_id:
                continue
            caps = infer_model_capabilities(model_id, item)
            self._capabilities_cache[model_id] = caps
            ctx = item.get("context_length")
            descriptors.append(
                ModelDescriptor(
                    model_id=model_id,
                    display_name=str(item.get("name") or model_id).strip(),
                    capabilities=caps,
                    context_length=int(ctx) if isinstance(ctx, (int, float)) else None,
                    pricing={"is_free": False},
                )
            )
        return descriptors

    def _request_or_raise(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        **kwargs: Any,
    ) -> httpx.Response:
        try:
            response = client.request(method, url, headers=headers, **kwargs)
        except Exception as exc:
            raise self.map_transport_exception(
                exc,
                provider_type=self.provider_type,
                base_url=self.base_url,
                timeout_seconds=self.timeout_seconds,
            ) from exc
        if response.status_code >= 400:
            raise self.map_http_error(response, provider_type=self.provider_type)
        return response

    @staticmethod
    def _parse_json_dict(response: httpx.Response, context: str, provider_type: str) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"{provider_type} returned invalid JSON during {context}.",
                failure_kind="invalid_response",
                provider_type=provider_type,
            ) from exc
        if not isinstance(data, dict):
            raise ProviderError(
                f"{provider_type} returned a non-object payload during {context}.",
                failure_kind="invalid_response",
                provider_type=provider_type,
            )
        return data

    def parse_document(
        self,
        file_bytes: bytes,
        *,
        mime_type: str = "application/pdf",
        filename: str = "document.pdf",
    ) -> dict[str, Any]:
        """Run Sarvam Document Intelligence async job (create -> upload -> poll -> download)."""
        doc_base = str(self.settings.get("document_base_url") or self.base_url).strip().rstrip("/")
        if not doc_base:
            raise ProviderError(
                f"No base_url configured for {self.provider_type}.",
                failure_kind="unavailable",
                provider_type=self.provider_type,
            )

        language = str(self.settings.get("document_language") or "en-IN")
        poll_interval = float(self.settings.get("poll_interval_seconds", 0.5))
        max_wait = float(self.settings.get("document_timeout_seconds", self.timeout_seconds))
        deadline = time.monotonic() + max_wait

        with self._build_client(self.timeout_seconds) as client:
            # 1. Create document intelligence job
            create_resp = self._request_or_raise(
                client,
                "POST",
                f"{doc_base}/document-intelligence/jobs",
                headers=self._headers(),
                json={
                    "job_parameters": {
                        "language": language,
                        "output_format": "md",
                    }
                },
            )
            create_data = self._parse_json_dict(create_resp, "job creation", self.provider_type)
            job_id = str(create_data.get("job_id") or create_data.get("id") or "").strip()
            if not job_id:
                raise ProviderError(
                    f"{self.provider_type} job creation did not return a job_id.",
                    failure_kind="invalid_response",
                    provider_type=self.provider_type,
                )

            # 2. Upload source document bytes
            upload_url = create_data.get("upload_url")
            if isinstance(upload_url, str) and upload_url.strip():
                self._request_or_raise(
                    client,
                    "PUT",
                    upload_url.strip(),
                    headers={"Content-Type": mime_type},
                    content=file_bytes,
                )
            else:
                self._request_or_raise(
                    client,
                    "POST",
                    f"{doc_base}/document-intelligence/jobs/{job_id}/files",
                    headers=self._multipart_headers(),
                    files={"file": (filename, file_bytes, mime_type)},
                )

            # 3. Poll job status until completed or failed
            status_data: dict[str, Any] = {}
            while True:
                status_resp = self._request_or_raise(
                    client,
                    "GET",
                    f"{doc_base}/document-intelligence/jobs/{job_id}",
                    headers=self._headers(),
                )
                status_data = self._parse_json_dict(status_resp, "job status poll", self.provider_type)
                state = str(
                    status_data.get("job_state") or status_data.get("status") or ""
                ).strip().lower()
                if state in _COMPLETED_JOB_STATES:
                    break
                if state in _FAILED_JOB_STATES:
                    err_detail = str(
                        status_data.get("error_message")
                        or status_data.get("error")
                        or f"job state '{state}'"
                    )
                    raise ProviderError(
                        f"{self.provider_type} document job {job_id} failed: {err_detail}",
                        failure_kind="invalid_response",
                        provider_type=self.provider_type,
                    )
                if time.monotonic() >= deadline:
                    raise ProviderError(
                        f"{self.provider_type} document job {job_id} timed out after {int(max_wait)}s.",
                        failure_kind="timeout",
                        provider_type=self.provider_type,
                    )
                if poll_interval > 0:
                    time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))

            # 4. Extract inline result or fetch download payload
            result_payload: dict[str, Any] | None = None
            if any(k in status_data for k in ("markdown", "pages", "content")):
                result_payload = status_data
            else:
                download_url = status_data.get("download_url") or status_data.get("output_url")
                if isinstance(download_url, str) and download_url.strip():
                    dl_target = download_url.strip()
                    dl_headers = self._headers() if _is_same_origin(dl_target, doc_base) else {}
                    dl_resp = self._request_or_raise(
                        client,
                        "GET",
                        dl_target,
                        headers=dl_headers,
                    )
                else:
                    dl_url = f"{doc_base}/document-intelligence/jobs/{job_id}/download"
                    try:
                        dl_resp = client.get(dl_url, headers=self._headers())
                    except Exception as exc:
                        raise self.map_transport_exception(
                            exc,
                            provider_type=self.provider_type,
                            base_url=doc_base,
                            timeout_seconds=self.timeout_seconds,
                        ) from exc
                    if dl_resp.status_code == 404:
                        dl_resp = self._request_or_raise(
                            client,
                            "GET",
                            f"{doc_base}/document-intelligence/jobs/{job_id}/output",
                            headers=self._headers(),
                        )
                    elif dl_resp.status_code >= 400:
                        raise self.map_http_error(dl_resp, provider_type=self.provider_type)

                try:
                    parsed = dl_resp.json()
                    if isinstance(parsed, dict):
                        result_payload = parsed
                    elif isinstance(parsed, list):
                        result_payload = {"pages": parsed}
                except ValueError:
                    result_payload = {"markdown": dl_resp.text}

            payload = result_payload or {}
            markdown = str(
                payload.get("markdown") or payload.get("content") or payload.get("text") or ""
            ).strip()
            raw_pages = payload.get("pages")
            if isinstance(raw_pages, list):
                pages = raw_pages
            elif markdown:
                pages = [{"page": 1, "markdown": markdown}]
            else:
                pages = []

            if not markdown and pages:
                markdown = "\n\n".join(
                    str(p.get("markdown") or p.get("content") or p.get("text") or "")
                    if isinstance(p, dict)
                    else str(p or "")
                    for p in pages
                ).strip()

            return {
                "markdown": markdown,
                "pages": pages,
                "provider_type": self.provider_type,
                "job_id": job_id,
            }
