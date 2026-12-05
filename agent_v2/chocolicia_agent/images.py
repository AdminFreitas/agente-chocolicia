from __future__ import annotations

import base64
import hashlib
import io
import logging
from typing import Any

import httpx
from PIL import Image, ImageOps

from .llm import parse_json_object
from .settings import Settings

logger = logging.getLogger(__name__)

PEXELS_LICENSE = "https://www.pexels.com/license/"
PIXABAY_LICENSE = "https://pixabay.com/service/license-summary/"


class ImageError(RuntimeError):
    pass


def _search_candidates(settings: Settings, query: str) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    headers = {"User-Agent": "ChocoliciaAgent/2.0 (editorial image search)"}

    if settings.pexels_api_key:
        response = httpx.get(
            "https://api.pexels.com/v1/search",
            headers={"Authorization": settings.pexels_api_key},
            params={"query": query, "orientation": "landscape", "size": "large", "per_page": 12},
            timeout=20,
        )
        response.raise_for_status()
        for item in response.json().get("photos", []):
            src = item.get("src") or {}
            url = src.get("large2x") or src.get("large")
            if url and item.get("url"):
                candidates.append({
                    "provider": "pexels", "url": url, "page": item["url"],
                    "author": item.get("photographer") or "Autor não informado",
                    "license": "Pexels License", "license_url": PEXELS_LICENSE,
                })

    if settings.pixabay_api_key:
        response = httpx.get(
            "https://pixabay.com/api/",
            params={
                "key": settings.pixabay_api_key, "q": query,
                "image_type": "photo", "orientation": "horizontal",
                "safesearch": "true", "per_page": 12,
            },
            headers=headers, timeout=20,
        )
        response.raise_for_status()
        for item in response.json().get("hits", []):
            url = item.get("largeImageURL") or item.get("webformatURL")
            if url and item.get("pageURL"):
                candidates.append({
                    "provider": "pixabay", "url": url, "page": item["pageURL"],
                    "author": item.get("user") or "Autor não informado",
                    "license": "Pixabay Content License", "license_url": PIXABAY_LICENSE,
                })

    if not candidates:
        raise ImageError("Nenhuma imagem encontrada nos provedores gratuitos configurados.")
    return candidates


def _verify_visual(settings: Settings, image_webp: bytes, title: str, timeout: float) -> dict[str, Any]:
    if not settings.gemini_api_key:
        raise ImageError("A validação visual exige GEMINI_API_KEY.")
    import json

    prompt = (
        "Avalie esta imagem para uso como capa editorial. Tema esperado: " + title + ". "
        "Responda somente JSON com os campos: match (boolean), confidence (0 a 1), "
        "composition_ok (boolean), contains_people (boolean), contains_text_or_logo (boolean), "
        "reason (string). match só pode ser true se o assunto visual corresponder diretamente ao tema. "
        "Rejeite interiores, banheiros, pessoas, bicicletas, imagens genéricas, texto e logotipos. "
        "Não infira o tema por metadados; avalie somente os pixels."
    )
    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/webp", "data": base64.b64encode(image_webp).decode("ascii")}},
            ],
        }],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    response = httpx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        params={"key": settings.gemini_api_key},
        json=body,
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
    raw = "\n".join(part.get("text", "") for part in parts)
    result = parse_json_object(raw)
    required = ("match", "confidence", "composition_ok", "contains_people", "contains_text_or_logo")
    if any(key not in result for key in required):
        raise ImageError("A validação visual retornou campos incompletos.")
    return result


def select_cover(settings: Settings, title: str, timeout: float = 45.0) -> dict[str, Any]:
    """Busca por título/tema, valida visualmente e retorna bytes WebP e proveniência."""
    candidates = _search_candidates(settings, title)
    failures: list[str] = []

    for candidate in candidates:
        try:
            response = httpx.get(candidate["url"], follow_redirects=True, timeout=timeout)
            response.raise_for_status()
            source_bytes = response.content
            if not source_bytes or len(source_bytes) > 12_000_000:
                raise ImageError("Arquivo de imagem vazio ou acima de 12 MB.")

            with Image.open(io.BytesIO(source_bytes)) as original:
                image = ImageOps.exif_transpose(original).convert("RGB")
                width, height = image.size
                if width < 1280 or height < 720 or width < height:
                    raise ImageError(f"Imagem pequena ou não paisagem: {width}x{height}.")
                output = io.BytesIO()
                image.save(output, format="WEBP", quality=84, method=6)
                webp = output.getvalue()

            with Image.open(io.BytesIO(webp)) as checked:
                if checked.format != "WEBP" or checked.width < 1280 or checked.width < checked.height:
                    raise ImageError("A conversão WebP não passou na validação de dimensões.")

            visual = _verify_visual(settings, webp, title, timeout)
            if (
                visual.get("match") is not True
                or not isinstance(visual.get("confidence"), (int, float))
                or float(visual["confidence"]) < 0.8
                or visual.get("composition_ok") is not True
                or visual.get("contains_people") is not False
                or visual.get("contains_text_or_logo") is not False
            ):
                raise ImageError("A imagem não correspondeu aos critérios visuais.")

            sha256 = hashlib.sha256(webp).hexdigest()
            attribution = f"Imagem de {candidate['author']} via {candidate['provider']}."
            return {
                "source_url": candidate["url"],
                "source_page_url": candidate["page"],
                "provider": candidate["provider"],
                "author": candidate["author"],
                "license": candidate["license"],
                "license_url": candidate["license_url"],
                "attribution_text": attribution,
                "alt": f"{title} — fotografia ilustrativa relacionada ao tema.",
                "webp_bytes": webp,
                "webp_base64": base64.b64encode(webp).decode("ascii"),
                "verified_file": {
                    "width": image.width, "height": image.height,
                    "mime": "image/webp", "sha256": sha256,
                },
                "visual_validation": {
                    "match": True,
                    "confidence": float(visual["confidence"]),
                    "composition_ok": True,
                    "contains_people": False,
                    "contains_text_or_logo": False,
                    "reason": str(visual.get("reason", ""))[:500],
                },
            }
        except Exception as exc:
            failures.append(f"{candidate['provider']}:{type(exc).__name__}")
            logger.info("Capa rejeitada (%s): %s", candidate["provider"], type(exc).__name__)

    raise ImageError("Nenhuma capa passou pela validação: " + ", ".join(failures))
