"""Busca, download seguro, conversão WebP e validação visual de capas.

A consulta de dicas usa exclusivamente o título. Provedores: Pixabay e Pexels.
A capa só segue adiante com licença, autoria, hash e aprovação visual.
"""
from __future__ import annotations

import base64
import hashlib
import io
import ipaddress
import json
import re
import os
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from PIL import Image, ImageOps

from .llm import _to_json_object

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_WEBP_BYTES = 1_800_000
MAX_REDIRECTS = 3


class ImagePipelineError(RuntimeError):
    pass


TIP_IMAGE_TERMS = (
    ("caixas presenteaveis", "confectionery gift boxes handmade sweets packaging"),
    ("caixas presenteáveis", "confectionery gift boxes handmade sweets packaging"),
    ("bicos de confeitar", "pastry piping tips cake decorating"),
    ("bancada", "organized pastry kitchen workbench baking utensils"),
    ("fluxo de caixa", "small bakery cash flow bookkeeping ledger"),
    ("precificar", "bakery product pricing ingredients calculator notebook"),
    ("estoque", "bakery ingredients inventory organized pantry"),
    ("fotografar doces", "confectionery dessert food photography natural light"),
    ("vitrine", "bakery pastry display case cakes desserts"),
    ("batedeira", "stand mixer pastry baking equipment"),
    ("embalagem", "confectionery sweets gift packaging boxes"),
    ("natal", "Christmas confectionery gift boxes handmade sweets display"),
    ("higienizacao", "clean pastry utensils kitchen workbench"),
    ("higienização", "clean pastry utensils kitchen workbench"),
    ("mise en place", "pastry chef organized ingredients mise en place"),
)
RECIPE_IMAGE_TERMS = (
    ("torta de nozes", "walnut tart pie dulce de leche dessert"),
    ("bolo de chocolate", "chocolate cake slice chocolate frosting"),
    ("bolo de cenoura", "Brazilian carrot cake chocolate ganache"),
    ("torta de limao", "Brazilian lemon tart meringue dessert"),
    ("torta de limão", "Brazilian lemon tart meringue dessert"),
    ("brigadeiro", "Brazilian chocolate brigadeiro truffles sprinkles"),
    ("mousse de maracuja", "Brazilian passion fruit mousse dessert"),
    ("mousse de maracujá", "Brazilian passion fruit mousse dessert"),
    ("pudim", "Brazilian caramel flan pudding dessert"),
)


def _title_queries(title: str, terms: tuple[tuple[str, str], ...]) -> list[str]:
    # Somente o título pode orientar a imagem; traduções são sinônimos editoriais do próprio título.
    normalized = " ".join(title.lower().split())
    mapped = [query for phrase, query in terms if phrase in normalized]
    ordered = list(dict.fromkeys(mapped + ([title.strip()] if title.strip() else [])))
    return ordered


def tip_queries(title: str) -> list[str]:
    return _title_queries(title, TIP_IMAGE_TERMS)


def recipe_queries(title: str) -> list[str]:
    return _title_queries(title, RECIPE_IMAGE_TERMS)


def _public_https(url: str, allowed_hosts: tuple[str, ...]) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.username or parsed.password:
        raise ImagePipelineError("URL de imagem não é HTTPS pública.")
    if not any(host == item or host.endswith("." + item) for item in allowed_hosts):
        raise ImagePipelineError("Host fora da lista permitida para o provedor.")
    try:
        for result in socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM):
            if not ipaddress.ip_address(result[4][0]).is_global:
                raise ImagePipelineError("Host resolve para endereço IP não público.")
    except socket.gaierror as exc:
        raise ImagePipelineError("Não foi possível resolver o host da imagem.") from exc


def _download(url: str, allowed_hosts: tuple[str, ...]) -> bytes:
    headers = {"User-Agent": "ChocoliciaAgent/1.0 (+https://www.chocolicia.site)",
               "Accept": "image/avif,image/webp,image/jpeg,image/png"}
    current = url
    with httpx.Client(timeout=httpx.Timeout(15, connect=8), headers=headers, follow_redirects=False) as client:
        for _ in range(MAX_REDIRECTS + 1):
            _public_https(current, allowed_hosts)
            with client.stream("GET", current) as response:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise ImagePipelineError("Redirecionamento sem destino.")
                    current = urljoin(current, location)
                    continue
                if response.status_code != 200:
                    raise ImagePipelineError(f"Download da imagem retornou HTTP {response.status_code}.")
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                    raise ImagePipelineError("Imagem excede 10 MB.")
                chunks = bytearray()
                for chunk in response.iter_bytes(65536):
                    chunks.extend(chunk)
                    if len(chunks) > MAX_IMAGE_BYTES:
                        raise ImagePipelineError("Imagem excede 10 MB.")
                return bytes(chunks)
    raise ImagePipelineError("Redirecionamentos demais ao baixar imagem.")


