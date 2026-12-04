import pytest

from agente_receitas.scripts.reparar_capas import _pixabay_image_candidates


def test_pixabay_refresh_returns_same_id_high_resolution_candidates():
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
