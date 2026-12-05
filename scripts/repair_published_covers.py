"""Substitui capas comprovadamente incorretas em receitas e dicas já publicadas.

Só atualiza capas após seleção por provedor permitido, licença, arquivo real,
deduplicação e confirmação visual Gemini. Nunca altera título, texto ou slug.
"""
from __future__ import annotations

import base64
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

# Scripts executados diretamente pelo GitHub Actions recebem scripts/ no sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from agente_receitas.services.image_providers import (
    GeminiVerificadorVisao,
    ImageSelector,
    ImagensUsadasMemoria,
    PixabayProvider,
    PexelsProvider,
    WikimediaProvider,
)
from pipeline.gerar_dica import _cover_image_data

log = logging.getLogger("chocolicia.repair_covers")
BASE_URL = "https://www.chocolicia.site"
RECIPES_TO_REPAIR = {
    "mousse-de-maracuja-com-textura-aerada": {
        "expected": "mousse de maracujá",
        "terms": [
            "mousse de maracujá",
            "mousse de maracuja Brazilian passion fruit dessert",
            "Brazilian passion fruit mousse in glass bowl with seeds",
            "mousse de maracuja sobremesa cremosa em taca",
        ],
    },
    "bolo-de-chocolate-classico": {
        "expected": "bolo de chocolate",
        "terms": [
            "classic chocolate cake slice chocolate frosting",
            "homemade chocolate cake with ganache",
            "bolo de chocolate fatia cobertura",
        ],
    },
    "bolo-de-chocolate-fofinho-com-calda-cremosa": {
        "expected": "bolo de chocolate com calda",
        "terms": [
            "fluffy chocolate cake slice with chocolate sauce",
            "soft chocolate cake glossy chocolate ganache",
            "bolo de chocolate fofinho com calda cremosa",
        ],
    },
    "torta-de-limao-com-base-crocante-e-creme-suave": {
        "expected": "torta de limão",
        "terms": [
            "lemon meringue pie slice lemon curd",
            "lemon tart slice with creamy lemon filling",
            "torta de limao fatia merengue",
        ],
    },
}
TIPS_TO_REPAIR = {
    "uso-da-derretedeira-de-chocolate-para-evitar-desperdicio",
    "termometro-culinario-no-chocolate-uso-correto-e-leitura-precisa",
}


def _json(response: httpx.Response) -> dict[str, Any]:
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("resposta_json_invalida")
    return data


def _register_existing_recipe_images(client: httpx.Client, token: str, used: ImagensUsadasMemoria) -> list[str]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    body = _json(client.get(f"{BASE_URL}/api/recipes?limit=24", headers=headers))
    items = body.get("items", [])
    if not isinstance(items, list):
        raise ValueError("recipes_list_contract_invalid")
    for row in items:
        if not isinstance(row, dict):
            continue
        slug = str(row.get("slug") or "")
        if not slug:
            continue
        try:
            detail = _json(client.get(f"{BASE_URL}/api/recipes/{slug}", headers=headers))
            recipe = detail.get("recipe") if isinstance(detail.get("recipe"), dict) else detail
            meta = recipe.get("generationMeta") or recipe.get("generation_meta") or {}
            cover = meta.get("cover") if isinstance(meta, dict) else None
            if not isinstance(cover, dict):
                continue
            storage = cover.get("storage") if isinstance(cover.get("storage"), dict) else {}
            receipt = cover.get("verifiedFile") if isinstance(cover.get("verifiedFile"), dict) else {}
            sha = str(receipt.get("sha256") or storage.get("sha256") or "")
            source_url = str(cover.get("sourceImageUrl") or "")
            provider = str(cover.get("provider") or "")
            provider_id = str(cover.get("providerImageId") or "")
            if sha and provider:
                used.registrar(source_url, sha, provider, provider_id)
        except Exception as exc:
            log.warning("Não foi possível carregar proveniência de %s (%s)", slug, type(exc).__name__)
    return [str(row.get("coverImageUrl") or "") for row in items if isinstance(row, dict) and row.get("coverImageUrl")]


def _repair_recipe(
    client: httpx.Client,
    token: str,
    selector: ImageSelector,
    used: ImagensUsadasMemoria,
    slug: str,
    spec: dict[str, Any],
) -> str:
    result = selector.selecionar(
        termos=spec["terms"],
        esperado=spec["expected"],
        prompt_imagem=spec["expected"],
        usadas=used,
        visao=GeminiVerificadorVisao(),
        geracao_permitida=False,
    )
    if result.status != "stock" or not result.cover or not result.conteudo:
        raise RuntimeError(
            "nenhuma imagem passou pela validação visual; "
            f"verificações={result.verificacoes_visao}; rejeições={result.rejeitadas[-8:]}"
        )

    meta = result.meta
    cover = {
        **result.cover,
        "licenseUrl": meta.get("license_url"),
        "authorUrl": meta.get("author_url"),
        "providerImageId": meta.get("provider_image_id"),
        "verifiedFile": {
            "width": meta["width"],
            "height": meta["height"],
            "mime": meta["mime"],
            "sha256": meta["sha256"],
        },
        "vision": meta.get("visao", ""),
        **({"derivativeLicense": result.cover["license"]} if "sa" in str(result.cover.get("license", "")).lower() else {}),
    }
    alt = str(meta.get("visao") or f"Fotografia de {spec['expected']}")
    payload = {
        "slug": slug,
        "sourceImageUrl": result.cover["sourceImageUrl"],
        "coverImageAlt": alt[:240],
        "cover": cover,
        "coverImageDataBase64": base64.b64encode(result.conteudo).decode("ascii"),
    }
    response = client.post(
        f"{BASE_URL}/api/recipes/replace-cover",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        json=payload,
    )
    response.raise_for_status()
    used.registrar(
        result.cover["sourceImageUrl"], meta["sha256"],
        result.cover["provider"], meta.get("provider_image_id", ""),
    )
    log.info("Capa corrigida: receita %s -> %s", slug, response.status_code)
    return result.cover["sourceImageUrl"]


