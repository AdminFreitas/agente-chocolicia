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
from agente_receitas.services.image_providers.storage import baixar_imagem_em_memoria

log = logging.getLogger("chocolicia.repair_covers")
BASE_URL = "https://www.chocolicia.site"
RECIPES_TO_REPAIR = {
    "mousse-de-maracuja-com-textura-aerada": {
        "expected": "mousse cremosa e aerada de maracujá, em taça ou recipiente, com aparência de sobremesa de maracujá; não bolo, torta ou sobremesa de chocolate",
        "terms": [
            "mousse de maracujá",
            "mousse de maracuja Brazilian passion fruit dessert",
            "Brazilian passion fruit mousse in glass bowl with seeds",
            "mousse de maracuja sobremesa cremosa em taca",
        ],
    },
    "bolo-de-chocolate-classico": {
        "expected": "bolo clássico de chocolate, com massa visivelmente de chocolate e cobertura ou ganache; não bolo de frutas ou bolo claro",
        "terms": [
            "classic chocolate cake slice chocolate frosting",
            "homemade chocolate cake with ganache",
            "bolo de chocolate fatia cobertura",
        ],
    },
    "bolo-de-chocolate-fofinho-com-calda-cremosa": {
        "expected": "fatia ou bolo fofinho de chocolate com calda ou cobertura cremosa de chocolate claramente visível; não bolo seco sem calda ou bolo de outro sabor",
        "terms": [
            "fluffy chocolate cake slice with chocolate sauce",
            "soft chocolate cake glossy chocolate ganache",
            "bolo de chocolate fofinho com calda cremosa",
        ],
    },
    "torta-de-limao-com-base-crocante-e-creme-suave": {
        "expected": "torta de limão com base de massa e recheio cremoso amarelo de limão, podendo ter merengue; não torta de maçã ou torta de outra fruta",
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


def _hash_existing_image(url: str) -> str:
    providers = (WikimediaProvider(), PexelsProvider(), PixabayProvider())
    allowed_hosts = tuple({host for provider in providers for host in provider.IMAGE_HOSTS})
    return baixar_imagem_em_memoria(url, hosts_permitidos=allowed_hosts).sha256


def _sha256_from_cover_metadata(cover: dict[str, Any]) -> str:
    """Obtém o hash do arquivo já persistido sem depender da URL temporária do provedor."""
    for key in ("verifiedFile", "storage"):
        record = cover.get(key)
        if not isinstance(record, dict):
            continue
        sha = str(record.get("sha256") or "").strip().lower()
        if len(sha) == 64 and all(char in "0123456789abcdef" for char in sha):
            return sha
    return ""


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
                cover = {}
            listed = next((item for item in items if isinstance(item, dict) and str(item.get("slug") or "") == slug), {})
            source_url = str(
                cover.get("sourceImageUrl")
                or cover.get("originalSourceImageUrl")
                or listed.get("coverImageUrl")
                or listed.get("cover_image_url")
                or ""
            )
            provider = str(cover.get("provider") or "")
            provider_id = str(cover.get("providerImageId") or "")
            if not source_url:
                raise RuntimeError("url_de_origem_da_capa_ausente")

            # O site já baixou, validou e persistiu a imagem no Blob. O hash
            # storage.sha256 (ou verifiedFile.sha256) é a referência durável
            # do arquivo salvo. Não refaça o download de URLs Pixabay antigas:
            # a documentação do provedor permite exibição temporária e proíbe
            # hotlink permanente; essas URLs podem deixar de responder.
            sha = _sha256_from_cover_metadata(cover)
            if sha:
                log.info("Hash da capa existente recuperado dos metadados persistidos: %s", slug)
            else:
                # Compatibilidade com registros legados sem hash persistido.
                sha = _hash_existing_image(source_url)
            used.registrar(source_url, sha, provider or "unknown", provider_id)
        except Exception as exc:
            raise RuntimeError(
                f"Não foi possível verificar a imagem existente da receita {slug}: {type(exc).__name__}"
            ) from exc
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
    before_detail = _json(client.get(
        f"{BASE_URL}/api/recipes/{slug}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    ))
    before_recipe = before_detail.get("recipe") if isinstance(before_detail.get("recipe"), dict) else before_detail
    old_url = str(before_recipe.get("coverImageUrl") or before_recipe.get("cover_image_url") or "")
    before_meta = before_recipe.get("generationMeta") or before_recipe.get("generation_meta") or {}
    before_cover = before_meta.get("cover") if isinstance(before_meta, dict) else {}
    old_source_url = str(before_cover.get("sourceImageUrl") or "") if isinstance(before_cover, dict) else ""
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
    after_detail = _json(client.get(
        f"{BASE_URL}/api/recipes/{slug}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    ))
    after_recipe = after_detail.get("recipe") if isinstance(after_detail.get("recipe"), dict) else after_detail
    saved_url = str(after_recipe.get("coverImageUrl") or after_recipe.get("cover_image_url") or "")
    saved_meta = after_recipe.get("generationMeta") or after_recipe.get("generation_meta") or {}
    saved_cover = saved_meta.get("cover") if isinstance(saved_meta, dict) else {}
    saved_file = saved_cover.get("verifiedFile") if isinstance(saved_cover, dict) else {}
    saved_hash = str(saved_file.get("sha256") or "") if isinstance(saved_file, dict) else ""
    saved_source_url = str(saved_cover.get("sourceImageUrl") or "") if isinstance(saved_cover, dict) else ""
    if (
        not saved_url or saved_url == old_url
        or saved_source_url != result.cover["sourceImageUrl"]
        or saved_hash != meta["sha256"]
    ):
        raise RuntimeError(
            f"A API não confirmou a URL persistida, origem e SHA-256 novos para a capa da receita {slug}."
        )
    used.registrar(
        result.cover["sourceImageUrl"], meta["sha256"],
        result.cover["provider"], meta.get("provider_image_id", ""),
    )
    log.info("Capa corrigida: receita %s -> %s", slug, response.status_code)
    return result.cover["sourceImageUrl"]


def _repair_tips(
    client: httpx.Client, token: str, recent_image_urls: list[str],
    recent_image_hashes: set[str],
) -> None:
    rows = _json(client.get(
        f"{BASE_URL}/api/tips?limit=50",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )).get("items", [])
    if not isinstance(rows, list):
        raise ValueError("tips_list_contract_invalid")
    by_slug = {}
    # Registrar primeiro todas as capas de dicas já publicadas, inclusive as que
    # não estão no lote de reparo. A comparação usa URL e SHA-256 do arquivo.
    for row in rows:
        if not isinstance(row, dict):
            continue
        tip = row.get("tip") if isinstance(row.get("tip"), dict) else row
        image_url = str(tip.get("coverImageUrl") or tip.get("cover_image_url") or "")
        if image_url and image_url not in recent_image_urls:
            recent_image_urls.append(image_url)
        generation_meta = tip.get("generationMeta") or tip.get("generation_meta") or {}
        cover_meta = generation_meta.get("cover") if isinstance(generation_meta, dict) else {}
        if not isinstance(cover_meta, dict):
            cover_meta = {}
        verified = cover_meta.get("verifiedFile") or {}
        sha = str(verified.get("sha256") or "") if isinstance(verified, dict) else ""
        if image_url and not sha:
            sha = _hash_existing_image(image_url)
        if sha:
            recent_image_hashes.add(sha)
        elif image_url:
            raise RuntimeError(f"Não foi possível calcular SHA-256 da capa existente da dica {tip.get('slug') or 'sem-slug'}.")
        slug = str(tip.get("slug") or "")
        if slug in TIPS_TO_REPAIR:
            by_slug[slug] = {
                "title": str(tip.get("title") or ""),
                "topic": str(tip.get("topicSlug") or tip.get("topic_slug") or row.get("topicSlug") or "equipamentos-uso"),
                "content": str(tip.get("content") or tip.get("body") or ""),
                "excerpt": str(tip.get("excerpt") or tip.get("summary") or ""),
                "old_url": image_url,
            }

    missing = sorted(slug for slug in TIPS_TO_REPAIR if slug not in by_slug or not by_slug[slug]["title"])
    if missing:
        raise RuntimeError("Dicas obrigatórias ausentes ou sem título: " + ", ".join(missing))

    for slug in sorted(TIPS_TO_REPAIR):
        item = by_slug[slug]
        contexto = (
            f"Título: {item['title']}. Resumo: {item['excerpt']}. "
            f"Categoria: {item['topic']}. Conteúdo de apoio: {item['content'][:1800]}"
        )
        cover = _cover_image_data(
            item["title"], item["topic"], recent_image_urls,
            sorted(recent_image_hashes), contexto,
        )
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
        if cover["url"] == item["old_url"] or cover["provenance"]["verifiedFile"]["sha256"] in recent_image_hashes:
            raise RuntimeError(f"A capa da dica {slug} não é nova ou reutiliza hash anterior.")

        # Reconsultar a API: HTTP 2xx isolado não comprova que o registro mudou.
        refreshed = _json(client.get(
            f"{BASE_URL}/api/tips?limit=50",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )).get("items", [])
        saved = None
        for row in refreshed if isinstance(refreshed, list) else []:
            if not isinstance(row, dict):
                continue
            candidate = row.get("tip") if isinstance(row.get("tip"), dict) else row
            if str(candidate.get("slug") or "") == slug:
                saved = candidate
                break
        saved_url = str((saved or {}).get("coverImageUrl") or (saved or {}).get("cover_image_url") or "")
        saved_meta = (saved or {}).get("generationMeta") or (saved or {}).get("generation_meta") or {}
        saved_cover = saved_meta.get("cover") if isinstance(saved_meta, dict) else {}
        saved_file = saved_cover.get("verifiedFile") if isinstance(saved_cover, dict) else {}
        saved_hash = str(saved_file.get("sha256") or "") if isinstance(saved_file, dict) else ""
        provenance_ok = (
            isinstance(saved_cover, dict)
            and bool(saved_cover.get("provider"))
            and bool(saved_cover.get("sourcePageUrl"))
            and bool(saved_cover.get("license"))
            and bool(saved_cover.get("author"))
            and bool(saved_cover.get("attributionText"))
        )
        if not saved or saved_url != cover["url"] or saved_hash != cover["provenance"]["verifiedFile"]["sha256"] or not provenance_ok:
            raise RuntimeError(f"A API não confirmou URL, SHA-256 e proveniência da capa da dica {slug}.")
        recent_image_urls.append(cover["url"])
        recent_image_hashes.add(cover["provenance"]["verifiedFile"]["sha256"])
        log.info("Capa corrigida e confirmada: dica %s -> %s", slug, response.status_code)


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
        # O verificador já faz fallback Gemini -> Groq. Não repita a chamada
        # inteira quando os dois provedores recusarem ou estiverem indisponíveis.
        approved, details = original(image, mime, subject)
        return approved, details

    vision_module.verificar_correspondencia_visual = paced
    tips_module.verificar_correspondencia_visual = paced


def main() -> int:
    token = os.getenv("RECIPES_AGENT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("RECIPES_AGENT_TOKEN ausente")
    if os.getenv("SITE_BASE_URL", BASE_URL).rstrip("/") != BASE_URL:
        raise RuntimeError("A correção aceita somente Production: https://www.chocolicia.site")
    if not any(os.getenv(key, "").strip() for key in ("GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY")):
        raise RuntimeError("Configure GEMINI_API_KEY, GROQ_API_KEY ou OPENROUTER_API_KEY para a validação visual.")
    for key in ("PIXABAY_API_KEY", "PEXELS_API_KEY"):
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
        recent_hashes: set[str] = set()
        # Hashes das receitas vêm do registro persistido na memória de deduplicação;
        # as dicas serão carregadas e adicionadas antes de selecionar qualquer capa.
        recent_hashes.update(getattr(used, "_hashes", set()))
        failures = []
        for slug, spec in RECIPES_TO_REPAIR.items():
            try:
                recent_urls.append(_repair_recipe(client, token, selector, used, slug, spec))
            except Exception as exc:
                failures.append(f"receita:{slug}:{type(exc).__name__}")
                log.exception("Falha ao corrigir receita %s: %s", slug, type(exc).__name__)
        recent_hashes.update(getattr(used, "_hashes", set()))
        try:
            _repair_tips(client, token, recent_urls, recent_hashes)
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
