"""Substitui capas comprovadamente incorretas em receitas e dicas já publicadas.

Só atualiza capas após seleção por provedor permitido, licença, arquivo real,
deduplicação e confirmação visual Gemini. Nunca altera título, texto ou slug.
"""
from __future__ import annotations

import argparse
import base64
import logging
import os
import sys
import time
import unicodedata
from urllib.parse import urlparse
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
        "expected": "mousse de maracujá servida em taça, com polpa amarelo-alaranjada e sementes escuras de maracujá claramente visíveis na cobertura ou ao lado; uma mousse branca genérica, frutas vermelhas, morango, framboesa, hortelã ou sobremesa de chocolate NÃO correspondem",
        "terms": [
            "MouseDeMaracuja",
            "Mousse de maracujá passion fruit mousse dessert",
            "Brazilian passion fruit mousse in serving glass with yellow pulp and dark seeds",
            "mousse de maracuja sobremesa cremosa em taca com polpa e sementes"
        ],
    },
    "bolo-de-chocolate-classico": {
        "expected": "fatia de BOLO clássico de chocolate, com miolo aerado de bolo, camadas ou estrutura de bolo e cobertura/ganache; NÃO brownie, blondie, cookie, fondant ou sobremesa de chocolate sem bolo",
        "terms": [
            "classic chocolate layer cake slice with chocolate ganache",
            "homemade chocolate sponge cake layers with frosting",
            "traditional chocolate birthday cake slice ganache crumb",
            "bolo classico de chocolate em camadas cobertura cremosa",
        ],
    },
    "bolo-de-chocolate-fofinho-com-calda-cremosa": {
        "expected": "fatia de BOLO fofo de chocolate, com miolo leve e aerado de massa de bolo e calda ou cobertura cremosa de chocolate claramente visível; NÃO brownie compacto, cookie ou sobremesa com sorvete no lugar do bolo",
        "terms": [
            "fluffy chocolate sponge cake slice with glossy chocolate sauce",
            "soft airy chocolate layer cake with creamy ganache frosting",
            "Brazilian chocolate cake with brigadeiro sauce slice",
            "bolo fofinho de chocolate com calda cremosa fatia miolo aerado",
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

# Hashes dos arquivos problemáticos antes do lote atual. Permitem que o reparo
# seja retomado sem substituir novamente capas que já foram persistidas.
KNOWN_BAD_RECIPE_HASHES = {
    "mousse-de-maracuja-com-textura-aerada": {
        "d636891439bd372a3b49c7bec3639daddd9aa375bf8587e631713e663cab7c19",
        "06935b7234407b064a8bca75b5defe52a08ce28331d24bd157e5693ae61be6c0",
    },
    "bolo-de-chocolate-fofinho-com-calda-cremosa": {
        "d636891439bd372a3b49c7bec3639daddd9aa375bf8587e631713e663cab7c19",
        "38a3bd93ed60a16a3bd2772e112a13b02f8642e8c3de3ade90bb90bf3d005d2b",
    },
    "bolo-de-chocolate-classico": {
        "8a52aa19e81a096d5181702b646e4e314a4b0c2eb1abc1a8a3e59141c88126c0",
        "cdd653fb610b42e419dc0b1309b9127b964d87a567977fdd10d3cd141a98f5c5",
    },
    "torta-de-limao-com-base-crocante-e-creme-suave": {"3c9366645542d3bb7e0cbb0464d01b4ca129b5dbb2d346e2a263d41e1381e90f"},
}
KNOWN_BAD_TIP_HASHES = {
    "termometro-culinario-no-chocolate-uso-correto-e-leitura-precisa": "c113ee523b0767c13a5ec6c2252742eca85d02bd11cfb7046ca7e97a8d7c4f21",
    "uso-da-derretedeira-de-chocolate-para-evitar-desperdicio": "c113ee523b0767c13a5ec6c2252742eca85d02bd11cfb7046ca7e97a8d7c4f21",
}
def _is_thermometer_temperagem_tip(title: str) -> bool:
    normalized = unicodedata.normalize("NFKD", title.casefold()).encode("ascii", "ignore").decode("ascii")
    return "termometro" in normalized and "temperagem" in normalized


TIP_VISUAL_BRIEFS = {
    "termometro-culinario-no-chocolate-uso-correto-e-leitura-precisa": (
        "Fotografia horizontal de um termômetro culinário digital de espeto ou infravermelho "
        "medindo chocolate derretido em recipiente de confeitaria. O termômetro e seu visor "
        "ou haste devem estar nítidos e ser o assunto principal. Mãos podem aparecer ao "
        "demonstrar a medição. Não usar foto genérica de barras, bombons ou sobremesas."
    ),
    "uso-da-derretedeira-de-chocolate-para-evitar-desperdicio": (
        "Fotografia horizontal do processo profissional de derretimento de chocolate em confeitaria. "
        "Correspondência preferida: derretedeira elétrica profissional ou máquina de temperagem, "
        "com cuba de inox e chocolate líquido claramente visíveis. Alternativa visual aceitável: "
        "tigela ou cuba de inox com chocolate completamente derretido sendo mexido ou recolhido "
        "em bancada profissional de confeitaria, mostrando claramente a operação de derretimento. "
        "O chocolate líquido e o recipiente/equipamento devem dominar a composição. "
        "Não aceitar barras sólidas, bombons, trufas, cookies, sobremesas prontas, embalagens "
        "de chocolate, panelas vazias ou cozinhas genéricas."
    ),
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




def _mousse_description_is_specific(description: str) -> bool:
    text = (description or "").casefold()
    return any(term in text for term in ("maracuj", "passion fruit", "passionfruit"))



def _chocolate_cake_description_is_specific(description: str) -> bool:
    text = (description or "").casefold()
    cake_terms = ("bolo", "cake", "sponge", "layer cake")
    excluded_terms = ("brownie", "blondie", "cookie", "fudge square")
    return any(term in text for term in cake_terms) and not any(term in text for term in excluded_terms)


class _StrictRecipeVision(GeminiVerificadorVisao):
    """Não aceita mousse genérica como comprovação de mousse de maracujá."""

    def __init__(self, slug: str):
        self.slug = slug

    def verificar(self, image: bytes, mime: str, expected: str):
        result = super().verificar(image, mime, expected)
        if self.slug == "mousse-de-maracuja-com-textura-aerada" and not _mousse_description_is_specific(result.observacao):
            result.prato_correto = False
            result.observacao = (
                result.observacao + " | Reprovada: a descrição visual não confirma maracujá."
            )[:240]
        if self.slug in {
            "bolo-de-chocolate-classico",
            "bolo-de-chocolate-fofinho-com-calda-cremosa",
        } and not _chocolate_cake_description_is_specific(result.observacao):
            result.prato_correto = False
            result.observacao = (
                result.observacao + " | Reprovada: não foi confirmado bolo fofo; brownie não corresponde."
            )[:240]
        return result


def _blob_url(value: str) -> bool:
    parsed = urlparse(value or "")
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and host.endswith(".public.blob.vercel-storage.com")


def _persisted_recipe_cover_matches(
    saved_url: str,
    old_url: str,
    saved_source_url: str,
    expected_source_url: str,
    saved_hash: str,
    storage_hash: str,
) -> bool:
    """Valida o hash do WebP no Blob, não o hash do JPEG/PNG de origem."""
    return (
        bool(saved_url)
        and saved_url != old_url
        and _blob_url(saved_url)
        and saved_source_url == expected_source_url
        and len(saved_hash) == 64
        and all(char in "0123456789abcdef" for char in saved_hash.lower())
        and saved_hash.lower() == storage_hash.lower()
    )


def _repair_recipe(
    client: httpx.Client,
    token: str,
    selector: ImageSelector,
    used: ImagensUsadasMemoria,
    slug: str,
    spec: dict[str, Any],
) -> str:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    # O detalhe público das receitas usa cache CDN. O parâmetro exclusivo evita
    # ler uma versão anterior depois de um replace-cover recente.
    before_detail = _json(client.get(
        f"{BASE_URL}/api/recipes/{slug}?repairCheck={time.time_ns()}",
        headers=headers,
    ))
    before_recipe = before_detail.get("recipe") if isinstance(before_detail.get("recipe"), dict) else before_detail
    old_url = str(before_recipe.get("coverImageUrl") or before_recipe.get("cover_image_url") or "")
    before_meta = before_recipe.get("generationMeta") or before_recipe.get("generation_meta") or {}
    before_cover = before_meta.get("cover") if isinstance(before_meta, dict) else {}
    if not isinstance(before_cover, dict):
        before_cover = {}
    old_source_url = str(before_cover.get("sourceImageUrl") or "")
    old_verified = before_cover.get("verifiedFile") if isinstance(before_cover.get("verifiedFile"), dict) else {}
    old_storage = before_cover.get("storage") if isinstance(before_cover.get("storage"), dict) else {}
    old_hash = str(old_verified.get("sha256") or old_storage.get("sha256") or "").lower()

    # Reexecuções não devem substituir outra vez as capas que já saíram do lote
    # problemático. O hash atual e a URL Blob precisam estar persistidos.
    if (
        old_hash
        and old_hash not in KNOWN_BAD_RECIPE_HASHES.get(slug, set())
        and _blob_url(old_url)
        and old_source_url
        and bool(before_cover.get("sourcePageUrl"))
        and bool(before_cover.get("vision"))
    ):
        used.registrar(
            old_source_url,
            old_hash,
            str(before_cover.get("provider") or "unknown"),
            str(before_cover.get("providerImageId") or ""),
        )
        log.info("Capa da receita já reparada e persistida; ignorando: %s", slug)
        return old_source_url

    result = selector.selecionar(
        termos=spec["terms"],
        esperado=spec["expected"],
        prompt_imagem=spec["expected"],
        usadas=used,
        visao=_StrictRecipeVision(slug),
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
        headers=headers,
        json=payload,
    )
    response_data = _json(response)
    after_detail = _json(client.get(
        f"{BASE_URL}/api/recipes/{slug}?repairVerify={time.time_ns()}",
        headers=headers,
    ))
    after_recipe = after_detail.get("recipe") if isinstance(after_detail.get("recipe"), dict) else after_detail
    saved_url = str(after_recipe.get("coverImageUrl") or after_recipe.get("cover_image_url") or "")
    saved_meta = after_recipe.get("generationMeta") or after_recipe.get("generation_meta") or {}
    saved_cover = saved_meta.get("cover") if isinstance(saved_meta, dict) else {}
    saved_verified = saved_cover.get("verifiedFile") if isinstance(saved_cover, dict) else {}
    saved_storage = saved_cover.get("storage") if isinstance(saved_cover, dict) else {}
    saved_hash = str(saved_verified.get("sha256") or "") if isinstance(saved_verified, dict) else ""
    storage_hash = str(saved_storage.get("sha256") or "") if isinstance(saved_storage, dict) else ""
    saved_source_url = str(saved_cover.get("sourceImageUrl") or "") if isinstance(saved_cover, dict) else ""
    response_url = str(response_data.get("coverImageUrl") or "")
    if (
        response_url != saved_url
        or not _persisted_recipe_cover_matches(
            saved_url,
            old_url,
            saved_source_url,
            result.cover["sourceImageUrl"],
            saved_hash,
            storage_hash,
        )
        or (old_source_url and saved_source_url == old_source_url)
    ):
        raise RuntimeError(
            f"A API não confirmou URL Blob, origem e SHA-256 persistidos para a capa da receita {slug}."
        )
    used.registrar(
        result.cover["sourceImageUrl"], meta["sha256"],
        result.cover["provider"], meta.get("provider_image_id", ""),
    )
    log.info(
        "Capa corrigida e confirmada: receita %s -> %s (SHA-256 Blob: %s)",
        slug, response.status_code, saved_hash,
    )
    return result.cover["sourceImageUrl"]


def _repair_tips(
    client: httpx.Client, token: str, recent_image_urls: list[str],
    recent_image_hashes: set[str],
) -> None:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Cache-Control": "no-store",
    }
    history_url = f"{BASE_URL}/api/tips/agent/history?limit=50"
    rows = _json(client.get(history_url, headers=headers)).get("items", [])
    if not isinstance(rows, list):
        raise ValueError("tips_agent_history_contract_invalid")

    by_slug = {}
    target_slugs = set(TIPS_TO_REPAIR)
    thermometer_temperagem_slugs: set[str] = set()
    # A rota pública remove generationMeta deliberadamente. A rota privada do
    # agente devolve somente o mínimo necessário: URL, SHA-256 e conteúdo editorial.
    for row in rows:
        if not isinstance(row, dict):
            continue
        tip = row.get("tip") if isinstance(row.get("tip"), dict) else row
        image_url = str(tip.get("coverImageUrl") or tip.get("cover_image_url") or "")
        image_sha = str(tip.get("coverImageSha256") or "").strip().lower()
        if image_url and image_url not in recent_image_urls:
            recent_image_urls.append(image_url)
        if not image_sha and image_url:
            image_sha = _hash_existing_image(image_url)
        if image_sha:
            recent_image_hashes.add(image_sha)
        elif image_url:
            raise RuntimeError(
                f"Não foi possível confirmar o SHA-256 da capa existente da dica {tip.get('slug') or 'sem-slug'}."
            )
        slug = str(tip.get("slug") or "")
        title = str(tip.get("title") or "")
        if slug in TIPS_TO_REPAIR or _is_thermometer_temperagem_tip(title):
            by_slug[slug] = {
                "title": title,
                "topic": str(tip.get("topicSlug") or tip.get("topic_slug") or "equipamentos-uso"),
                "content": str(tip.get("content") or ""),
                "excerpt": str(tip.get("excerpt") or ""),
                "old_url": image_url,
                "old_sha": image_sha,
            }
            if _is_thermometer_temperagem_tip(title):
                target_slugs.add(slug)
                thermometer_temperagem_slugs.add(slug)

    missing = sorted(slug for slug in TIPS_TO_REPAIR if slug not in by_slug or not by_slug[slug]["title"])
    if missing:
        raise RuntimeError("Dicas obrigatórias ausentes ou sem título: " + ", ".join(missing))
    if not thermometer_temperagem_slugs:
        raise RuntimeError("Dica obrigatória de termômetro na temperagem não encontrada no histórico privado.")

    for slug in sorted(target_slugs):
        item = by_slug[slug]
        known_bad_sha = KNOWN_BAD_TIP_HASHES.get(slug, "")
        if _blob_url(item["old_url"]) and item["old_sha"] and (
            not known_bad_sha or item["old_sha"] != known_bad_sha
        ):
            log.info("Capa da dica já está no Blob e tem hash persistido; ignorando: %s", slug)
            continue

        contexto = TIP_VISUAL_BRIEFS.get(slug) or (
            f"Título: {item['title']}. Resumo: {item['excerpt']}. "
            f"Categoria: {item['topic']}. Conteúdo de apoio: {item['content'][:1000]}"
        )
        if slug not in TIP_VISUAL_BRIEFS and _is_thermometer_temperagem_tip(item["title"]):
            contexto = (
                "Fotografia horizontal de termômetro culinário digital medindo chocolate "
                "derretido durante a temperagem. O visor ou a haste de medição precisa estar "
                "nítido e ser o assunto principal. Não usar foto genérica de barras, bombons "
                "ou sobremesas sem o termômetro."
            )
        cover = _cover_image_data(
            item["title"], item["topic"], recent_image_urls,
            sorted(recent_image_hashes), contexto,
        )
        if not cover.get("image_data_base64"):
            raise RuntimeError(f"A capa validada da dica {slug} não trouxe os bytes WebP aprovados.")
        generation_meta = {
            "cover": cover["provenance"],
            "coverCorrection": {
                "method": "provider-search+gemini-groq-openrouter-vision",
                "correctedAt": "automatic-repair",
            },
        }
        response = client.post(
            f"{BASE_URL}/api/tips/replace-cover",
            headers=headers,
            json={
                "slug": slug,
                "coverImageUrl": cover["url"],
                "coverImageAlt": cover["alt"],
                "generationMeta": generation_meta,
                "coverImageDataBase64": cover["image_data_base64"],
            },
        )
        response_data = _json(response)
        blob_url = str(response_data.get("coverImageUrl") or "")
        blob_hash = str(response_data.get("coverImageSha256") or "").strip().lower()
        if (
            not _blob_url(blob_url)
            or blob_url == item["old_url"]
            or cover["provenance"]["verifiedFile"]["sha256"] in recent_image_hashes
            or len(blob_hash) != 64
            or not all(char in "0123456789abcdef" for char in blob_hash)
        ):
            raise RuntimeError(f"A API não confirmou uma nova capa no Vercel Blob para a dica {slug}.")

        refreshed = _json(client.get(history_url, headers=headers)).get("items", [])
        saved = next(
            (
                row for row in refreshed
                if isinstance(row, dict) and str(row.get("slug") or "") == slug
            ),
            None,
        )
        saved_url = str((saved or {}).get("coverImageUrl") or "")
        saved_hash = str((saved or {}).get("coverImageSha256") or "").strip().lower()
        if not saved or saved_url != blob_url or saved_hash != blob_hash or not _blob_url(saved_url):
            raise RuntimeError(
                f"A API não confirmou URL Blob e SHA-256 persistidos no histórico privado da dica {slug}."
            )
        recent_image_urls.append(blob_url)
        recent_image_hashes.add(blob_hash)
        log.info("Capa corrigida e confirmada: dica %s -> %s (SHA-256: %s)", slug, response.status_code, saved_hash)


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
        # O verificador já faz fallback Gemini -> Groq -> OpenRouter. Não repita a chamada
        # inteira quando os dois provedores recusarem ou estiverem indisponíveis.
        approved, details = original(image, mime, subject)
        return approved, details

    vision_module.verificar_correspondencia_visual = paced
    tips_module.verificar_correspondencia_visual = paced


def main() -> int:
    parser = argparse.ArgumentParser(description="Corrige capas antigas publicadas da Chocolícia.")
    parser.add_argument(
        "--tips-only",
        action="store_true",
        help="Migra somente as três capas de dicas; não altera capas de receitas.",
    )
    args = parser.parse_args()
    token = next((
        os.getenv(key, "").strip()
        for key in (
            "RECIPES_AGENT_TOKEN",
            "SITE_TOKEN_PUBLISH_PROD",
            "SITE_TOKEN_PUBLISH",
            "SITE_TOKEN_DRAFT_PROD",
            "SITE_TOKEN_DRAFT",
        )
        if os.getenv(key, "").strip()
    ), "")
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
        if not args.tips_only:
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
