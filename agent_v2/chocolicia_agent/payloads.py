from __future__ import annotations

from typing import Any

from .site import slugify


RECIPE_TAXONOMY = {
    "Bolos": ["bolos-de-chocolate", "bolos-de-aniversario", "bolos-caseiros", "bolos-recheados", "bolos-especiais"],
    "Brigadeiros e docinhos": ["brigadeiros", "docinhos"],
    "Tortas": ["tortas-doces"],
    "Sobremesas": ["mousses"],
    "Chocolates": ["trufas-e-bombons"],
    "Festas e buffet": ["docinhos-para-festa"],
    "Datas especiais": ["celebracoes"],
}


def _cover_fields(cover: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    metadata = {
        "provider": cover["provider"],
        "sourceImageUrl": cover["source_url"],
        "sourcePageUrl": cover["source_page_url"],
        "licenseUrl": cover["license_url"],
        "author": cover["author"],
        "license": cover["license"],
        "attributionText": cover["attribution_text"],
        "verifiedFile": cover["verified_file"],
        "visualValidation": cover["visual_validation"],
    }
    return cover["source_url"], cover["alt"], metadata


def recipe_payload(
    content: dict[str, Any],
    cover: dict[str, Any],
    model: str,
    research_sources: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    category = content.get("category")
    subcategory = content.get("subcategorySlug")
    if category not in RECIPE_TAXONOMY or subcategory not in RECIPE_TAXONOMY[category]:
        raise ValueError("Categoria/subcategoria não pertence à taxonomia publicada pelo site.")
    image_url, image_alt, cover_meta = _cover_fields(cover)
    return {
        "slug": slugify(content["title"]),
        "title": content["title"],
        "excerpt": content["excerpt"],
        "category": category,
        "subcategorySlug": subcategory,
        "tags": content.get("tags", [])[:12],
        "coverImageUrl": image_url,
        "coverImageDataBase64": cover["webp_base64"],
        "coverImageAlt": image_alt,
        "ingredients": content["ingredients"],
        "steps": content["steps"],
        "tips": content.get("tips", [])[:12],
        "storageNotes": content.get("storageNotes", ""),
        "faq": content.get("faq", [])[:12],
        "prepTimeMin": content["prepTimeMin"],
        "cookTimeMin": content.get("cookTimeMin", 0),
        "servings": content["servings"],
        "difficulty": content["difficulty"],
        "status": "published",
        "aiModel": model,
        "generationMeta": {
            "agent": "chocolicia-agent-v2",
            "editorial": {"research_sources": research_sources or []},
            "cover": cover_meta,
        },
        "agentTopicSlug": slugify(content["title"]),
    }


def tip_payload(content: dict[str, Any], cover: dict[str, Any], model: str) -> dict[str, Any]:
    image_url, image_alt, cover_meta = _cover_fields(cover)
    topic_slug = content["topicSlug"]
    return {
        "slug": slugify(content["title"]),
        "title": content["title"],
        "excerpt": content.get("excerpt"),
        "content": content["content"],
        "tipType": "dica",
        "topicSlug": topic_slug,
        "coverImageUrl": image_url,
        "coverImageDataBase64": cover["webp_base64"],
        "coverImageAlt": image_alt,
        "metaTitle": content["title"][:180],
        "metaDescription": (content.get("excerpt") or content["title"])[:320],
        "tags": [],
        "images": [],
        "status": "published",
        "generationMeta": {
            "agent": "chocolicia-agent-v2",
            "model": model,
            "cover": cover_meta,
            "editorial": {
                "automated_validation": "passed",
                "publication_mode": "automatic",
            },
        },
        "agentTopicSlug": topic_slug,
    }
