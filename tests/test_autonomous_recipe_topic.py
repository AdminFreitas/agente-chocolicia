from argparse import Namespace

import rodar_conteudo


def test_pauta_automatica_escolhe_subcategoria_permitida_e_considera_publicadas(monkeypatch):
    recentes = [{"title": "Bolo de chocolate clássico", "slug": "bolo-de-chocolate-classico"}]
    monkeypatch.setattr(rodar_conteudo, "_listar_receitas_recentes", lambda _url: recentes)
    prompts = []

    def gerar(_tarefa, prompt):
        prompts.append(prompt)
        return {
            "texto": '{"tema":"Trufa de chocolate com café","subcategoria":"trufas-e-bombons"}',
            "provedor": "gemini",
            "modelo": "flash",
        }

    monkeypatch.setattr(rodar_conteudo.llm_service, "gerar_texto_com_metadados", gerar)
    args = Namespace(tema="automatico", subcategoria="")

    tema, subcategoria = rodar_conteudo._selecionar_pauta(args, "https://www.chocolicia.site")

    assert tema == "Trufa de chocolate com café"
    assert subcategoria == "trufas-e-bombons"
    assert "Bolo de chocolate clássico" in prompts[0]
    assert "bolo-de-chocolate-classico" in prompts[0]


def test_pauta_manual_com_subcategoria_valida_nao_exige_selecao_por_ia(monkeypatch):
    def unexpected(*_args, **_kwargs):
        raise AssertionError("A seleção automática não deve substituir uma escolha manual explícita.")

    monkeypatch.setattr(rodar_conteudo, "_listar_receitas_recentes", unexpected)
    monkeypatch.setattr(rodar_conteudo.llm_service, "gerar_texto_com_metadados", unexpected)
    args = Namespace(tema="Bolo de chocolate com laranja", subcategoria="bolos-de-chocolate")

    assert rodar_conteudo._selecionar_pauta(args, "https://www.chocolicia.site") == (
        "Bolo de chocolate com laranja",
        "bolos-de-chocolate",
    )


def test_pauta_automatica_tenta_novamente_se_o_tema_repetir(monkeypatch):
    monkeypatch.setattr(
        rodar_conteudo,
        "_listar_receitas_recentes",
        lambda _url: [{"title": "Bolo de chocolate", "slug": "bolo-de-chocolate"}],
    )
    prompts = []
    respostas = iter([
        {"texto": '{"tema":"Bolo de chocolate","subcategoria":"bolos-de-chocolate"}'},
        {"texto": '{"tema":"Brigadeiro de pistache","subcategoria":"brigadeiros"}'},
    ])

    def gerar(_tarefa, prompt):
        prompts.append(prompt)
        return next(respostas)

    monkeypatch.setattr(rodar_conteudo.llm_service, "gerar_texto_com_metadados", gerar)
    args = Namespace(tema="automatico", subcategoria="")

    assert rodar_conteudo._selecionar_pauta(args, "https://www.chocolicia.site") == (
        "Brigadeiro de pistache",
        "brigadeiros",
    )
    assert len(prompts) == 2
    assert "repetiu uma pauta existente" in prompts[1]


def test_falha_ao_consultar_historico_nao_bloqueia_a_escolha(monkeypatch):
    monkeypatch.setattr(
        rodar_conteudo,
        "_listar_receitas_recentes",
        lambda _url: [],
    )
    monkeypatch.setattr(
        rodar_conteudo.llm_service,
        "gerar_texto_com_metadados",
        lambda *_args: {
            "texto": '{"tema":"Pavê de chocolate e maracujá","subcategoria":"mousses"}',
        },
    )
    args = Namespace(tema="automatico", subcategoria="")

    assert rodar_conteudo._selecionar_pauta(args, "https://www.chocolicia.site") == (
        "Pavê de chocolate e maracujá",
        "mousses",
    )
