import unittest

from services.image_providers.base import StandardImageResult
from services.image_providers.query_builder import build_recipe_image_queries, build_tip_image_queries
from services.image_providers.relevance import rank_image_candidates


def imagem(provider_id, title, tags=()):
    return StandardImageResult(
        provider="pexels",
        provider_image_id=str(provider_id),
        title=title,
        original_image_url=f"https://images.pexels.com/{provider_id}.jpg",
        original_page_url=f"https://www.pexels.com/photo/{provider_id}/",
        photographer="Fotógrafo",
        photographer_url="https://www.pexels.com/",
        license="Pexels License",
        license_url="https://www.pexels.com/license/",
        attribution_text="Foto por Fotógrafo no Pexels",
        width=1920,
        height=1280,
        tags=list(tags),
    )


class ImageRelevanceTests(unittest.TestCase):
    def test_receita_especifica_prioriza_trufa_de_caramelo_salgado(self):
        queries = build_recipe_image_queries(
            "Trufa de caramelo salgado com flor de sal e recheio cremoso de chocolate ao leite",
            category="Doces",
            subcategory="Trufas e Bombons",
            ingredients=["chocolate ao leite", "caramelo", "flor de sal"],
        )
        self.assertIn("salted caramel chocolate truffles filled bonbons fleur de sel close up", queries[0][0])
        self.assertTrue(all(language == "en" for _, language in queries[:3]))

    def test_busca_de_dica_gera_consulta_em_ingles_sem_usar_corpo_secundario(self):
        queries = build_tip_image_queries(
            "Como organizar a bancada antes da produção",
            "O texto cita mixer e limpeza do banheiro apenas como exemplos.",
        )
        self.assertEqual(
            queries[0],
            "organized pastry kitchen workbench ingredients utensils mise en place",
        )
        self.assertFalse(any("bathroom" in query for query in queries))

    def test_ranking_prioriza_metadados_que_identificam_o_prato(self):
        generica = imagem(1, "Dessert on a plate", ["sweet", "food"])
        correta = imagem(2, "Salted caramel chocolate truffles", ["fleur de sel", "bonbons"])
        ordenadas = rank_image_candidates(
            [generica, correta],
            "Trufa de caramelo salgado com flor de sal e chocolate",
        )
        self.assertEqual(ordenadas[0].provider_image_id, "2")

    def test_ranking_nao_descarta_candidatas_apenas_por_metadados(self):
        desconhecida = imagem(3, "Beautiful food photography", [])
        ordenadas = rank_image_candidates([desconhecida], "mousse de maracujá")
        self.assertEqual(len(ordenadas), 1)


if __name__ == "__main__":
    unittest.main()
