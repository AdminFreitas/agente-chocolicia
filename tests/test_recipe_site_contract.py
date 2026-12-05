"""Contrato de receita: validação local e JSON enviado devem refletir shared/recipes.ts."""

import httpx

from agente_receitas.integration.cliente_site import ClienteSite, ErroSite
from agente_receitas.integration.contratos import ReceitaV1
from integration.content import build_payload


COVER = {
    "mode": "stock",
    "provider": "pexels",
    "sourceImageUrl": "https://images.example.com/bolo.jpg",
    "sourcePageUrl": "https://www.pexels.com/photo/bolo",
    "author": "Fotógrafa de teste",
    "authorUrl": "https://www.pexels.com/@fotografa-teste/",
    "license": "Pexels License",
    "licenseUrl": "https://www.pexels.com/license/",
    "attributionText": "Foto: Fotógrafa de teste",
    "verifiedFile": {"width": 1600, "height": 1200, "mime": "image/webp", "sha256": "a" * 64},
    "visualValidation": {
        "match": True, "confidence": 0.96, "composition_ok": True,
        "contains_people": False, "contains_text_or_logo": False, "provider": "gemini",
    },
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


def test_chave_de_receita_permanece_igual_ao_trocar_tema_na_mesma_execucao():
    primeira = build_payload(
        "receita", GENERATED, topic="Bolos de chocolate", cover=COVER,
        model="gemini:flash", phase=1, publish=False,
        subcategoria="bolos-de-chocolate", run_id="github-run-123",
    )[0]
    segunda = build_payload(
        "receita", GENERATED, topic="Sobremesas", cover=COVER,
        model="gemini:flash", phase=1, publish=False,
        subcategoria="bolos-de-chocolate", run_id="github-run-123",
    )[0]
    assert primeira["agentIdempotencyKey"] == segunda["agentIdempotencyKey"]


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


def _published_tip_client(api_status: int, idempotent: bool = False):
    body = {
        "tip": {
            "id": 101,
            "slug": "como-organizar-a-bancada",
            "status": "published",
        },
        "idempotent": idempotent,
    }

    def responder(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/tips"
        assert request.headers["Authorization"] == "Bearer integration-token"
        return httpx.Response(api_status, json=body, request=request)

    http = httpx.Client(transport=httpx.MockTransport(responder))
    return ClienteSite(
        "https://preview.example.com",
        token_draft="integration-token",
        fase=1,
        cliente=http,
    ), http


def test_cliente_de_dicas_confirma_http_201_na_criacao():
    client, http = _published_tip_client(201)
    try:
        result = client.criar_dica(
            {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
            run_id="tip-execution-12345678",
        )
        assert result.situacao == "criado"
        assert result.http_status == 201
    finally:
        http.close()


def test_cliente_de_dicas_aceita_http_200_somente_em_replay_idempotente():
    client, http = _published_tip_client(200, idempotent=True)
    try:
        result = client.criar_dica(
            {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
            run_id="tip-execution-12345678",
        )
        assert result.situacao == "repetido"
        assert result.http_status == 200
    finally:
        http.close()


def test_cliente_de_dicas_rejeita_http_200_sem_confirmacao_idempotente():
    client, http = _published_tip_client(200, idempotent=False)
    try:
        try:
            client.criar_dica(
                {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
                run_id="tip-execution-12345678",
            )
        except ErroSite as exc:
            assert exc.http_status == 200
            assert "esperado 201" in str(exc)
        else:
            raise AssertionError("HTTP 200 sem replay idempotente não pode ser tratado como nova publicação")
    finally:
        http.close()


def _published_tip_client(api_status: int, idempotent: bool = False):
    body = {
        "tip": {"id": 101, "slug": "como-organizar-a-bancada", "status": "published"},
        "idempotent": idempotent,
    }

    def responder(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/tips"
        assert request.headers["Authorization"] == "Bearer integration-token"
        return httpx.Response(api_status, json=body, request=request)

    http = httpx.Client(transport=httpx.MockTransport(responder))
    return ClienteSite(
        "https://preview.example.com",
        token_draft="integration-token",
        fase=1,
        cliente=http,
    ), http


def test_cliente_de_dicas_confirma_http_201_na_criacao():
    client, http = _published_tip_client(201)
    try:
        result = client.criar_dica(
            {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
            run_id="tip-execution-12345678",
        )
        assert result.situacao == "criado"
        assert result.http_status == 201
    finally:
        http.close()


def test_cliente_de_dicas_aceita_http_200_somente_em_replay_idempotente():
    client, http = _published_tip_client(200, idempotent=True)
    try:
        result = client.criar_dica(
            {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
            run_id="tip-execution-12345678",
        )
        assert result.situacao == "repetido"
        assert result.http_status == 200
    finally:
        http.close()


def test_cliente_de_dicas_rejeita_http_200_sem_confirmacao_idempotente():
    client, http = _published_tip_client(200, idempotent=False)
    try:
        try:
            client.criar_dica(
                {"status": "published", "agentIdempotencyKey": "tip-execution-12345678"},
                run_id="tip-execution-12345678",
            )
        except ErroSite as exc:
            assert exc.http_status == 200
            assert "esperado 201" in str(exc)
        else:
            raise AssertionError("HTTP 200 sem replay idempotente não pode ser tratado como nova publicação")
    finally:
        http.close()


def _published_recipe_client(api_status: int, replay: bool = False):
    request_payload = build_payload(
        "receita", GENERATED, topic="Bolos de chocolate", cover=COVER,
        model="gemini:flash", phase=1, publish=True,
        subcategoria="bolos-de-chocolate", run_id="github-run-published",
    )[0]
    response_body = {
        "id": 701,
        "slug": request_payload["slug"],
        "status": "published",
    }

    def responder(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/recipes"
        assert request.headers["Authorization"] == "Bearer publish-token"
        headers = {"Idempotent-Replay": "true"} if replay else {}
        return httpx.Response(api_status, json=response_body, headers=headers, request=request)

    http = httpx.Client(transport=httpx.MockTransport(responder))
    client = ClienteSite(
        "https://preview.example.com",
        token_publish="publish-token",
        fase=1,
        cliente=http,
    )
    return client, http, request_payload


def test_cliente_de_receitas_exige_http_201_para_nova_publicacao():
    client, http, request_payload = _published_recipe_client(201)
    try:
        result = client.criar_receita(request_payload, run_id="github-run-published")
        assert result.situacao == "criado"
        assert result.http_status == 201
    finally:
        http.close()


def test_cliente_de_receitas_aceita_http_200_somente_em_replay():
    client, http, request_payload = _published_recipe_client(200, replay=True)
    try:
        result = client.criar_receita(request_payload, run_id="github-run-published")
        assert result.situacao == "repetido"
        assert result.http_status == 200
    finally:
        http.close()


def test_cliente_de_receitas_rejeita_http_200_sem_confirmacao_de_replay():
    client, http, request_payload = _published_recipe_client(200, replay=False)
    try:
        try:
            client.criar_receita(request_payload, run_id="github-run-published")
        except ErroSite as exc:
            assert exc.http_status == 200
            assert "esperado 201" in str(exc)
        else:
            raise AssertionError("HTTP 200 sem replay idempotente não confirma criação nova")
    finally:
        http.close()
