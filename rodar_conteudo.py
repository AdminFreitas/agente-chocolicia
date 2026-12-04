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

from dotenv import load_dotenv

from integration.content import build_payload, prompt_for, slugify
from services.image_providers.selector import ImageSelector
from agente_receitas.services.image_providers.storage import baixar_imagem_em_memoria, preparar_imagem_webp_base64
from agente_receitas.integration.cliente_site import ClienteSite
from agente_receitas.integration.contratos import ReceitaV1
from services import llm_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("rodar_conteudo")


def _json_da_resposta(texto: str) -> dict:
    texto = texto.strip()
    texto = re.sub(r"^\x60{3}(?:json)?\s*", "", texto, flags=re.IGNORECASE)
    texto = re.sub(r"\s*\x60{3}$", "", texto)
    inicio, fim = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fim < inicio:
        raise ValueError("O modelo não retornou um objeto JSON.")
    dados = json.loads(texto[inicio:fim + 1])
    if not isinstance(dados, dict):
        raise ValueError("A resposta do modelo precisa ser um objeto JSON.")
    return dados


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

        prompt = prompt_for(args.tipo, args.tema, args.subcategoria, args.assunto)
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

        # O site Production exige o arquivo da capa para armazená-lo no Vercel Blob.
        # Baixa apenas do host autorizado pelo provedor selecionado, valida o arquivo
        # e gera WebP/base64 dentro do limite do contrato compartilhado.
        provider_name = str(cover.get("provider", "")).strip().lower()
        # A interface ImageProvider atual não declara IMAGE_HOSTS. Use uma
        # allowlist explícita por provedor, sem confiar em atributo inexistente.
        hosts_por_provedor = {
            "pixabay": ("pixabay.com", "cdn.pixabay.com"),
            "pexels": ("images.pexels.com",),
            "wikimedia": ("upload.wikimedia.org",),
            # Openverse agrega hosts de terceiros; só aceitamos domínios conhecidos.
            "openverse": (
                "upload.wikimedia.org",
                "images.unsplash.com",
                "live.staticflickr.com",
                "images.pexels.com",
                "cdn.pixabay.com",
            ),
        }
        allowed_hosts = hosts_por_provedor.get(provider_name)
        if not allowed_hosts:
            raise RuntimeError(f"Provedor de capa sem allowlist de download: {provider_name or 'vazio'}.")
        downloaded = baixar_imagem_em_memoria(
            str(cover["sourceImageUrl"]),
            hosts_permitidos=allowed_hosts,
        )
        cover_image_data_base64, verified_file = preparar_imagem_webp_base64(downloaded.conteudo)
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
        result = {"status": payload["status"], "payload": payload, "provider": provedor_atual, "model": modelo_atual}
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
    parser.add_argument("--tema", required=True)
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
