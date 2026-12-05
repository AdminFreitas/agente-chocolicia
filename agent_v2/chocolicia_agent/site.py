from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import httpx

from .retry import retry_call
from .settings import Settings


class SiteAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


def slugify(value: str) -> str:
    import unicodedata
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", ascii_text)).strip("-")


def _idempotency_key(kind: str, title: str, payload: dict[str, Any]) -> str:
    stable = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256((kind + "|" + title.casefold() + "|" + stable).encode("utf-8")).hexdigest()
    return f"chocolicia-v2-{kind}-{digest[:48]}"


def publish(settings: Settings, kind: str, payload: dict[str, Any], timeout: float = 45.0) -> dict[str, Any]:
    if kind not in {"recipe", "tip"}:
        raise ValueError("kind deve ser recipe ou tip.")
    endpoint = "/api/recipes" if kind == "recipe" else "/api/tips"
    title = str(payload.get("title", "")).strip()
    if not title:
        raise SiteAPIError("O payload não possui título.")

    body = dict(payload)
    body["agentIdempotencyKey"] = body.get("agentIdempotencyKey") or _idempotency_key(kind, title, body)

    def send() -> httpx.Response:
        response = httpx.post(
            settings.site_base_url + endpoint,
            headers={
                "Authorization": f"Bearer {settings.site_token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=timeout,
        )
        if response.status_code not in {200, 201}:
            try:
                details = response.json()
            except ValueError:
                details = response.text[:1000]
            error = httpx.HTTPStatusError(
                f"API Chocolícia HTTP {response.status_code}: {details}",
                request=response.request, response=response,
            )
            raise error
        return response

    response = retry_call(send, attempts=3)
    try:
        data = response.json()
    except ValueError as exc:
        raise SiteAPIError("A API respondeu sucesso sem JSON válido.", response.status_code) from exc
    if not isinstance(data, dict):
        raise SiteAPIError("A API respondeu sucesso com formato inesperado.", response.status_code)
    data["_http_status"] = response.status_code
    data["_idempotency_key"] = body["agentIdempotencyKey"]
    return data
