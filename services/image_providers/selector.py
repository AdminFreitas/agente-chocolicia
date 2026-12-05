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
        """
        Realiza a busca em cascata nos 4 provedores, seleciona a melhor imagem,
        faz o download seguro (com proteção SSRF) e persiste os metadados.
        """
        queries = self._gerar_queries(titulo, categoria, subcategoria, ingredientes)
        verificacoes_visuais = 0
        
        # Filtra provedores ativos e disponíveis
        provedores_ativos = [p for p in self.providers if p.is_available()]
        if not provedores_ativos:
            print("[ImageSelector] Nenhum provedor de imagem está ativo/configurado.")
            return None

        for query_texto, lang in queries:
            for provider in provedores_ativos:
                try:
                    candidatos = provider.search(
                        query=query_texto,
                        limit=5,
                        min_width=min_width,
                        lang=lang,
                    )

                    if not candidatos:
                        continue

                    # Não selecionar cegamente o primeiro resultado do banco.
                    # Confirmar por visão que a foto mostra o prato/equipamento pedido.
                    validos = [
                        c for c in candidatos
                        if c.is_commercial_friendly and c.is_horizontal and c.width >= min_width
                    ]
                    escolhido: StandardImageResult | None = None
                    imagem_base64_validada: str | None = None
                    arquivo_verificado: dict | None = None
                    validacao_visual: dict | None = None
                    descricao_alvo = (
                        f"{titulo}. Categoria: {categoria}. Subcategoria: {subcategoria}. "
                        f"Ingredientes principais: {', '.join((ingredientes or [])[:8])}."
                    )
                    hosts_por_provedor = {
                        "pixabay": ("pixabay.com", "cdn.pixabay.com"),
                        "pexels": ("images.pexels.com",),
                        "wikimedia": ("upload.wikimedia.org",),
                    }
                    for candidata in validos[:8]:
                        if verificacoes_visuais >= MAX_VISUAL_CHECKS:
                            break
                        hosts = hosts_por_provedor.get(candidata.provider)
                        if candidata.provider != "openverse" and not hosts:
                            continue
                        try:
                            # Openverse agrega fontes externas; o downloader continua
                            # validando HTTPS, DNS público, redirecionamentos, MIME e tamanho.
                            baixada = baixar_imagem_em_memoria(
                                candidata.original_image_url,
                                hosts_permitidos=hosts,
                            )
                            verificacoes_visuais += 1
                            correta, visao = verificar_correspondencia_visual(
                                baixada.conteudo, baixada.mime, descricao_alvo
                            )
                            if correta:
                                try:
                                    imagem_base64_validada, arquivo_verificado = preparar_imagem_webp_base64(
                                        baixada.conteudo
                                    )
                                except Exception as exc:
                                    logger.warning(
                                        "Capa aprovada visualmente, mas a normalização falhou (%s); candidata recusada",
                                        type(exc).__name__,
                                    )
                                    continue
                                escolhido = candidata
                                validacao_visual = visao
                                logger.info(
                                    "Capa confirmada visualmente: %s / %s",
                                    candidata.provider, candidata.provider_image_id,
                                )
                                break
                            if visao.get("unavailable"):
                                logger.warning(
                                    "Validação visual indisponível para candidata de %s; "
                                    "capa não aprovada e busca continuará",
                                    candidata.provider,
                                )
                            else:
                                logger.info(
                                    "Capa recusada por divergência visual: %s",
                                    visao.get("description") or visao.get("reason") or "sem confirmação",
                                )
                        except Exception as exc:
                            logger.warning("Candidata de capa recusada (%s)", type(exc).__name__)
                    if escolhido is None:
                        if verificacoes_visuais >= MAX_VISUAL_CHECKS:
                            return None
                        continue

                    slug_base = re.sub(r"[^\w-]", "-", titulo.lower())[:30]
                    alt_texto = f"{titulo} pronto para servir"

                    resultado_final = {
                        "mode": "stock",
                        "provider": escolhido.provider,
                        "provider_image_id": escolhido.provider_image_id,
                        "sourceImageUrl": escolhido.original_image_url,
                        "sourcePageUrl": escolhido.original_page_url,
                        "author": escolhido.photographer,
                        "authorUrl": escolhido.photographer_url,
                        "authorUrl": escolhido.photographer_url,
                        "license": escolhido.license,
                        "licenseUrl": escolhido.license_url,
                        "attributionText": escolhido.attribution_text,
                        "coverImageAlt": alt_texto,
                        "width": escolhido.width,
                        "height": escolhido.height,
                        "search_query": query_texto,
                        "image_data_base64": imagem_base64_validada,
                        "verifiedFile": arquivo_verificado,
                        "visualValidation": validacao_visual,
                    }

                    # Se solicitado o download real e armazenamento
                    if baixar:
                        download_info = baixar_e_processar_imagem(
                            url=escolhido.original_image_url,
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

                        # Grava no banco de dados local com metadados completos
                        reg_id = registrar_imagem(
                            provider=escolhido.provider,
                            provider_image_id=escolhido.provider_image_id,
                            original_image_url=escolhido.original_image_url,
                            original_page_url=escolhido.original_page_url,
                            stored_image_url=download_info["stored_url"],
                            stored_path=download_info["stored_path"],
                            photographer=escolhido.photographer,
                            license=escolhido.license,
                            license_url=escolhido.license_url,
                            attribution_text=escolhido.attribution_text,
                            search_query=query_texto,
                            width=download_info["width"],
                            height=download_info["height"],
                            image_status="stored",
                        )
                        resultado_final["db_record_id"] = reg_id

                    return resultado_final

                except Exception as e:
                    print(f"[ImageSelector] Erro ao consultar {provider.name} com query '{query_texto}': {e}")
                    continue

        return None

