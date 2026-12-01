"""Adaptador mínimo para a API nativa de chat do Ollama."""

from __future__ import annotations

import os

import httpx


def _base_url() -> str:
    return (os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_URL") or "").strip().rstrip("/")


def gerar_texto(prompt: str, modelo: str, timeout: float | None = None) -> str:
    """Gera texto via Ollama e deixa erros de rede/HTTP chegarem ao fallback."""
    base_url = _base_url()
    if not base_url:
        raise RuntimeError("OLLAMA_BASE_URL ou OLLAMA_URL não configurado")
    limite = timeout if timeout is not None else float(os.getenv("OLLAMA_TIMEOUT", "180"))
    resposta = httpx.post(
        f"{base_url}/api/chat",
        json={
            "model": modelo,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
        },
        timeout=limite,
    )
    resposta.raise_for_status()
    dados = resposta.json()
    conteudo = ((dados.get("message") or {}).get("content") or "").strip()
    if not conteudo:
        raise RuntimeError("Resposta vazia do Ollama")
    return conteudo
