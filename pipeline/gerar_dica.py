"""Geração e publicação automática de dicas culinárias pela API Chocolícia.

O modelo de linguagem é selecionado pelo serviço compartilhado services.llm_service.
O contrato de publicação é a API dedicada /api/tips do site.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from urllib.parse import urlparse
from datetime import date
from pathlib import Path
from uuid import uuid4

from agente_receitas.integration.cliente_site import ClienteSite
from services import llm_service

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

TOPICOS: dict[str, tuple[str, tuple[str, ...]]] = {
    "preparo": ("Preparo de doces", ("erros comuns", "passo a passo", "temperatura e ponto", "como corrigir")),
    "montagem-e-apresentacao": ("Montagem e apresentação", ("acabamento", "embalagem", "fotografia de doces")),
    "ornamentacao": ("Ornamentação", ("decoração com chocolate", "confeitos e coberturas", "técnicas de bico")),
    "equipamentos-uso": ("Uso de equipamentos", ("cuidados e limpeza", "uso correto", "aproveitamento")),
    "equipamentos-compra": ("Compra de equipamentos", ("o que priorizar", "iniciante ou profissional", "custo-benefício")),
    "negocios": ("Negócios de doces", ("precificação", "atendimento e vendas", "organização da produção")),
}

class DicaInvalida(ValueError):
    pass


def escolher_topico(assunto: str | None, rng: random.Random | None = None) -> str:
    if assunto and assunto != "automatico":
        if assunto not in TOPICOS:
            raise DicaInvalida(f"Assunto desconhecido '{assunto}'. Válidos: {', '.join(TOPICOS)}.")
        return assunto
    return (rng or random).choice(list(TOPICOS))


def montar_prompt(topico: str, angulo: str) -> str:
    rotulo = TOPICOS[topico][0]
    return f"""Você é a editora culinária sênior da Chocolícia. Escreva em português brasileiro natural, claro e profissional.
Tema: {rotulo}. Ângulo: {angulo}.

ENTREGA EDITORIAL
- Produza uma dica realmente útil, com orientação prática e explicação do motivo de cada cuidado.
- O texto deve ter entre 300 e 500 palavras, sem introduções genéricas nem encerramentos promocionais.
- Título específico, com a expressão de busca principal no início quando soar natural. Evite títulos vagos.
- Resumo com 120 a 160 caracteres, explicando o benefício concreto para quem lê.
- Corpo com 3 a 5 subtítulos H2. Cada subtítulo deve começar em uma linha própria, com uma linha em branco antes e depois.
- Use uma lista numerada para passos práticos e marcadores para cuidados ou erros comuns.
- Não use tabelas, colunas, HTML, blocos de código ou caracteres decorativos.
- Não escreva títulos no meio de parágrafos. Preserve as quebras de linha do Markdown.
- Prefira frases diretas, vocabulário de confeitaria usado no Brasil e parágrafos curtos.
- Evite repetição, exageros, promessas absolutas, adjetivos vazios e frases como "eleve o nível das suas criações".
- Não use travessões decorativos, emojis ou sequências de símbolos. Use pontuação simples.

PRECISÃO TÉCNICA
- Não invente temperaturas, tempos, proporções, capacidades, normas ou recomendações de segurança.
- Só informe números técnicos quando forem sustentados por fonte confiável e identifique quando forem uma referência de fabricante ou produto específico.
- Quando os valores variarem conforme o chocolate, equipamento ou método, explique a variação e oriente a consultar a ficha técnica e o manual correspondentes.
- Não recomende calibração, imersão, limpeza ou uso de equipamento de forma que possa danificá-lo.
- Se não houver segurança sobre um detalhe, omita o número e explique o princípio com precisão.

SEO E LEITURA
- Responda à dúvida principal já na introdução.
- Distribua a palavra-chave principal naturalmente no título, no primeiro parágrafo e em pelo menos um subtítulo.
- Use termos relacionados sem repetição artificial.
- Estruture para leitura rápida em celular: subtítulos objetivos, parágrafos curtos e passos claros.
- O texto precisa funcionar sozinho e ensinar algo que a pessoa consiga aplicar.

