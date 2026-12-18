"""
services/image_providers/selector.py — Orquestrador de busca, filtragem,
seleção e persistência de imagens para o Chocolícia.
"""

import os
import re
import logging
from typing import Any, Dict, List, Optional

from services.image_providers.base import StandardImageResult
from services.image_providers.pixabay import PixabayProvider
from services.image_providers.pexels import PexelsProvider
from services.image_providers.openverse import OpenverseProvider
from services.image_providers.wikimedia import WikimediaProvider
from services.image_providers.storage import baixar_e_processar_imagem
from services.image_providers.database import registrar_imagem
from agente_receitas.services.image_providers.storage import (
    baixar_imagem_em_memoria,
    preparar_imagem_webp_base64,
)
from services.image_providers.vision import verificar_correspondencia_visual
from services.image_providers.query_builder import build_recipe_image_queries
from services.image_providers.relevance import rank_image_candidates

logger = logging.getLogger(__name__)

# Limite global de downloads/verificações visuais por execução de busca.
MAX_VISUAL_CHECKS = 20


# Termos culinários frequentes de confeitaria (PT -> EN) para enriquecimento de busca
DICIONARIO_CULINARIO_EN = {
    "bolo": "cake",
    "bolos": "cakes",
    "cenoura": "carrot",
    "chocolate": "chocolate",
    "morango": "strawberry",
    "limao": "lemon",
    "limão": "lemon",
    "torta": "pie tart",
    "tortas": "tarts pies",
    "brigadeiro": "chocolate truffles fudge",
    "trufa": "chocolate truffle",
    "trufas": "chocolate truffles",
    "bombom": "chocolate bonbon",
    "brownie": "chocolate brownie",
    "cupcake": "cupcake",
    "pudim": "caramel pudding flan",
    "mousse": "mousse dessert",
    "maracuja": "passion fruit",
    "maracujá": "passion fruit",
    "batedeira": "stand mixer",
    "mixer": "hand blender",
    "termometro": "kitchen thermometer",
    "termômetro": "kitchen thermometer",
    "cookies": "chocolate chip cookies",
    "biscoito": "cookies biscuits",
    "doce": "dessert sweet",
    "doces": "desserts sweets",
    "sobremesa": "dessert",
    "confeitaria": "pastry confectionery bakery",
    "aniversario": "birthday cake",
    "aniversário": "birthday cake",
}

STOPWORDS = {
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "de", "do", "da", "dos",
    "das", "em", "no", "na", "nos", "nas", "por", "para", "com", "sem", "sob",
    "sobre", "e", "ou", "que", "se", "como", "facil", "fácil", "rapido", "rápido",
    "caseiro", "caseira", "delicioso", "deliciosa", "receita", "passo",
}


