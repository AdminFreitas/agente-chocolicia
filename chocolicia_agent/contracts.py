"""Validação local dos contratos públicos de ingestão do site Chocolícia.

Este módulo valida estrutura e integridade antes da chamada HTTP. As regras
canônicas continuam no backend do site; nenhuma regra local substitui o Zod.
"""
from __future__ import annotations

import re
import base64
import hashlib
from typing import Any
from urllib.parse import urlparse

RECIPE_CATEGORIES = {
    "Bolos", "Brigadeiros e docinhos", "Tortas", "Sobremesas",
    "Chocolates", "Festas e buffet", "Datas especiais",
}
SUBCATEGORIES = {
    "bolos-de-chocolate", "bolos-de-aniversario", "bolos-caseiros",
    "bolos-recheados", "bolos-especiais", "brigadeiros", "docinhos",
    "tortas-doces", "mousses", "trufas-e-bombons",
    "docinhos-para-festa", "celebracoes",
}
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class ContractError(ValueError):
    """Payload incompatível com a API pública do site."""


def _https(value: Any, field: str) -> None:
    parsed = urlparse(value if isinstance(value, str) else "")
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ContractError(f"{field} precisa ser uma URL HTTPS pública.")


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
    if len(str(payload["title"]).strip()) < 5 or len(str(payload["excerpt"]).strip()) < 20:
        raise ContractError("Título ou resumo abaixo do mínimo do site.")
    if not isinstance(payload["ingredients"], list) or not payload["ingredients"]:
        raise ContractError("Receita sem seções de ingredientes.")
    if not isinstance(payload["steps"], list) or len(payload["steps"]) < 2:
        raise ContractError("Receita precisa de pelo menos duas etapas.")
    if payload.get("status", "published") != "published":
        raise ContractError("O agente de produção só envia status=published.")
    if len(str(payload["agentIdempotencyKey"])) < 8:
        raise ContractError("agentIdempotencyKey inválida.")
    _https(payload["coverImageUrl"], "coverImageUrl")
    if len(str(payload["coverImageAlt"]).strip()) < 8:
        raise ContractError("Texto alternativo da capa muito curto.")
    meta = payload["generationMeta"]
    cover = meta.get("cover", {}) if isinstance(meta, dict) else {}
    for field in ("provider", "sourceImageUrl", "sourcePageUrl", "licenseUrl", "author", "license", "attributionText"):
        if not cover.get(field):
            raise ContractError(f"Metadado de imagem ausente: cover.{field}.")
    provider = str(cover["provider"]).lower()
    if provider not in {"pixabay", "pexels"}:
        raise ContractError("Provedor de imagem não permitido pelo núcleo novo.")
    if cover["sourceImageUrl"] != payload["coverImageUrl"]:
        raise ContractError("A URL da capa não corresponde à origem registrada.")
    _https(cover.get("sourcePageUrl"), "cover.sourcePageUrl")
    _https(cover.get("licenseUrl"), "cover.licenseUrl")
    _https(cover.get("sourceImageUrl"), "cover.sourceImageUrl")
    page_host = "pexels.com" if provider == "pexels" else "pixabay.com"
    image_host = "images.pexels.com" if provider == "pexels" else "cdn.pixabay.com"
    from urllib.parse import urlparse
    if not (urlparse(cover["sourcePageUrl"]).hostname == page_host or urlparse(cover["sourcePageUrl"]).hostname.endswith("." + page_host)):
        raise ContractError("Página de origem não corresponde ao provedor.")
    if not (urlparse(cover["sourceImageUrl"]).hostname == image_host or urlparse(cover["sourceImageUrl"]).hostname.endswith("." + image_host)):
        if provider != "pixabay" or urlparse(cover["sourceImageUrl"]).hostname != "pixabay.com":
            raise ContractError("Arquivo de imagem não corresponde ao provedor.")
    verified = cover.get("verifiedFile", {})
    visual = cover.get("visualValidation", {})
    if verified.get("mime") != "image/webp" or int(verified.get("width", 0)) < 1280 or int(verified.get("height", 0)) <= 0 or int(verified.get("width", 0)) < int(verified.get("height", 0)):
        raise ContractError("Arquivo de capa precisa ser WebP horizontal com largura mínima de 1280px.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(verified.get("sha256", ""))):
        raise ContractError("Hash SHA-256 da capa inválido.")
    try:
        image_bytes = base64.b64decode(payload["coverImageDataBase64"], validate=True)
    except Exception as exc:
        raise ContractError("Bytes da capa não são Base64 válido.") from exc
    if hashlib.sha256(image_bytes).hexdigest() != verified["sha256"]:
        raise ContractError("Hash SHA-256 não corresponde aos bytes da capa.")
    try:
        image_bytes = base64.b64decode(payload["coverImageDataBase64"], validate=True)
    except Exception as exc:
        raise ContractError("Bytes da capa não são Base64 válido.") from exc
    if hashlib.sha256(image_bytes).hexdigest() != verified["sha256"]:
        raise ContractError("Hash SHA-256 não corresponde aos bytes da capa.")
    if visual.get("match") is not True or float(visual.get("confidence", 0)) < 0.8:
        raise ContractError("Imagem sem confirmação visual suficiente.")
    if visual.get("composition_ok") is not True or visual.get("contains_people") is not False or visual.get("contains_text_or_logo") is not False:
        raise ContractError("Imagem reprovada pela validação visual.")
    if len(str(payload["coverImageDataBase64"])) < 100:
        raise ContractError("Bytes da imagem não foram enviados.")


def validate_tip(payload: dict[str, Any]) -> None:
    required = ("title", "content", "topicSlug", "agentIdempotencyKey",
                "coverImageUrl", "coverImageAlt", "coverImageDataBase64", "generationMeta")
    missing = [key for key in required if payload.get(key) in (None, "", [], {})]
    if missing:
        raise ContractError("Campos obrigatórios ausentes: " + ", ".join(missing))
    if len(str(payload["title"]).strip()) < 5 or len(str(payload["content"]).strip()) < 30:
        raise ContractError("Título ou conteúdo abaixo do mínimo do site.")
    if not SLUG_RE.fullmatch(str(payload["topicSlug"])):
        raise ContractError("topicSlug inválido.")
    if payload.get("status") != "published":
        raise ContractError("O agente de produção só envia status=published.")
    if len(str(payload["agentIdempotencyKey"])) < 8:
        raise ContractError("agentIdempotencyKey inválida.")
    _https(payload["coverImageUrl"], "coverImageUrl")
    meta = payload["generationMeta"]
    editorial = meta.get("editorial", {}) if isinstance(meta, dict) else {}
    if editorial.get("automated_validation") != "passed" or editorial.get("publication_mode") != "automatic":
        raise ContractError("Metadados não comprovam validação técnica automática.")
    cover = meta.get("cover", {}) if isinstance(meta, dict) else {}
    visual = cover.get("visualValidation", {}) if isinstance(cover, dict) else {}
    verified = cover.get("verifiedFile", {}) if isinstance(cover, dict) else {}
    for field in ("provider", "sourceImageUrl", "sourcePageUrl", "licenseUrl", "author", "license", "attributionText"):
        if not cover.get(field):
            raise ContractError(f"Metadado de imagem ausente: cover.{field}.")
    provider = str(cover["provider"]).lower()
    if provider not in {"pixabay", "pexels"} or cover["sourceImageUrl"] != payload["coverImageUrl"]:
        raise ContractError("Origem da capa incompatível com o provedor ou com a URL enviada.")
    _https(cover.get("sourcePageUrl"), "cover.sourcePageUrl")
    _https(cover.get("licenseUrl"), "cover.licenseUrl")
    _https(cover.get("sourceImageUrl"), "cover.sourceImageUrl")
    page_host = urlparse(cover["sourcePageUrl"]).hostname or ""
    image_host = urlparse(cover["sourceImageUrl"]).hostname or ""
    if provider == "pexels" and not (page_host == "pexels.com" or page_host.endswith(".pexels.com") and image_host == "images.pexels.com"):
        raise ContractError("Origem Pexels inválida.")
    if provider == "pixabay" and not (page_host == "pixabay.com" or page_host.endswith(".pixabay.com")):
        raise ContractError("Origem Pixabay inválida.")
    if provider == "pixabay" and image_host not in {"pixabay.com", "cdn.pixabay.com"}:
        raise ContractError("Arquivo Pixabay inválido.")
    if provider == "pexels" and image_host != "images.pexels.com":
        raise ContractError("Arquivo Pexels inválido.")
    if visual.get("match") is not True or float(visual.get("confidence", 0)) < 0.8:
        raise ContractError("Imagem sem confirmação visual suficiente.")
    if visual.get("composition_ok") is not True or visual.get("contains_people") is not False or visual.get("contains_text_or_logo") is not False:
        raise ContractError("Imagem reprovada pela validação visual.")
    if verified.get("mime") != "image/webp" or int(verified.get("width", 0)) < 1280:
        raise ContractError("Arquivo de capa precisa ser WebP horizontal com largura mínima de 1280px.")
    if not re.fullmatch(r"[a-f0-9]{64}", str(verified.get("sha256", ""))):
        raise ContractError("Hash SHA-256 da capa inválido.")
