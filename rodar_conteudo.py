#!/usr/bin/env python3
"""Gera conteúdo culinário com o serviço compartilhado de IA e integra com a API Chocolícia."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import uuid
from pathlib import Path

import httpx
from dotenv import load_dotenv

from integration.content import SUBCATEGORIA_CATEGORIA, build_payload, prompt_for, slugify
from services.image_providers.selector import ImageSelector
from agente_receitas.services.image_providers.storage import baixar_imagem_em_memoria, preparar_imagem_webp_base64
from agente_receitas.integration.cliente_site import ClienteSite
from agente_receitas.integration.contratos import ReceitaV1
from services import llm_service
from services.pesquisa_editorial import pesquisar_pauta
from services.image_providers.vision import verificar_correspondencia_visual

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("rodar_conteudo")


def _json_da_resposta(texto: str) -> dict:
    """Extrai um objeto JSON e recupera erros de sintaxe comuns produzidos por LLMs."""
    texto = texto.strip()
    texto = re.sub(r"^\x60{3}(?:json)?\s*", "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\s*\x60{3}$", "", texto)
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim < inicio:
        raise ValueError("O modelo não retornou um objeto JSON.")

    trecho = texto[inicio:fim + 1]
    try:
        dados = json.loads(trecho)
    except json.JSONDecodeError as erro_original:
        # Respostas de LLM podem conter aspas não escapadas, vírgulas finais
        # ou quebras de linha dentro de strings. Recupera apenas a sintaxe;
        # a validação do contrato continua sendo feita por build_payload.
        try:
            from json_repair import repair_json

            dados = repair_json(trecho, return_objects=True)
        except Exception as erro_reparo:
            raise ValueError(
                "O modelo retornou JSON inválido e a recuperação automática falhou: "
                f"{erro_original.msg} (linha {erro_original.lineno}, coluna {erro_original.colno})."
            ) from erro_reparo
        logger.warning(
            "JSON da IA recuperado automaticamente após erro de sintaxe "
            "(linha %s, coluna %s).",
            erro_original.lineno,
            erro_original.colno,
        )

    if not isinstance(dados, dict):
        raise ValueError("A resposta do modelo precisa ser um objeto JSON.")
    return dados

def _listar_receitas_recentes(base_url: str) -> list[dict]:
    """Consulta o histórico público; sem histórico verificável, bloqueia a publicação para evitar duplicação."""
    if not base_url:
        raise RuntimeError("SITE_BASE_URL não configurada para consultar o histórico de receitas.")
    try:
        response = httpx.get(
            base_url.rstrip("/") + "/api/recipes?limit=24",
            headers={"Accept": "application/json"},
            timeout=12,
        )
        response.raise_for_status()
        data = response.json()
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError("A API de receitas retornou um histórico em formato inválido.")
        return [
            {
                "title": str(item.get("title", "")).strip(),
                "slug": str(item.get("slug", "")).strip(),
            }
            for item in items
            if isinstance(item, dict) and (item.get("title") or item.get("slug"))
        ]
    except Exception as exc:
        raise RuntimeError(
            "Não foi possível consultar o histórico de receitas em Production; publicação bloqueada "
            f"({type(exc).__name__})."
        ) from exc


def _selecionar_pauta(args: argparse.Namespace, base_url: str) -> tuple[str, str]:
    """Escolhe automaticamente tema e subcategoria, sem depender de inputs manuais."""
    tema_solicitado = (getattr(args, "tema", None) or "automatico").strip()
    subcategoria_solicitada = (getattr(args, "subcategoria", None) or "").strip() or None

    if tema_solicitado.lower() != "automatico" and subcategoria_solicitada:
        if subcategoria_solicitada not in SUBCATEGORIA_CATEGORIA:
            raise ValueError(f"Subcategoria '{subcategoria_solicitada}' não existe no contrato do site.")
        return tema_solicitado, subcategoria_solicitada

    candidatas = {
        slug: categoria
        for slug, categoria in SUBCATEGORIA_CATEGORIA.items()
        if not subcategoria_solicitada or slug == subcategoria_solicitada
    }
    if not candidatas:
        raise ValueError(f"Subcategoria '{subcategoria_solicitada}' não existe no contrato do site.")

    recentes = _listar_receitas_recentes(base_url)
    recent_titles = [item["title"] for item in recentes if item.get("title")]
    recent_slugs = {
        item.get("slug") or slugify(item.get("title", ""))
        for item in recentes
        if item.get("slug") or item.get("title")
    }
    opcoes = [
        {"subcategory_slug": slug, "category": categoria}
        for slug, categoria in candidatas.items()
    ]

    tema_fixo = tema_solicitado if tema_solicitado.lower() != "automatico" else None
    prompt = (
        "Você é o planejador editorial autônomo da Chocolícia, um portal de receitas e confeitaria. "
        "Escolha a próxima pauta de receita sem pedir tema ou autorização ao usuário. "
        "Prefira variedade de preparos e ingredientes e evite repetir conteúdos já publicados. "
        "Escolha exatamente uma subcategoria da lista permitida e produza um tema específico e publicável.\n"
        f"Subcategorias permitidas (use o slug exatamente como escrito): {json.dumps(opcoes, ensure_ascii=False)}\n"
        f"Receitas recentemente publicadas que devem ser evitadas: {json.dumps(recent_titles, ensure_ascii=False)}\n"
        f"Slugs recentes que devem ser evitados: {json.dumps(sorted(recent_slugs), ensure_ascii=False)}\n"
        f"Tema solicitado pelo operador, caso exista: {tema_fixo or 'nenhum; escolha autonomamente'}\n"
        "Retorne somente JSON válido neste formato: "
        '{"tema":"nome específico da receita","subcategoria":"slug permitido"}. '
        "Não retorne explicações, Markdown, avisos ou campos adicionais."
    )

    for tentativa in range(2):
        resposta = llm_service.gerar_texto_com_metadados("criacao", prompt)
        escolha = _json_da_resposta(resposta["texto"])
        tema = tema_fixo or str(escolha.get("tema", "")).strip()
        subcategoria = str(escolha.get("subcategoria", "")).strip()
        if not 5 <= len(tema) <= 120:
            raise ValueError("O planejador não retornou um tema de receita válido.")
        if subcategoria not in candidatas:
            raise ValueError("O planejador retornou uma subcategoria fora da taxonomia permitida.")
        if slugify(tema) not in recent_slugs:
            logger.info("Pauta selecionada automaticamente: %s (%s)", tema, subcategoria)
            return tema, subcategoria
        prompt += (
            f"\nA tentativa anterior repetiu uma pauta existente ({tema!r}). "
            "Escolha outro tema e mantenha a subcategoria permitida."
        )

    raise ValueError("O planejador repetiu uma receita existente após duas tentativas; nenhuma publicação foi enviada.")


def run(args: argparse.Namespace) -> dict:
    load_dotenv()
    run_id = os.getenv("GITHUB_RUN_ID", "").strip() or str(uuid.uuid4())
    output_dir = Path("output")
    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / f"{run_id}.json"
    try:
        if args.send and os.getenv("AGENT_ENABLED", "false").lower() != "true":
            raise RuntimeError("Envio desabilitado: AGENT_ENABLED precisa estar true.")
        if args.publish and not args.send:
            raise RuntimeError("--publish exige --send.")
        if args.publish and not (os.getenv("SITE_TOKEN_PUBLISH") or os.getenv("CHOCOLICIA_TOKEN_PUBLISH") or os.getenv("RECIPES_AGENT_TOKEN")):
            raise RuntimeError("Token de publicação SITE_TOKEN_PUBLISH não configurado.")

        base_url = os.getenv("SITE_BASE_URL", "").strip()
        args.tema, args.subcategoria = _selecionar_pauta(args, base_url)
        logger.info("Pauta automática definida: tema=%s subcategoria=%s", args.tema, args.subcategoria)
        pesquisa = pesquisar_pauta("receita", args.tema, args.subcategoria or "", args.assunto or "")
        prompt = prompt_for(args.tipo, args.tema, args.subcategoria, args.assunto)
        prompt += "\n\n" + pesquisa["context"]
        resposta = llm_service.gerar_texto_com_metadados("criacao", prompt)
        generated = _json_da_resposta(resposta["texto"])
        modelo = f"{resposta.get('provedor', '')}:{resposta.get('modelo', '')}"[:120]

        # Buscar uma imagem real licenciada automaticamente nos provedores configurados.
        # Não exige CHOCOLICIA_COVER_JSON: seleciona uma imagem licenciada e prepara
        # o arquivo para armazenamento persistente no Vercel Blob do site.
        cover_raw = os.getenv("CHOCOLICIA_COVER_JSON", "").strip()
        cover = json.loads(cover_raw) if cover_raw else None
        selector = ImageSelector()
        if cover is None:
            ingredients = [
                str(item.get("name", "")).strip()
                for section in generated.get("ingredients", [])
                if isinstance(section, dict)
                for item in section.get("items", [])
                if isinstance(item, dict) and item.get("name")
            ]
            cover = selector.buscar_e_armazenar_imagem(
                titulo=str(generated.get("title", args.tema)),
                categoria=args.subcategoria or "confeitaria",
                subcategoria=args.subcategoria or "",
                ingredientes=ingredients,
                min_width=1280,
                baixar=False,
            )
            if not cover:
                raise RuntimeError(
                    "Não foi encontrada uma capa stock licenciada. "
                    "Configure PIXABAY_API_KEY ou PEXELS_API_KEY no repositório do agente."
                )

        # Reaproveita exatamente os bytes que passaram pela visão quando vieram do seletor.
        provider_name = str(cover.get("provider", "")).strip().lower()
        cover_image_data_base64 = cover.get("image_data_base64")
        verified_file = cover.get("verifiedFile")
        visual_validation = cover.get("visualValidation")
        if not (
            isinstance(cover_image_data_base64, str)
            and len(cover_image_data_base64) >= 100
            and isinstance(verified_file, dict)
            and isinstance(visual_validation, dict)
            and visual_validation.get("match") is True
            and isinstance(visual_validation.get("confidence"), (int, float))
            and not isinstance(visual_validation.get("confidence"), bool)
            and visual_validation["confidence"] >= 0.8
            and visual_validation.get("composition_ok") is True
            and visual_validation.get("contains_people") is False
            and visual_validation.get("contains_text_or_logo") is False
        ):
            # CHOCOLICIA_COVER_JSON é uma alternativa de configuração, não um bypass
            # de validação: baixa, analisa os pixels e só prepara o arquivo se aprovado.
            hosts_por_provedor = {
                "pixabay": ("pixabay.com", "cdn.pixabay.com"),
                "pexels": ("images.pexels.com",),
                "wikimedia": ("upload.wikimedia.org",),
            }
            if provider_name not in {"pixabay", "pexels", "wikimedia", "openverse"}:
                raise RuntimeError(f"Provedor de capa não permitido: {provider_name or 'vazio'}.")
            allowed_hosts = hosts_por_provedor.get(provider_name)
            downloaded = baixar_imagem_em_memoria(
                str(cover["sourceImageUrl"]),
                hosts_permitidos=allowed_hosts,
            )
            ingredientes_visuais = [
                str(item.get("name", "")).strip()
                for section in generated.get("ingredients", [])
                if isinstance(section, dict)
                for item in section.get("items", [])
                if isinstance(item, dict) and item.get("name")
            ]
            briefing_visual = (
                f"{generated.get('title', args.tema)}. "
                f"Categoria: {args.subcategoria or 'confeitaria'}. "
                f"Ingredientes principais: {', '.join(ingredientes_visuais[:8])}."
            )
            aprovada, visual_validation = verificar_correspondencia_visual(
                downloaded.conteudo, downloaded.mime, briefing_visual
            )
            if not aprovada or visual_validation.get("unavailable"):
                raise RuntimeError(
                    "Capa manual recusada: a validação visual efetiva não confirmou correspondência com a receita."
                )
            cover_image_data_base64, verified_file = preparar_imagem_webp_base64(downloaded.conteudo)
            cover["visualValidation"] = visual_validation
        cover["verifiedFile"] = verified_file
        provedor_atual = resposta.get("provedor")
        modelo_atual = resposta.get("modelo")
        payload = schema_org = slug = None
        for tentativa_validacao in range(3):
            try:
                payload, schema_org, slug = build_payload(
                    args.tipo,
                    generated,
                    topic=args.tema,
                    cover=cover,
                    model=f"{provedor_atual or ''}:{modelo_atual or ''}"[:120],
                    phase=int(os.getenv("AGENT_PHASE", "0")),
                    publish=args.publish,
                    subcategoria=args.subcategoria,
                    assunto=args.assunto,
                    run_id=run_id,
                )
                payload["coverImageDataBase64"] = cover_image_data_base64
                payload["generationMeta"]["sources"] = pesquisa["sources"]
                break
            except ValueError as validation_error:
                if tentativa_validacao >= 2:
                    raise
                logger.warning(
                    "Conteúdo fora do contrato (%s). Solicitando correção ao provedor de IA (%s/2).",
                    validation_error,
                    tentativa_validacao + 1,
                )
                repair_prompt = (
                    "Você é um revisor técnico de receitas da Chocolícia. Corrija o JSON abaixo "
                    "para cumprir integralmente o contrato de receita. Preserve o prato, o título, "
                    "a intenção culinária e as proporções coerentes. Cada ingrediente deve conter "
                    "name, quantity e unit não vazios; não invente ingredientes desnecessários. "
                    "Cada seção deve ter name e items; cada etapa deve ter instruction. "
                    "Mantenha todos os campos obrigatórios e quantidades plausíveis. "
                    "Responda SOMENTE com o objeto JSON completo, sem markdown.\n\n"
                    f"Erro de validação: {validation_error}\n\n"
                    "JSON a corrigir:\n"
                    + json.dumps(generated, ensure_ascii=False)
                )
                resposta_reparo = llm_service.gerar_texto_com_metadados("criacao", repair_prompt)
                generated = _json_da_resposta(resposta_reparo["texto"])
                provedor_atual = resposta_reparo.get("provedor")
                modelo_atual = resposta_reparo.get("modelo")
                modelo = f"{provedor_atual or ''}:{modelo_atual or ''}"[:120]
        if payload is None or schema_org is None or slug is None:
            raise RuntimeError("Não foi possível validar a receita após as tentativas de correção.")
        result = {
            "status": payload["status"],
            "topic": args.tema,
            "subcategory": args.subcategoria,
            "payload": payload,
            "provider": provedor_atual,
            "model": modelo_atual,
            "research": pesquisa,
        }
        result["meta_description"] = payload["excerpt"]
        if schema_org:
            (output_dir / f"{slug}.schema.jsonld").write_text(
                json.dumps(schema_org, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        if args.tipo == "receita":
            ReceitaV1.model_validate(payload)
        if args.send:
            if args.tipo != "receita":
                raise RuntimeError("Este executor é exclusivo para receitas; use pipeline.gerar_dica para dicas.")
            base_url = os.getenv("SITE_BASE_URL", "").strip()
            if not base_url:
                raise RuntimeError("SITE_BASE_URL não configurada para o ambiente selecionado.")
            cliente = ClienteSite(
                base_url,
                token_draft=os.getenv("SITE_TOKEN_DRAFT"),
                token_publish=os.getenv("SITE_TOKEN_PUBLISH"),
                fase=int(os.getenv("AGENT_PHASE", "0")),
                contract_version=os.getenv("CONTRACT_VERSION", "1"),
                dry_run=False,
                allow_production=os.getenv("TARGET", "").strip().lower() == "producao",
                contract="v1",
            )
            result["site_response"] = cliente.criar_receita(payload, run_id=run_id).__dict__
        else:
            logger.info("Execução local concluída sem envio ao site.")
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result
    except Exception as exc:
        logger.exception("Geração/publicação falhou.")
        failed = {"status": "failed", "error": str(exc), "run_id": run_id}
        result_path.write_text(json.dumps(failed, ensure_ascii=False, indent=2), encoding="utf-8")
        return failed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tipo", choices=("receita",), default="receita")
    parser.add_argument("--tema", default="automatico")
    parser.add_argument("--subcategoria")
    parser.add_argument("--assunto")
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    result = run(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
