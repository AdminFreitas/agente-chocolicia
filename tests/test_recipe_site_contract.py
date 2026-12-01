"""Contrato de receita: validação local e JSON enviado devem refletir shared/recipes.ts."""

from agente_receitas.integration.cliente_site import ClienteSite
from agente_receitas.integration.contratos import ReceitaV1
from integration.content import build_payload


COVER = {
    "mode": "stock",
    "provider": "pexels",
    "sourceImageUrl": "https://images.example.com/bolo.jpg",
    "sourcePageUrl": "https://www.pexels.com/photo/bolo",
    "author": "Fotógrafa de teste",
    "license": "Pexels License",
    "attributionText": "Foto: Fotógrafa de teste",
}

GENERATED = {
    "title": "Bolo de chocolate fofinho",
    "excerpt": "Um bolo de chocolate macio, simples e ideal para o café da tarde.",
    "coverImageAlt": "Fatia de bolo de chocolate em um prato",
    "prepTimeMin": 20,
    "cookTimeMin": 35,
    "servings": 10,
    "difficulty": "Fácil",
    "ingredients": [{
        "name": "Massa",
        "items": [{"name": "farinha de trigo", "quantity": "2", "unit": "xícaras"}],
    }],
    "steps": [
        {"title": "Misture", "instruction": "Misture os ingredientes secos."},
        {"title": "Asse", "instruction": "Leve ao forno preaquecido até assar."},
    ],
    "tips": ["Não abra o forno antes de a massa firmar."],
    "faq": [],
    "tags": ["bolo", "chocolate"],
}


def payload():
    return build_payload(
        "receita", GENERATED, topic="Bolos de chocolate", cover=COVER,
        model="gemini:flash", phase=1, publish=False,
        subcategoria="bolos-de-chocolate", run_id="github-run-123",
    )[0]


def test_payload_contem_campos_obrigatorios_do_site():
    data = payload()
    assert data["category"] == "Bolos"
    assert data["coverImageUrl"] == COVER["sourceImageUrl"]
    assert len(data["agentIdempotencyKey"]) == 64
    assert data["status"] == "draft"
    assert data["generationMeta"]["cover"]["attributionText"] == COVER["attributionText"]
    assert "cover" not in data
    assert "intro" not in data
    assert "restTimeMin" not in data
    ReceitaV1.model_validate(data)


def test_cliente_coloca_a_chave_no_json_e_no_cabecalho_dry_run():
    data = payload()
    client = ClienteSite(
        "https://preview.example.com",
        token_draft="token-de-teste",
        fase=1,
        dry_run=True,
        contract="v1",
    )
    result = client.criar_receita(data, run_id="github-run-123")
    assert result.situacao == "dry_run"
    assert result.payload["agentIdempotencyKey"] == data["agentIdempotencyKey"]
    assert result.cabecalhos["Idempotency-Key"] == data["agentIdempotencyKey"]


def test_capa_generate_e_rejeitada_sem_endpoint_de_upload_no_site():
    generated_cover = {"mode": "generate", "imagePrompt": "bolo de chocolate"}
    try:
        build_payload(
            "receita", GENERATED, topic="Bolos de chocolate", cover=generated_cover,
            model="gemini:flash", subcategoria="bolos-de-chocolate",
            run_id="github-run-123",
        )
    except ValueError as exc:
        assert "POST /api/uploads" in str(exc)
    else:
        raise AssertionError("capa gerada não pode ser enviada sem endpoint de upload")


def test_capa_com_licenca_restritiva_e_rejeitada():
    restricted = {**COVER, "license": "CC BY-SA 4.0"}
    try:
        build_payload(
            "receita", GENERATED, topic="Bolos de chocolate", cover=restricted,
            model="gemini:flash", subcategoria="bolos-de-chocolate",
            run_id="github-run-123",
        )
    except ValueError as exc:
        assert "Licença de imagem recusada" in str(exc)
    else:
        raise AssertionError("licença CC BY-SA não pode ser aceita")
