"""Verificação visual de relevância para capas editoriais da Chocolícia."""
from __future__ import annotations

import json
import os
import time


def _erro_transitorio(exc: Exception) -> bool:
    """Identifica indisponibilidade temporária/cota para permitir nova tentativa."""
    mensagem = f"{type(exc).__name__}: {exc}".lower()
    marcadores = (
        "429", "503", "500", "resource_exhausted", "resource exhausted",
        "too many requests", "service unavailable", "unavailable",
        "deadline exceeded", "timeout", "temporarily unavailable",
    )
    return any(marcador in mensagem for marcador in marcadores)


def verificar_correspondencia_visual(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False, {"reason": "GEMINI_API_KEY ausente"}

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=45_000),
        )
        prompt = (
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

        # Gemini pode responder 429/503 mesmo com intervalo entre chamadas.
        # Repetimos somente erros transitórios; falhas editoriais/JSON não são mascaradas.
        response = None
        for tentativa in range(4):
            try:
                response = client.models.generate_content(
                    model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
                    contents=[prompt, types.Part.from_bytes(data=imagem, mime_type=mime)],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0,
                    ),
                )
                break
            except Exception as exc:
                if tentativa == 3 or not _erro_transitorio(exc):
                    raise
                espera = 20 * (2 ** tentativa)
                time.sleep(espera)

        data = json.loads((response.text or "").strip())
        confidence = float(data.get("confidence", 0))
        detalhes = {
            "match": data.get("match") is True,
            "confidence": confidence,
            "description": str(data.get("description", ""))[:240],
            "contains_people": data.get("contains_people"),
            "contains_text_or_logo": data.get("contains_text_or_logo"),
            "composition_ok": data.get("composition_ok"),
        }
        aprovado = (
            detalhes["match"]
            and confidence >= 0.8
            and detalhes["contains_people"] is False
            and detalhes["contains_text_or_logo"] is False
            and detalhes["composition_ok"] is True
        )
        return aprovado, detalhes
    except Exception as exc:
        return False, {"reason": f"verificação visual indisponível: {type(exc).__name__}"}
