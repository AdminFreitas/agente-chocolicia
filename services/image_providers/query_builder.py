"""Consultas de imagem semânticas para capas de receitas e dicas.

As consultas priorizam o objeto/prato que precisa aparecer na fotografia. Não
usa categoria genérica como primeira opção, pois isso tende a trazer imagens
decorativas sem relação com o conteúdo.
"""
from __future__ import annotations

import re
import unicodedata


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", str(texto or "").lower()).encode("ascii", "ignore").decode("ascii")


def _deduplicar(consultas: list[str]) -> list[str]:
    resultado: list[str] = []
    vistos: set[str] = set()
    for consulta in consultas:
        consulta = " ".join(str(consulta or "").split()).strip(" ,.;:-")
        chave = _normalizar(consulta)
        if consulta and chave not in vistos:
            vistos.add(chave)
            resultado.append(consulta)
    return resultado


TIP_QUERIES = (
    ("bicos de confeitar", "pastry piping tips decorating buttercream cake close up"),
    ("bico de confeitar", "pastry piping nozzle decorating frosting cake"),
    ("manga de confeitar", "pastry piping bag decorating cake frosting"),
    ("decoracao de bolos", "cake decorating with piping bag pastry"),
    ("organizar a bancada", "organized pastry kitchen workbench ingredients utensils mise en place"),
    ("organizar bancada", "organized pastry kitchen workbench ingredients utensils mise en place"),
    ("organizacao da bancada", "organized pastry kitchen workbench ingredients utensils"),
    ("mise en place", "pastry chef mise en place bowls measured baking ingredients"),
    ("higienizacao", "cleaning sanitizing stainless steel commercial pastry kitchen work surface"),
    ("higiene", "clean hygienic professional bakery kitchen workstation"),
    ("batedeira planetaria", "planetary stand mixer mixing cake batter in stainless steel bowl"),
    ("batedeira", "stand mixer baking cake batter stainless steel bowl"),
    ("mixer", "hand blender immersion blender mixing pastry cream in bowl"),
    ("balanca", "digital kitchen scale weighing baking ingredients"),
    ("precificacao", "bakery ingredient costing calculator notebook calculator ingredients"),
    ("preco de venda", "bakery product costing price calculation ingredients calculator"),
    ("margem", "bakery business costing calculator notebook"),
    ("embalagem", "pastry dessert gift packaging boxes sweets"),
    ("estoque", "bakery pantry ingredient storage labeled airtight containers"),
    ("armazenar", "pastry ingredients airtight storage containers organized pantry"),
    ("geladeira", "organized commercial bakery refrigerator pastry ingredients"),
    ("freezer", "commercial bakery freezer organized food storage"),
    ("validade", "food storage date labels containers commercial kitchen"),
    ("limpeza", "cleaning bakery equipment stainless steel kitchen utensils"),
    ("conservacao", "bakery equipment maintenance cleaning stand mixer"),
    ("batedor globo", "stand mixer wire whisk attachment baking equipment close up"),
    ("batedor raquete", "stand mixer flat beater paddle attachment mixing bowl"),
    ("batedor gancho", "stand mixer dough hook attachment stainless steel bowl"),
    ("gancho na batedeira", "stand mixer dough hook attachment stainless steel bowl"),
    ("pá ou gancho", "stand mixer flat beater paddle attachment mixing bowl"),
    ("utensilios", "pastry baking utensils organized on professional kitchen workbench"),
    ("acabamento uniforme", "smooth cake frosting finish offset spatula cake turntable"),
    ("confeitos", "cake decorating applying sprinkles close up pastry"),
    ("fotografar doces", "confectionery dessert photography natural window light setup"),
    ("vitrine", "bakery pastry display case cakes desserts presentation"),
    ("transportar", "dessert delivery transport cake box secure packaging"),
    ("transporte", "dessert delivery transport cake box secure packaging"),
    ("caixa presenteavel", "handmade confectionery sweets gift box packaging"),
    ("mao de obra", "bakery labor cost calculation production planning notebook"),
    ("fluxo de caixa", "small bakery cash flow bookkeeping ledger calculator"),
    ("desperdicio", "bakery food waste prevention measured ingredients prep containers"),
    ("quantidade de producao", "bakery batch production planning trays ingredients preparation"),
    ("cardapio sazonal", "seasonal confectionery sweets menu Christmas gift boxes"),
    ("compras", "bakery ingredient purchasing inventory checklist pantry"),
    ("natal", "Christmas confectionery gift boxes assorted handmade sweets"),
    ("mousse de maracuja", "Brazilian passion fruit mousse dessert in glass with yellow pulp and dark seeds"),
    ("mousse", "mousse dessert served in glass ramekin"),
    ("maracuja", "passion fruit dessert yellow pulp black seeds"),
    # Consultas orientadas ao processo e aos equipamentos reais de derretimento.
    # A alternativa "bowl/bain marie" mantém relação visual com a pauta quando
    # o banco não indexa fotografias da máquina profissional específica.
    ("derretedeira", "commercial chocolate melter with melted chocolate in stainless steel basin"),
    ("derretedeira", "electric chocolate melting pot stainless steel bowl"),
    ("derretedeira", "chocolate tempering machine liquid chocolate bowl"),
    ("derretedeira", "melting chocolate in stainless steel bowl bain marie pastry kitchen"),
    ("derretedeira", "professional chocolate melting equipment liquid couverture"),
    ("termometro", "digital probe kitchen thermometer"),
    ("termometro", "thermometer probe inserted into melted chocolate"),
    ("termometro", "digital probe food thermometer measuring chocolate in bowl"),
)


