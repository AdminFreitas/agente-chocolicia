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
        # Não exige CHOCOLICIA_COVER_JSON nem grava arquivos locais: apenas envia a URL
        # HTTPS e os metadados de proveniência para a API do site.
        cover_raw = os.getenv("CHOCOLICIA_COVER_JSON", "").strip()
        cover = json.loads(cover_raw) if cover_raw else None
        if cover is None:
            ingredients = [
                str(item.get("name", "")).strip()
                for section in generated.get("ingredients", [])
                if isinstance(section, dict)
                for item in section.get("items", [])
                if isinstance(item, dict) and item.get("name")
            ]
            cover = ImageSelector().buscar_e_armazenar_imagem(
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
        payload, schema_org, slug = build_payload(
            args.tipo,
            generated,
            topic=args.tema,
            cover=cover,
            model=modelo,
            phase=int(os.getenv("AGENT_PHASE", "0")),
            publish=args.publish,
            subcategoria=args.subcategoria,
            assunto=args.assunto,
            run_id=run_id,
        )
        result = {"status": payload["status"], "payload": payload, "provider": resposta.get("provedor"), "model": resposta.get("modelo")}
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
