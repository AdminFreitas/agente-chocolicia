"""Verificação visual de relevância para capas editoriais da Chocolícia."""
from __future__ import annotations
import json
import os

def verificar_correspondencia_visual(imagem: bytes, mime: str, assunto: str) -> tuple[bool, dict]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return False, {"reason": "GEMINI_API_KEY ausente"}
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        prompt = (
            "Você verifica capas editoriais. Examine a fotografia anexada e responda somente "
            "JSON: {match:boolean, confidence:number, description:string}. "
            f"O assunto exato que a foto precisa mostrar é: {assunto}. "
            "Marque match=true somente se o objeto principal corresponder claramente. "
            "Não aceite uma imagem apenas genericamente relacionada a comida, chocolate ou confeitaria. "
            "Bolo não corresponde a mousse de maracujá; barras de chocolate não correspondem a "
            "termômetro, batedeira ou mixer; utensílios genéricos não correspondem a equipamento específico. "
            "Julgue somente os pixels, não o nome, URL ou texto alternativo. Na dúvida, match=false "
            "e confidence abaixo de 0.8."
        )
        response=client.models.generate_content(
            model=os.getenv("GEMINI_MODEL","gemini-3.8-flash"),
            contents=[prompt,types.Part.from_bytes(data=imagem,mime_type=mime)],
            config=types.GenerateContentConfig(response_mime_type="application/json",temperature=0),
        )
        data=json.loads((response.text or "").strip())
        confidence=float(data.get("confidence",0))
        return data.get("match") is True and confidence >= 0.8, {
            "match": data.get("match") is True,
            "confidence": confidence,
            "description": str(data.get("description",""))[:240],
        }
    except Exception as exc:
        return False, {"reason": f"verificação visual indisponível: {type(exc).__name__}"}