class ImageSelector:
    """Gerencia a consulta a múltiplos bancos de imagens e seleciona a melhor candidata."""

    def __init__(self):
        # Inicializa os quatro provedores respeitando a ordem de prioridade
        self.providers = [
            PixabayProvider(),      # Prioritário
            PexelsProvider(),       # Complementar fotográfico
            OpenverseProvider(),    # Complementar Creative Commons
            WikimediaProvider(),    # Complementar enciclopédico/educativo
        ]

    def _gerar_queries(
        self,
        titulo: str,
        categoria: str = "",
        subcategoria: str = "",
        ingredientes: Optional[List[str]] = None,
    ) -> List[tuple[str, str]]:
        """
        Retorna lista de tuplas (query, idioma), ordenadas por especificidade.
        """
        # Consultas específicas do prato e ingredientes antes de categorias genéricas.
        return build_recipe_image_queries(titulo, categoria, subcategoria, ingredientes)

    def buscar_e_armazenar_imagem(
        self,
        titulo: str,
        categoria: str = "",
        subcategoria: str = "",
        ingredientes: Optional[List[str]] = None,
        min_width: int = 1280,
        baixar: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """Busca em todos os provedores, ranqueia metadados e só então valida visualmente.

        O ranking melhora a ordem de avaliação; não substitui nem flexibiliza
        licença, dimensões, proveniência, deduplicação ou aprovação visual.
        """
        # Três consultas de maior especificidade equilibram precisão e limites das APIs.\n        queries = self._gerar_queries(titulo, categoria, subcategoria, ingredientes)[:3]
        provedores_ativos = [p for p in self.providers if p.is_available()]
        if not provedores_ativos:
            logger.warning("[ImageSelector] Nenhum provedor de imagem ativo/configurado.")
            return None

        candidatos_por_id: dict[tuple[str, str], StandardImageResult] = {}
        for query_texto, lang in queries:
            for provider in provedores_ativos:
                try:
                    encontrados = provider.search(
                        query=query_texto,
                        limit=10,
                        min_width=min_width,
                        lang=lang,
                    )
                except Exception as exc:
                    logger.warning(
                        "Busca de imagens falhou em %s (%s)",
                        provider.name,
                        type(exc).__name__,
                    )
                    continue
                for candidata in encontrados or []:
                    chave = (candidata.provider, str(candidata.provider_image_id))
                    anterior = candidatos_por_id.get(chave)
                    # Mantém a primeira consulta que encontrou a imagem, que é
                    # a mais específica por construção da lista de queries.
                    if anterior is None:
                        candidatos_por_id[chave] = candidata

        validos = [
            candidata for candidata in candidatos_por_id.values()
            if candidata.is_commercial_friendly
            and candidata.is_horizontal
            and candidata.width >= min_width
        ]
        if not validos:
            logger.warning("[ImageSelector] Nenhuma candidata passou pela triagem técnica.")
            return None

        alvo = (
            f"{titulo}. Categoria: {categoria}. Subcategoria: {subcategoria}. "
            f"Ingredientes principais: {', '.join((ingredientes or [])[:8])}."
        )
        ordenados = rank_image_candidates(validos, alvo, limit=MAX_VISUAL_CHECKS)
        logger.info(
            "[ImageSelector] %s candidatas válidas; %s priorizadas por aderência textual.",
            len(validos),
            len(ordenados),
        )

        hosts_por_provedor = {
            "pixabay": ("pixabay.com", "cdn.pixabay.com"),
            "pexels": ("images.pexels.com",),
            "wikimedia": ("upload.wikimedia.org",),
        }
        for candidata in ordenados:
            hosts = hosts_por_provedor.get(candidata.provider)
            if candidata.provider != "openverse" and not hosts:
                logger.warning("Host de imagem sem política definida para %s.", candidata.provider)
                continue
            try:
                # Openverse agrega fontes externas; o downloader valida HTTPS,
                # DNS público, redirecionamentos, MIME e tamanho.
                baixada = baixar_imagem_em_memoria(
                    candidata.original_image_url,
                    hosts_permitidos=hosts,
                )
            except Exception as exc:
                logger.warning(
                    "Download da candidata %s recusado (%s).",
                    candidata.provider_image_id,
                    type(exc).__name__,
                )
                continue

            if (
                baixada.largura < min_width
                or baixada.altura <= 0
                or baixada.largura < baixada.altura
            ):
                logger.info(
                    "Candidata %s recusada: dimensões reais %sx%s.",
                    candidata.provider_image_id,
                    baixada.largura,
                    baixada.altura,
                )
                continue

            correta, visao = verificar_correspondencia_visual(
                baixada.conteudo,
                baixada.mime,
                alvo,
            )
            if visao.get("unavailable"):
                # Se todos os verificadores estão indisponíveis, repetir a mesma
                # cadeia para outras 19 fotos só consome cota. Nenhuma é aprovada.
                logger.error(
                    "Verificação visual indisponível; seleção interrompida em modo seguro: %s",
                    visao.get("providers", []),
                )
                return None
            if not correta:
                logger.info(
                    "Candidata %s recusada visualmente: %s",
                    candidata.provider_image_id,
                    visao.get("description") or visao.get("reason") or "assunto não confirmado",
                )
                continue

            try:
                imagem_base64_validada, arquivo_verificado = preparar_imagem_webp_base64(
                    baixada.conteudo
                )
            except Exception as exc:
                logger.warning(
                    "Capa aprovada visualmente, mas normalização falhou (%s).",
                    type(exc).__name__,
                )
                continue

            slug_base = re.sub(r"[^\w-]", "-", titulo.lower())[:30]
            resultado_final = {
                "mode": "stock",
                "provider": candidata.provider,
                "provider_image_id": candidata.provider_image_id,
                "sourceImageUrl": candidata.original_image_url,
                "sourcePageUrl": candidata.original_page_url,
                "author": candidata.photographer,
                "authorUrl": candidata.photographer_url,
                "license": candidata.license,
                "licenseUrl": candidata.license_url,
                "attributionText": candidata.attribution_text,
                "coverImageAlt": f"{titulo} pronto para servir",
                "width": baixada.largura,
                "height": baixada.altura,
                "search_query": candidata.search_query,
                "image_data_base64": imagem_base64_validada,
                "verifiedFile": arquivo_verificado,
                "visualValidation": visao,
            }

            if baixar:
                download_info = baixar_e_processar_imagem(
                    url=candidata.original_image_url,
                    slug=slug_base,
                )
                resultado_final.update({
                    "stored_path": download_info["stored_path"],
                    "stored_image_url": download_info["stored_url"],
                    "final_width": download_info["width"],
                    "final_height": download_info["height"],
                    "file_size_bytes": download_info["size_bytes"],
                    "format": download_info["format"],
                })
                reg_id = registrar_imagem(
                    provider=candidata.provider,
                    provider_image_id=candidata.provider_image_id,
                    original_image_url=candidata.original_image_url,
                    original_page_url=candidata.original_page_url,
                    stored_image_url=download_info["stored_url"],
                    stored_path=download_info["stored_path"],
                    photographer=candidata.photographer,
                    license=candidata.license,
                    license_url=candidata.license_url,
                    attribution_text=candidata.attribution_text,
                    search_query=candidata.search_query,
                    width=download_info["width"],
                    height=download_info["height"],
                    image_status="stored",
                )
                resultado_final["db_record_id"] = reg_id

            logger.info(
                "Capa aprovada: %s / %s / score de aderência priorizado / consulta=%s",
                candidata.provider,
                candidata.provider_image_id,
                candidata.search_query,
            )
            return resultado_final

        logger.warning(
            "[ImageSelector] Nenhuma candidata passou por todas as validações; publicação deve permanecer bloqueada."
        )
        return None
