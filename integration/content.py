"""Adaptação de receita gerada para o schema atual de POST /api/recipes."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime, timezone
from typing import Any

from agente_receitas.services.image_providers.licencas import classificar_licenca


PROMPT_BASE = """Você é redator culinário da Chocolícia. Escreva em português do Brasil,
com tom acolhedor, direto, preciso e natural. Evite clichês de IA, introduções
longas e conclusões artificiais. Não use primeira pessoa, alegue testes,
invente fontes, marcas, dados técnicos ou promessas de saúde. Use apenas os
fatos do tema fornecido. Responda somente com um objeto JSON válido, sem cercas.
"""

SUBCATEGORIA_CATEGORIA = {
    "bolos-de-chocolate": "Bolos",
    "bolos-de-aniversario": "Bolos",
    "bolos-caseiros": "Bolos",
    "bolos-recheados": "Bolos",
    "bolos-especiais": "Bolos",
    "brigadeiros": "Brigadeiros e docinhos",
    "docinhos": "Brigadeiros e docinhos",
    "tortas-doces": "Tortas",
    "mousses": "Sobremesas",
    "trufas-e-bombons": "Chocolates",
    "docinhos-para-festa": "Festas e buffet",
    "celebracoes": "Datas especiais",
}


def slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    return slug[:180].strip("-")


def prompt_for(tipo: str, tema: str, subcategoria: str | None, assunto: str | None) -> str:
    if tipo != "receita":
        raise ValueError("Este gerador aceita somente receitas; dicas usam pipeline.gerar_dica.")
    contract = """JSON fields: title, excerpt (20-160 characters), intro,
