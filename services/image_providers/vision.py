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
        "específico deve estar claramente visível, a menos que o briefing descreva explicitamente "
        "uma alternativa visual equivalente. Nesse caso, aceite a alternativa somente se ela "
        "representar claramente a mesma operação ou uso, não apenas o mesmo setor. "
        "Para uma pauta sobre derretimento de chocolate, uma derretedeira profissional com cuba "
        "e chocolate líquido é a melhor correspondência; uma cuba ou tigela de inox com chocolate "
        "totalmente derretido em processo de preparo também pode ser aceita quando a máquina não "
        "estiver disponível. Barras sólidas, bombons, trufas, sobremesas prontas e chocolate em "
        "embalagem NÃO representam o processo de derretimento. "
        "Para organização, higiene ou mise en place, a bancada/cozinha/ingredientes descritos "
        "devem dominar a imagem. "
        "Não reprove mãos ou braços parcialmente visíveis quando estiverem demonstrando o uso correto do equipamento e não encobrirem o objeto principal. " +
        "contains_people=true somente quando uma pessoa ou rosto dominar a composição, ou quando o corpo/mãos competirem com o equipamento como assunto principal. "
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


def _post_com_retry_transitorio(*args, **kwargs):
    """Repete uma vez erros transitórios respeitando Retry-After, sem espera ilimitada."""
    for tentativa in range(2):
        try:
            response = httpx.post(*args, **kwargs)
            response.raise_for_status()
            return response
        except Exception as exc:
            if tentativa == 0 and _erro_transitorio(exc):
                resposta = getattr(exc, "response", None)
                cabecalhos = getattr(resposta, "headers", {}) or {}
                retry_after = cabecalhos.get("Retry-After")
                try:
                    espera = float(retry_after) if retry_after else 2.0
                except (TypeError, ValueError):
                    espera = 2.0
                # Não prende o runner: espera no máximo 10 s e então tenta uma vez.
                time.sleep(min(max(espera, 1.0), 10.0))
                continue
            raise


def _verificar_openai_compatible(
    imagem: bytes,
    mime: str,
    assunto: str,
    *,
    provider: str,
    api_url: str,
    api_key: str,
    model: str,
    extra_headers: dict[str, str] | None = None,
) -> tuple[bool, dict]:
    if not api_key:
        raise RuntimeError(f"{provider.upper()}_API_KEY ausente")
    data_url = f"data:{mime};base64,{base64.b64encode(imagem).decode('ascii')}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        **(extra_headers or {}),
    }
    response = _post_com_retry_transitorio(
        api_url,
        headers=headers,
        json={
            "model": model,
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
        raise ValueError(f"resposta_vazia_{provider}")
    return _interpretar_resposta(texto, provider)


def _verificar_groq(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    return _verificar_openai_compatible(
        imagem, mime, assunto,
        provider="groq",
        api_url="https://api.groq.com/openai/v1/chat/completions",
        api_key=os.getenv("GROQ_API_KEY", "").strip(),
        model=os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip(),
    )


def _verificar_openrouter(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    return _verificar_openai_compatible(
        imagem, mime, assunto,
        provider="openrouter",
        api_url="https://openrouter.ai/api/v1/chat/completions",
        api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
        model=os.getenv("OPENROUTER_VISION_MODEL", "nvidia/nemotron-3.5-super-vl:free").strip(),
        extra_headers={
            "HTTP-Referer": os.getenv("SITE_BASE_URL", "https://www.chocolicia.site"),
            "X-Title": "Chocolicia Cover Verification",
        },
    )


def verificar_correspondencia_visual(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    """Verifica com Gemini, Groq e OpenRouter nessa ordem; falha sempre fechada."""
    erros: list[str] = []
    providers = (
        ("gemini", os.getenv("GEMINI_API_KEY", "").strip(), _verificar_gemini),
        ("groq", os.getenv("GROQ_API_KEY", "").strip(), _verificar_groq),
        ("openrouter", os.getenv("OPENROUTER_API_KEY", "").strip(), _verificar_openrouter),
    )

    for nome, api_key, verifier in providers:
        if not api_key:
            erros.append(f"{nome}:chave_ausente")
            continue
        try:
            # Uma decisão visual válida (inclusive reprovação) é final. Só falha
            # técnica permite acionar o próximo provedor da cadeia.
            return verifier(imagem, mime, assunto)
        except Exception as exc:
            erros.append(f"{nome}:{type(exc).__name__}")

    return False, {
        "reason": "verificação visual indisponível; nenhum provedor conseguiu analisar a imagem",
        "unavailable": True,
        "failure_kind": "provider_unavailable",
        "providers": erros,
    }
