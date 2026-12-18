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
        self.assertTrue(any("cookie biscuit cream ganache" in query and lang == "en" for query, lang in queries))

    def test_dica_de_bicos_prioriza_ferramenta_e_contexto(self):
        queries = build_tip_image_queries(
            "Como escolher bicos de confeitar para decorar bolos",
            "A dica compara formatos de bicos e mostra o uso de manga de confeitar.",
        )
        self.assertEqual(
            queries[0],
            "pastry piping tips decorating buttercream cake close up",
        )
        # A busca usa somente o título; "manga de confeitar" aparece apenas no contexto secundário.
        self.assertNotIn("pastry piping bag decorating cake frosting", queries)
        self.assertIn("Como escolher bicos de confeitar para decorar bolos", queries)

    def test_derretedeira_prioriza_equipamento_e_permite_processo_de_derretimento(self):
        queries = build_tip_image_queries(
            "Uso da derretedeira de chocolate para evitar desperdício",
        )
        self.assertEqual(
            queries[:5],
            [
                "commercial chocolate melter with melted chocolate in stainless steel basin",
                "electric chocolate melting pot stainless steel bowl",
                "chocolate tempering machine liquid chocolate bowl",
                "melting chocolate in stainless steel bowl bain marie pastry kitchen",
                "professional chocolate melting equipment liquid couverture",
            ],
        )
        self.assertNotIn("Photo Tempereuse", queries)
        self.assertNotIn("chocolate bars", queries)

    def test_contexto_secundario_nao_desvia_busca_da_capa_do_titulo(self):
        titulo = "Como calcular o preço de venda dos doces"
        consultas = build_tip_image_queries(
            titulo,
            "O texto cita mixer, limpeza do banheiro e pessoas trabalhando como exemplos secundários.",
        )
        self.assertEqual(consultas[0], "bakery product costing price calculation ingredients calculator")
        self.assertNotIn("hand blender immersion blender mixing pastry cream in bowl", consultas)
        self.assertNotIn("cleaning bakery equipment stainless steel kitchen utensils", consultas)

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

    def test_dicas_de_equipamentos_geram_consultas_do_acessorio_especifico(self):
        queries = build_tip_image_queries(
            "Quando usar batedor globo, pá ou gancho na batedeira",
            "Compare o batedor raquete, o batedor gancho e a aplicação correta de cada um.",
        )
        self.assertIn("stand mixer wire whisk attachment baking equipment close up", queries)
        self.assertIn("stand mixer flat beater paddle attachment mixing bowl", queries)
        self.assertIn("stand mixer dough hook attachment stainless steel bowl", queries)

    def test_dicas_de_gestao_geram_consultas_de_custo_e_fluxo_de_caixa(self):
        precificacao = build_tip_image_queries(
            "Como calcular mão de obra na precificação de doces",
            "Considere horas de produção, custo de trabalho e margem.",
        )
        caixa = build_tip_image_queries(
            "Como organizar o fluxo de caixa da confeitaria",
            "Registre entradas, pagamentos e compras de ingredientes.",
        )
        self.assertIn("bakery labor cost calculation production planning notebook", precificacao)
        self.assertIn("small bakery cash flow bookkeeping ledger calculator", caixa)

    def test_dicas_de_apresentacao_geram_consultas_de_fotografia_e_transporte(self):
        fotografia = build_tip_image_queries(
            "Como fotografar doces usando luz natural",
            "Monte uma cena simples para registrar a apresentação dos produtos.",
        )
        transporte = build_tip_image_queries(
            "Como transportar sobremesas sem danificar a decoração",
            "Escolha embalagem firme para o trajeto.",
        )
        self.assertIn("confectionery dessert photography natural window light setup", fotografia)
        self.assertIn("dessert delivery transport cake box secure packaging", transporte)


if __name__ == "__main__":
    unittest.main()
