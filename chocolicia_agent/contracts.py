"""Validação local dos contratos de ingestão do site Chocolícia."""
from __future__ import annotations

import base64
import hashlib
import re
from typing import Any
from urllib.parse import urlparse

RECIPE_CATEGORIES = {
    "Bolos", "Brigadeiros e docinhos", "Tortas", "Sobremesas",
    "Chocolates", "Festas e buffet", "Datas especiais",
}
SUBCATEGORIES = {
    "bolos-de-chocolate", "bolos-de-aniversario", "bolos-caseiros",
    "bolos-recheados", "bolos-especiais", "brigadeiros", "docinhos",
    "tortas-doces", "mousses", "trufas-e-bombons", "docinhos-para-festa", "celebracoes",
}
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class ContractError(ValueError):
    """Payload incompatível com a API pública do site."""


def _https(value: Any, field: str) -> str:
    parsed = urlparse(value if isinstance(value, str) else "")
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ContractError(f"{field} precisa ser uma URL HTTPS pública.")
    return parsed.hostname.lower()


def _cover(payload: dict[str, Any]) -> None:
    meta = payload.get("generationMeta")
    cover = meta.get("cover") if isinstance(meta, dict) else None
    if not isinstance(cover, dict):
        raise ContractError("generationMeta.cover ausente.")
    for field in ("provider", "sourceImageUrl", "sourcePageUrl", "licenseUrl", "author", "license", "attributionText"):
        if not cover.get(field):
            raise ContractError(f"Metadado de imagem ausente: cover.{field}.")
    provider = str(cover["provider"]).lower()
    if provider not in {"pixabay", "pexels"}:
        raise ContractError("Provedor de imagem não permitido pelo núcleo novo.")
    if cover["sourceImageUrl"] != payload.get("coverImageUrl"):
        raise ContractError("A URL da capa não corresponde à origem registrada.")
    page_host = _https(cover["sourcePageUrl"], "cover.sourcePageUrl")
    _https(cover["licenseUrl"], "cover.licenseUrl")
    image_host = _https(cover["sourceImageUrl"], "cover.sourceImageUrl")
    if provider == "pexels":
        if not (page_host == "pexels.com" or page_host.endswith(".pexels.com")) or image_host != "images.pexels.com":
            raise ContractError("Origem/arquivo Pexels inválido.")
    if provider == "pixabay":
        if not (page_host == "pixabay.com" or page_host.endswith(".pixabay.com")) or image_host not in {"pixabay.com", "cdn.pixabay.com"}:
            raise ContractError("Origem/arquivo Pixabay inválido.")

    verified = cover.get("verifiedFile")
    visual = cover.get("visualValidation")
    if not isinstance(verified, dict) or not isinstance(visual, dict):
        raise ContractError("Comprovantes da imagem ausentes.")
    width, height = verified.get("width"), verified.get("height")
    if (verified.get("mime") != "image/webp" or not isinstance(width, int) or width < 1280
            or not isinstance(height, int) or height <= 0 or width < height):
        raise ContractError("A capa precisa ser WebP horizontal com largura mínima de 1280px.")
    digest = verified.get("sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ContractError("Hash SHA-256 da capa inválido.")
    encoded = payload.get("coverImageDataBase64")
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except Exception as exc:
        raise ContractError("Bytes da capa não são Base64 válido.") from exc
    if len(encoded) < 100 or hashlib.sha256(image_bytes).hexdigest() != digest:
        raise ContractError("Hash SHA-256 não corresponde aos bytes da capa.")
    if (visual.get("match") is not True or not isinstance(visual.get("confidence"), (int, float))
            or isinstance(visual.get("confidence"), bool) or visual["confidence"] < 0.8
            or visual.get("composition_ok") is not True or visual.get("contains_people") is not False
            or visual.get("contains_text_or_logo") is not False):
        raise ContractError("Imagem reprovada pela validação visual.")


def validate_recipe(payload: dict[str, Any]) -> None:
    required = ("title", "excerpt", "category", "coverImageUrl", "coverImageAlt",
                "coverImageDataBase64", "ingredients", "steps", "prepTimeMin", "servings",
                "difficulty", "agentIdempotencyKey", "generationMeta")
    missing = [key for key in required if payload.get(key) in (None, "", [], {})]
    if missing:
        raise ContractError("Campos obrigatórios ausentes: " + ", ".join(missing))
    if payload["category"] not in RECIPE_CATEGORIES:
        raise ContractError("Categoria fora da taxonomia do site.")
    sub = payload.get("subcategorySlug")
    if sub and sub not in SUBCATEGORIES:
        raise ContractError("Subcategoria fora da taxonomia do site.")
    if len(str(payload["title"]).strip()) < 5 or not 20 <= len(str(payload["excerpt"]).strip()) <= 160:
        raise ContractError("Título ou resumo fora do limite do site.")
    if not isinstance(payload["ingredients"], list) or not payload["ingredients"]:
        raise ContractError("Receita sem seções de ingredientes.")
    if not isinstance(payload["steps"], list) or len(payload["steps"]) < 2:
        raise ContractError("Receita precisa de pelo menos duas etapas.")
    if payload.get("status", "published") != "published":
        raise ContractError("O agente de produção só envia status=published.")
    if len(str(payload["agentIdempotencyKey"])) < 8:
        raise ContractError("agentIdempotencyKey inválida.")
    if len(str(payload["coverImageAlt"]).strip()) < 8:
        raise ContractError("Texto alternativo da capa muito curto.")
    _https(payload["coverImageUrl"], "coverImageUrl")
    _cover(payload)


def validate_tip(payload: dict[str, Any]) -> None:
    required = ("title", "content", "topicSlug", "agentIdempotencyKey", "coverImageUrl",
                "coverImageAlt", "coverImageDataBase64", "generationMeta")
    missing = [key for key in required if payload.get(key) in (None, "", [], {})]
    if missing:
        raise ContractError("Campos obrigatórios ausentes: " + ", ".join(missing))
    if len(str(payload["title"]).strip()) < 5 or not 30 <= len(str(payload["content"]).strip()) <= 50000:
        raise ContractError("Título ou conteúdo fora do limite do site.")
    if not SLUG_RE.fullmatch(str(payload["topicSlug"])):
        raise ContractError("topicSlug inválido.")
    if payload.get("status") != "published":
        raise ContractError("O agente de produção só envia status=published.")
    if len(str(payload["agentIdempotencyKey"])) < 8:
        raise ContractError("agentIdempotencyKey inválida.")
    if len(str(payload["coverImageAlt"]).strip()) < 8:
        raise ContractError("Texto alternativo da capa muito curto.")
    _https(payload["coverImageUrl"], "coverImageUrl")
    meta = payload["generationMeta"]
    editorial = meta.get("editorial", {}) if isinstance(meta, dict) else {}
    if editorial.get("automated_validation") != "passed" or editorial.get("publication_mode") != "automatic":
        raise ContractError("Metadados não comprovam validação técnica automática.")
    _cover(payload)
