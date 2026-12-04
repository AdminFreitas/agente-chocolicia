"""
Modelos Pydantic do payload efetivamente aceito por POST /api/recipes.
A fonte canônica é shared/recipes.ts no repositório AdminFreitas/chocolicia.
O agente valida localmente o mesmo subconjunto de campos que envia ao site.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, model_validator

CONTRACT_VERSION = "1"
PASTA_CONTRATOS = Path(__file__).resolve().parent.parent / "contracts"
SLUG_RE = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
SLUG = re.compile(SLUG_RE)

RecipeCategory = Literal[
    "Bolos",
    "Brigadeiros e docinhos",
    "Tortas",
    "Sobremesas",
    "Chocolates",
    "Festas e buffet",
    "Datas especiais",
]


class _Estrito(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemIngredienteV1(_Estrito):
    name: str = Field(min_length=1, max_length=180)
    quantity: str = Field(max_length=80)
    unit: str = Field(max_length=40)
    note: Optional[str] = Field(default=None, max_length=180)


class SecaoIngredientesV1(_Estrito):
    name: str = Field(min_length=1, max_length=100)
    items: list[ItemIngredienteV1] = Field(min_length=1, max_length=80)


class PassoV1(_Estrito):
    title: Optional[str] = Field(default=None, max_length=120)
    instruction: str = Field(min_length=1, max_length=1200)


class FaqV1(_Estrito):
    question: str = Field(min_length=1, max_length=240)
    answer: str = Field(min_length=1, max_length=1200)


class ReceitaV1(_Estrito):
    # Espelha shared/recipes.ts: recipeInputSchema.
    slug: Optional[str] = Field(default=None, min_length=3, max_length=180, pattern=SLUG_RE)
    title: str = Field(min_length=5, max_length=180)
    excerpt: str = Field(min_length=20, max_length=160)
    category: RecipeCategory
    subcategorySlug: Optional[str] = Field(default=None, min_length=1, max_length=120, pattern=SLUG_RE)
    tags: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(default_factory=list, max_length=12)
    coverImageUrl: AnyHttpUrl
    coverImageDataBase64: Optional[str] = Field(default=None, min_length=100, max_length=2_500_000)
    coverImageAlt: str = Field(min_length=8, max_length=240)
    ingredients: list[SecaoIngredientesV1] = Field(min_length=1, max_length=20)
    steps: list[PassoV1] = Field(min_length=2, max_length=30)
    tips: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(default_factory=list, max_length=12)
    storageNotes: str = Field(default="", max_length=3000)
    faq: list[FaqV1] = Field(default_factory=list, max_length=12)
    prepTimeMin: int = Field(ge=1, le=1440)
    cookTimeMin: int = Field(default=0, ge=0, le=1440)
    servings: int = Field(ge=1, le=500)
    difficulty: Literal["Fácil", "Média", "Difícil"]
    status: Literal["draft", "published"] = "draft"
    aiModel: Optional[str] = Field(default=None, max_length=120)
    generationMeta: dict[str, Any] = Field(default_factory=dict)
    agentIdempotencyKey: str = Field(min_length=8, max_length=128)
    agentTopicSlug: Optional[str] = Field(default=None, min_length=1, max_length=180, pattern=SLUG_RE)
    agentRequestHash: Optional[str] = Field(default=None, min_length=16, max_length=64)

    @model_validator(mode="after")
    def _regras(self):
        if not str(self.coverImageUrl).startswith("https://"):
            raise ValueError("coverImageUrl precisa ser uma URL pública HTTPS")
        if len(set(self.tags)) != len(self.tags):
            raise ValueError("tags não pode conter valores repetidos")
        for tag in self.tags:
            if not tag or len(tag) > 40:
                raise ValueError("cada tag deve ter entre 1 e 40 caracteres")
        return self


# Compatibilidade isolada com o endpoint antigo; não é usado pelos workflows atuais.
class IngredienteLegado(_Estrito):
    name: str = Field(min_length=1, max_length=180)
    quantity: str = Field(min_length=1, max_length=80)
    unit: str = Field(min_length=1, max_length=40)


class SecaoIngredientesLegada(_Estrito):
    name: str = Field(min_length=1, max_length=100)
    items: list[IngredienteLegado] = Field(min_length=1, max_length=80)


class PassoLegado(_Estrito):
    instruction: str = Field(min_length=1, max_length=1200)


class ReceitaLegada(_Estrito):
    title: str = Field(min_length=5, max_length=180)
    excerpt: str = Field(min_length=20, max_length=160)
    category: str = Field(min_length=2, max_length=80)
    categorySlug: Optional[str] = Field(default=None, min_length=1, max_length=120, pattern=SLUG_RE)
    subcategorySlug: Optional[str] = Field(default=None, min_length=1, max_length=120, pattern=SLUG_RE)
    coverImageUrl: AnyHttpUrl
    coverImageAlt: str = Field(min_length=8, max_length=240)
    ingredients: list[SecaoIngredientesLegada] = Field(min_length=1, max_length=20)
    steps: list[PassoLegado] = Field(min_length=2, max_length=30)
    prepTimeMin: int = Field(ge=1, le=1440)
    cookTimeMin: int = Field(ge=0, le=1440)
    servings: int = Field(ge=1, le=500)
    difficulty: Literal["Fácil", "Média", "Difícil"]
    status: Literal["draft", "published"] = "draft"


_ARQUIVOS: dict[str, type[BaseModel]] = {}  # o schema canônico é shared/recipes.ts no repositório do site
_ORIGEM = "espelho do subconjunto enviado a shared/recipes.ts: recipeInputSchema"


def gerar_schemas() -> dict[str, dict]:
    saida = {}
    for nome, modelo in _ARQUIVOS.items():
        schema = modelo.model_json_schema()
        schema["x-origem"] = _ORIGEM
        schema["x-contract-version"] = CONTRACT_VERSION
        saida[nome] = schema
    return saida


def _texto(schema: dict) -> str:
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def exportar(pasta: Path = PASTA_CONTRATOS) -> list[Path]:
    pasta.mkdir(parents=True, exist_ok=True)
    escritos = []
    for nome, schema in gerar_schemas().items():
        destino = pasta / nome
        destino.write_text(_texto(schema), encoding="utf-8", newline="\n")
        escritos.append(destino)
    return escritos


def desatualizados(pasta: Path = PASTA_CONTRATOS) -> list[str]:
    return [
        nome for nome, schema in gerar_schemas().items()
        if not (pasta / nome).is_file() or (pasta / nome).read_text(encoding="utf-8") != _texto(schema)
    ]


def validar_receita(payload: dict) -> ReceitaV1:
    return ReceitaV1.model_validate(payload)


if __name__ == "__main__":
    if "--exportar" in sys.argv:
        print("\n".join(str(p) for p in exportar()))
    elif "--verificar" in sys.argv:
        ruins = desatualizados()
        print("contracts/ desatualizado: " + ", ".join(ruins) if ruins else "contracts/ em dia")
        sys.exit(1 if ruins else 0)
    else:
        print(__doc__)
