"""Migra capas históricas do Pixabay/Pexels para o Blob público da Chocolícia.

A migração usa o identificador da página original do provedor. Ela nunca troca
uma foto por outra aproximada e nunca altera autoria/licença/crédito no banco.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from agente_receitas.services.image_providers.storage import (
    baixar_imagem_em_memoria,
    preparar_imagem_webp_base64,
)

log = logging.getLogger("chocolicia.reparar_capas")
TIMEOUT = 25.0
LIMITE_POR_EXECUCAO = 24


def _get_json(client: httpx.Client, url: str, *, headers: dict | None = None, params: dict | None = None) -> dict:
    response = client.get(url, headers=headers, params=params)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("resposta_json_invalida")
    return data


def _id_pixabay(source_page_url: str) -> str | None:
    parsed = urlparse(source_page_url)
    if parsed.scheme != "https" or parsed.hostname not in {"pixabay.com", "www.pixabay.com"}:
        return None
    match = re.search(r"-(\d{5,})/?$", parsed.path)
    return match.group(1) if match else None


def _id_pexels(source_page_url: str) -> str | None:
    parsed = urlparse(source_page_url)
    if parsed.scheme != "https" or parsed.hostname not in {"pexels.com", "www.pexels.com"}:
        return None
    match = re.search(r"-(\d{5,})/?$", parsed.path)
    return match.group(1) if match else None


def _pixabay_image_candidates(client: httpx.Client, media_id: str, api_key: str) -> list[str]:
    """Return fresh URLs for the exact Pixabay image id, highest resolution first."""
    data = _get_json(
        client,
        "https://pixabay.com/api/",
        params={
            "key": api_key,
            "id": media_id,
            "image_type": "photo",
            "orientation": "horizontal",
            "safesearch": "true",
        },
    )
    hits = data.get("hits")
    if not isinstance(hits, list):
        raise ValueError("pixabay_hits_invalid")
    hit = next(
        (item for item in hits if isinstance(item, dict) and str(item.get("id")) == media_id),
        None,
    )
    if not hit:
        raise ValueError("pixabay_original_id_not_found")
    page_url = str(hit.get("pageURL") or "")
    if _id_pixabay(page_url) != media_id:
        raise ValueError("pixabay_page_id_mismatch")

    allowed_hosts = {"pixabay.com", "cdn.pixabay.com"}
    # Pixabay URLs stored in older records may be time-limited. Refresh from
    # the provider's exact original image ID, and try every high-resolution
    # rendition in order before falling back to the stale URL already stored.
    candidates: list[str] = []
    for field in ("fullHDURL", "imageURL", "largeImageURL"):
        value = hit.get(field)
        if not isinstance(value, str) or not value:
            continue
        parsed = urlparse(value)
        if parsed.scheme == "https" and (parsed.hostname or "").lower() in allowed_hosts and value not in candidates:
            candidates.append(value)
    if not candidates:
        raise ValueError("pixabay_image_url_invalid")
    return candidates


def _pexels_image(client: httpx.Client, media_id: str, api_key: str) -> str:
    data = _get_json(
        client,
        f"https://api.pexels.com/v1/photos/{media_id}",
        headers={"Authorization": api_key},
    )
    if str(data.get("id")) != media_id:
        raise ValueError("pexels_original_id_mismatch")
    page_url = str(data.get("url") or "")
    if not page_url or media_id not in page_url:
        raise ValueError("pexels_page_id_mismatch")
    src = data.get("src")
    image_url = src.get("original") if isinstance(src, dict) else None
    if not isinstance(image_url, str) or urlparse(image_url).hostname != "images.pexels.com":
        raise ValueError("pexels_image_url_invalid")
    return image_url


def _cover_metadata(detail: dict[str, Any]) -> dict[str, Any] | None:
    meta = detail.get("generationMeta") or detail.get("generation_meta") or {}
    if not isinstance(meta, dict):
        return None
    cover = meta.get("cover")
    if not isinstance(cover, dict):
        return None
    required = ("provider", "sourcePageUrl", "author", "license", "attributionText")
    if any(not isinstance(cover.get(key), str) or not cover[key].strip() for key in required):
        return None
    return cover


def _get_published_recipes(client: httpx.Client, base_url: str, token: str) -> list[dict[str, Any]]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while len(items) < LIMITE_POR_EXECUCAO:
        params: dict[str, str | int] = {"limit": min(24, LIMITE_POR_EXECUCAO - len(items))}
        if cursor:
            params["cursor"] = cursor
        response = client.get(f"{base_url}/api/recipes", headers=headers, params=params)
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict) or not isinstance(body.get("items"), list):
            raise ValueError("recipes_list_contract_invalid")
        items.extend(item for item in body["items"] if isinstance(item, dict))
        next_cursor = body.get("nextCursor") or body.get("next_cursor")
        if not isinstance(next_cursor, str) or not next_cursor:
            break
        cursor = next_cursor
    return items[:LIMITE_POR_EXECUCAO]


def _repair_one(
    client: httpx.Client,
    *,
    base_url: str,
    token: str,
    recipe: dict[str, Any],
    pixabay_key: str,
    pexels_key: str,
) -> str:
    slug = recipe.get("slug")
    if not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        return "slug_invalid"
    current_url = str(recipe.get("coverImageUrl") or recipe.get("cover_image_url") or "")
    current_host = urlparse(current_url).hostname or ""
    if current_host.endswith(".public.blob.vercel-storage.com"):
        return "already_persistent"

    detail_response = client.get(f"{base_url}/api/recipes/{slug}", headers={"Accept": "application/json"})
    detail_response.raise_for_status()
    detail = detail_response.json()
    if not isinstance(detail, dict):
        return "recipe_detail_invalid"
    cover = _cover_metadata(detail)
    if cover is None:
        return "provenance_incomplete"

    provider = str(cover.get("provider", "")).lower()
    source_page = str(cover.get("sourcePageUrl", ""))
    stored_source = cover.get("sourceImageUrl")
    refresh_urls: list[str] = []
    if provider == "pixabay":
        media_id = _id_pixabay(source_page)
        if not media_id:
            return "pixabay_source_page_invalid"
        allowed_hosts = ("pixabay.com", "cdn.pixabay.com")
        try:
            refresh_urls = _pixabay_image_candidates(client, media_id, pixabay_key) if pixabay_key else []
        except Exception as exc:
            log.warning("Não foi possível renovar URL Pixabay de %s (%s)", slug, type(exc).__name__)
            refresh_urls = []
    elif provider == "pexels":
        media_id = _id_pexels(source_page)
        if not media_id:
            return "pexels_source_page_invalid"
        allowed_hosts = ("images.pexels.com",)
        try:
            refresh_url = _pexels_image(client, media_id, pexels_key) if pexels_key else None
            refresh_urls = [refresh_url] if refresh_url else []
        except Exception as exc:
            log.warning("Não foi possível renovar URL Pexels de %s (%s)", slug, type(exc).__name__)
            refresh_url = None
            refresh_urls = []
    else:
        return "provider_not_supported"

    # URLs do provedor são temporárias. Tenta primeiro as URLs renovadas
    # pela API para o MESMO ID de imagem; só depois tenta a URL histórica.
    candidates: list[str] = list(refresh_urls)
    if isinstance(stored_source, str):
        parsed_source = urlparse(stored_source)
        if parsed_source.scheme == "https" and (parsed_source.hostname or "").lower() in allowed_hosts and stored_source not in candidates:
            candidates.append(stored_source)
    if not candidates:
        return f"{provider}_source_unavailable"

    downloaded = None
    encoded = None
    last_download_error: Exception | None = None
    for candidate in candidates:
        try:
            candidate_download = baixar_imagem_em_memoria(candidate, hosts_permitidos=allowed_hosts)
            candidate_encoded, _ = preparar_imagem_webp_base64(candidate_download.conteudo)
            downloaded = candidate_download
            encoded = candidate_encoded
            break
        except Exception as exc:
            last_download_error = exc
    if downloaded is None or encoded is None:
        log.warning("Não foi possível baixar/processar a capa %s (%s)", slug, type(last_download_error).__name__)
        return f"{provider}_download_failed"
    fresh_url = downloaded.url_final

    response = client.post(
        f"{base_url}/api/recipes/repair-cover",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        json={
            "slug": slug,
            "sourceImageUrl": fresh_url,
            "coverImageDataBase64": encoded,
        },
    )
    if response.status_code not in (200, 201):
        return f"api_http_{response.status_code}"
    result = response.json()
    if not isinstance(result, dict) or result.get("slug") != slug:
        return "api_response_invalid"
    return "restored" if result.get("restored") is True else "already_persistent"


def main() -> int:
    base_url = os.getenv("SITE_BASE_URL", "https://www.chocolicia.site").rstrip("/")
    token = os.getenv("RECIPES_AGENT_TOKEN", "").strip()
    pixabay_key = os.getenv("PIXABAY_API_KEY", "").strip()
    pexels_key = os.getenv("PEXELS_API_KEY", "").strip()
    if base_url != "https://www.chocolicia.site" or not token:
        log.error("Restauração de capas desabilitada: alvo ou token ausente")
        return 2

    totals: dict[str, int] = {}
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
        try:
            recipes = _get_published_recipes(client, base_url, token)
        except Exception as exc:
            log.error("Não foi possível listar receitas publicadas (%s)", type(exc).__name__)
            return 1
        for recipe in recipes:
            slug = str(recipe.get("slug") or "sem-slug")
            try:
                result = _repair_one(
                    client,
                    base_url=base_url,
                    token=token,
                    recipe=recipe,
                    pixabay_key=pixabay_key,
                    pexels_key=pexels_key,
                )
            except Exception as exc:
                result = f"failed_{type(exc).__name__}"
            totals[result] = totals.get(result, 0) + 1
            log.info("Capa %s: %s", slug, result)

    log.info("Resumo de restauração: %s", totals)
    failures = {key: count for key, count in totals.items() if key not in {"restored", "already_persistent"}}
    if failures:
        log.error("A restauração não foi concluída para todos os registros: %s", failures)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(levelname)s %(message)s")
    raise SystemExit(main())