prepTimeMin (integer 1-1440), cookTimeMin (integer 0-1440), servings
(integer 1-500), difficulty (Fácil/Média/Difícil),
ingredients (array of sections {name, items:[{name,quantity,unit,note}]}),
steps (2-30 objects {title,instruction}), tips (array up to 12),
coverImageAlt (8-240 characters), faq (optional array of {question,answer}),
tags (array of short strings). Align ingredient quantities with the sequential
instructions. Use standardized culinary units and precise, plausible quantities.
Do not invent safety/storage claims. Do not include category or image URLs:
the code derives category from the registered subcategory and uses the verified
HTTPS stock-image URL configured in CHOCOLICIA_COVER_JSON.
"""
    return (
        f"{PROMPT_BASE}\nTipo: receita\nTema: {tema}\n"
        f"Subcategoria: {subcategoria or 'não informada'}\n"
        f"Assunto: {assunto or 'não aplicável'}\n\nContrato de saída:\n{contract}"
    )


def _require_text(data: dict[str, Any], key: str, minimum: int = 1, maximum: int | None = None) -> str:
    value = data.get(key)
    if not isinstance(value, str):
        raise ValueError(f"Campo obrigatório inválido: {key}")
    value = value.strip()
    if len(value) < minimum or (maximum is not None and len(value) > maximum):
        raise ValueError(f"Campo {key} deve ter entre {minimum} e {maximum or '∞'} caracteres.")
    return value


def _validate_cover(cover: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(cover, dict) or cover.get("mode") != "stock":
        raise ValueError(
            "A API atual do site não oferece POST /api/uploads para o agente. "
            "Use uma capa stock com URL HTTPS pública; imagens geradas exigem uma rota de upload no site."
        )
    required = ("provider", "sourceImageUrl", "sourcePageUrl", "author", "license", "attributionText")
    if not all(isinstance(cover.get(key), str) and cover[key].strip() for key in required):
        raise ValueError("Capa stock exige provider, URLs, autor, licença e crédito.")
    provider = cover["provider"].strip().lower()
    if provider not in {"pixabay", "pexels", "openverse", "wikimedia"}:
        raise ValueError(f"Provedor de imagem não permitido: {provider}.")
    if not cover["sourceImageUrl"].startswith("https://") or not cover["sourcePageUrl"].startswith("https://"):
        raise ValueError("A imagem e a página de origem precisam usar HTTPS.")
    license_result = classificar_licenca(provider, cover["license"], cover.get("licenseUrl"))
    if not license_result.aceita:
        raise ValueError(f"Licença de imagem recusada: {license_result.motivo}.")
    result = {key: str(cover[key]).strip() for key in required}
    result["provider"] = provider
    if cover.get("licenseUrl"):
        result["licenseUrl"] = str(cover["licenseUrl"]).strip()
    if cover.get("authorUrl"):
        result["authorUrl"] = str(cover["authorUrl"]).strip()
    verified = cover.get("verifiedFile")
    if not isinstance(verified, dict):
        raise ValueError("Capa sem recibo de arquivo validado.")
    if (
        isinstance(verified.get("width"), bool)
        or not isinstance(verified.get("width"), int)
        or verified["width"] < 1280
        or isinstance(verified.get("height"), bool)
        or not isinstance(verified.get("height"), int)
        or verified["height"] <= 0
        or verified["width"] < verified["height"]
        or verified.get("mime") != "image/webp"
        or not isinstance(verified.get("sha256"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", verified["sha256"])
    ):
        raise ValueError("Recibo de imagem inválido: dimensões, formato ou hash incorretos.")
    visual = cover.get("visualValidation")
    if not isinstance(visual, dict) or not (
        visual.get("match") is True
        and isinstance(visual.get("confidence"), (int, float))
        and not isinstance(visual.get("confidence"), bool)
        and visual["confidence"] >= 0.8
        and visual.get("composition_ok") is True
        and visual.get("contains_people") is False
        and visual.get("contains_text_or_logo") is False
    ):
        raise ValueError("Capa sem validação visual efetiva aprovada.")
    result["verifiedFile"] = dict(verified)
    result["visualValidation"] = dict(visual)
    return result


def build_payload(
    tipo: str,
    generated: dict[str, Any],
    *,
    topic: str,
    cover: dict[str, Any] | None,
    model: str,
    phase: int = 0,
    publish: bool = False,
    subcategoria: str | None = None,
    assunto: str | None = None,
    run_id: str,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    if tipo != "receita":
        raise ValueError("Este construtor aceita somente receitas; dicas usam pipeline.gerar_dica.")
    title = _require_text(generated, "title", 5, 180)
    excerpt = _require_text(generated, "excerpt", 20, 160)
    slug = slugify(title)
    if len(slug) < 3:
        raise ValueError("O título não produziu slug válido.")

    subcategory_slug = subcategoria or generated.get("subcategorySlug")
    category = SUBCATEGORIA_CATEGORIA.get(str(subcategory_slug or ""))
    if not category:
        raise ValueError(f"Subcategoria '{subcategory_slug}' não existe na taxonomia atual do site.")

    cover_data = _validate_cover(cover)
    topic_slug = slugify(topic) or slug
    idempotency_key = hashlib.sha256(f"recipe|{topic_slug}|{run_id}".encode("utf-8")).hexdigest()

    required = ("prepTimeMin", "cookTimeMin", "servings", "difficulty", "ingredients", "steps")
    missing = [key for key in required if key not in generated]
    if missing:
        raise ValueError(f"Campos de receita ausentes: {', '.join(missing)}")
    if generated["difficulty"] not in {"Fácil", "Média", "Difícil"}:
        raise ValueError("difficulty deve ser Fácil, Média ou Difícil conforme contrato do site.")

    raw_ingredients = generated["ingredients"]
    raw_steps = generated["steps"]
    if not isinstance(raw_ingredients, list) or not 1 <= len(raw_ingredients) <= 20:
        raise ValueError("ingredients deve conter de 1 a 20 seções.")
    if not isinstance(raw_steps, list) or not 2 <= len(raw_steps) <= 30:
        raise ValueError("steps deve conter de 2 a 30 passos.")

    ingredients = []
    for section in raw_ingredients:
        if not isinstance(section, dict) or not section.get("name") or not isinstance(section.get("items"), list) or not section["items"]:
            raise ValueError("Cada seção de ingredientes exige name e items não vazios.")
        items = []
        for item in section["items"]:
            if not isinstance(item, dict) or not all(item.get(key) for key in ("name", "quantity", "unit")):
                raise ValueError("Cada ingrediente exige name, quantity e unit.")
            items.append({
                "name": str(item["name"]).strip(),
                "quantity": str(item["quantity"]).strip(),
                "unit": str(item["unit"]).strip(),
                **({"note": str(item["note"]).strip()} if item.get("note") else {}),
            })
        ingredients.append({"name": str(section["name"]).strip(), "items": items})

    steps = []
    for step in raw_steps:
        if not isinstance(step, dict) or not step.get("instruction"):
            raise ValueError("Cada passo exige instruction.")
        steps.append({
            "instruction": str(step["instruction"]).strip(),
            **({"title": str(step["title"]).strip()} if step.get("title") else {}),
        })

    raw_tags = generated.get("tags", [])
    raw_tips = generated.get("tips", [])
    raw_faq = generated.get("faq", [])
    if not isinstance(raw_tags, list) or not isinstance(raw_tips, list) or not isinstance(raw_faq, list):
        raise ValueError("tags, tips e faq devem ser listas.")
    tags = list(dict.fromkeys(slugify(str(tag))[:40] for tag in raw_tags if slugify(str(tag))))[:12]
    tips = [_require_text({"value": tip}, "value", 1, 1000) for tip in raw_tips[:12]]
    faq = []
    for entry in raw_faq[:12]:
        if not isinstance(entry, dict):
            raise ValueError("Cada FAQ precisa ser um objeto com question e answer.")
        faq.append({
            "question": _require_text(entry, "question", 1, 240),
            "answer": _require_text(entry, "answer", 1, 1200),
        })

    payload = {
        "title": title,
        "slug": slug,
        "excerpt": excerpt,
        "category": category,
        "subcategorySlug": subcategory_slug,
        "tags": tags,
        "coverImageUrl": cover_data["sourceImageUrl"],
        "coverImageAlt": _require_text(generated, "coverImageAlt", 8, 240),
        "ingredients": ingredients,
        "steps": steps,
        "tips": tips,
        "storageNotes": str(generated.get("storageNotes", "")).strip()[:3000],
        "faq": faq,
        "prepTimeMin": generated["prepTimeMin"],
        "cookTimeMin": generated["cookTimeMin"],
        "servings": generated["servings"],
        "difficulty": generated["difficulty"],
        "status": "published" if publish else "draft",
        "aiModel": model[:120],
        "agentIdempotencyKey": idempotency_key,
        "generationMeta": {
            "run_id": run_id,
            "topic_slug": topic_slug,
            "prompt_version": "chocolicia-site-recipe-1.1.0",
            "phase": phase,
            "sources": [],
            "validators_version": "site-recipe-contract-1.0.0",
            "cover": cover_data,
        },
    }
    jsonld = {
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": title,
        "description": excerpt,
        "recipeCategory": subcategory_slug,
        "prepTime": f"PT{payload['prepTimeMin']}M",
        "cookTime": f"PT{payload['cookTimeMin']}M",
        "recipeYield": f"{payload['servings']} porções",
        "recipeIngredient": [
            " ".join(str(item.get(key, "")).strip() for key in ("quantity", "unit", "name", "note") if item.get(key))
            for section in ingredients for item in section["items"]
        ],
        "recipeInstructions": [{"@type": "HowToStep", "text": step["instruction"]} for step in steps],
    }
    return payload, jsonld, slug


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()
