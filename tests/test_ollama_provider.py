import httpx
import pytest

import integration.ollama_provider as ollama


def _response(status=200, payload=None):
    return httpx.Response(status, json=payload or {}, request=httpx.Request("POST", "http://ollama/api/chat"))


def test_resposta_valida(monkeypatch):
    chamadas = []
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama/")
    monkeypatch.setattr(ollama.httpx, "post", lambda url, **kwargs: (chamadas.append((url, kwargs)) or _response(payload={"message": {"content": "  ok  "}})))
    assert ollama.gerar_texto("p", "qwen2.5:3b") == "ok"
    assert chamadas[0][0] == "http://ollama/api/chat"
    assert chamadas[0][1]["json"]["stream"] is False


def test_resposta_vazia_rejeitada(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama")
    monkeypatch.setattr(ollama.httpx, "post", lambda *args, **kwargs: _response(payload={"message": {"content": ""}}))
    with pytest.raises(RuntimeError, match="Resposta vazia"):
        ollama.gerar_texto("p", "qwen2.5:3b")


def test_falha_http_propagada(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://ollama")
    monkeypatch.setattr(ollama.httpx, "post", lambda *args, **kwargs: _response(503, {"error": "down"}))
    with pytest.raises(httpx.HTTPStatusError):
        ollama.gerar_texto("p", "qwen2.5:3b")


def test_endpoint_ausente(monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    with pytest.raises(RuntimeError, match="não configurado"):
        ollama.gerar_texto("p", "qwen2.5:3b")
