from __future__ import annotations

import logging
from collections import Counter
from typing import Any

import httpx

from .images import select_cover
from .llm import generate_json
from .payloads import RECIPE_TAXONOMY, recipe_payload, tip_payload
from .research import research_if_needed
from .settings import Settings
from .site import publish, slugify

logger = logging.getLogger(__name__)

TIP_TOPICS = (
    "preparo", "montagem-e-apresentacao", "ornamentacao",
    "equipamentos-uso", "equipamentos-compra", "negocios",
)


def _get_history(settings: Settings, kind: str) -> list[dict[str, Any]]:
    endpoint = "/api/recipes?limit=24" if kind == "recipe" else "/api/tips/agent/history?limit=50"
    response = httpx.get(
        settings.site_base_url + endpoint,
        headers={"Authorization": f"Bearer {settings.site_token}"} if kind == "tip" else {},
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    items = data.get("items", []) if isinstance(data, dict) else []
    if not isinstance(items, list):
        raise RuntimeError(f"Histórico de {kind} retornou formato inválido.")
    return [item for item in items if isinstance(item, dict)]


def _choose_recipe_subcategory(history: list[dict[str, Any]]) -> tuple[str, str]:
    counts: Counter[str] = Counter()
    for item in history:
        slug = str(item.get("subcategorySlug") or "")
        if slug:
            counts[slug] += 1
    choices = [
        (category, slug)
        for category, slugs in RECIPE_TAXONOMY.items()
        for slug in slugs
    ]
    return min(choices, key=lambda pair: (counts[pair[1]], pair[1]))


def _choose_tip_topic(history: list[dict[str, Any]]) -> str:
    counts = Counter(str(item.get("topicSlug") or "") for item in history)
    return min(TIP_TOPICS, key=lambda slug: (counts[slug], slug))


def _recipe_prompt(topic: str, category: str, subcategory: str, history: list[dict[str, Any]], sources: list[dict[str, str]] | None = None) -> str:
    recent = [str(item.get("title", "")) for item in history[:24] if item.get("title")]
    return f"""
Crie uma receita original e completa para a Chocolícia, em português brasileiro.
Tema editorial: {topic or "escolha uma pauta específica e inédita dentro da subcategoria"}.
Categoria obrigatória: {category}. subcategorySlug obrigatório: {subcategory}.
Não repita estes títulos: {recent}.
Use ingredientes com quantidades/unidades claras e etapas executáveis em cozinha doméstica.
Não invente alegações médicas ou terapêuticas. Não acrescente avisos genéricos sobre alergias.
Se storageNotes trouxer afirmações de conservação/validade, use exclusivamente estas fontes:
{sources or []}
Retorne somente JSON válido com title, excerpt (20-160 caracteres), category, subcategorySlug,
tags (lista), ingredients (lista de grupos {{"name":str,"items":[{{"quantity":str,"unit":str,"name":str,"note"?:str}}]}}),
steps (lista de {{"title"?:str,"instruction":str}}), tips (lista), storageNotes (string),
faq (lista de {{"question":str,"answer":str}}), prepTimeMin (inteiro), cookTimeMin (inteiro),
servings (inteiro) e difficulty (Fácil, Média ou Difícil).
""".strip()


def _tip_prompt(topic: str, history: list[dict[str, Any]], sources: list[dict[str, str]] | None = None) -> str:
    recent = [str(item.get("title", "")) for item in history[:30] if item.get("title")]
    return f"""
Escreva uma dica original, prática e aprofundada para o blog Chocolícia, em português brasileiro.
topicSlug obrigatório: {topic}.
Não repita estes títulos: {recent}.
Produza um título específico, resumo curto e conteúdo em Markdown com orientação aplicável.
Dicas de negócios, vendas, decoração e apresentação devem ser tratadas como esses assuntos,
sem inserir regras de segurança alimentar irrelevantes. Se houver orientação sobre conservação,
validade, temperatura, armazenamento ou segurança alimentar, use estas fontes técnicas:
{sources or []}
Retorne somente JSON válido com title, excerpt, content (mínimo 30 caracteres),
topicSlug exatamente "{topic}" e tags (lista vazia se não houver tags cadastradas).
""".strip()


def _validate_recipe(data: dict[str, Any], category: str, subcategory: str) -> None:
    required = ("title", "excerpt", "ingredients", "steps", "prepTimeMin", "servings", "difficulty")
    if any(key not in data for key in required):
        raise ValueError("Receita sem campos obrigatórios.")
    if not isinstance(data["title"], str) or len(data["title"].strip()) < 5:
        raise ValueError("Título de receita inválido.")
    if not isinstance(data["excerpt"], str) or not 20 <= len(data["excerpt"].strip()) <= 160:
        raise ValueError("Resumo da receita deve ter de 20 a 160 caracteres.")
    if data.get("category") != category or data.get("subcategorySlug") != subcategory:
        raise ValueError("A IA alterou a categoria/subcategoria escolhida.")
    if not isinstance(data["ingredients"], list) or not data["ingredients"]:
        raise ValueError("A receita precisa de grupos de ingredientes.")
    if not isinstance(data["steps"], list) or len(data["steps"]) < 2:
        raise ValueError("A receita precisa de pelo menos duas etapas.")
    for group in data["ingredients"]:
        if not isinstance(group, dict) or not isinstance(group.get("items"), list) or not group["items"]:
            raise ValueError("Grupo de ingredientes inválido.")
        for item in group["items"]:
            if not isinstance(item, dict) or not str(item.get("name", "")).strip():
                raise ValueError("Ingrediente sem nome.")
    for step in data["steps"]:
        if not isinstance(step, dict) or not str(step.get("instruction", "")).strip():
            raise ValueError("Etapa sem instrução.")
    if data["difficulty"] not in {"Fácil", "Média", "Difícil"}:
        raise ValueError("Dificuldade inválida.")


def _validate_tip(data: dict[str, Any], topic: str) -> None:
    if data.get("topicSlug") != topic:
        raise ValueError("A IA alterou o tópico selecionado.")
    if len(str(data.get("title", "")).strip()) < 5:
        raise ValueError("Título da dica inválido.")
    if len(str(data.get("content", "")).strip()) < 30:
        raise ValueError("Conteúdo da dica vazio ou curto demais.")


def run(settings: Settings, kind: str, topic: str = "automatico") -> dict[str, Any]:
    if kind not in {"recipe", "tip"}:
        raise ValueError("kind deve ser recipe ou tip.")

    history = _get_history(settings, kind)
    if kind == "recipe":
        category, subcategory = _choose_recipe_subcategory(history)
        selected_topic = "" if topic == "automatico" else topic
        initial, model = generate_json(settings, _recipe_prompt(selected_topic, category, subcategory, history))
        _validate_recipe(initial, category, subcategory)
        sources = research_if_needed(settings, str(initial.get("storageNotes", "")) + " " + str(initial.get("tips", "")))
        if sources:
            initial, model = generate_json(settings, _recipe_prompt(selected_topic, category, subcategory, history, sources))
            _validate_recipe(initial, category, subcategory)
        cover = select_cover(settings, initial["title"])
        payload = recipe_payload(initial, cover, model)
    else:
        selected_topic = _choose_tip_topic(history) if topic == "automatico" else topic
        if selected_topic not in TIP_TOPICS:
            raise ValueError(f"Tópico inválido. Valores aceitos: {', '.join(TIP_TOPICS)}")
        initial, model = generate_json(settings, _tip_prompt(selected_topic, history))
        _validate_tip(initial, selected_topic)
        sources = research_if_needed(settings, initial["title"] + " " + initial["content"])
        if sources:
            initial, model = generate_json(settings, _tip_prompt(selected_topic, history, sources))
            _validate_tip(initial, selected_topic)
        cover = select_cover(settings, initial["title"])
        payload = tip_payload(initial, cover, model)
        payload["generationMeta"]["editorial"]["research_sources"] = sources

    result = publish(settings, kind, payload)
    return {
        "status": "published" if result.get("_http_status") in {200, 201} else "unknown",
        "kind": kind,
        "title": payload["title"],
        "slug": payload["slug"],
        "topic": selected_topic,
        "http_status": result.get("_http_status"),
        "site_id": result.get("id"),
        "site_response": result,
        "image_provider": cover["provider"],
        "image_sha256": cover["verified_file"]["sha256"],
    }
