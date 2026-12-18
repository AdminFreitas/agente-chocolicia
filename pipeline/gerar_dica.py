"""Geração e publicação automática de dicas culinárias pela API Chocolícia.

O modelo de linguagem é selecionado pelo serviço compartilhado services.llm_service.
O contrato de publicação é a API dedicada /api/tips do site.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import unicodedata

import httpx
from urllib.parse import urlparse
from datetime import date
from pathlib import Path
from uuid import uuid4

from agente_receitas.integration.cliente_site import ClienteSite
from agente_receitas.services.image_providers.licencas import classificar_licenca
from agente_receitas.services.image_providers.openverse import OpenverseProvider
from agente_receitas.services.image_providers.pexels import PexelsProvider
from agente_receitas.services.image_providers.pixabay import PixabayProvider
from agente_receitas.services.image_providers.wikimedia import WikimediaProvider
from agente_receitas.services.image_providers.storage import (
    baixar_imagem_em_memoria,
    preparar_imagem_webp_base64,
)
from services import llm_service
from services.pesquisa_editorial import pesquisar_pauta
from services.image_providers.query_builder import build_tip_image_queries
from services.image_providers.relevance import rank_image_candidates
from services.image_providers.vision import verificar_correspondencia_visual

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

TOPICOS: dict[str, tuple[str, tuple[str, ...]]] = {
    "preparo": ("Preparo e organização da produção", (
        "como organizar a bancada antes de começar a produção",
        "higienização de utensílios e superfícies entre preparos",
        "mise en place para produzir mais rápido e com menos erros",
        "como armazenar ingredientes depois de abertos",
        "como organizar geladeira e freezer para doces",
        "como separar ingredientes por etapa usando mise en place",
        "como higienizar bicos, mangas e sacos de confeitar entre preparos",
        "como identificar potes com data de abertura e validade",
        "como armazenar chocolate, cacau e recheios depois de abertos",
        "como reduzir sobras pesando ingredientes antes da produção",
        "como organizar formas e assadeiras por tamanho e uso",
        "como planejar a produção por etapas sem cruzar tarefas",
        "como montar uma lista de preparação para encomendas do dia",
        "como separar utensílios limpos e usados durante a rotina",
        "como evitar contaminação cruzada entre preparações na bancada",
    )),
    "montagem-e-apresentacao": ("Montagem, embalagem e apresentação", (
        "como escolher embalagem para transportar doces sem danificar",
        "como montar caixas presenteáveis para encomendas",
        "como fotografar doces usando luz natural",
        "como padronizar tamanho, peso e acabamento dos produtos",
        "como transportar sobremesas com segurança",
        "como proteger doces delicados durante o transporte",
        "como escolher embalagem que evita umidade e amassados",
        "como conferir quantidades e etiquetas antes de fechar encomendas",
        "como organizar caixas e divisórias por tipo de doce",
    )),
    "ornamentacao": ("Decoração e acabamento", (
        "decoração simples com bicos de confeitar",
        "como aplicar confeitos sem comprometer o acabamento",
        "como fazer acabamento uniforme em bolos e tortas",
        "como escolher cores e elementos para uma vitrine",
        "técnicas de decoração que agilizam a produção",
        "como preencher e fechar sacos de confeitar sem desperdício",
        "como escolher bicos de confeitar para cada acabamento",
        "como manter a mesma pressão para decorar peças padronizadas",
        "como evitar bolhas e marcas ao alisar cobertura",
        "como limpar e secar bicos de confeitar após o uso",
    )),
    "equipamentos-uso": ("Uso e conservação de equipamentos", (
        "como usar batedeira planetária sem sobrecarregar o motor",
        "quando usar batedor globo, pá ou gancho na batedeira",
        "como limpar e guardar a batedeira corretamente",
        "como usar mixer de mão em cremes e ganaches",
        "cuidados para aumentar a vida útil de balanças e utensílios",
        "como identificar sinais de desgaste em equipamentos",
        "como evitar sobrecarga da batedeira em massas pesadas",
        "como limpar e secar formas e assadeiras sem danificar o revestimento",
        "como guardar bicos e adaptadores para não perder peças",
        "como organizar utensílios de uso diário ao alcance da bancada",
        "como conservar espátulas, raspadores e fouets",
        "como verificar o estado de cabos e acessórios antes de usar",
    )),
    "equipamentos-compra": ("Escolha de equipamentos e utensílios", (
        "como escolher uma batedeira para o volume de produção",
        "quais utensílios realmente ajudam quem está começando",
        "como comparar capacidade, potência e garantia de equipamentos",
        "como montar uma cozinha de confeitaria com orçamento limitado",
        "quando vale a pena investir em um equipamento profissional",
        "como escolher formas pelo tamanho e volume de produção",
        "quais balanças atendem melhor à rotina de confeitaria",
        "como escolher recipientes adequados para armazenar recheios",
        "como montar um conjunto básico de utensílios sem compras duplicadas",
    )),
    "negocios": ("Gestão, precificação e vendas de doces", (
        "como calcular o preço de venda incluindo ingredientes, embalagem e energia",
        "como calcular mão de obra e margem sem confundir faturamento com lucro",
        "ideias de produtos de confeitaria para vender no Natal e no fim do ano",
        "como montar um cardápio sazonal para festas de dezembro",
        "como planejar combos e caixas de presente para encomendas",
        "como calcular quantidade de produção com base nas encomendas",
        "como organizar fluxo de caixa e compras de ingredientes",
        "como controlar estoque mínimo de chocolate, farinha e embalagens",
        "como registrar perdas e sobras para reduzir desperdício",
        "como planejar compras por validade e giro de ingredientes",
        "como calcular rendimento real de recheios e coberturas",
        "como organizar fichas técnicas para padronizar produção",
        "como definir rotina de conferência de estoque",
        "como planejar a produção para evitar sobras de recheios",
        "como divulgar produtos de fim de ano com antecedência",
    )),
}

class DicaInvalida(ValueError):
    pass


def escolher_topico(assunto: str | None, rng: random.Random | None = None, topicos_recentes: list[str] | None = None) -> str:
    historico = [item for item in (topicos_recentes or [])[:30] if item in TOPICOS]
    bloqueados = set(historico[:3])
    disponiveis = [item for item in TOPICOS if item not in bloqueados]
    if not disponiveis:
        raise DicaInvalida("Não há categoria editorial disponível fora do bloqueio das três últimas publicações.")

    if assunto and assunto != "automatico":
        if assunto not in TOPICOS:
            raise DicaInvalida(f"Assunto desconhecido '{assunto}'. Válidos: {', '.join(TOPICOS)}.")
        if assunto in bloqueados:
            frequencia = {item: historico.count(item) for item in disponiveis}
            menor_uso = min(frequencia.values(), default=0)
            equilibrados = [item for item in disponiveis if frequencia[item] == menor_uso]
            substituto = (rng or random).choice(equilibrados or disponiveis)
            print(
                f"Categoria manual '{assunto}' substituída por '{substituto}': "
                "a categoria solicitada está entre as três publicações mais recentes."
            )
            return substituto
        return assunto

    frequencia = {item: historico.count(item) for item in disponiveis}
    menor_uso = min(frequencia.values(), default=0)
    equilibrados = [item for item in disponiveis if frequencia[item] == menor_uso]
    return (rng or random).choice(equilibrados or disponiveis)


def _angulo_semelhante_recente(candidato: str, recentes: list[str], limite: float = 0.72) -> bool:
    def tokens(valor: str) -> set[str]:
        return {
            token for token in re.findall(r"[a-z0-9áàâãéèêíìîóòôõúùûüç]+", unicodedata.normalize("NFKC", valor.casefold()))
            if len(token) > 2
        }
    novos = tokens(candidato)
    if not novos:
        return True
    for anterior in recentes:
        antigos = tokens(anterior)
        if not antigos:
            continue
        semelhanca = len(novos & antigos) / max(1, min(len(novos), len(antigos)))
        if semelhanca >= limite:
            return True
    return False


def montar_prompt(topico: str, angulo: str, titulos_recentes: list[str] | None = None, pesquisa_contexto: str | None = None) -> str:
    rotulo = TOPICOS[topico][0]
    recentes = "\n".join(f"- {titulo}" for titulo in (titulos_recentes or [])[:12]) or "- Nenhum histórico recebido"
    return f"""Você é a editora-chefe de conteúdo prático da Chocolícia.