def _to_webp(raw: bytes) -> tuple[bytes, dict[str, Any]]:
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise ImagePipelineError("Formato original não permitido.")
            if source.width * source.height > 40_000_000:
                raise ImagePipelineError("Imagem excede limite de pixels.")
            image = ImageOps.exif_transpose(source)
            if image.width < 1280 or image.width < image.height:
                raise ImagePipelineError("Imagem precisa ser horizontal e ter ao menos 1280 px.")
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (255, 255, 255))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            output = io.BytesIO()
            for quality in (84, 78, 72, 66, 60):
                output.seek(0); output.truncate(0)
                image.save(output, format="WEBP", quality=quality, method=6)
                if output.tell() <= MAX_WEBP_BYTES:
                    break
            data = output.getvalue()
            if len(data) > MAX_WEBP_BYTES:
                raise ImagePipelineError("WebP excedeu o limite de 1,8 MB.")
            with Image.open(io.BytesIO(data)) as check:
                if check.format != "WEBP" or check.size != image.size:
                    raise ImagePipelineError("Verificação final do WebP falhou.")
            return data, {"width": image.width, "height": image.height, "mime": "image/webp",
                          "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    except ImagePipelineError:
        raise
    except Exception as exc:
        raise ImagePipelineError(f"Imagem inválida ({type(exc).__name__}).") from exc


def _search_pixabay(query: str) -> list[dict[str, Any]]:
    key = os.getenv("PIXABAY_API_KEY", "").strip()
    if not key:
        return []
    response = httpx.get("https://pixabay.com/api/", params={
        "key": key, "q": query, "image_type": "photo", "orientation": "horizontal",
        "safesearch": "true", "min_width": 1280, "per_page": 8,
    }, timeout=20)
    response.raise_for_status()
    results=[]
    for item in response.json().get("hits", []):
        results.append({"provider":"pixabay", "image_url":item.get("largeImageURL"),
            "page_url":item.get("pageURL"), "author":item.get("user"),
            "license":"Pixabay Content License", "license_url":"https://pixabay.com/service/license-summary/",
            "attribution":f"Imagem de {item.get('user')} via Pixabay", "width":item.get("imageWidth",0),
            "height":item.get("imageHeight",0), "title":item.get("tags","")})
    return results


def _search_pexels(query: str) -> list[dict[str, Any]]:
    key = os.getenv("PEXELS_API_KEY", "").strip()
    if not key:
        return []
    response = httpx.get("https://api.pexels.com/v1/search", headers={"Authorization":key},
        params={"query":query,"orientation":"landscape","size":"large","per_page":8}, timeout=20)
    response.raise_for_status()
    results=[]
    for item in response.json().get("photos", []):
        src=item.get("src",{})
        results.append({"provider":"pexels", "image_url":src.get("large2x") or src.get("original"),
            "page_url":item.get("url"), "author":item.get("photographer"),
            "license":"Pexels License", "license_url":"https://www.pexels.com/license/",
            "attribution":f"Foto por {item.get('photographer')} no Pexels",
            "width":item.get("width",0),"height":item.get("height",0),"title":item.get("alt") or query})
    return results


def _vision(raw: bytes, mime: str, title: str) -> dict[str, Any]:
    prompt = (
      "Analise os pixels desta fotografia como capa editorial. Responda somente JSON com "
      "match boolean, confidence number, description string, contains_people boolean, "
      "contains_text_or_logo boolean e composition_ok boolean. O tema principal solicitado é: "
      + title + ". A imagem precisa mostrar claramente esse tema, não apenas algo genericamente "
      "relacionado a comida/confeitaria. Reprove banheiros e interiores sem relação. Pessoas, rostos ou corpos "
      "não podem dominar a composição nem competir com o objeto principal. Mãos e braços parcialmente visíveis "
      "são permitidos quando demonstram o uso de utensílio ou produto. Reprove marcas d'água, texto e logotipos. "
      "Não deduza pelo nome ou URL da imagem. Na dúvida, match=false e confidence abaixo de 0.8."
    )
    encoded=base64.b64encode(raw).decode("ascii")
    errors=[]
    gemini=os.getenv("GEMINI_API_KEY","").strip()
    if gemini:
        try:
            from google import genai
            from google.genai import types
            client=genai.Client(api_key=gemini, http_options=types.HttpOptions(timeout=45000))
            try:
                result=client.models.generate_content(model=os.getenv("GEMINI_MODEL","gemini-3.8-flash"),
                    contents=[prompt,types.Part.from_bytes(data=raw,mime_type=mime)],
                    config=types.GenerateContentConfig(response_mime_type="application/json",temperature=0))
                data=_to_json_object(result.text or "")
                data["provider"]="gemini"
                return data
            finally:
                client.close()
        except Exception as exc:
            reason=re.sub(r"https?://\S+","[url]",str(exc))[:160]
            errors.append("gemini:"+type(exc).__name__+":"+reason)
    for provider, key_name, url, model in [
        ("groq","GROQ_API_KEY","https://api.groq.com/openai/v1/chat/completions",os.getenv("GROQ_VISION_MODEL","qwen/qwen3.8-27b")),
        ("openrouter","OPENROUTER_API_KEY","https://openrouter.ai/api/v1/chat/completions",os.getenv("OPENROUTER_VISION_MODEL","qwen/qwen3.8-27b"))]:
        key=os.getenv(key_name,"").strip()
        if not key: continue
        try:
            headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"}
            if provider=="openrouter": headers.update({"HTTP-Referer":"https://www.chocolicia.site","X-Title":"Chocolicia Cover Validation"})
            response=httpx.post(url,headers=headers,json={"model":model,"messages":[{"role":"user","content":[
                {"type":"text","text":prompt},{"type":"image_url","image_url":{"url":f"data:{mime};base64,{encoded}"}}]}],
                "temperature":0,"response_format":{"type":"json_object"}},timeout=60)
            response.raise_for_status()
            data=_to_json_object(response.json()["choices"][0]["message"]["content"])
            data["provider"]=provider
            return data
        except Exception as exc:
            reason=re.sub(r"https?://\S+","[url]",str(exc))[:160]
            errors.append(provider+":"+type(exc).__name__+":"+reason)
    raise ImagePipelineError("Nenhum provedor de visão conseguiu validar a capa: "+", ".join(errors))


def find_cover(title: str, kind: str) -> tuple[str, str, str, dict[str, Any], str]:
    queries = tip_queries(title) if kind == "dica" else recipe_queries(title)
    providers = [("pixabay", _search_pixabay), ("pexels", _search_pexels)]
    failures: list[str] = []
    visual_checks = 0

    for query in queries:
        for provider_name, search in providers:
            try:
                candidates = search(query)
            except Exception as exc:
                reason = re.sub(r"https?://\S+", "[url]", str(exc))[:160]
                failures.append(f"{provider_name}:search:{type(exc).__name__}:{reason}")
                continue

            if not candidates:
                failures.append(f"{provider_name}:sem_resultados:{query[:70]}")
                continue

            for candidate in candidates:
                if visual_checks >= 8:
                    break
                width = int(candidate.get("width") or 0)
                height = int(candidate.get("height") or 0)
                if width < 1280 or height <= 0 or width < height:
                    failures.append(f"{provider_name}:dimensoes_insuficientes:{width}x{height}")
                    continue

                image_url = candidate.get("image_url") or ""
                hosts = ("images.pexels.com",) if provider_name == "pexels" else ("pixabay.com", "cdn.pixabay.com")
                page_hosts = ("pexels.com",) if provider_name == "pexels" else ("pixabay.com",)
                try:
                    _public_https(image_url, hosts)
                    _public_https(candidate.get("page_url", ""), page_hosts)
                    raw = _download(image_url, hosts)
                    webp, verified = _to_webp(raw)
                    visual_checks += 1
                    vision = _vision(webp, "image/webp", title)

                    accepted = (
                        vision.get("match") is True
                        and float(vision.get("confidence", 0)) >= 0.8
                        and vision.get("composition_ok") is True
                        and vision.get("contains_people") is False
                        and vision.get("contains_text_or_logo") is False
                    )
                    if not accepted:
                        failures.append(
                            f"{provider_name}:reprovada_visualmente:"
                            f"match={vision.get('match')},confidence={vision.get('confidence')},"
                            f"composition={vision.get('composition_ok')},"
                            f"people={vision.get('contains_people')},"
                            f"text_logo={vision.get('contains_text_or_logo')}"
                        )
                        continue

                    cover = {
                        **candidate,
                        "sourceImageUrl": image_url,
                        "sourcePageUrl": candidate["page_url"],
                        "visualValidation": vision,
                        "verifiedFile": verified,
                        "originalSourceImageUrl": image_url,
                    }
                    return (
                        image_url,
                        base64.b64encode(webp).decode("ascii"),
                        candidate.get("title") or title,
                        cover,
                        "image/webp",
                    )
                except Exception as exc:
                    reason = re.sub(r"https?://\S+", "[url]", str(exc))[:160]
                    failures.append(f"{provider_name}:candidato:{type(exc).__name__}:{reason}")
                    continue

            if visual_checks >= 8:
                break
        if visual_checks >= 8:
            break

    raise ImagePipelineError(
        f"Nenhuma imagem passou na validação após {visual_checks} verificações visuais. "
        + "; ".join(failures[-16:])
    )
