import unittest
from types import SimpleNamespace
from unittest.mock import patch

from services.image_providers.base import StandardImageResult
from services.image_providers.selector import ImageSelector


class FakeProvider:
    def __init__(self, name, candidates):
        self.name = name
        self.candidates = candidates
        self.calls = 0

    def is_available(self):
        return True

    def search(self, **kwargs):
        self.calls += 1
        return self.candidates


def candidate(provider, index):
    hosts = {
        "pixabay": ("cdn.pixabay.com", "pixabay.com"),
        "pexels": ("images.pexels.com", "pexels.com"),
        "openverse": ("images.unsplash.com", "openverse.org"),
        "wikimedia": ("upload.wikimedia.org", "commons.wikimedia.org"),
    }
    image_host, page_host = hosts[provider]
    return StandardImageResult(
        provider=provider,
        provider_image_id=f"{provider}-{index}",
        title="Imagem de teste",
        original_image_url=f"https://{image_host}/{index}.jpg",
        original_page_url=f"https://{page_host}/photo/{index}",
        photographer="Autor",
        photographer_url=None,
        license="CC0",
        license_url="https://creativecommons.org/publicdomain/zero/1.0/",
        attribution_text="Foto: Autor",
        width=1600,
        height=1000,
    )


class ImageSelectorFallbackTests(unittest.TestCase):
    def test_continua_em_outro_provedor_depois_de_oito_rejeicoes(self):
        primeiro = FakeProvider(
            "pixabay", [candidate("pixabay", index) for index in range(8)]
        )
        segundo = FakeProvider("pexels", [candidate("pexels", 1)])
        seletor = ImageSelector()
        seletor.providers = [primeiro, segundo]

        baixada = SimpleNamespace(conteudo=b"image-bytes", mime="image/jpeg", largura=1600, altura=1000)
        with patch(
            "services.image_providers.selector.baixar_imagem_em_memoria",
            return_value=baixada,
        ), patch(
            "services.image_providers.selector.preparar_imagem_webp_base64",
            return_value=("a" * 128, {
                "width": 1600, "height": 1000, "mime": "image/webp",
                "sha256": "b" * 64, "bytes": 512,
            }),
        ), patch(
            "services.image_providers.selector.verificar_correspondencia_visual",
            side_effect=[
                (False, {"reason": "imagem incompatível"})
            ] * 8 + [(True, {"description": "capa correta"})],
        ):
            resultado = seletor.buscar_e_armazenar_imagem(
                titulo="Torta Holandesa",
                categoria="Tortas",
                baixar=False,
            )

        self.assertEqual(primeiro.calls, 3)
        self.assertEqual(segundo.calls, 3)
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado["provider"], "pexels")


    def test_interrompe_quando_todos_os_verificadores_visuais_estao_indisponiveis(self):
        provedor = FakeProvider("pixabay", [candidate("pixabay", index) for index in range(3)])
        seletor = ImageSelector()
        seletor.providers = [provedor]
        baixada = SimpleNamespace(conteudo=b"image-bytes", mime="image/jpeg", largura=1600, altura=1000)
        with patch(
            "services.image_providers.selector.baixar_imagem_em_memoria",
            return_value=baixada,
        ), patch(
            "services.image_providers.selector.verificar_correspondencia_visual",
            return_value=(False, {"unavailable": True, "providers": ["gemini:429", "groq:429"]}),
        ) as verificar:
            resultado = seletor.buscar_e_armazenar_imagem(
                titulo="Torta Holandesa",
                categoria="Tortas",
                baixar=False,
            )
        self.assertIsNone(resultado)
        verificar.assert_called_once()

    def test_openverse_usa_host_dinamico_com_validacao_ssrf_ativa(self):
        provedor = FakeProvider("openverse", [candidate("openverse", 99)])
        seletor = ImageSelector()
        seletor.providers = [provedor]
        baixada = SimpleNamespace(conteudo=b"image-bytes", mime="image/jpeg", largura=1600, altura=1000)
        with patch(
            "services.image_providers.selector.baixar_imagem_em_memoria",
            return_value=baixada,
        ) as download, patch(
            "services.image_providers.selector.preparar_imagem_webp_base64",
            return_value=("a" * 128, {
                "width": 1600, "height": 1000, "mime": "image/webp",
                "sha256": "b" * 64, "bytes": 512,
            }),
        ), patch(
            "services.image_providers.selector.verificar_correspondencia_visual",
            return_value=(True, {"description": "capa correta"}),
        ):
            resultado = seletor.buscar_e_armazenar_imagem(
                titulo="Torta Holandesa",
                categoria="Tortas",
                baixar=False,
            )
        self.assertIsNotNone(resultado)
        self.assertEqual(resultado["provider"], "openverse")
        download.assert_called_once_with(
            "https://images.unsplash.com/99.jpg",
            hosts_permitidos=None,
        )

    def test_tenta_os_quatro_provedores_antes_de_atingir_o_limite_global(self):
        nomes = ("pixabay", "pexels", "openverse", "wikimedia")
        provedores = [
            FakeProvider(nome, [candidate(nome, indice) for indice in range(5)])
            for nome in nomes
        ]
        seletor = ImageSelector()
        seletor.providers = provedores

        baixada = SimpleNamespace(conteudo=b"image-bytes", mime="image/jpeg", largura=1600, altura=1000)
        with patch(
            "services.image_providers.selector.baixar_imagem_em_memoria",
            return_value=baixada,
        ), patch(
            "services.image_providers.selector.verificar_correspondencia_visual",
            return_value=(False, {"reason": "imagem incompatível"}),
        ) as verificar:
            resultado = seletor.buscar_e_armazenar_imagem(
                titulo="Torta Holandesa",
                categoria="Tortas",
                baixar=False,
            )

        self.assertIsNone(resultado)
        self.assertEqual([provider.calls for provider in provedores], [3, 3, 3, 3])
        self.assertEqual(verificar.call_count, 20)


if __name__ == "__main__":
    unittest.main()
