"""Cliente HTTP mínimo para publicar conteúdo na API oficial do site."""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

import httpx

from .contracts import validate_recipe, validate_tip


class SitePublishError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None, response: Any = None):
        super().__init__(message)
        self.status_code = status_code
        self.response = response


class SiteClient:
    def __init__(self, base_url: str | None = None, token: str | None = None, timeout: float = 45.0):
        self.base_url = (base_url or os.getenv("SITE_BASE_URL") or "https://www.chocolicia.site").rstrip("/")
        self.token = token or os.getenv("RECIPES_AGENT_TOKEN")
        self.timeout = timeout
        if not self.token:
            raise SitePublishError("RECIPES_AGENT_TOKEN não configurado.")
        if not self.base_url.startswith("https://"):
            raise SitePublishError("SITE_BASE_URL precisa usar HTTPS.")

    def _post(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Idempotency-Key": str(payload["agentIdempotencyKey"]),
        }
        try:
            response = httpx.post(self.base_url + endpoint, headers=headers, json=payload,
                                  timeout=self.timeout, follow_redirects=False)
        except httpx.HTTPError as exc:
            raise SitePublishError(f"Falha de transporte ao publicar em {endpoint}: {type(exc).__name__}.") from exc
        try:
            data = response.json()
        except ValueError:
            data = {"raw": response.text[:1000]}
        if response.status_code not in (200, 201):
            detail = data.get("error") or data.get("message") or data.get("code") or "resposta sem detalhe"
            raise SitePublishError(f"API {endpoint} respondeu HTTP {response.status_code}: {detail}", response.status_code, data)
        if response.status_code == 200 and not (data.get("idempotent") is True or response.headers.get("Idempotent-Replay") == "true"):
            raise SitePublishError("HTTP 200 sem confirmação explícita de idempotência; publicação não comprovada.", 200, data)
        return {"http_status": response.status_code, "idempotent": response.status_code == 200, "data": data}

    def publish_recipe(self, payload: dict[str, Any]) -> dict[str, Any]:
        validate_recipe(payload)
        return self._post("/api/recipes", payload)

    def publish_tip(self, payload: dict[str, Any]) -> dict[str, Any]:
        validate_tip(payload)
        return self._post("/api/tips", payload)


def stable_idempotency_key(kind: str, topic: str, content: dict[str, Any]) -> str:
    canonical = json.dumps({"kind": kind, "topic": topic, "content": content}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"chocolicia-{kind}-{digest[:48]}"
