"""Cliente resiliente de texto para provedores configurados como gratuitos.

O modelo e a ordem são lidos do catálogo já mantido no repositório. O módulo
não registra URLs com chaves, cabeçalhos Authorization nem corpos secretos.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import httpx


class ProviderExhausted(RuntimeError):
    pass


DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "config" / "modelos_aprovados.json"


def _catalog(path: Path = DEFAULT_CATALOG) -> list[dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("criacao", [])
    return [item for item in items if item.get("provedor") in {"gemini", "groq", "openrouter"} and item.get("modelo")]


def _key(provider: str) -> str:
    names = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
    return os.getenv(names[provider], "").strip()


def _request(provider: str, model: str, prompt: str, api_key: str, timeout: float) -> str:
    with httpx.Client(timeout=timeout) as client:
        if provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            response = client.post(url, params={"key": api_key}, json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            })
            response.raise_for_status()
            data = response.json()
            return data["candidates"][0]["content"]["parts"][0]["text"]
        url = "https://api.groq.com/openai/v1/chat/completions" if provider == "groq" else "https://openrouter.ai/api/v1/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        if provider == "openrouter":
            headers["HTTP-Referer"] = "https://www.chocolicia.site"
            headers["X-Title"] = "Agente Chocolicia"
        response = client.post(url, headers=headers, json={
            "model": model,
            "messages": [{"role": "system", "content": "Responda somente com um objeto JSON válido."},
                         {"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0.7,
        })
        response.raise_for_status()
        return str(response.json()["choices"][0]["message"]["content"])


def _to_json_object(text: str) -> dict[str, Any]:
    from json_repair import repair_json
    value = repair_json(text.strip(), return_objects=True)
    if not isinstance(value, dict):
        raise ValueError("A resposta do provedor não contém um objeto JSON.")
    return value


def generate_json(prompt: str, *, catalog_path: Path = DEFAULT_CATALOG,
                  request_fn=_request, timeout: float = 60.0) -> tuple[dict[str, Any], dict[str, str]]:
    """Tenta os provedores na ordem do catálogo; 429 troca imediatamente de provedor."""
    errors: list[str] = []
    for item in _catalog(catalog_path):
        provider, model = item["provedor"], item["modelo"]
        api_key = _key(provider)
        if not api_key:
            errors.append(f"{provider}: chave ausente")
            continue
        for attempt in range(2):
            try:
                raw = request_fn(provider, model, prompt, api_key, timeout)
                parsed = _to_json_object(raw)
                return parsed, {"provider": provider, "model": model}
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                errors.append(f"{provider}: HTTP {status}")
                if status in {400, 401, 403, 404} or status == 429:
                    break
                if status not in {408, 425, 500, 502, 503, 504}:
                    break
                if attempt == 0:
                    time.sleep(1.5)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                errors.append(f"{provider}: {type(exc).__name__}")
                if attempt == 0:
                    time.sleep(1.0)
            except Exception as exc:
                # Falha inesperada em SDK/transporte também aciona o próximo provedor.
                # O texto da exceção pode conter dados internos; registrar só o tipo.
                errors.append(f"{provider}: falha ({type(exc).__name__})")
                break
    raise ProviderExhausted("Todos os provedores disponíveis falharam: " + "; ".join(errors))
