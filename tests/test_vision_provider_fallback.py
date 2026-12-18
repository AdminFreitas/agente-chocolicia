import json
import os
import unittest
from unittest.mock import patch

import httpx

from services.image_providers import vision


def visual_payload(match=True):
    return {
        "match": match,
        "confidence": 0.95,
        "description": "capa analisada",
        "contains_people": False,
        "contains_text_or_logo": False,
        "composition_ok": True,
    }


class VisionProviderFallbackTests(unittest.TestCase):
    def test_prompt_aceita_alternativa_visual_equivalente_de_derretimento(self):
        prompt = vision._prompt_visual(
            "Derretedeira profissional ou tigela de inox com chocolate derretido em processo de preparo."
        )
        self.assertIn("alternativa visual equivalente", prompt)
        self.assertIn("chocolate totalmente derretido", prompt)
        self.assertIn("Barras sólidas", prompt)

    def test_indisponibilidade_de_todos_os_provedores_fica_explicita(self):
        env = {
            "GEMINI_API_KEY": "gemini-test",
            "GROQ_API_KEY": "groq-test",
            "OPENROUTER_API_KEY": "openrouter-test",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch.object(vision, "_verificar_gemini", side_effect=RuntimeError("503 unavailable")) as gemini:
                with patch.object(vision, "_verificar_groq", side_effect=RuntimeError("429 rate limit")) as groq:
                    with patch.object(vision, "_verificar_openrouter", side_effect=RuntimeError("504 timeout")) as router:
                        aprovado, detalhes = vision.verificar_correspondencia_visual(
                            b"imagem", "image/jpeg", "bolo de chocolate"
                        )

        self.assertFalse(aprovado)
        self.assertTrue(detalhes["unavailable"])
        self.assertEqual(detalhes["failure_kind"], "provider_unavailable")
        self.assertEqual(len(detalhes["providers"]), 3)
        gemini.assert_called_once()
        groq.assert_called_once()
        router.assert_called_once()

    def test_reprovacao_visual_valida_nao_e_trocada_por_outro_provedor(self):
        env = {
            "GEMINI_API_KEY": "gemini-test",
            "GROQ_API_KEY": "groq-test",
            "OPENROUTER_API_KEY": "openrouter-test",
        }
        resposta = (False, {"match": False, "confidence": 0.42, "description": "foto incompatível"})
        with patch.dict(os.environ, env, clear=False):
            with patch.object(vision, "_verificar_gemini", return_value=resposta):
                with patch.object(vision, "_verificar_groq") as groq:
                    aprovado, detalhes = vision.verificar_correspondencia_visual(
                        b"imagem", "image/jpeg", "mousse de maracujá"
                    )

        self.assertFalse(aprovado)
        self.assertFalse(detalhes.get("unavailable", False))
        groq.assert_not_called()

    def test_requisicao_respeita_retry_after_com_limite_de_espera(self):
        request = httpx.Request("POST", "https://api.example.test/chat/completions")
        resposta_429 = httpx.Response(
            429,
            request=request,
            headers={"Retry-After": "4"},
        )
        erro = httpx.HTTPStatusError(
            "429 Too Many Requests",
            request=request,
            response=resposta_429,
        )
        resposta_ok = unittest.mock.MagicMock()
        resposta_ok.raise_for_status.return_value = None
        with patch.object(
            vision.httpx,
            "post",
            side_effect=[erro, resposta_ok],
        ) as post:
            with patch.object(vision.time, "sleep") as sleep:
                resultado = vision._post_com_retry_transitorio(
                    "https://api.example.test/chat/completions"
                )
        self.assertIs(resultado, resposta_ok)
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(4.0)

    def test_retry_after_nao_prende_runner_por_mais_de_dez_segundos(self):
        request = httpx.Request("POST", "https://api.example.test/chat/completions")
        resposta_429 = httpx.Response(
            429,
            request=request,
            headers={"Retry-After": "120"},
        )
        erro = httpx.HTTPStatusError(
            "429 Too Many Requests",
            request=request,
            response=resposta_429,
        )
        resposta_ok = unittest.mock.MagicMock()
        resposta_ok.raise_for_status.return_value = None
        with patch.object(vision.httpx, "post", side_effect=[erro, resposta_ok]):
            with patch.object(vision.time, "sleep") as sleep:
                vision._post_com_retry_transitorio("https://api.example.test/chat/completions")
        sleep.assert_called_once_with(10.0)

    def test_requisicao_http_repete_uma_vez_erro_transitorio(self):
        resposta_json = json.dumps(visual_payload())
        resposta = unittest.mock.MagicMock()
        resposta.json.return_value = {
            "choices": [{"message": {"content": resposta_json}}]
        }
        resposta.raise_for_status.return_value = None

        with patch.object(
            vision.httpx,
            "post",
            side_effect=[httpx.ConnectError("503 service unavailable"), resposta],
        ) as post:
            with patch.object(vision.time, "sleep") as sleep:
                aprovado, detalhes = vision._verificar_openai_compatible(
                    b"imagem",
                    "image/jpeg",
                    "bolo de cenoura",
                    provider="teste",
                    api_url="https://api.example.test/chat/completions",
                    api_key="test-key",
                    model="vision-test",
                )

        self.assertTrue(aprovado)
        self.assertEqual(detalhes["provider"], "teste")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(2.0)


if __name__ == "__main__":
    unittest.main()
