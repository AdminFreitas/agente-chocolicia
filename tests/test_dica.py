"""Testes do fluxo de dicas pelo endpoint dedicado do site."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import gerar_dica
from scripts import repair_published_covers  # noqa: F401
from agente_receitas.services.image_providers.base import StandardImageResult

CORPO = """## Por que observar o ponto

O brigadeiro muda de consistência durante o cozimento. A massa precisa ser mexida por inteiro, inclusive nas laterais e no fundo da panela, para aquecer de maneira uniforme. O sinal mais confiável é a combinação entre textura, brilho e comportamento da massa ao passar a espátula. Não dependa apenas de um tempo fixo, porque a panela, a chama e a quantidade preparada alteram o resultado.

## Como conduzir o preparo

1. Separe os ingredientes e escolha uma panela de fundo grosso, que distribui melhor o calor.
2. Misture os ingredientes antes de levar ao fogo, até não restarem partes secas ou concentradas.
3. Cozinhe em fogo baixo a médio, mexendo continuamente e raspando o fundo e as laterais.
4. Observe a massa: ela deve engrossar de forma gradual e cair da espátula em uma faixa contínua.
5. Desligue o fogo quando atingir o ponto adequado para a finalidade. O ponto de enrolar é mais firme do que o usado para recheios.

## Erros que prejudicam a textura

- Fogo muito alto pode queimar o fundo antes de a mistura engrossar por igual.
- Parar de mexer favorece pontos de superaquecimento e grumos.
- Cozinhar além do necessário deixa a massa firme depois de fria; para recheio, interrompa antes.
- Colocar a massa quente em recipiente fundo retarda o resfriamento. Espalhe em camada uniforme e proteja a superfície.

## Como confirmar o resultado

Para enrolar, espere a massa esfriar completamente e verifique se ela mantém o formato ao ser modelada com as mãos untadas. Para rechear, a textura deve continuar cremosa e espalhável depois do resfriamento. Ajuste o ponto à aplicação e registre o resultado para repetir o processo com a mesma panela e quantidade.

