import base64
import io

import pytest
from PIL import Image

from agente_receitas.services.image_providers.storage import (
    DownloadRecusado,
    preparar_imagem_webp_base64,
)
from agente_receitas.scripts.reparar_capas import _id_pixabay, _id_pexels


def _image_bytes(width=1280, height=720, image_format="JPEG"):
    image = Image.new("RGB", (width, height), color=(150, 90, 60))
    buffer = io.BytesIO()
    image.save(buffer, format=image_format)
    return buffer.getvalue()


def test_prepara_webp_base64_com_dimensoes_hash_e_limite():
    encoded, meta = preparar_imagem_webp_base64(_image_bytes())

    content = base64.b64decode(encoded, validate=True)
    assert content.startswith(b"RIFF")
    assert content[8:12] == b"WEBP"
    assert meta["mime"] == "image/webp"
    assert meta["width"] == 1280
    assert meta["height"] == 720
    assert meta["bytes"] == len(content)
    assert len(meta["sha256"]) == 64
    assert meta["bytes"] <= 1_800_000


def test_rejeita_imagem_vertical():
    with pytest.raises(DownloadRecusado):
        preparar_imagem_webp_base64(_image_bytes(720, 1280))


def test_rejeita_bytes_que_nao_sao_imagem():
    with pytest.raises(DownloadRecusado):
        preparar_imagem_webp_base64(b"nao-e-uma-imagem-valida")


def test_extrai_id_pixabay_da_pagina_original():
    assert _id_pixabay("https://pixabay.com/pt/photos/bolo-bagas-sobremesa-doce-8233676/") == "8233676"
    assert _id_pixabay("https://example.com/bolo-8233676/") is None


def test_extrai_id_pexels_da_pagina_original():
    assert _id_pexels("https://www.pexels.com/photo/person-checking-temperature-6035326/") == "6035326"
    assert _id_pexels("http://www.pexels.com/photo/person-6035326/") is None
