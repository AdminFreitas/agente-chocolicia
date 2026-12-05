import unittest

from services.image_providers.query_builder import (
    build_recipe_image_queries,
    build_tip_image_queries,
)


class ImageQueryBuilderTests(unittest.TestCase):
    def test_torta_holandesa_prioriza_prato_especifico(self):
        queries = build_recipe_image_queries(
            "Torta Holandesa Tradicional com Creme Suave e Ganache",
            category="Tortas",
            subcategory="tortas",
            ingredients=["biscoito", "creme de leite", "chocolate", "manteiga"],
        )
        self.assertEqual(
            queries[0],
            ("Dutch cream pie chocolate ganache chocolate cookie crust dessert", "en"),
        )
        self.assertNotEqual(queries[0][0], "tortas")

    def test_receita_inclui_ingredientes_depois_da_busca_especifica(self):
        queries = build_recipe_image_queries(
            "Torta Holandesa Tradicional",
            ingredients=["biscoito", "creme", "ganache"],
        )
        self.assertEqual(queries[1], ("biscoito creme ganache", "en"))

    def test_dica_de_bicos_prioriza_ferramenta_e_contexto(self):
        queries = build_tip_image_queries(
            "Como escolher bicos de confeitar para decorar bolos",
            "A dica compara formatos de bicos e mostra o uso de manga de confeitar.",
        )
        self.assertEqual(
            queries[0],
            "pastry piping tips decorating buttercream cake close up",
        )
        self.assertIn("pastry piping bag decorating cake frosting", queries)

    def test_dica_de_organizacao_nao_cai_em_busca_generica_de_confeitaria(self):
        queries = build_tip_image_queries(
            "Como organizar a bancada antes da produção",
            "Separe ingredientes, utensílios e recipientes em uma bancada de trabalho.",
        )
        self.assertEqual(
            queries[0],
            "organized pastry kitchen workbench ingredients utensils mise en place",
        )
        self.assertNotEqual(queries[0], "pastry kitchen")


if __name__ == "__main__":
    unittest.main()
