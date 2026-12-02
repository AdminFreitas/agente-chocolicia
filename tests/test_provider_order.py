import json
from pathlib import Path

import pytest

import services.llm_service as root_llm
import agente_receitas.services.llm_service as package_llm


@pytest.mark.parametrize("module, catalog", [
    (root_llm, Path("config/modelos_aprovados.json")),
    (package_llm, Path("agente_receitas/config/modelos_aprovados.json")),
])
def test_ordem_efetiva_dos_providers_em_nuvem(module, catalog, monkeypatch):
    dados = json.loads(catalog.read_text(encoding="utf-8"))
    monkeypatch.setattr(module, "FALLBACK_ORDER", "gemini,groq,openrouter")
    monkeypatch.setattr(module, "_chave_provedor", lambda provider: "cloud")
    assert [item["provedor"] for item in module._ordenar_modelos_por_fallback(dados["criacao"])] == [
        "gemini", "groq", "openrouter"
    ]
    assert all(item["provedor"] != "ollama" for tarefa in dados.values() for item in tarefa)
