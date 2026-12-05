"""Verificação visual estrita com fallback de provedores em ordem de prioridade.

Gemini é primário. Groq Qwen Vision é fallback quando Gemini está sem chave,
indisponível ou com erro transitório/configuração. Falha técnica nunca aprova capa.
"""
from __future__ import annotations

import base64
import json
import os
import time

import httpx


def _erro_transitorio(exc: Exception) -> bool:
    """Identifica indisponibilidade temporária/cota para permitir nova tentativa."""
    mensagem = f"{type(exc).__name__}: {exc}".lower()
    marcadores = (
        "429", "503", "500", "502", "504", "resource_exhausted",
        "resource exhausted", "too many requests", "service unavailable",
        "unavailable", "deadline exceeded", "timeout", "temporarily unavailable",
    )
    return any(marcador in mensagem for marcador in marcadores)


def _prompt_visual(assunto: str) -> str:
    return (
        "Você é um verificador rigoroso de fotografia editorial. Analise os pixels da imagem. "
        "Responda somente JSON válido com os campos: match (boolean), confidence (number), "
        "description (string), contains_people (boolean), contains_text_or_logo (boolean), "
        "composition_ok (boolean). "
        f"Briefing editorial (pode conter contexto além do que precisa aparecer na foto): {assunto}. "
        "Extraia desse briefing o assunto visual principal e os elementos indispensáveis. "
        "Não exija que a imagem mostre cada ingrediente, utensílio ou etapa citada no texto; "
        "exija que o objeto/cena principal corresponda claramente ao título e ao resumo. "
        "match=true somente quando o objeto ou cena principal for claramente compatível com esse assunto; "
        "não aceite imagem genericamente relacionada a comida, chocolate ou confeitaria. "
        "Uma foto de bolo não corresponde a mousse de maracujá. Barras de chocolate não "
        "correspondem a termômetro, batedeira ou mixer. Para equipamentos, o equipamento "
        "específico deve estar claramente visível. Para organização, higiene ou mise en place, "
        "a bancada/cozinha/ingredientes descritos devem dominar a imagem. "
        "contains_people=true se houver pessoa reconhecível ou mãos em destaque. "
        "contains_text_or_logo=true se houver texto sobreposto, marca d'água ou logotipo. "
        "composition_ok=true somente se a foto for horizontal, nítida e adequada como capa. "
        "Julgue somente os pixels, nunca o nome do arquivo, URL ou texto alternativo. "
        "Na dúvida, match=false e confidence abaixo de 0.8."
    )


def _interpretar_resposta(texto: str, provedor: str) -> tuple[bool, dict]:
    data = json.loads(texto.strip())
    if not isinstance(data, dict):
        raise ValueError("resposta_visual_nao_objeto")
    confidence_raw = data.get("confidence")
    if isinstance(confidence_raw, bool) or not isinstance(confidence_raw, (int, float)):
        raise ValueError("confidence_visual_invalida")
    if not isinstance(data.get("match"), bool):
        raise ValueError("match_visual_invalido")
    for key in ("contains_people", "contains_text_or_logo", "composition_ok"):
        if not isinstance(data.get(key), bool):
            raise ValueError(f"{key}_visual_invalido")
    detalhes = {
        "match": data["match"],
        "confidence": float(confidence_raw),
        "description": str(data.get("description", ""))[:240],
        "contains_people": data["contains_people"],
        "contains_text_or_logo": data["contains_text_or_logo"],
        "composition_ok": data["composition_ok"],
        "provider": provedor,
    }
    aprovado = (
        detalhes["match"]
        and detalhes["confidence"] >= 0.8
        and detalhes["contains_people"] is False
        and detalhes["contains_text_or_logo"] is False
        and detalhes["composition_ok"] is True
    )
    return aprovado, detalhes


def _verificar_gemini(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    from google import genai
    from google.genai import types

    client = genai.Client(
        api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        http_options=types.HttpOptions(timeout=45_000),
    )
    response = None
    # Uma repetição curta é suficiente: se a quota estiver indisponível,
    # o fluxo passa ao Groq sem consumir minutos com backoff longo.
    for tentativa in range(2):
        try:
            response = client.models.generate_content(
                model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
                contents=[_prompt_visual(assunto), types.Part.from_bytes(data=imagem, mime_type=mime)],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0,
                ),
            )
            break
        except Exception as exc:
            if tentativa == 1 or not _erro_transitorio(exc):
                raise
            time.sleep(2)
    texto = getattr(response, "text", None)
    if not texto:
        raise ValueError("resposta_vazia_gemini")
    return _interpretar_resposta(texto, "gemini")


def _verificar_groq(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    api_key = os.getenv("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY ausente")
    modelo = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip()
    data_url = f"data:{mime};base64,{base64.b64encode(imagem).decode('ascii')}"
    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": modelo,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": _prompt_visual(assunto)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }],
            "temperature": 0,
            "max_completion_tokens": 700,
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    response.raise_for_status()
    payload = response.json()
    texto = payload["choices"][0]["message"]["content"]
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("resposta_vazia_groq")
    return _interpretar_resposta(texto, "groq")


def verificar_correspondencia_visual(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    """Verifica com Gemini primeiro e Groq Vision em fallback; falha sempre fechada."""
    erros: list[str] = []
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if gemini_key:
        try:
            # Uma decisão visual válida (inclusive uma reprovação) é final.
            return _verificar_gemini(imagem, mime, assunto)
        except Exception as exc:
            erros.append(f"gemini:{type(exc).__name__}")
    else:
        erros.append("gemini:chave_ausente")

    if groq_key:
        try:
            return _verificar_groq(imagem, mime, assunto)
        except Exception as exc:
            erros.append(f"groq:{type(exc).__name__}")
    else:
        erros.append("groq:chave_ausente")

    return False, {
        "reason": "verificação visual indisponível; nenhum provedor conseguiu analisar a imagem",
        "providers": erros,
    }
