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
