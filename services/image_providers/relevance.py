"""Ranqueamento determinístico de imagens por aderência textual.

A pontuação apenas ordena candidatas. Nunca aprova uma imagem: a validação
visual, licença, resolução, proveniência e deduplicação continuam obrigatórias.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable


_STOPWORDS = {
    "a", "as", "o", "os", "um", "uma", "uns", "umas", "de", "do", "da",
    "dos", "das", "em", "no", "na", "nos", "nas", "por", "para", "com",
    "sem", "sob", "sobre", "e", "ou", "que", "se", "como", "qual", "quais",
    "mais", "menos", "muito", "muita", "receita", "dica", "guia", "passo",
    "preparo", "fazer", "usar", "uso", "melhor", "facil", "facilmente",
    "delicioso", "deliciosa", "tradicional", "caseiro", "caseira",
}
_ALIASES = {
    "bolo": "cake", "bolos": "cakes", "torta": "pie tart", "tortas": "tarts pies",
    "trufa": "truffle", "trufas": "truffles", "bombom": "bonbon",
    "brigadeiro": "brigadeiro chocolate truffle", "caramelo": "caramel",
    "salgado": "salted", "salgada": "salted", "sal": "salt",
    "chocolate": "chocolate", "leite": "milk", "morango": "strawberry",
    "maracuja": "passion fruit", "limao": "lemon", "cenoura": "carrot",
    "mousse": "mousse", "ganache": "ganache", "biscoito": "cookie biscuit",
    "creme": "cream", "baunilha": "vanilla", "castanha": "nut",
    "pistache": "pistachio", "coco": "coconut", "nozes": "walnut",
    "termometro": "thermometer", "batedeira": "mixer stand",
    "mixer": "blender", "balanca": "scale", "bico": "piping nozzle",
    "confeitar": "piping decorating", "embalagem": "packaging",
    "bancada": "workbench counter", "ingredientes": "ingredients",
    "utensilios": "utensils", "limpeza": "cleaning",
}


def _normalizar(texto: str) -> str:
    return unicodedata.normalize("NFKD", str(texto or "").casefold()).encode("ascii", "ignore").decode("ascii")


def _tokens(texto: str) -> set[str]:
    encontrados: set[str] = set()
    for token in re.findall(r"[a-z0-9]+", _normalizar(texto)):
        if len(token) < 3 or token in _STOPWORDS:
            continue
        encontrados.add(token)
        alias = _ALIASES.get(token)
        if alias:
            encontrados.update(alias.split())
    return encontrados


def _texto_candidato(candidata) -> str:
    partes = [
        getattr(candidata, "title", ""),
        " ".join(getattr(candidata, "tags", []) or []),
    ]
    raw = getattr(candidata, "raw_data", {}) or {}
    if isinstance(raw, dict):
        for chave in ("alt", "description", "tags", "title", "name"):
            valor = raw.get(chave)
            if isinstance(valor, str):
                partes.append(valor)
            elif isinstance(valor, list):
                partes.extend(str(item) for item in valor if isinstance(item, str))
    return " ".join(str(parte) for parte in partes if parte)


def rank_image_candidates(candidates: Iterable, target: str, limit: int | None = None) -> list:
    """Ordena por cobertura semântica dos metadados e qualidade técnica.

    Nenhuma pontuação elimina ou aprova uma candidata. A decisão final continua
    sendo feita pelo verificador visual existente.
    """
    alvo = _tokens(target)
    if not alvo:
        resultado = list(candidates)
        return resultado[:limit] if limit else resultado

    avaliadas = []
    prioridade = {"pixabay": 0, "pexels": 1, "openverse": 2, "wikimedia": 3}
    for indice, candidata in enumerate(candidates):
        metadados = _tokens(_texto_candidato(candidata))
        intersecao = alvo & metadados
        cobertura = len(intersecao) / max(len(alvo), 1)
        largura = max(int(getattr(candidata, "width", 0) or 0), 0)
        altura = max(int(getattr(candidata, "height", 0) or 0), 0)
        proporcao = largura / altura if altura else 0
        composicao = 1 if 1.25 <= proporcao <= 2.0 else 0
        # O score só organiza a fila; não é um limiar de aprovação editorial.
        score = (cobertura * 1000) + (composicao * 8) + min(largura, 2400) / 10000
        avaliadas.append((
            -score,
            prioridade.get(getattr(candidata, "provider", ""), 9),
            indice,
            candidata,
        ))
    avaliadas.sort(key=lambda item: item[:3])
    ordenadas = [item[3] for item in avaliadas]
    return ordenadas[:limit] if limit else ordenadas