A prática melhora quando você observa a massa em vez de confiar apenas no relógio. Anote a quantidade, o tipo de panela e o ponto final que funcionou para a sua receita.
"""
TEXTO = """TITULO: Como acertar o ponto do brigadeiro
RESUMO: Aprenda a reconhecer o ponto do brigadeiro, controlar o fogo e evitar uma massa mole ou açucarada para conseguir doces com textura uniforme.
TEMPO_LEITURA: 4 min
===CORPO===
""" + CORPO
META = {"texto": TEXTO, "provedor": "gemini", "modelo": "gemini-3.8-flash", "familia": "google-gemini", "tempo_ms": 0}
COVER = {
    "mode": "stock",
    "provider": "pexels",
    "sourceImageUrl": "https://images.pexels.com/photos/123/pexels-test.jpeg",
    "sourcePageUrl": "https://www.pexels.com/photo/pexels-test/",
    "author": "Autora de teste",
    "license": "Pexels License",
    "licenseUrl": "https://www.pexels.com/license/",
    "authorUrl": "https://www.pexels.com/@autora-teste/",
    "attributionText": "Foto: Autora de teste",
}


class DicaFlowTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "CHOCOLICIA_COVER_JSON": json.dumps(COVER),
            "AGENT_PHASE": "1",
            "SITE_BASE_URL_PREVIEW": "https://preview.example.com",
            "SITE_TOKEN_DRAFT_PREVIEW": "integration-token",
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.history = patch.object(gerar_dica, "_listar_dicas_recentes", return_value=[])
        self.history.start()
        self.addCleanup(self.history.stop)
        self.research = patch.object(
            gerar_dica,
            "pesquisar_pauta",
            return_value={
                "status": "aprovada",
                "sources": [{"title": "Fonte de teste", "url": "https://example.org/fonte", "domain": "example.org"}],
                "consulted_at": "2026-12-05T00:00:00+00:00",
                "context": "Fatos editoriais de teste, sem alegações técnicas.",
            },
        )
        self.research.start()
        self.addCleanup(self.research.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = patch.object(gerar_dica, "OUTPUT_DIR", Path(self.tmp.name))
        self.output.start()
        self.addCleanup(self.output.stop)
        def responder(tarefa, prompt, *args, **kwargs):
            return META

        self.llm = patch.object(
            gerar_dica.llm_service,
            "gerar_texto_com_metadados",
            side_effect=responder,
        )
        self.llm_mock = self.llm.start()
        self.addCleanup(self.llm.stop)
        self.cover_validation = patch.object(
            gerar_dica,
            "_validar_arquivo_capa",
            return_value=(
                SimpleNamespace(
                    largura=1600, altura=1200, mime="image/jpeg",
                    sha256="a" * 64, conteudo=b"imagem-de-teste",
                ),
                {"width": 1600, "height": 1200, "mime": "image/jpeg", "sha256": "a" * 64},
            ),
        )
        self.cover_validation.start()
        self.addCleanup(self.cover_validation.stop)
        self.cover_download = patch.object(
            gerar_dica,
            "baixar_imagem_em_memoria",
            return_value=SimpleNamespace(
                largura=1600, altura=1200, mime="image/jpeg",
                sha256="a" * 64, conteudo=b"imagem-de-teste",
            ),
        )
        self.cover_download.start()
        self.addCleanup(self.cover_download.stop)
        self.webp = patch.object(
            gerar_dica,
            "preparar_imagem_webp_base64",
            return_value=(
                "a" * 128,
                {"width": 1600, "height": 1200, "mime": "image/webp", "sha256": "b" * 64, "bytes": 512},
            ),
        )
        self.webp.start()
        self.addCleanup(self.webp.stop)
        self.cover_vision = patch.object(
            gerar_dica,
            "verificar_correspondencia_visual",
            return_value=(True, {"match": True, "confidence": 0.95, "description": "Imagem de teste"}),
        )
        self.cover_vision.start()
        self.addCleanup(self.cover_vision.stop)

    def test_dry_run_gera_payload_do_contrato_tips_sem_rede(self):
        with patch.object(gerar_dica, "ClienteSite") as cliente:
            result = gerar_dica.gerar_dica("preparo", dry_run=True)
        cliente.assert_not_called()
        payload = result["payload"]
        self.assertFalse(result["enviado"])
        self.assertEqual(payload["topicSlug"], "preparo")
        self.assertEqual(payload["tipType"], "dica")
        self.assertEqual(payload["status"], "draft")
        self.assertEqual(payload["reviewStatus"], "pending")
        self.assertEqual(payload["generationMeta"]["editorial"]["automated_validation"], "passed")
        self.assertEqual(payload["generationMeta"]["editorial"]["publication_mode"], "automatic")
        self.assertNotIn("review", payload["generationMeta"]["editorial"])
        self.assertEqual(self.llm_mock.call_count, 1)
        self.assertEqual(self.llm_mock.call_args.args[0], "criacao")
        self.assertEqual(payload["coverImageUrl"], COVER["sourceImageUrl"])
        self.assertGreaterEqual(len(payload["coverImageDataBase64"]), 100)
        self.assertGreaterEqual(len(payload["content"]), 600)
        self.assertEqual(len(payload["agentIdempotencyKey"]), 64)
        self.assertNotIn("bodyMd", payload)
        self.assertNotIn("tipTopic", payload)

    def test_envio_chama_somente_cliente_dedicado_de_dicas(self):
        resposta = SimpleNamespace(
            situacao="criado", http_status=201, id="tip-1",
            slug="como-acertar-o-ponto-do-brigadeiro", status="draft",
        )
        with patch.object(gerar_dica, "ClienteSite") as cliente_cls:
            cliente = cliente_cls.return_value
            cliente.criar_dica.return_value = resposta
            result = gerar_dica.gerar_dica("preparo", target="preview")
        args, kwargs = cliente_cls.call_args
        self.assertEqual(args[0], "https://preview.example.com")
        cliente.criar_dica.assert_called_once()
        sent = cliente.criar_dica.call_args.args[0]
        self.assertEqual(sent["topicSlug"], "preparo")
        self.assertEqual(result["site"]["id"], "tip-1")

    def test_api_de_dicas_precisa_confirmar_http_201_na_criacao(self):
        with patch.dict(os.environ, {
            "SITE_BASE_URL": "https://preview.example.com",
            "SITE_TOKEN_DRAFT": "integration-token",
            "AGENT_PHASE": "1",
        }, clear=False):
            with patch.object(gerar_dica, "ClienteSite") as cliente_cls:
                cliente_cls.return_value.criar_dica.return_value = SimpleNamespace(
                    situacao="criado", http_status=200, id="tip-replayed",
                    slug="dica-repetida", status="published",
                )
                result = gerar_dica.gerar_dica("preparo", target="preview", publish=True)
        self.assertEqual(result["site"]["http_status"], 200)

    def test_publicacao_automatica_sem_revisor_ou_segunda_chamada(self):
        with patch.object(gerar_dica, "ClienteSite") as cliente_cls:
            cliente_cls.return_value.criar_dica.return_value = SimpleNamespace(
                situacao="criado", http_status=201, id="tip-2",
                slug="como-acertar-o-ponto-do-brigadeiro", status="published",
            )
            result = gerar_dica.gerar_dica("preparo", target="preview", publish=True)
        self.assertEqual(result["payload"]["status"], "published")
        self.assertEqual(result["payload"]["reviewStatus"], "pending")
        self.assertEqual(result["payload"]["generationMeta"]["editorial"]["automated_validation"], "passed")
        self.assertEqual(result["payload"]["generationMeta"]["editorial"]["publication_mode"], "automatic")
        self.assertNotIn("review", result["payload"]["generationMeta"]["editorial"])
        self.assertEqual(self.llm_mock.call_count, 1)
        self.llm_mock.assert_called_once_with("criacao", self.llm_mock.call_args.args[1])

    def test_imagem_pixabay_e_validada_com_credito(self):
        candidata = StandardImageResult(
            provider="pixabay",
            provider_image_id="12345",
            title="Chocolate preparado em uma bancada",
            original_image_url="https://cdn.pixabay.com/photo/2026/01/01/chocolate.jpg",
            original_page_url="https://pixabay.com/photos/chocolate-test-12345/",
            photographer="Autora Teste",
            photographer_url="https://pixabay.com/users/autora-123/",
            license="Pixabay Content License",
            license_url="https://pixabay.com/service/terms/",
            attribution_text="Foto: Autora Teste via Pixabay",
            width=1920,
            height=1280,
        )
        with patch.dict(os.environ, {
            "CHOCOLICIA_COVER_JSON": "",
            "PIXABAY_API_KEY": "test",
            "PEXELS_API_KEY": "test",
        }, clear=False):
            with patch.object(gerar_dica.PixabayProvider, "is_available", return_value=True):
                with patch.object(gerar_dica.PixabayProvider, "search", return_value=[candidata]):
                    with patch.object(gerar_dica.PexelsProvider, "is_available", return_value=False):
                        with patch.object(gerar_dica, "baixar_imagem_em_memoria", return_value=SimpleNamespace(
                            largura=1920, altura=1280, mime="image/jpeg", sha256="b" * 64, conteudo=b"imagem",
                        )) as baixar:
                            with patch.object(gerar_dica, "verificar_correspondencia_visual", return_value=(
                                True, {"match": True, "confidence": 0.95, "description": "Chocolate preparado em bancada"}
                            )) as validar:
                                capa = gerar_dica._cover_image_data(
                                    "Como preparar chocolate", "preparo",
                                    contexto_visual="Dica: organizar bancada e separar ingredientes e utensílios.",
                                )
        self.assertEqual(capa["provenance"]["provider"], "pixabay")
        self.assertEqual(capa["provenance"]["author"], "Autora Teste")
        self.assertEqual(capa["provenance"]["license"], "Pixabay Content License")
        validar.assert_called_once()
        self.assertIn("organizar bancada", validar.call_args.args[2])
        baixar.assert_called_once()

    def test_pixabay_com_arquivo_invalido_faz_fallback_para_pexels(self):
        pixabay = StandardImageResult(
            provider="pixabay", provider_image_id="1", title="Chocolate",
            original_image_url="https://cdn.pixabay.com/photo/chocolate.jpg",
            original_page_url="https://pixabay.com/photos/chocolate-1/",
            photographer="Autor Pixa", photographer_url="https://pixabay.com/users/autor-1/",
            license="Pixabay Content License", license_url="https://pixabay.com/service/terms/",
            attribution_text="Foto: Autor Pixa via Pixabay", width=1920, height=1280,
        )
        pexels = StandardImageResult(
            provider="pexels", provider_image_id="2", title="Chocolate sendo temperado",
            original_image_url="https://images.pexels.com/photos/123/chocolate.jpeg",
            original_page_url="https://www.pexels.com/photo/chocolate-2/",
            photographer="Autora Pexels", photographer_url="https://www.pexels.com/@autora/",
            license="Pexels License", license_url="https://www.pexels.com/license/",
            attribution_text="Foto por Autora Pexels no Pexels", width=1920, height=1280,
        )
        with patch.dict(os.environ, {
            "CHOCOLICIA_COVER_JSON": "",
            "PIXABAY_API_KEY": "test",
            "PEXELS_API_KEY": "test",
        }, clear=False):
            with patch.object(gerar_dica.PixabayProvider, "is_available", return_value=True):
                with patch.object(gerar_dica.PixabayProvider, "search", return_value=[pixabay]):
                    with patch.object(gerar_dica.PexelsProvider, "is_available", return_value=True):
                        with patch.object(gerar_dica.PexelsProvider, "search", return_value=[pexels]):
                            with patch.object(gerar_dica, "baixar_imagem_em_memoria", side_effect=[
                                gerar_dica.DicaInvalida("imagem inválida"),
                                SimpleNamespace(largura=1920, altura=1280, mime="image/jpeg", sha256="c" * 64, conteudo=b"imagem"),
                            ]):
                                with patch.object(gerar_dica, "verificar_correspondencia_visual", return_value=(
                                    True, {"match": True, "confidence": 0.95, "description": "Chocolate sendo temperado"}
                                )):
                                    capa = gerar_dica._cover_image_data("Como preparar chocolate", "preparo")
        self.assertEqual(capa["provenance"]["provider"], "pexels")
        self.assertEqual(capa["provenance"]["author"], "Autora Pexels")

    def test_fallback_usa_openverse_apos_pixabay_e_pexels_sem_candidatas(self):
        candidata = StandardImageResult(
            provider="openverse",
            provider_image_id="openverse-123",
            title="Bancada de confeitaria organizada",
            original_image_url="https://cdn.example.org/pastry-workbench.webp",
            original_page_url="https://example.org/photos/pastry-workbench",
            photographer="Autora Exemplo",
            photographer_url="https://example.org/authors/autora",
            license="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            attribution_text="Foto de Autora Exemplo sob CC BY 4.0",
            width=1920,
            height=1280,
        )
        with patch.dict(os.environ, {"CHOCOLICIA_COVER_JSON": ""}, clear=False):
            with patch.object(gerar_dica.PixabayProvider, "is_available", return_value=False):
                with patch.object(gerar_dica.PexelsProvider, "is_available", return_value=False):
                    with patch.object(gerar_dica.OpenverseProvider, "is_available", return_value=True):
                        with patch.object(gerar_dica.OpenverseProvider, "search", return_value=[candidata]):
                            with patch.object(gerar_dica.WikimediaProvider, "is_available", return_value=False):
                                with patch.object(
                                    gerar_dica, "baixar_imagem_em_memoria",
                                    return_value=SimpleNamespace(
                                        largura=1920, altura=1280, mime="image/jpeg",
                                        sha256="c" * 64, conteudo=b"imagem-openverse",
                                    ),
                                ) as baixar:
                                    with patch.object(
                                        gerar_dica, "verificar_correspondencia_visual",
                                        return_value=(True, {"match": True, "confidence": 0.96, "description": "Bancada organizada"}),
                                    ):
                                        capa = gerar_dica._cover_image_data(
                                            "Como organizar a bancada", "preparo",
                                            contexto_visual="Organização de bancada de confeitaria e utensílios.",
                                        )
        self.assertEqual(capa["provenance"]["provider"], "openverse")
        self.assertEqual(capa["provenance"]["license"], "CC BY 4.0")
        self.assertTrue(capa["image_data_base64"])
        self.assertIsNone(baixar.call_args.kwargs["hosts_permitidos"])

    def test_rotacao_automatica_evitaria_categoria_publicada_nas_tres_ultimas(self):
        rng = SimpleNamespace(choice=lambda opcoes: opcoes[0])
        topico = gerar_dica.escolher_topico(
            "automatico", rng=rng,
            topicos_recentes=["equipamentos-uso", "equipamentos-uso", "equipamentos-uso"],
        )
        self.assertNotEqual(topico, "equipamentos-uso")

    def test_titulo_igual_ao_historico_recente_e_bloqueado(self):
        dados = {
            "titulo": "Como organizar a bancada de confeitaria",
            "corpo": "Conteúdo técnico e prático sobre organização da bancada. " * 20,
        }
        with self.assertRaises(gerar_dica.DicaInvalida):
            gerar_dica._validar_novidade_editorial(
                dados, "preparo", "como organizar a bancada",
                ["Como organizar a bancada de confeitaria"],
                ["Conteúdo anterior sobre utensílios e ingredientes."],
            )

    def test_chave_idempotente_da_dica_depende_apenas_do_run_id(self):
        chave = gerar_dica.chave_idempotencia_dica("github-run-123")
        self.assertEqual(chave, gerar_dica.chave_idempotencia_dica(" github-run-123 "))
        self.assertEqual(len(chave), 64)
        with self.assertRaises(ValueError):
            gerar_dica.chave_idempotencia_dica("")

    def test_busca_de_imagem_usa_o_assunto_real_e_nao_categoria_generica(self):
        consultas = gerar_dica._consultas_imagem_dica("Mousse de maracujá aerada")
        self.assertIn("Mousse de maracujá aerada", consultas)
        self.assertTrue(any("passion fruit" in consulta for consulta in consultas))
        self.assertFalse(any("thermometer" in consulta for consulta in consultas))


    def test_consultas_especificas_de_equipamentos_precedem_titulo_generico(self):
        queries = gerar_dica._consultas_imagem_dica(
            "Uso da derretedeira de chocolate para evitar desperdício"
        )
        self.assertEqual(queries[0], "Photo Tempereuse")
        self.assertIn("chocolate tempering machine filled with melted chocolate", queries)

    def test_consulta_de_mousse_prioriza_sobremesa_com_maracuja(self):
        queries = gerar_dica._consultas_imagem_dica(
            "Mousse de maracujá com textura aerada"
        )
        self.assertEqual(
            queries[0],
            "Brazilian passion fruit mousse dessert in glass with yellow pulp and dark seeds",
        )

    def test_busca_de_imagem_para_termometro_e_derretedeira_e_especifica(self):
        termometro = gerar_dica._consultas_imagem_dica(
            "Termômetro culinário no chocolate: uso correto e leitura precisa"
        )
        derretedeira = gerar_dica._consultas_imagem_dica(
            "Uso da derretedeira de chocolate para evitar desperdício"
        )
        self.assertTrue(any("digital probe kitchen thermometer" in query for query in termometro))
        self.assertTrue(any("thermometer probe inserted into melted chocolate" in query for query in termometro))
        self.assertTrue(any("electric chocolate melter machine" in query for query in derretedeira))
        self.assertTrue(any("professional chocolate melting tank" in query for query in derretedeira))

    def test_historico_privado_recupera_topico_hash_e_angulo_editorial(self):
        self.history.stop()
        resposta = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"items": [
                {
                    "slug": "ultima-dica",
                    "title": "Como organizar a bancada de confeitaria",
                    "excerpt": "Organização de bancada para começar a produção.",
                    "content": "Separe os utensílios e ingredientes antes de iniciar a produção.",
                    "topicSlug": "equipamentos-uso",
                    "coverImageUrl": "https://images.pexels.com/cover.jpg",
                    "coverImageSha256": "e" * 64,
                    "editorialAngle": "como organizar a bancada antes da produção",
                },
                {
                    "slug": "outra-dica",
                    "title": "Higienização correta da cozinha",
                    "topicSlug": "preparo",
                    "coverImageUrl": "https://images.pexels.com/cover-2.jpg",
                    "coverImageSha256": "f" * 64,
                    "editorialAngle": "higienização entre preparos",
                },
            ]},
        )
        with patch.object(gerar_dica.httpx, "get", return_value=resposta) as get:
            historico = gerar_dica._listar_dicas_recentes(
                "https://site.example", limite=30, token="agent-secret",
            )

        args, kwargs = get.call_args
        self.assertEqual(args[0], "https://site.example/api/tips/agent/history?limit=30")
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer agent-secret")
        self.assertEqual(historico[0]["topic_slug"], "equipamentos-uso")
        self.assertEqual(historico[0]["image_sha256"], "e" * 64)
        self.assertEqual(historico[0]["angle"], "como organizar a bancada antes da produção")
        topico = gerar_dica.escolher_topico(
            "automatico",
            rng=SimpleNamespace(choice=lambda opcoes: opcoes[0]),
            topicos_recentes=[item["topic_slug"] for item in historico] + ["equipamentos-uso"],
        )
        self.assertNotEqual(topico, "equipamentos-uso")

    def test_historico_sem_titulo_nao_quebra_e_preserva_metadados(self):
        self.history.stop()
        resposta = SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"items": [{
                "slug": "registro-sem-titulo",
                "coverImageUrl": "https://images.pexels.com/old.jpg",
                "generationMeta": {"cover": {"verifiedFile": {"sha256": "d" * 64}}},
            }]},
        )
        with patch.object(gerar_dica.httpx, "get", return_value=resposta):
            historico = gerar_dica._listar_dicas_recentes("https://site.example", limite=30)
        self.assertEqual(len(historico), 1)
        self.assertEqual(historico[0]["title"], "")
        self.assertEqual(historico[0]["image_sha256"], "d" * 64)

    def test_conteudo_semanticalmente_repetido_e_bloqueado(self):
        anterior = "Organizar a bancada e separar ingredientes e utensílios antes da produção."
        novo = {
            "titulo": "Prepare a bancada antes de iniciar a confeitaria",
            "corpo": "Organize a bancada e separe ingredientes, utensílios e recipientes antes de começar a produção. " * 12,
        }
        with self.assertRaises(gerar_dica.DicaInvalida):
            gerar_dica._validar_novidade_editorial(
                novo, "preparo", "como organizar a bancada antes de começar a produção",
                ["Organizar a bancada e separar ingredientes"],
                [anterior],
            )


    def test_brownie_nao_comprova_foto_de_bolo_de_chocolate(self):
        from scripts import repair_published_covers as repair

        self.assertFalse(repair._chocolate_cake_description_is_specific(
            "Fatia de brownie de chocolate com calda e sorvete."
        ))
        self.assertFalse(repair._chocolate_cake_description_is_specific(
            "Brownie com textura de bolo e cobertura cremosa."
        ))
        self.assertTrue(repair._chocolate_cake_description_is_specific(
            "Fatia de bolo fofo de chocolate com miolo aerado e ganache."
        ))

    def test_mousse_generica_nao_comprova_mousse_de_maracuja(self):
        from scripts import repair_published_covers as repair

        self.assertFalse(repair._mousse_description_is_specific(
            "Uma taça com mousse branca decorada com frutas vermelhas e hortelã."
        ))
        self.assertTrue(repair._mousse_description_is_specific(
            "Mousse de maracujá com polpa amarela e sementes pretas na cobertura."
        ))

    def test_reparo_falha_se_uma_dica_obrigatoria_nao_existir(self):
        with patch.object(repair_published_covers, "_json", return_value={"items": []}):
            with self.assertRaisesRegex(RuntimeError, "Dicas obrigatórias ausentes"):
                repair_published_covers._repair_tips(
                    SimpleNamespace(get=lambda *args, **kwargs: None), "token", [], set(),
                )

    def test_topico_desconhecido_e_rejeitado(self):
        with self.assertRaises(gerar_dica.DicaInvalida):
            gerar_dica.gerar_dica("assunto-inexistente", dry_run=True)

    def test_conteudo_curto_e_rejeitado(self):
        resposta_curta = {
            **META,
            "texto": "TITULO: Dica curta\nRESUMO: Texto curto.\nTEMPO_LEITURA: 1 min\n===CORPO===\nSó uma frase.",
        }
        self.llm_mock.side_effect = lambda tarefa, prompt, *args, **kwargs: resposta_curta
        with self.assertRaises(gerar_dica.DicaInvalida):
            gerar_dica.gerar_dica("preparo", dry_run=True)

    def test_dica_sem_capa_e_rejeitada_antes_da_publicacao(self):
        with patch.dict(os.environ, {"CHOCOLICIA_COVER_JSON": "", "PEXELS_API_KEY": "", "PIXABAY_API_KEY": ""}, clear=False):
            with patch.object(gerar_dica, "ClienteSite") as cliente:
                with self.assertRaises(gerar_dica.DicaInvalida):
                    gerar_dica.gerar_dica("preparo", dry_run=True)
        cliente.assert_not_called()


    def test_categoria_manual_recente_e_substituida(self):
        historico = ["preparo", "preparo", "montagem-e-apresentacao"]
        rng = SimpleNamespace(choice=lambda opcoes: opcoes[0])
        with patch("builtins.print") as log:
            selecionado = gerar_dica.escolher_topico("preparo", rng=rng, topicos_recentes=historico)
        self.assertNotEqual(selecionado, "preparo")
        log.assert_called_once()
        self.assertIn("substituída", log.call_args.args[0])

    def test_categoria_manual_fora_do_bloqueio_e_preservada(self):
        selecionado = gerar_dica.escolher_topico(
            "negocios", topicos_recentes=["preparo", "preparo", "ornamentacao"]
        )
        self.assertEqual(selecionado, "negocios")

    def test_rotacao_automatica_exclui_tres_categorias_mais_recentes(self):
        rng = SimpleNamespace(choice=lambda opcoes: opcoes[0])
        historico = ["preparo", "negocios", "ornamentacao", "preparo"]
        selecionado = gerar_dica.escolher_topico("automatico", rng=rng, topicos_recentes=historico)
        self.assertNotIn(selecionado, set(historico[:3]))

    def test_angulo_semelhante_ao_historico_e_bloqueado(self):
        anterior = "como organizar a bancada antes de começar a produção"
        candidato = "como organizar a bancada antes de iniciar a produção"
        self.assertTrue(gerar_dica._angulo_semelhante_recente(candidato, [anterior]))

    def test_angulo_distinto_nao_e_bloqueado(self):
        self.assertFalse(gerar_dica._angulo_semelhante_recente(
            "como escolher embalagem para transportar doces",
            ["como higienizar bicos e mangas de confeitar"],
        ))

    def test_ausencia_de_pauta_inedita_interrompe_geracao_apos_rotacao_manual(self):
        # As três últimas publicações bloqueiam "preparo". A rotação escolhe
        # "montagem-e-apresentacao" (primeira categoria disponível no empate),
        # cuja lista inteira de ângulos também já consta no histórico.
        historico = [
            {"title": f"Publicação recente {i}", "topic_slug": "preparo", "angle": f"ângulo recente {i}"}
            for i in range(3)
        ]
        historico.extend(
            {
                "title": f"Ângulo já publicado {i}",
                "topic_slug": "preparo",
                "angle": angle,
            }
            for i, angle in enumerate(gerar_dica.TOPICOS["montagem-e-apresentacao"][1])
        )
        with patch.object(gerar_dica, "_listar_dicas_recentes", return_value=historico):
            # Torna determinístico o desempate entre categorias igualmente pouco usadas.
            with patch.object(gerar_dica.random, "choice", side_effect=lambda opcoes: opcoes[0]):
                with patch.object(gerar_dica, "ClienteSite") as cliente:
                    with self.assertRaisesRegex(
                        gerar_dica.DicaInvalida,
                        "Não há pauta inédita disponível na categoria montagem-e-apresentacao",
                    ):
                        gerar_dica.gerar_dica("preparo", dry_run=True)
                cliente.assert_not_called()
                self.llm_mock.assert_not_called()


    def test_falha_na_pesquisa_bloqueia_geracao_e_publicacao(self):
        with patch.dict(os.environ, {
            "SITE_BASE_URL_PROD": "https://www.chocolicia.site",
            "SITE_TOKEN_DRAFT_PROD": "production-test-token",
            "SITE_TOKEN_PUBLISH_PROD": "production-test-token",
        }):
            with patch.object(
                gerar_dica,
                "pesquisar_pauta",
                side_effect=RuntimeError("Pesquisa insuficiente: fontes verificáveis ausentes"),
            ) as pesquisar:
                with patch.object(gerar_dica.llm_service, "gerar_texto_com_metadados") as gerar:
                    with patch.object(gerar_dica, "ClienteSite") as cliente:
                        with self.assertRaisesRegex(RuntimeError, "Pesquisa insuficiente"):
                            gerar_dica.gerar_dica("preparo", target="producao", dry_run=False, publish=True)
        pesquisar.assert_called_once()
        gerar.assert_not_called()
        cliente.assert_not_called()


    def test_reparo_identifica_a_terceira_dica_de_termometro_na_temperagem(self):
        from scripts import repair_published_covers as repair

        self.assertTrue(repair._is_thermometer_temperagem_tip(
            "Como usar o termômetro na temperagem do chocolate"
        ))
        self.assertFalse(repair._is_thermometer_temperagem_tip(
            "Uso da derretedeira de chocolate para evitar desperdício"
        ))


if __name__ == "__main__":
    unittest.main()