Tema editorial: {rotulo}. Pauta específica desta publicação: {angulo}.

HISTÓRICO QUE NÃO PODE SER RECICLADO
{recentes}
- Não repita títulos, assuntos, exemplos centrais, equipamentos ou abordagens recentes.
- Não transforme toda dica em conteúdo sobre chocolate ou temperagem.
- Não publique sobre termômetro, temperagem ou leitura de temperatura, salvo se expressamente solicitado.
- Varie entre organização e higiene da cozinha, mise en place, batedeira, mixer, balança, limpeza, armazenamento, estoque, precificação, mão de obra, margem, embalagens, vendas sazonais, Natal e fim de ano.

ENTREGA EDITORIAL
- Desenvolva exatamente a pauta acima; não a substitua por uma dica genérica de chocolate.
- Produza 300 a 500 palavras úteis, com ações aplicáveis.
- Título de 40 a 70 caracteres, específico e inédito em relação ao histórico.
- Resumo de 120 a 160 caracteres.
- Corpo com 3 a 5 subtítulos H2 em linhas próprias, passos numerados e cuidados em marcadores.
- Não use tabelas, HTML, blocos de código ou caracteres decorativos.
- Use português brasileiro natural, claro e direto.

PRECISÃO
- Não invente temperaturas, tempos, proporções, capacidades, normas ou instruções de segurança.
- Para equipamentos, respeite o manual do fabricante e não recomende limpeza ou manutenção que possa danificá-los.
- Para precificação, diferencie custo, faturamento, margem e lucro e considere custos diretos e indiretos.
- Para vendas sazonais, sugira ideias viáveis e planejamento, sem prometer resultados.

