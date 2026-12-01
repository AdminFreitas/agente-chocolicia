import json
from pathlib import Path

import pytest

import services.llm_service as root_llm
import agente_receitas.services.llm_service as package_llm


@pytest.mark.parametrize("module, catalog", [
    (root_llm, Path("config/modelos_aprovados.json")),
    (package_llm, Path("agente_receitas/config/modelos_aprovados.json")),
])
def test_ordem_efetiva_dos_providers(module, catalog, monkeypatch):
    dados = json.loads(catalog.read_text(encoding="utf-8"))
    monkeypatch.setattr(module, "FALLBACK_ORDER", "gemini,groq,openrouter,ollama")
    monkeypatch.setattr(module, "_chave_provedor", lambda provider: "local" if provider == "ollama" else "cloud")
    assert [item["provedor"] for item in module._ordenar_modelos_por_fallback(dados["criacao"])] == [
        "gemini", "groq", "openrouter", "ollama"
    ]


@pytest.mark.parametrize("module", [root_llm, package_llm])
def test_ollama_so_elegivel_com_endpoint(module, monkeypatch):
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    monkeypatch.setattr(module, "OLLAMA_BASE_URL", "")
    assert module._chave_provedor("ollama") is None
    monkeypatch.setenv("OLLAMA_URL", "http://localhost:11434")
    assert module._chave_provedor("ollama") == "http://localhost:11434"