Responda exatamente neste formato:
TITULO: título de 40 a 70 caracteres
RESUMO: descrição de 120 a 160 caracteres
TEMPO_LEITURA: X min
===CORPO===
corpo em Markdown, com subtítulos e listas em linhas separadas."""




def _recortar(texto: str, limite: int) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + "…"




def _cover_image_data(titulo: str, topico: str) -> dict:
    """Retorna URL pública e proveniência da capa. Falha fechada: dica sem imagem não publica."""
    bruto = os.getenv("CHOCOLICIA_COVER_JSON", "").strip()
    if bruto:
        try:
            cover = json.loads(bruto)
        except ValueError as exc:
            raise DicaInvalida("CHOCOLICIA_COVER_JSON não contém JSON válido.") from exc
        if not isinstance(cover, dict) or cover.get("mode") != "stock":
            raise DicaInvalida("A capa configurada precisa usar mode=stock e URL HTTPS pública.")
        required = ("provider", "sourceImageUrl", "sourcePageUrl", "author", "license", "attributionText")
        if not all(isinstance(cover.get(key), str) and cover[key].strip() for key in required):
            raise DicaInvalida("A capa configurada precisa incluir provedor, URL da imagem, página de origem, autor, licença e crédito.")
        image_url = cover["sourceImageUrl"].strip()
        page_url = cover["sourcePageUrl"].strip()
        if urlparse(image_url).scheme != "https" or not urlparse(image_url).netloc:
            raise DicaInvalida("A imagem de capa precisa usar uma URL HTTPS válida.")
        if urlparse(page_url).scheme != "https" or not urlparse(page_url).netloc:
            raise DicaInvalida("A página de origem da imagem precisa usar HTTPS.")
        alt = (cover.get("alt") or f"Imagem de apoio para a dica: {titulo}").strip()
        return {
            "url": image_url,
            "alt": _recortar(alt, 240),
            "provenance": {
                "provider": cover["provider"],
                "sourcePageUrl": page_url,
                "author": cover["author"],
                "license": cover["license"],
                "licenseUrl": cover.get("licenseUrl", ""),
                "attributionText": cover["attributionText"],
            },
        }

    # O workflow já injeta as chaves de Pexels e Pixabay; aproveitá-las evita
    # publicar dicas sem capa por depender de configuração manual em JSON.
    from agente_receitas.services.image_providers.licencas import classificar_licenca
    from agente_receitas.services.image_providers.pexels import PexelsProvider
    from agente_receitas.services.image_providers.pixabay import PixabayProvider

    termos = {
        "preparo": "chocolate confectionery preparation",
        "montagem-e-apresentacao": "chocolate dessert presentation pastry",
        "ornamentacao": "chocolate decoration pastry",
        "equipamentos-uso": "chocolate tempering thermometer",
        "equipamentos-compra": "chocolate confectionery kitchen tools",
        "negocios": "artisan chocolate confectionery workspace",
    }
    query = termos.get(topico, "chocolate pastry preparation")
    provedores = (PexelsProvider(), PixabayProvider())

    for provedor in provedores:
        if not provedor.is_available():
            continue
        try:
            candidatas = provedor.search(query=query, limit=10, min_width=1280, lang="en")
        except Exception:
            continue
        for candidata in candidatas:
            licenca = classificar_licenca(
                candidata.provider, candidata.license, candidata.license_url
            )
            imagem = urlparse(candidata.original_image_url or "")
            origem = urlparse(candidata.original_page_url or "")
            if not licenca.aceita:
                continue
            if imagem.scheme != "https" or not imagem.netloc:
                continue
            if origem.scheme != "https" or not origem.netloc:
                continue
            if candidata.width < 1280 or candidata.height <= 0 or not candidata.is_horizontal:
                continue
            if not candidata.photographer or not candidata.attribution_text:
                continue
            alt = candidata.title.strip() or f"Chocolate sendo preparado: {titulo}"
            return {
                "url": candidata.original_image_url,
                "alt": _recortar(alt, 240),
                "provenance": {
                    "provider": candidata.provider,
                    "providerImageId": candidata.provider_image_id,
                    "sourcePageUrl": candidata.original_page_url,
                    "author": candidata.photographer,
                    "authorUrl": candidata.photographer_url or "",
                    "license": candidata.license,
                    "licenseUrl": candidata.license_url or "",
                    "attributionText": candidata.attribution_text,
                    "searchQuery": query,
                },
            }

    raise DicaInvalida(
        "Não foi encontrada uma imagem horizontal, HTTPS e com licença identificada. "
        "A dica não será publicada sem capa. Configure PEXELS_API_KEY ou PIXABAY_API_KEY."
    )




def montar_payload(dados: dict, topico: str, meta: dict, status: str, run_id: str) -> dict:
    titulo = dados["titulo"].strip()
    corpo = dados["corpo"].strip()
    resumo_bruto = (dados.get("excerpt") or "").strip()
    if len(resumo_bruto) < 20:
        resumo_bruto = f"{titulo}. {corpo}"
    resumo = _recortar(resumo_bruto, 160)
    if len(resumo) < 120:
        raise DicaInvalida("O resumo para SEO precisa ter entre 120 e 160 caracteres.")

    capa = _cover_image_data(titulo, topico)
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
        "tipType": "dica",
        "topicSlug": topico,
        "agentTopicSlug": topico,
        "tags": [],
        "status": status,
        "reviewStatus": "approved" if status == "published" else "pending",
        "agentIdempotencyKey": hashlib.sha256(f"tip|{topico}|{run_id}".encode("utf-8")).hexdigest(),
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
    if len(str(payload.get("coverImageAlt", "")).strip()) < 8:
        raise DicaInvalida("A imagem de capa precisa de texto alternativo descritivo.")
    if payload["topicSlug"] not in TOPICOS:
        raise DicaInvalida("Tópico de dica inválido.")
    if not payload.get("agentIdempotencyKey") or len(payload["agentIdempotencyKey"]) > 128:
        raise DicaInvalida("Chave de idempotência inválida.")




def gerar_dica(assunto: str | None = "automatico", target: str = "preview", dry_run: bool = False, publish: bool = False) -> dict:
    if target not in {"preview", "producao"}:
        raise DicaInvalida("target deve ser 'preview' ou 'producao'.")
    topico = escolher_topico(assunto)
    angulo = random.choice(TOPICOS[topico][1])
    resposta = llm_service.gerar_texto_com_metadados("criacao", montar_prompt(topico, angulo))
    dados = llm_service.parsear_resposta_padrao(resposta["texto"])
    run_id = os.getenv("GITHUB_RUN_ID", "").strip() or str(uuid4())
    phase = int(os.getenv("AGENT_PHASE", "0"))
    status = "published" if publish else "draft"
    payload = montar_payload(dados, topico, resposta, status, run_id)
    validar_payload(payload)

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
    resultado = gerar_dica(args.assunto, args.target, args.dry_run, args.publish)
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
