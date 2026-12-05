"""Evita publicação duplicada quando há mais de um gatilho automático no mesmo dia.

Os workflows do GitHub Actions usam ``schedule`` como disparador autonomo principal.
A verificacao tambem protege contra publicacao duplicada caso outro disparo (por exemplo,
uma execucao manual ou um agendador legado) aconteca no mesmo dia. Este script grava
``pular=true`` em GITHUB_OUTPUT quando o site ja tem publicacao do tipo pedido na data de hoje (Brasilia).

Uso: python scripts/ja_publicado_hoje.py receita|dica
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
ROTAS = {"receita": "/api/recipes?limit=1", "dica": "/api/tips?limit=1"}


def publicado_hoje(corpo: dict, agora: datetime) -> bool:
    hoje = agora.astimezone(FUSO).date()
    for linha in corpo["items"]:
        item = linha.get("tip", linha)
        valor = item.get("publishedAt")
        if valor and datetime.fromisoformat(valor.replace("Z", "+00:00")).astimezone(FUSO).date() == hoje:
            return True
    return False


def consultar(url: str) -> dict:
    pedido = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "agente-chocolicia"})
    with urllib.request.urlopen(pedido, timeout=20) as resposta:
        return json.load(resposta)


def main() -> int:
    tipo = sys.argv[1]
    base = (os.getenv("SITE_BASE_URL") or "https://www.chocolicia.site").rstrip("/")
    pular = False
    verificado = False
    ultimo_erro = "falha desconhecida"
    for tentativa in range(3):
        try:
            pular = publicado_hoje(consultar(base + ROTAS[tipo]), datetime.now(FUSO))
            verificado = True
            break
        except Exception as exc:
            ultimo_erro = type(exc).__name__
            print(f"::warning::Consulta do histórico falhou ({ultimo_erro}); tentativa {tentativa + 1}/3.")
            if tentativa < 2:
                time.sleep(10)
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as saida:
            saida.write(f"pular={'true' if pular or not verificado else 'false'}\\n")
            saida.write(f"verificacao={'ok' if verificado else 'erro'}\\n")
    if not verificado:
        print(f"::error::Não foi possível confirmar o histórico de Production ({ultimo_erro}); publicação bloqueada.")
        return 1
    print(f"{tipo}: " + ("já publicada hoje; execução será ignorada." if pular else "histórico confirmado; nenhuma publicação hoje."))
    return 0


if __name__ == "__main__":
    sys.exit(main())