Responda exatamente neste formato:
TITULO: título de 40 a 70 caracteres
RESUMO: descrição de 120 a 160 caracteres
TEMPO_LEITURA: X min
===CORPO===
corpo em Markdown, com subtítulos e listas em linhas separadas.""" + (f"\n\n{pesquisa_contexto}" if pesquisa_contexto else "")

def _listar_dicas_recentes(base_url: str, limite: int = 50, token: str | None = None) -> list[dict]:
    if not base_url:
        raise DicaInvalida("SITE_BASE_URL não configurada para consultar o histórico editorial.")
    try:
        token = (token or "").strip()
        # Com token, usa a rota privada que devolve metadados mínimos de deduplicação.
        # Sem token, mantém compatibilidade com previews/fixtures que só oferecem a rota pública.
        endpoint = "/api/tips/agent/history" if token else "/api/tips"
        headers = {"Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        response = httpx.get(
            base_url.rstrip("/") + f"{endpoint}?limit={limite}",
            headers=headers,
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("items", []) if isinstance(data, dict) else []
        if not isinstance(items, list):
            raise ValueError("formato inesperado no histórico de dicas")
        result = []
        for row in items:
            if not isinstance(row, dict):
                continue
            item = row.get("tip") if isinstance(row.get("tip"), dict) else row
            title = str(item.get("title") or "").strip()
            generation_meta = item.get("generationMeta") or item.get("generation_meta") or {}
            if not isinstance(generation_meta, dict):
                generation_meta = {}
            editorial_meta = generation_meta.get("editorial") or {}
            if not isinstance(editorial_meta, dict):
                editorial_meta = {}
            cover_meta = generation_meta.get("cover") or {}
            if not isinstance(cover_meta, dict):
                cover_meta = {}
            verified_file = cover_meta.get("verifiedFile") or {}
            if not isinstance(verified_file, dict):
                verified_file = {}
            storage = cover_meta.get("storage") or {}
            if not isinstance(storage, dict):
                storage = {}
            topic_slug = (
                item.get("topicSlug") or item.get("topic_slug")
                or item.get("agentTopicSlug") or item.get("agent_topic_slug")
                or generation_meta.get("topic_slug")
                or row.get("topicSlug") or row.get("topic_slug") or ""
            )
            result.append({
                "title": title,
                "slug": str(item.get("slug") or ""),
                "topic_slug": str(topic_slug),
                "image_url": str(item.get("coverImageUrl") or item.get("cover_image_url") or ""),
                "image_sha256": str(
                    item.get("coverImageSha256")
                    or verified_file.get("sha256")
                    or storage.get("sha256")
                    or ""
                ),
                "excerpt": str(item.get("excerpt") or item.get("summary") or ""),
                "content": str(item.get("content") or item.get("body") or ""),
                "angle": str(item.get("editorialAngle") or editorial_meta.get("angle") or ""),
            })
        return result
    except Exception as exc:
        raise DicaInvalida(
            "Não foi possível ler o histórico de dicas; publicação interrompida para evitar repetição. "
            + type(exc).__name__
        ) from exc


def _consultas_imagem_dica(titulo: str, contexto_visual: str = "") -> list[str]:
    """Prioriza objetos e cenas citados no título e no conteúdo da dica."""
    consultas = build_tip_image_queries(titulo, contexto_visual)
    titulo_normalizado = unicodedata.normalize("NFKD", titulo.casefold()).encode("ascii", "ignore").decode("ascii")
    if "derretedeira" in titulo_normalizado:
        # Termo alternativo mantido por compatibilidade com o índice de fotos
        # de equipamentos; as consultas em inglês específicas vêm logo depois.
        consultas = ["Photo Tempereuse", *consultas]
    return list(dict.fromkeys(consultas))



def _recortar(texto: str, limite: int) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"




def _dominio_corresponde(hostname: str | None, dominios: tuple[str, ...]) -> bool:
    host = (hostname or "").lower().rstrip(".")
    return bool(host) and any(host == dominio or host.endswith("." + dominio) for dominio in dominios)


def _validar_arquivo_capa(url: str, provedor) -> tuple[object, dict]:
    """Baixa e valida a imagem em memória antes de liberar a URL."""
    baixada = baixar_imagem_em_memoria(url, hosts_permitidos=tuple(provedor.IMAGE_HOSTS))
    if baixada.largura < 1280 or baixada.altura <= 0 or baixada.largura < baixada.altura:
        raise DicaInvalida("Imagem inválida: exige orientação horizontal e largura mínima de 1280 px.")
    return baixada, {
        "width": baixada.largura,
        "height": baixada.altura,
        "mime": baixada.mime,
        "sha256": baixada.sha256,
    }


def _cover_image_data(
    titulo: str, topico: str, imagens_recentes: list[str] | None = None,
    hashes_recentes: list[str] | None = None, contexto_visual: str = "",
) -> dict:
    """Busca capa em provedores autorizados e valida licença, origem e arquivo real."""
    imagens_recentes = set(imagens_recentes or [])
    hashes_recentes = set(hashes_recentes or [])
    bruto = os.getenv("CHOCOLICIA_COVER_JSON", "").strip()
    if bruto:
        try:
            cover = json.loads(bruto)
        except ValueError as exc:
            raise DicaInvalida("CHOCOLICIA_COVER_JSON não contém JSON válido.") from exc
        if not isinstance(cover, dict) or cover.get("mode") != "stock":
            raise DicaInvalida("A capa configurada precisa usar mode=stock.")
        provider_name = str(cover.get("provider") or "").strip().lower()
        if provider_name == "pexels":
            provedor = PexelsProvider()
            source_domain = "pexels.com"
        elif provider_name == "pixabay":
            provedor = PixabayProvider()
            source_domain = "pixabay.com"
        else:
            raise DicaInvalida("O provedor de capa deve ser Pexels ou Pixabay.")
        required = ("sourceImageUrl", "sourcePageUrl", "author", "license", "attributionText")
        if not all(isinstance(cover.get(key), str) and cover[key].strip() for key in required):
            raise DicaInvalida("A capa configurada precisa incluir URL, página de origem, autor, licença e crédito.")
        image_url = cover["sourceImageUrl"].strip()
        page_url = cover["sourcePageUrl"].strip()
        image = urlparse(image_url)
        page = urlparse(page_url)
        if image.scheme != "https" or not _dominio_corresponde(image.hostname, tuple(provedor.IMAGE_HOSTS)):
            raise DicaInvalida("A URL da imagem precisa ser HTTPS e pertencer ao host oficial do provedor.")
        if page.scheme != "https" or not _dominio_corresponde(page.hostname, (source_domain,)):
            raise DicaInvalida("A página de origem não corresponde ao provedor declarado.")
        licenca = classificar_licenca(provider_name, cover["license"], cover.get("licenseUrl"))
        if not licenca.aceita:
            raise DicaInvalida("Licença de capa recusada: " + licenca.motivo)
        baixada, arquivo = _validar_arquivo_capa(image_url, provedor)
        if image_url in imagens_recentes or arquivo["sha256"] in hashes_recentes:
            raise DicaInvalida("A capa configurada já foi usada em publicação recente; selecione outra imagem.")
        assunto_visual = contexto_visual or f"{titulo}. Categoria editorial: {TOPICOS.get(topico, (topico, ()))[0]}."
        aprovada, visao = verificar_correspondencia_visual(baixada.conteudo, baixada.mime, assunto_visual)
        if not aprovada:
            raise DicaInvalida(
                "A capa configurada não passou pela verificação visual: "
                + str(visao.get("description") or visao.get("reason") or "assunto não confirmado")
            )
        cover_base64, optimized_file = preparar_imagem_webp_base64(baixada.conteudo)
        return {
            "url": image_url,
            "image_data_base64": cover_base64,
            "alt": _recortar(str(cover.get("alt") or f"Imagem de apoio para a dica: {titulo}"), 240),
            "provenance": {
                "provider": provider_name,
                "providerImageId": cover.get("providerImageId", ""),
                "sourcePageUrl": page_url,
                "author": cover["author"].strip(),
                "authorUrl": cover.get("authorUrl", ""),
                "license": cover["license"],
                "licenseUrl": cover.get("licenseUrl", ""),
                "attributionText": cover["attributionText"].strip(),
                "sourceVerifiedFile": arquivo,
                "verifiedFile": optimized_file,
                "visualValidation": visao,
            },
        }
    queries = _consultas_imagem_dica(titulo, contexto_visual)
    provedores = (PixabayProvider(), PexelsProvider(), OpenverseProvider(), WikimediaProvider())
    falhas: list[str] = []
    pool = {}
    provedores_por_nome = {provedor.name: provedor for provedor in provedores}

    # Coleta resultados de todos os provedores antes de escolher a ordem de
    # inspeção. O ranking é apenas pré-seleção; nunca aprova a imagem.
    for query in queries:
        idioma = "pt" if query == titulo else "en"
        for provedor in provedores:
            if not provedor.is_available():
                continue
            try:
                candidatas = provedor.search(
                    query=query,
                    limit=12,
                    min_width=1280,
                    lang=idioma,
                )
            except Exception as exc:
                falhas.append(f"{provedor.name}: busca falhou ({type(exc).__name__})")
                continue
            for candidata in candidatas or []:
                chave = (candidata.provider, str(candidata.provider_image_id))
                pool.setdefault(chave, candidata)

    if not pool:
        falhas.append("nenhum provedor retornou candidatas para as consultas específicas")

    alvo_ranking = f"{titulo}. {contexto_visual[:500]}"
    ordenadas = rank_image_candidates(pool.values(), alvo_ranking, limit=24)
    verificacoes_visuais = 0
    verificacao_global_indisponivel = False

    for candidata in ordenadas:
        if verificacoes_visuais >= 24:
            break
        provedor = provedores_por_nome.get(candidata.provider)
        if provedor is None or candidata.original_image_url in imagens_recentes:
            continue
        licenca = classificar_licenca(candidata.provider, candidata.license, candidata.license_url)
        if not licenca.aceita:
            falhas.append(f"{candidata.provider}: licença recusada")
            continue
        imagem = urlparse(candidata.original_image_url or "")
        origem = urlparse(candidata.original_page_url or "")
        if imagem.scheme != "https" or not imagem.hostname or imagem.username or imagem.password:
            continue
        if origem.scheme != "https" or not origem.hostname or origem.username or origem.password:
            continue
        dominios_origem = {
            "wikimedia": ("commons.wikimedia.org",),
            "pexels": ("pexels.com",),
            "pixabay": ("pixabay.com",),
        }.get(candidata.provider, ())
        if candidata.provider != "openverse":
            if not dominios_origem or not _dominio_corresponde(origem.hostname, dominios_origem):
                continue
        elif origem.hostname.lower() in {"localhost", "127.0.0.1"}:
            continue
        if candidata.width < 1280 or candidata.height <= 0 or not candidata.is_horizontal:
            continue
        if not candidata.photographer or not candidata.attribution_text:
            continue
        try:
            hosts_permitidos = tuple(provedor.IMAGE_HOSTS) or None
            baixada = baixar_imagem_em_memoria(
                candidata.original_image_url,
                hosts_permitidos=hosts_permitidos,
            )
            if baixada.largura < 1280 or baixada.altura <= 0 or baixada.largura < baixada.altura:
                raise DicaInvalida("arquivo sem dimensão horizontal adequada")
            if baixada.sha256 in hashes_recentes:
                falhas.append(f"{provedor.name}: arquivo idêntico a uma capa já publicada")
                continue

            verificacoes_visuais += 1
            # A visão recebe o título e o resumo, não o corpo inteiro da dica.
            # Isso evita que exemplos secundários desviem o julgamento da capa.
            assunto_visual = contexto_visual or f"{titulo}. Categoria editorial: {TOPICOS.get(topico, (topico, ()))[0]}."
            aprovada, visao = verificar_correspondencia_visual(
                baixada.conteudo,
                baixada.mime,
                assunto_visual,
            )
            if visao.get("unavailable"):
                falhas.append(
                    "verificação visual indisponível em todos os provedores; "
                    "nenhuma imagem foi aprovada"
                )
                verificacao_global_indisponivel = True
                break
            if not aprovada:
                falhas.append(
                    f"{provedor.name}: imagem fora do assunto "
                    f"({visao.get('description') or visao.get('reason') or 'não confirmada'})"
                )
                continue
        except Exception as exc:
            falhas.append(f"{provedor.name}: arquivo/visão recusado ({type(exc).__name__})")
            continue

        source_file = {
            "width": baixada.largura,
            "height": baixada.altura,
            "mime": baixada.mime,
            "sha256": baixada.sha256,
        }
        cover_base64, optimized_file = preparar_imagem_webp_base64(baixada.conteudo)
        alt = visao.get("description") or f"Imagem de {titulo}"
        return {
            "url": candidata.original_image_url,
            "alt": _recortar(alt, 240),
            "image_data_base64": cover_base64,
            "provenance": {
                "provider": candidata.provider,
                "providerImageId": candidata.provider_image_id,
                "sourceImageUrl": candidata.original_image_url,
                "sourcePageUrl": candidata.original_page_url,
                "author": candidata.photographer,
                "authorUrl": candidata.photographer_url or "",
                "license": candidata.license,
                "licenseUrl": candidata.license_url or "",
                "attributionText": candidata.attribution_text,
                "searchQuery": candidata.search_query,
                "sourceVerifiedFile": source_file,
                "verifiedFile": optimized_file,
                "visualValidation": visao,
            },
        }

    if verificacao_global_indisponivel:
        falhas.append("busca interrompida para não repetir chamadas a verificadores indisponíveis")

    detalhe = "; ".join(falhas) if falhas else "nenhuma candidata passou pelas validações"
    raise DicaInvalida(
        "Não foi encontrada uma capa válida; a publicação foi bloqueada. "
        "Verifique as chaves PIXABAY_API_KEY/PEXELS_API_KEY. " + detalhe
    )


def chave_idempotencia_dica(run_id: str) -> str:
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id é obrigatório para gerar a chave idempotente da dica.")
    return hashlib.sha256(f"tip|{run_id.strip()}".encode("utf-8")).hexdigest()


def montar_payload(
    dados: dict, topico: str, meta: dict, status: str, run_id: str,
    imagens_recentes: list[str] | None = None, hashes_recentes: list[str] | None = None,
) -> dict:
    titulo = dados["titulo"].strip()
    corpo = dados["corpo"].strip()
    resumo_bruto = (dados.get("excerpt") or "").strip()
    if len(resumo_bruto) < 20:
        resumo_bruto = f"{titulo}. {corpo}"
    resumo = _recortar(resumo_bruto, 160)
    if len(resumo) < 120:
        raise DicaInvalida("O resumo para SEO precisa ter entre 120 e 160 caracteres.")

    contexto_visual = (
        f"Título: {titulo}. Resumo editorial: {resumo}. "
        f"Categoria: {TOPICOS[topico][0]}. "
        "A imagem deve representar o assunto central do título, não exemplos laterais do texto."
    )
    capa = _cover_image_data(titulo, topico, imagens_recentes, hashes_recentes, contexto_visual)
    palavra_chave = " ".join(titulo.split()[:5]).strip(".,:;!?").lower()
    payload = {
        "title": titulo,
        "slug": llm_service.gerar_slug(titulo),
        "excerpt": resumo,
        "metaTitle": titulo,
        "metaDescription": resumo,
        "content": corpo,
        "coverImageUrl": capa["url"],
        "coverImageAlt": capa["alt"],
        "coverImageDataBase64": capa["image_data_base64"],
        "tipType": "dica",
        "topicSlug": topico,
        "agentTopicSlug": topico,
        "tags": [],
        "status": status,
        # Compatibilidade com o contrato antigo; o site atribui o estado final após validação automática.
        "reviewStatus": "pending",
        "agentIdempotencyKey": chave_idempotencia_dica(run_id),
        "generationMeta": {
            "run_id": run_id,
            "topic_slug": topico,
            "prompt_version": "chocolicia-tips-2.0.0",
            "phase": int(os.getenv("AGENT_PHASE", "0")),
            "sources": [],
            "validators_version": "culinary-content-2.0.0",
            "provider": meta.get("provedor", ""),
            "model": meta.get("modelo", ""),
            "seo": {
                "primary_keyword": palavra_chave,
                "meta_title": titulo,
                "meta_description": resumo,
            },
            "editorial": {
                "format": "markdown",
                "prompt_version": "chocolicia-tips-2.0.0",
                "automated_validation": "pending",
            },
            "cover": capa["provenance"],
        },
    }
    return payload




def validar_payload(payload: dict) -> None:
    titulo = payload["title"]
    corpo = payload["content"]
    resumo = payload["excerpt"]

    if len(titulo) < 30 or len(titulo) > 70:
        raise DicaInvalida("O título SEO precisa ter entre 30 e 70 caracteres.")
    if len(resumo) < 120 or len(resumo) > 160:
        raise DicaInvalida("A descrição SEO precisa ter entre 120 e 160 caracteres.")
    if len(corpo) < 1200:
        raise DicaInvalida("A dica precisa desenvolver o tema em pelo menos 1200 caracteres.")
    if len(corpo) > 30000:
        raise DicaInvalida("A dica excede o limite de 30000 caracteres aceito pelo site.")
    if len([line for line in corpo.splitlines() if line.startswith("## ")]) < 3:
        raise DicaInvalida("A dica precisa ter pelo menos três subtítulos H2 em linhas separadas.")
    if len([line for line in corpo.splitlines() if line.startswith(("- ", "* ", "1. ", "2. "))]) < 3:
        raise DicaInvalida("A dica precisa conter passos ou cuidados em uma lista legível.")
    if "|" in corpo:
        raise DicaInvalida("Não use tabelas Markdown nas dicas; prefira listas adequadas para celular.")
    if "coverImageUrl" not in payload or not str(payload["coverImageUrl"]).startswith("https://"):
        raise DicaInvalida("Toda dica publicada precisa de uma imagem de capa HTTPS.")
    if not isinstance(payload.get("coverImageDataBase64"), str) or len(payload["coverImageDataBase64"]) < 100:
        raise DicaInvalida("Toda dica publicada precisa enviar a imagem para armazenamento permanente.")
    if len(str(payload.get("coverImageAlt", "")).strip()) < 8:
        raise DicaInvalida("A imagem de capa precisa de texto alternativo descritivo.")
    if payload["topicSlug"] not in TOPICOS:
        raise DicaInvalida("Tópico de dica inválido.")
    if not payload.get("agentIdempotencyKey") or len(payload["agentIdempotencyKey"]) > 128:
        raise DicaInvalida("Chave de idempotência inválida.")




def _tokens_editoriais(texto: str) -> set[str]:
    normalizado = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode("ascii")
    ignorar = {"como", "para", "com", "uma", "das", "dos", "que", "sem", "mais", "depois", "quando", "sobre"}
    return {token for token in re.findall(r"[a-z0-9]{4,}", normalizado) if token not in ignorar}


def _validar_novidade_editorial(
    dados: dict, topico: str, angulo: str, titulos_recentes: list[str],
    conteudos_recentes: list[str] | None = None,
) -> None:
    titulo = str(dados.get("titulo") or "")
    corpo = str(dados.get("corpo") or "")
    texto = unicodedata.normalize("NFKD", f"{titulo} {corpo}".lower()).encode("ascii", "ignore").decode("ascii")
    historico = " ".join(titulos_recentes[:12])
    historico_normalizado = unicodedata.normalize("NFKD", historico.lower()).encode("ascii", "ignore").decode("ascii")
    pauta_normalizada = unicodedata.normalize("NFKD", angulo.lower()).encode("ascii", "ignore").decode("ascii")

    termos_repetidos = ("termometro", "temperagem", "temperar chocolate")
    if any(termo in historico_normalizado for termo in termos_repetidos):
        if any(termo in texto for termo in termos_repetidos) and not any(termo in pauta_normalizada for termo in termos_repetidos):
            raise DicaInvalida("Tema repetido: o histórico recente já contém termômetro/temperagem. Publicação bloqueada.")

    tokens_novo = _tokens_editoriais(f"{titulo} {corpo[:1800]}")
    historico_completo = (conteudos_recentes or [])[:30]
    tokens_titulo_novo = _tokens_editoriais(titulo)
    for indice, anterior in enumerate(titulos_recentes[:30]):
        tokens_titulo_antigo = _tokens_editoriais(anterior)
        if len(tokens_titulo_novo) >= 3 and len(tokens_titulo_antigo) >= 3:
            similaridade_titulo = len(tokens_titulo_novo & tokens_titulo_antigo) / max(
                1, len(tokens_titulo_novo | tokens_titulo_antigo)
            )
            cobertura_titulo = len(tokens_titulo_novo & tokens_titulo_antigo) / max(
                1, min(len(tokens_titulo_novo), len(tokens_titulo_antigo))
            )
            if similaridade_titulo >= 0.55 or cobertura_titulo >= 0.8:
                raise DicaInvalida(f"Título repetido ou muito semelhante a uma dica publicada: {anterior}")
        tokens_antigo = _tokens_editoriais(
            historico_completo[indice] if indice < len(historico_completo) else anterior
        )
        if len(tokens_novo) >= 5 and len(tokens_antigo) >= 5:
            semelhanca = len(tokens_novo & tokens_antigo) / max(1, len(tokens_novo | tokens_antigo))
            cobertura = len(tokens_novo & tokens_antigo) / max(1, min(len(tokens_novo), len(tokens_antigo)))
            if semelhanca >= 0.28 or cobertura >= 0.58:
                raise DicaInvalida(
                    f"Conteúdo editorial semelhante a uma das últimas 30 dicas: {anterior}"
                )


def gerar_dica(assunto: str | None = "automatico", target: str = "preview", dry_run: bool = False, publish: bool = False) -> dict:
    if target not in {"preview", "producao"}:
        raise DicaInvalida("target deve ser 'preview' ou 'producao'.")
    base_url_historico=os.getenv("SITE_BASE_URL","").strip() or os.getenv(
        "SITE_BASE_URL_PROD" if target=="producao" else "SITE_BASE_URL_PREVIEW",""
    ).strip()
    # Em Production, o histórico precisa vir da rota privada autenticada para
    # recuperar tópico, ângulo e hashes das capas sem expor esses dados publicamente.
    token_historico = (
        os.getenv("SITE_TOKEN_DRAFT", "").strip()
        or os.getenv("SITE_TOKEN_PUBLISH", "").strip()
        or os.getenv("SITE_TOKEN_DRAFT_PROD" if target == "producao" else "SITE_TOKEN_DRAFT_PREVIEW", "").strip()
        or os.getenv("SITE_TOKEN_PUBLISH_PROD" if target == "producao" else "SITE_TOKEN_PUBLISH_PREVIEW", "").strip()
    )
    if target == "producao" and not token_historico:
        raise DicaInvalida("Token de integração ausente para consultar o histórico privado de Production.")
    # O histórico é obrigatório também em execuções manuais: escolher uma categoria
    # explicitamente não autoriza reciclar uma pauta já publicada.
    recentes = _listar_dicas_recentes(base_url_historico, limite=30, token=token_historico)
    recentes_com_titulo=[item for item in recentes if item.get("title")]
    titulos_recentes=[item["title"] for item in recentes_com_titulo]
    historico_textual=[
        " ".join((item.get("title", ""), item.get("excerpt", ""), item.get("content", "")[:1200]))
        for item in recentes_com_titulo
    ]
    topicos_recentes=[item["topic_slug"] for item in recentes]
    pautas_recentes=[item.get("angle", "") for item in recentes if item.get("angle")]
    imagens_recentes=[item["image_url"] for item in recentes if item.get("image_url")]
    hashes_recentes=[item["image_sha256"] for item in recentes if item.get("image_sha256")]
    topico=escolher_topico(assunto,topicos_recentes=topicos_recentes)
    assunto_solicitado = assunto if assunto and assunto != "automatico" else ""
    candidatos=list(TOPICOS[topico][1])
    candidatos=[
        pauta for pauta in candidatos
        if not _angulo_semelhante_recente(pauta, pautas_recentes)
    ]
    if not candidatos:
        raise DicaInvalida(f"Não há pauta inédita disponível na categoria {topico}; publicação bloqueada.")
    angulo=random.choice(candidatos)
    pesquisa = pesquisar_pauta("dica", angulo, assunto=topico)
    prompt = montar_prompt(topico, angulo, titulos_recentes, pesquisa["context"])
    resposta=llm_service.gerar_texto_com_metadados("criacao", prompt)
    dados=llm_service.parsear_resposta_padrao(resposta["texto"])
    _validar_novidade_editorial(dados, topico, angulo, titulos_recentes, historico_textual)
    run_id=os.getenv("GITHUB_RUN_ID","").strip() or str(uuid4())
    phase=int(os.getenv("AGENT_PHASE","0"))
    # Publicação autônoma: o mesmo agente gera, valida regras determinísticas e publica.
    # Não há revisão humana nem segunda chamada de modelo.
    payload = montar_payload(
        dados, topico, resposta, "published" if publish else "draft", run_id,
        imagens_recentes, hashes_recentes,
    )
    payload["generationMeta"]["editorial"]["angle"] = angulo
    payload["generationMeta"]["editorial"]["requested_topic"] = assunto_solicitado
    payload["generationMeta"]["editorial"]["topic_substituted"] = bool(assunto_solicitado and assunto_solicitado != topico)
    payload["generationMeta"]["editorial"]["research"] = {
        "status": pesquisa["status"],
        "sources": pesquisa["sources"],
        "consulted_at": pesquisa["consulted_at"],
    }
    validar_payload(payload)
    payload["generationMeta"]["editorial"]["automated_validation"] = "passed"
    payload["generationMeta"]["editorial"]["publication_mode"] = "automatic"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / f"dica-{payload['slug']}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if dry_run:
        return {"enviado": False, "payload": payload}

    base_url = os.getenv("SITE_BASE_URL", "").strip()
    if not base_url:
        base_url = os.getenv("SITE_BASE_URL_PROD" if target == "producao" else "SITE_BASE_URL_PREVIEW", "").strip()
    token_publish = os.getenv("SITE_TOKEN_PUBLISH", "").strip()
    if not token_publish:
        token_publish = os.getenv("SITE_TOKEN_PUBLISH_PROD" if target == "producao" else "SITE_TOKEN_PUBLISH_PREVIEW", "").strip()
    token_draft = os.getenv("SITE_TOKEN_DRAFT", "").strip()
    if not token_draft:
        token_draft = os.getenv("SITE_TOKEN_DRAFT_PROD" if target == "producao" else "SITE_TOKEN_DRAFT_PREVIEW", "").strip()
    if not base_url:
        raise DicaInvalida("URL do ambiente Chocolícia não configurada.")
    token_escolhido = (token_publish or token_draft) if publish else token_draft
    if not token_escolhido:
        tipo_token = "publicação" if publish else "rascunho"
        raise DicaInvalida(f"Configure o token de {tipo_token} do ambiente escolhido.")

    cliente = ClienteSite(
        base_url,
        token_draft=token_draft,
        token_publish=token_publish,
        fase=phase,
        contract_version=os.getenv("CONTRACT_VERSION", "1"),
        dry_run=False,
        allow_production=(target == "producao"),
        contract="v1",
    )
    resposta_site = cliente.criar_dica(payload, run_id=run_id)
    return {"enviado": True, "payload": payload, "site": resposta_site.__dict__}


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Gera e publica automaticamente uma dica Chocolícia.")
    parser.add_argument("--assunto", default="automatico")
    parser.add_argument("--target", choices=("preview", "producao"), default=os.getenv("TARGET", "preview"))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        resultado = gerar_dica(args.assunto, args.target, args.dry_run, args.publish)
    except Exception as exc:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUTPUT_DIR / "resumo-execucao.md").write_text(
            "# Execução de dica — Chocolícia\n\n"
            f"- **Resultado:** falha\n"
            f"- **Destino:** {args.target}\n"
            f"- **Etapa:** geração, validação editorial, imagem ou publicação\n"
            f"- **Motivo:** {type(exc).__name__}: {str(exc)[:1200]}\n",
            encoding="utf-8",
        )
        raise

    payload = resultado["payload"]
    editorial = payload.get("generationMeta", {}).get("editorial", {})
    generation = payload.get("generationMeta", {})
    cover = generation.get("cover", {})
    site = resultado.get("site", {})
    resumo = [
        "# Execução automática de dica — Chocolícia",
        "",
        f"- **Resultado:** {'publicada' if site.get('status') == 'published' else 'concluída'}",
        f"- **Destino:** {args.target}",
        f"- **Dica:** {payload.get('title', '')}",
        f"- **Slug:** {payload.get('slug', '')}",
        f"- **Tópico:** {payload.get('topicSlug', '')}",
        f"- **Categoria solicitada:** {editorial.get('requested_topic') or 'automática'}",
        f"- **Categoria substituída pela rotação:** {'sim' if editorial.get('topic_substituted') else 'não'}",
        f"- **Status enviado:** {payload.get('status', '')}",
        f"- **Modo de publicação:** {editorial.get('publication_mode', '')}",
        f"- **Validação automática:** {editorial.get('automated_validation', '')}",
        f"- **Modelo gerador:** {generation.get('provider', '')} / {generation.get('model', '')}",
        f"- **Provedor da capa:** {cover.get('provider', '')}",
        f"- **Licença da capa:** {cover.get('license', '')}",
        f"- **Crédito da capa:** {cover.get('attributionText', '')}",
        f"- **API:** HTTP {site.get('http_status', '')}",
        f"- **ID no site:** {site.get('id', '')}",
        f"- **Resposta idempotente:** {site.get('idempotent', '')}",
        f"- **Dry run:** {args.dry_run}",
    ]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "resumo-execucao.md").write_text("\n".join(resumo) + "\n", encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
