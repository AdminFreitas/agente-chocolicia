from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

import httpx
from json_repair import repair_json

from .retry import retry_call
from .settings import Settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    name: str
    endpoint: str
    api_key: str
    model: str
    kind: str


def configured_providers(settings: Settings) -> list[Provider]:
    providers: list[Provider] = []
    if settings.gemini_api_key:
        providers.append(Provider(
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/models/" + settings.gemini_model + ":generateContent",
            settings.gemini_api_key, settings.gemini_model, "gemini",
        ))
    if settings.groq_api_key:
        providers.append(Provider(
            "groq", "https://api.groq.com/openai/v1/chat/completions",
            settings.groq_api_key, settings.groq_model, "openai",
        ))
    if settings.openrouter_api_key:
        providers.append(Provider(
            "openrouter", "https://openrouter.ai/api/v1/chat/completions",
            settings.openrouter_api_key, settings.openrouter_model, "openai",
        ))
    return providers


def _request(provider: Provider, prompt: str, timeout: float) -> str:
    headers = {"Content-Type": "application/json"}
    if provider.kind == "gemini":
        url = provider.endpoint + "?key=" + provider.api_key
        body = {
            "systemInstruction": {"parts": [{"text": "Responda em português brasileiro. Quando solicitado, retorne somente JSON válido."}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
        }
    else:
        url = provider.endpoint
        headers["Authorization"] = f"Bearer {provider.api_key}"
        body = {
            "model": provider.model,
            "temperature": 0.7,
            "messages": [
                {"role": "system", "content": "Responda em português brasileiro. Retorne somente JSON válido."},
                {"role": "user", "content": prompt},
            ],
        }
        if provider.name == "groq":
            body["response_format"] = {"type": "json_object"}

    def send() -> str:
        response = httpx.post(url, headers=headers, json=body, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        if provider.kind == "gemini":
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            result = "\n".join(str(part.get("text", "")) for part in parts)
        else:
            result = data.get("choices", [{}])[0].get("message", {}).get("content") or ""
        if not result.strip():
            raise LLMError(f"{provider.name}: resposta vazia.")
        return result

    return retry_call(send, attempts=3)


def parse_json_object(raw: str) -> dict[str, Any]:
    text = raw.strip()
    text = re.sub(r"^\x60{3}(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*\x60{3}$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise LLMError("O provedor não retornou um objeto JSON.")
    try:
        parsed = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        parsed = repair_json(text[start:end + 1], return_objects=True)
    if not isinstance(parsed, dict):
        raise LLMError("A resposta recuperada não é um objeto JSON.")
    return parsed


def generate_json(settings: Settings, prompt: str) -> tuple[dict[str, Any], str]:
    failures: list[str] = []
    for provider in configured_providers(settings):
        try:
            raw = _request(provider, prompt, settings.request_timeout_seconds)
            return parse_json_object(raw), provider.name
        except Exception as exc:
            logger.warning("Provedor %s indisponível: %s", provider.name, type(exc).__name__)
            failures.append(f"{provider.name}: {type(exc).__name__}")
    raise LLMError("Todos os provedores configurados falharam: " + "; ".join(failures))
