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


def test_pixabay_refresh_uses_current_high_resolution_urls_for_same_image():
    from agente_receitas.scripts.reparar_capas import _pixabay_image_candidates

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "hits": [{
                    "id": 8233676,
                    "pageURL": "https://pixabay.com/pt/photos/bolo-bagas-sobremesa-doce-8233676/",
                    "fullHDURL": "https://pixabay.com/get/fresh-fullhd_1920.jpg",
                    "imageURL": "https://cdn.pixabay.com/photo/original.jpg",
                    "largeImageURL": "https://pixabay.com/get/fresh-large_1280.jpg",
                    "webformatURL": "https://pixabay.com/get/fresh-web_640.jpg",
                    "untrustedURL": "https://untrusted.example/image.jpg",
                }]
            }

    class Client:
        def get(self, url, *, headers=None, params=None):
            assert url == "https://pixabay.com/api/"
            assert params["id"] == "8233676"
            return Response()

    assert _pixabay_image_candidates(Client(), "8233676", "test-api-key") == [
        "https://pixabay.com/get/fresh-fullhd_1920.jpg",
        "https://cdn.pixabay.com/photo/original.jpg",
        "https://pixabay.com/get/fresh-large_1280.jpg",
    ]


def test_pixabay_refresh_rejects_a_different_original_image_id():
    from agente_receitas.scripts.reparar_capas import _pixabay_image_candidates

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"hits": [{
                "id": 9999999,
                "pageURL": "https://pixabay.com/pt/photos/other-9999999/",
                "largeImageURL": "https://pixabay.com/get/other_1280.jpg",
            }]}

    class Client:
        def get(self, url, *, headers=None, params=None):
            return Response()

    with pytest.raises(ValueError, match="pixabay_original_id_not_found"):
        _pixabay_image_candidates(Client(), "8233676", "test-api-key")
