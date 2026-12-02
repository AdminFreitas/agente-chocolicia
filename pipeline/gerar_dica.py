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
from agente_receitas.services.image_providers.licencas import classificar_licenca
from agente_receitas.services.image_providers.pexels import PexelsProvider
from agente_receitas.services.image_providers.pixabay import PixabayProvider
from agente_receitas.services.image_providers.storage import baixar_imagem_em_memoria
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




def _dominio_corresponde(hostname: str | None, dominios: tuple[str, ...]) -> bool:
    host = (hostname or "").lower().rstrip(".")
    return bool(host) and any(host == dominio or host.endswith("." + dominio) for dominio in dominios)


def _validar_arquivo_capa(url: str, provedor) -> dict:
    """Baixa e valida a imagem em memória antes de liberar a URL."""
    baixada = baixar_imagem_em_memoria(url, hosts_permitidos=tuple(provedor.IMAGE_HOSTS))
    if baixada.largura < 1280 or baixada.altura <= 0 or baixada.largura < baixada.altura:
        raise DicaInvalida("Imagem inválida: exige orientação horizontal e largura mínima de 1280 px.")
    return {
        "width": baixada.largura,
        "height": baixada.altura,
        "mime": baixada.mime,
        "sha256": baixada.sha256,
    }


def _cover_image_data(titulo: str, topico: str) -> dict:
    """Busca capa em provedores autorizados e valida licença, origem e arquivo real."""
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
        arquivo = _validar_arquivo_capa(image_url, provedor)
        return {
            "url": image_url,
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
                "verifiedFile": arquivo,
            },
        }
    termos = {
        "preparo": "chocolate confectionery preparation",
        "montagem-e-apresentacao": "chocolate dessert presentation pastry",
        "ornamentacao": "chocolate decoration pastry",
        "equipamentos-uso": "chocolate tempering thermometer",
        "equipamentos-compra": "chocolate confectionery kitchen tools",
        "negocios": "artisan chocolate confectionery workspace",
    }
    query = termos.get(topico, "chocolate pastry preparation")
    provedores = (PixabayProvider(), PexelsProvider())
    falhas: list[str] = []

    for provedor in provedores:
        if not provedor.is_available():
            falhas.append(f"{provedor.name}: chave ausente ou desabilitado")
            continue
        try:
            candidatas = provedor.search(query=query, limit=10, min_width=1280, lang="en")
        except Exception as exc:
            falhas.append(f"{provedor.name}: busca falhou ({type(exc).__name__})")
            continue

        for candidata in candidatas:
            if candidata.provider != provedor.name:
                continue
            licenca = classificar_licenca(candidata.provider, candidata.license, candidata.license_url)
            if not licenca.aceita:
                continue
            imagem = urlparse(candidata.original_image_url or "")
            origem = urlparse(candidata.original_page_url or "")
            if imagem.scheme != "https" or not _dominio_corresponde(imagem.hostname, tuple(provedor.IMAGE_HOSTS)):
                continue
            dominio_origem = "pexels.com" if provedor.name == "pexels" else "pixabay.com"
            if origem.scheme != "https" or not _dominio_corresponde(origem.hostname, (dominio_origem,)):
                continue
            if candidata.width < 1280 or candidata.height <= 0 or not candidata.is_horizontal:
                continue
            if not candidata.photographer or not candidata.attribution_text:
                continue
            try:
                arquivo = _validar_arquivo_capa(candidata.original_image_url, provedor)
            except Exception as exc:
                falhas.append(f"{provedor.name}: arquivo recusado ({type(exc).__name__})")
                continue

            alt = candidata.title.strip() or f"Imagem de apoio para a dica: {titulo}"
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
                    "verifiedFile": arquivo,
                },
            }

    detalhe = "; ".join(falhas) if falhas else "nenhuma candidata passou pelas validações"
    raise DicaInvalida(
        "Não foi encontrada uma capa válida; a publicação foi bloqueada. "
        "Verifique as chaves PIXABAY_API_KEY/PEXELS_API_KEY. " + detalhe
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




def montar_prompt_revisao(payload: dict) -> str:
    return f"""Você é a revisora editorial e culinária independente da Chocolícia.
Avalie a dica pronta antes da publicação. Você não deve reescrever o texto.

Critérios obrigatórios:
1. Português brasileiro natural, clareza, utilidade prática e ausência de repetição.
2. Coerência culinária; as instruções não podem ser perigosas nem contraditórias.
3. Números exatos de temperatura, tempo, proporção, rendimento ou capacidade precisam estar apoiados por fonte verificável em generationMeta.sources ou por link explícito no conteúdo. Sem fonte, marque gravidade alta.
4. Título, resumo e subtítulos devem corresponder à dúvida principal e ao conteúdo.
5. Markdown com subtítulos em linhas separadas, listas legíveis e parágrafos curtos.
6. Sem tabela, HTML bruto, promessa médica, publicidade vazia ou alegação técnica sem suporte.
7. Capa com URL HTTPS, texto alternativo e proveniência completa: provedor, página de origem, autor, licença e atribuição.

Responda SOMENTE um objeto JSON válido, sem bloco Markdown, neste formato:
{{
  "aprovado": true,
  "problemas": [
    {{"campo": "conteúdo", "descricao": "descrição objetiva", "gravidade": "baixa"}}
  ]
}}
Use aprovado=false se houver qualquer problema grave ou se a dica não for publicável.
Não invente fontes nem aprove por simpatia.

DICA PARA REVISÃO:
{json.dumps(payload, ensure_ascii=False, indent=2)}
"""


def _extrair_json_revisao(texto: str) -> dict:
    texto = texto.strip()
    fence = chr(96) * 3
    if texto.startswith(fence):
        texto = texto.split("\n", 1)[-1]
        if texto.rstrip().endswith(fence):
            texto = texto.rstrip()[:-3].strip()
    inicio = texto.find("{")
    fim = texto.rfind("}")
    if inicio < 0 or fim <= inicio:
        raise DicaInvalida("A revisão independente não retornou um objeto JSON válido.")
    try:
        dados = json.loads(texto[inicio:fim + 1])
    except ValueError as exc:
        raise DicaInvalida("A revisão independente retornou JSON inválido.") from exc
    if not isinstance(dados, dict) or not isinstance(dados.get("aprovado"), bool):
        raise DicaInvalida("O revisor não devolveu o campo booleano aprovado.")
    problemas = dados.get("problemas")
    if not isinstance(problemas, list) or len(problemas) > 50:
        raise DicaInvalida("O revisor não devolveu uma lista válida de problemas.")
    for problema in problemas:
        if not isinstance(problema, dict):
            raise DicaInvalida("A revisão contém um problema fora do formato esperado.")
        campos = ("campo", "descricao", "gravidade")
        if not all(isinstance(problema.get(campo), str) and problema[campo].strip() for campo in campos):
            raise DicaInvalida("A revisão contém campos inválidos.")
        if problema["gravidade"] not in {"alta", "media", "baixa"}:
            raise DicaInvalida("A revisão contém uma gravidade inválida.")
    return dados


def revisar_payload(payload: dict, resposta_geracao: dict) -> dict:
    familia_gerador = str(resposta_geracao.get("familia") or "").strip()
    if not familia_gerador:
        raise DicaInvalida("Não foi possível identificar a família do modelo gerador.")
    resposta = llm_service.gerar_texto_com_metadados(
        "revisao",
        montar_prompt_revisao(payload),
        familia_excluida=familia_gerador,
    )
    familia_revisor = str(resposta.get("familia") or "").strip()
    if not familia_revisor or familia_revisor == familia_gerador:
        raise DicaInvalida("A revisão precisa usar uma família de modelo diferente da geração.")
    parecer = _extrair_json_revisao(resposta["texto"])
    problemas = parecer["problemas"]
    graves = [p for p in problemas if p["gravidade"] == "alta"]
    if parecer["aprovado"] is not True or graves:
        resumo = "; ".join(f'{p["campo"]}: {p["descricao"]}' for p in graves)
        raise DicaInvalida(
            "A dica foi reprovada pela revisão independente."
            + (f" Problemas graves: {resumo[:900]}" if resumo else "")
        )
    return {
        "approved": True,
        "provider": resposta.get("provedor", ""),
        "model": resposta.get("modelo", ""),
        "family": familia_revisor,
        "generatorFamily": familia_gerador,
        "issues": problemas,
        "reviewVersion": "chocolicia-tip-review-1.0.0",
    }


def gerar_dica(assunto: str | None = "automatico", target: str = "preview", dry_run: bool = False, publish: bool = False) -> dict:
    if target not in {"preview", "producao"}:
        raise DicaInvalida("target deve ser 'preview' ou 'producao'.")
    topico = escolher_topico(assunto)
    angulo = random.choice(TOPICOS[topico][1])
    resposta = llm_service.gerar_texto_com_metadados("criacao", montar_prompt(topico, angulo))
    dados = llm_service.parsear_resposta_padrao(resposta["texto"])
    run_id = os.getenv("GITHUB_RUN_ID", "").strip() or str(uuid4())
    phase = int(os.getenv("AGENT_PHASE", "0"))
    # A dica permanece em rascunho até passar por revisão independente.
    payload = montar_payload(dados, topico, resposta, "draft", run_id)
    validar_payload(payload)
    parecer = revisar_payload(payload, resposta)
    payload["generationMeta"]["editorial"]["automated_validation"] = "approved"
    payload["generationMeta"]["editorial"]["review"] = parecer
    payload["reviewStatus"] = "approved"
    payload["status"] = "published" if publish else "draft"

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
            "# Execução de dica — Chocolícia\\n\\n"
            f"- **Resultado:** falha\\n"
            f"- **Destino:** {args.target}\\n"
            f"- **Etapa:** geração, validação editorial, imagem ou publicação\\n"
            f"- **Motivo:** {type(exc).__name__}: {str(exc)[:1200]}\\n",
            encoding="utf-8",
        )
        raise

    payload = resultado["payload"]
    editorial = payload.get("generationMeta", {}).get("editorial", {})
    review = editorial.get("review", {})
    cover = payload.get("generationMeta", {}).get("cover", {})
    site = resultado.get("site", {})
    resumo = [
        "# Execução de dica — Chocolícia",
        "",
        f"- **Resultado:** {'publicada' if site.get('status') == 'published' else 'concluída'}",
        f"- **Destino:** {args.target}",
        f"- **Dica:** {payload.get('title', '')}",
        f"- **Slug:** {payload.get('slug', '')}",
        f"- **Tópico:** {payload.get('topicSlug', '')}",
        f"- **Status enviado:** {payload.get('status', '')}",
        f"- **Revisão editorial:** {'aprovada' if review.get('approved') is True else 'não aprovada'}",
        f"- **Modelo revisor:** {review.get('provider', '')} / {review.get('model', '')}",
        f"- **Família geradora:** {review.get('generatorFamily', '')}",
        f"- **Família revisora:** {review.get('family', '')}",
        f"- **Provedor da capa:** {cover.get('provider', '')}",
        f"- **Licença da capa:** {cover.get('license', '')}",
        f"- **Crédito da capa:** {cover.get('attributionText', '')}",
        f"- **API:** HTTP {site.get('http_status', '')}",
        f"- **ID no site:** {site.get('id', '')}",
        f"- **Resposta idempotente:** {site.get('idempotent', '')}",
        f"- **Dry run:** {args.dry_run}",
    ]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "resumo-execucao.md").write_text("\\n".join(resumo) + "\\n", encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