RECIPE_QUERIES = (
    ("torta holandesa", "Dutch cream pie chocolate ganache chocolate cookie crust dessert"),
    ("mousse de maracuja", "Brazilian passion fruit mousse dessert glass yellow pulp"),
    ("bolo de cenoura", "Brazilian carrot cake chocolate ganache topping"),
    ("bolo de chocolate", "moist chocolate cake slice chocolate frosting"),
    ("torta de limao", "Brazilian lemon tart meringue filling"),
    ("brigadeiro", "Brazilian chocolate brigadeiro truffles cocoa sprinkles"),
    ("trufa", "chocolate truffle bonbon cocoa powder"),
    ("brownie", "fudgy chocolate brownie squares"),
    ("pudim", "Brazilian caramel flan pudding dessert"),
    ("cupcake", "decorated cupcake buttercream frosting"),
)


def build_tip_image_queries(title: str, context: str = "") -> list[str]:
    """Gera consultas exclusivamente a partir do título editorial.

    O corpo completo pode mencionar exemplos, contraindicações ou assuntos
    secundários (por exemplo, banheiro, limpeza ou pessoas) que não devem
    determinar a fotografia de capa. Usar esse contexto como fonte de termos
    fazia a busca abandonar o tema principal e retornar imagens sem relação.
    """
    titulo = " ".join(str(title or "").split()).strip()
    texto = _normalizar(titulo)
    correspondencias = [
        (len(_normalizar(phrase)), ordem, query)
        for ordem, (phrase, query) in enumerate(TIP_QUERIES)
        if _normalizar(phrase) in texto
    ]
    correspondencias.sort(key=lambda item: (-item[0], item[1]))
    especificas = [query for _, _, query in correspondencias]
    # O título literal permanece como último fallback; o corpo nunca amplia a busca.
    return _deduplicar(especificas + ([titulo] if titulo else []))


def build_recipe_image_queries(
    title: str,
    category: str = "",
    subcategory: str = "",
    ingredients: list[str] | None = None,
) -> list[tuple[str, str]]:
    texto = _normalizar(title)
    specific = [(query, "en") for phrase, query in RECIPE_QUERIES if _normalizar(phrase) in texto]
    ingredient_terms = [str(item).strip() for item in (ingredients or []) if str(item).strip()]
    ingredient_query = " ".join(ingredient_terms[:4])
    # Busca o prato exato antes de consultas amplas de categoria.
    candidates = specific + ([(ingredient_query, "en")] if ingredient_query else [])
    candidates += [(title, "pt")]
    if subcategory:
        candidates.append((subcategory, "pt"))
    if category:
        candidates.append((category, "pt"))
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for query, lang in candidates:
        key = _normalizar(query)
        if query and key not in seen:
            seen.add(key)
            result.append((query, lang))
    return result