def _repair_tips(client: httpx.Client, token: str, recent_image_urls: list[str]) -> None:
    rows = _json(client.get(f"{BASE_URL}/api/tips?limit=50")).get("items", [])
    if not isinstance(rows, list):
        raise ValueError("tips_list_contract_invalid")
    by_slug = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        tip = row.get("tip") if isinstance(row.get("tip"), dict) else row
        slug = str(tip.get("slug") or "")
        if slug in TIPS_TO_REPAIR:
            by_slug[slug] = {
                "title": str(tip.get("title") or ""),
                "topic": str(row.get("topicSlug") or tip.get("topicSlug") or "equipamentos-uso"),
            }

    for slug in sorted(TIPS_TO_REPAIR):
        item = by_slug.get(slug)
        if not item or not item["title"]:
            log.warning("Dica alvo não encontrada: %s", slug)
            continue
        cover = _cover_image_data(item["title"], item["topic"], recent_image_urls)
        generation_meta = {
            "cover": cover["provenance"],
            "coverCorrection": {
                "method": "provider-search+gemini-vision",
                "correctedAt": "automatic-repair",
            },
        }
        response = client.post(
            f"{BASE_URL}/api/tips/replace-cover",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            json={
                "slug": slug,
                "coverImageUrl": cover["url"],
                "coverImageAlt": cover["alt"],
                "generationMeta": generation_meta,
            },
        )
        response.raise_for_status()
        recent_image_urls.append(cover["url"])
        log.info("Capa corrigida: dica %s -> %s", slug, response.status_code)


_LAST_VISION_CALL = 0.0


def _install_vision_rate_limit() -> None:
    """Respeita a cota de visão do Gemini durante a correção em lote."""
    global _LAST_VISION_CALL
    import services.image_providers.vision as vision_module
    import pipeline.gerar_dica as tips_module

    original = vision_module.verificar_correspondencia_visual

    def paced(image: bytes, mime: str, subject: str):
        global _LAST_VISION_CALL
        elapsed = time.monotonic() - _LAST_VISION_CALL
        if _LAST_VISION_CALL and elapsed < 16:
            time.sleep(16 - elapsed)
        _LAST_VISION_CALL = time.monotonic()
        approved, details = original(image, mime, subject)
        if not approved and "ClientError" in str(details.get("reason", "")):
            time.sleep(30)
            approved, details = original(image, mime, subject)
            _LAST_VISION_CALL = time.monotonic()
        return approved, details

    vision_module.verificar_correspondencia_visual = paced
    tips_module.verificar_correspondencia_visual = paced


def main() -> int:
    token = os.getenv("RECIPES_AGENT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("RECIPES_AGENT_TOKEN ausente")
    if os.getenv("SITE_BASE_URL", BASE_URL).rstrip("/") != BASE_URL:
        raise RuntimeError("A correção aceita somente Production: https://www.chocolicia.site")
    for key in ("GEMINI_API_KEY", "PIXABAY_API_KEY", "PEXELS_API_KEY"):
        if not os.getenv(key, "").strip():
            raise RuntimeError(f"{key} ausente")

    _install_vision_rate_limit()
    used = ImagensUsadasMemoria()
    selector = ImageSelector(
        providers=[WikimediaProvider(), PexelsProvider(), PixabayProvider()],
        max_verificacoes_visao=6,
    )
    with httpx.Client(timeout=45, follow_redirects=True) as client:
        recent_urls = _register_existing_recipe_images(client, token, used)
        failures = []
        for slug, spec in RECIPES_TO_REPAIR.items():
            try:
                recent_urls.append(_repair_recipe(client, token, selector, used, slug, spec))
            except Exception as exc:
                failures.append(f"receita:{slug}:{type(exc).__name__}")
                log.exception("Falha ao corrigir receita %s: %s", slug, type(exc).__name__)
        try:
            _repair_tips(client, token, recent_urls)
        except Exception as exc:
            failures.append(f"dicas:{type(exc).__name__}")
            log.exception("Falha ao corrigir capas de dicas: %s", type(exc).__name__)
    if failures:
        log.error("Correção parcial; alvos sem capa substituída: %s", failures)
        return 1
    log.info("Correção das capas selecionadas concluída.")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(levelname)s %(message)s")
    raise SystemExit(main())
