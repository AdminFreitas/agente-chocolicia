"""Hardening tests for the current API-only agent architecture."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agent_has_no_direct_site_database_setup():
    assert not (ROOT / "config" / "database.py").exists()
    assert not (ROOT / "scripts" / "setup_db.py").exists()
    assert importlib.util.find_spec("config.database") is None


def test_active_entrypoints_do_not_import_site_database():
    import rodar_conteudo  # noqa: F401
    import pipeline.gerar_dica  # noqa: F401

    assert "config.database" not in sys.modules


def test_gemini_vision_retries_transient_provider_errors_only():
    from services.image_providers.vision import _erro_transitorio

    assert _erro_transitorio(RuntimeError("429 Too Many Requests"))
    assert _erro_transitorio(RuntimeError("503 Service Unavailable"))
    assert _erro_transitorio(RuntimeError("RESOURCE_EXHAUSTED"))
    assert not _erro_transitorio(ValueError("invalid JSON response"))
    assert not _erro_transitorio(RuntimeError("invalid API key"))


def test_groq_vision_sends_inline_base64_and_parses_strict_json(monkeypatch):
    import json
    from services.image_providers import vision

    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "match": True,
                            "confidence": 0.93,
                            "description": "Mousse de maracujá em uma taça",
                            "contains_people": False,
                            "contains_text_or_logo": False,
                            "composition_ok": True,
                        })
                    }
                }]
            }

    def fake_post(url, headers, json, timeout):
        captured.update({"url": url, "headers": headers, "payload": json, "timeout": timeout})
        return FakeResponse()

    monkeypatch.setattr(vision.httpx, "post", fake_post)
    approved, details = vision._verificar_groq(b"imagem", "image/jpeg", "mousse de maracujá em taça")

    content = captured["payload"]["messages"][0]["content"]
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["payload"]["model"] == "qwen/qwen3.8-27b"
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,aW1hZ2Vt"
    assert captured["payload"]["response_format"] == {"type": "json_object"}
    assert approved is True
    assert details["provider"] == "groq"


def test_gemini_vision_falls_back_to_groq_only_when_gemini_unavailable(monkeypatch):
    from services.image_providers import vision

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setattr(
        vision,
        "_verificar_gemini",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("429 RESOURCE_EXHAUSTED")),
    )
    monkeypatch.setattr(
        vision,
        "_verificar_groq",
        lambda *_args: (True, {
            "match": True, "confidence": 0.95, "description": "Mousse de maracujá",
            "contains_people": False, "contains_text_or_logo": False,
            "composition_ok": True, "provider": "groq",
        }),
    )

    aprovado, detalhes = vision.verificar_correspondencia_visual(
        b"imagem", "image/jpeg", "mousse de maracujá em taça",
    )

    assert aprovado is True
    assert detalhes["provider"] == "groq"


def test_gemini_valid_visual_rejection_does_not_get_overridden_by_groq(monkeypatch):
    from services.image_providers import vision

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    calls = []
    monkeypatch.setattr(
        vision,
        "_verificar_gemini",
        lambda *_args: (False, {
            "match": False, "confidence": 0.2, "description": "Foto de bolo",
            "contains_people": False, "contains_text_or_logo": False,
            "composition_ok": True, "provider": "gemini",
        }),
    )
    monkeypatch.setattr(vision, "_verificar_groq", lambda *_args: calls.append(True))

    aprovado, detalhes = vision.verificar_correspondencia_visual(
        b"imagem", "image/jpeg", "mousse de maracujá em taça",
    )

    assert aprovado is False
    assert detalhes["provider"] == "gemini"
    assert calls == []


def test_vision_uses_openrouter_after_gemini_and_groq_fail(monkeypatch):
    from services.image_providers import vision

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-key")
    calls = []
    monkeypatch.setattr(
        vision, "_verificar_gemini",
        lambda *_args: calls.append("gemini") or (_ for _ in ()).throw(RuntimeError("429")),
    )
    monkeypatch.setattr(
        vision, "_verificar_groq",
        lambda *_args: calls.append("groq") or (_ for _ in ()).throw(RuntimeError("503")),
    )
    monkeypatch.setattr(
        vision, "_verificar_openrouter",
        lambda *_args: calls.append("openrouter") or (True, {
            "match": True, "confidence": 0.91, "description": "Mousse em taça",
            "contains_people": False, "contains_text_or_logo": False,
            "composition_ok": True, "provider": "openrouter",
        }),
    )

    approved, details = vision.verificar_correspondencia_visual(
        b"imagem", "image/jpeg", "mousse de maracujá em taça",
    )

    assert approved is True
    assert details["provider"] == "openrouter"
    assert calls == ["gemini", "groq", "openrouter"]


def test_vision_fails_closed_when_all_providers_are_unavailable(monkeypatch):
    from services.image_providers import vision

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("GROQ_API_KEY", "groq-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "openrouter-key")
    monkeypatch.setattr(
        vision, "_verificar_gemini",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("429 RESOURCE_EXHAUSTED")),
    )
    monkeypatch.setattr(
        vision, "_verificar_groq",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("503 Unavailable")),
    )
    monkeypatch.setattr(
        vision, "_verificar_openrouter",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("401 Unauthorized")),
    )

    aprovado, detalhes = vision.verificar_correspondencia_visual(
        b"imagem", "image/jpeg", "mousse de maracujá em taça",
    )

    assert aprovado is False
    assert "gemini:RuntimeError" in detalhes["providers"]
    assert "groq:RuntimeError" in detalhes["providers"]
    assert "openrouter:RuntimeError" in detalhes["providers"]


def test_cover_repair_uses_persisted_hash_instead_of_expired_pixabay_url(monkeypatch):
    from scripts import repair_published_covers as repair

    source_url = "https://pixabay.com/get/old-temporary-image_1280.jpg"
    stored_hash = "a" * 64

    class FakeResponse:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    class FakeClient:
        def get(self, url, headers=None):
            if url.endswith("/api/recipes?limit=24"):
                return FakeResponse({
                    "items": [{
                        "slug": "mousse-de-maracuja",
                        "coverImageUrl": "https://example.public.blob.vercel-storage.com/mousse.webp",
                    }]
                })
            return FakeResponse({
                "recipe": {
                    "generationMeta": {
                        "cover": {
                            "sourceImageUrl": source_url,
                            "provider": "pixabay",
                            "storage": {"sha256": stored_hash},
                        }
                    }
                }
            })

    def unexpected_download(_url):
        raise AssertionError("A URL antiga do Pixabay não deveria ser baixada novamente.")

    monkeypatch.setattr(repair, "_hash_existing_image", unexpected_download)
    used = repair.ImagensUsadasMemoria()

    repair._register_existing_recipe_images(FakeClient(), "test-token", used)

    assert used._hashes == {stored_hash}
    assert used.usada_url(source_url)


def test_cover_repair_falls_back_to_source_download_only_without_persisted_hash(monkeypatch):
    from scripts import repair_published_covers as repair

    source_url = "https://pixabay.com/get/legacy-image_1280.jpg"
    fallback_hash = "b" * 64

    class FakeResponse:
        def __init__(self, body):
            self.body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self.body

    class FakeClient:
        def get(self, url, headers=None):
            if url.endswith("/api/recipes?limit=24"):
                return FakeResponse({
                    "items": [{"slug": "receita-legada", "coverImageUrl": "https://example.com/cover.webp"}]
                })
            return FakeResponse({
                "recipe": {
                    "generationMeta": {
                        "cover": {
                            "sourceImageUrl": source_url,
                            "provider": "pixabay",
                        }
                    }
                }
            })

    calls = []
    monkeypatch.setattr(repair, "_hash_existing_image", lambda url: calls.append(url) or fallback_hash)
    used = repair.ImagensUsadasMemoria()

    repair._register_existing_recipe_images(FakeClient(), "test-token", used)

    assert calls == [source_url]
    assert used._hashes == {fallback_hash}


def test_prompt_visual_allows_hands_when_they_demonstrate_equipment():
    from services.image_providers.vision import _prompt_visual

    prompt = _prompt_visual("termômetro culinário digital medindo chocolate derretido")
    assert "Não reprove mãos ou braços parcialmente visíveis" in prompt
    assert "não encobrirem o objeto principal" in prompt



def test_recipe_cover_repair_accepts_persisted_webp_hash_not_source_jpeg_hash():
    from scripts.repair_published_covers import _persisted_recipe_cover_matches

    # O site converte o arquivo recebido para WebP antes de persistir.
    # A validação correta compara verifiedFile com storage, não com o SHA
    # do JPEG de origem recebido antes da conversão.
    stored_webp_sha = "b" * 64
    assert _persisted_recipe_cover_matches(
        "https://abc.public.blob.vercel-storage.com/recipes/test/new.webp",
        "https://abc.public.blob.vercel-storage.com/recipes/test/old.webp",
        "https://images.pexels.com/photos/new-source.jpeg",
        "https://images.pexels.com/photos/new-source.jpeg",
        stored_webp_sha,
        stored_webp_sha,
    )


def test_recipe_cover_repair_rejects_mismatched_persisted_hashes():
    from scripts.repair_published_covers import _persisted_recipe_cover_matches

    assert not _persisted_recipe_cover_matches(
        "https://abc.public.blob.vercel-storage.com/recipes/test/new.webp",
        "https://abc.public.blob.vercel-storage.com/recipes/test/old.webp",
        "https://images.pexels.com/photos/new-source.jpeg",
        "https://images.pexels.com/photos/new-source.jpeg",
        "b" * 64,
        "c" * 64,
    )
