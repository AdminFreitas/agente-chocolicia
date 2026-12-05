from __future__ import annotations

import httpx

from .retry import retry_call
from .settings import Settings


SENSITIVE_TERMS = (
    "conservação", "conservar", "validade", "prazo de validade", "armazenamento",
    "temperatura segura", "contaminação", "segurança alimentar", "intoxicação alimentar",
    "refrigeração", "congelamento", "descongelamento",
)


def needs_technical_source(text: str) -> bool:
    normalized = text.casefold()
    return any(term in normalized for term in SENSITIVE_TERMS)


def research_if_needed(settings: Settings, text: str) -> list[dict[str, str]]:
    """Pesquisa só quando o conteúdo aborda conservação, validade ou segurança alimentar."""
    if not needs_technical_source(text):
        return []
    if not settings.tavily_api_key:
        raise RuntimeError(
            "O tema contém orientação de conservação/validade/segurança alimentar, "
            "mas TAVILY_API_KEY não está configurada."
        )

    def search() -> list[dict[str, str]]:
        response = httpx.post(
            "https://api.tavily.com/search",
            json={
                "api_key": settings.tavily_api_key,
                "query": text[:700] + " orientações técnicas oficiais Brasil",
                "search_depth": "basic",
                "max_results": 5,
                "include_answer": False,
            },
            timeout=25,
        )
        response.raise_for_status()
        results = response.json().get("results", [])
        return [
            {"title": str(item.get("title", ""))[:240], "url": str(item.get("url", ""))[:1000],
             "snippet": str(item.get("content", ""))[:900]}
            for item in results
            if str(item.get("url", "")).startswith("https://")
        ]

    sources = retry_call(search, attempts=3)
    if not sources:
        raise RuntimeError("A pesquisa técnica não encontrou fontes HTTPS suficientes para o tema sensível.")
    return sources
