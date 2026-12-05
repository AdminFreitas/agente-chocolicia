from __future__ import annotations

import pytest

from chocolicia_agent.llm import parse_json_object
from chocolicia_agent.payloads import recipe_payload, tip_payload
from chocolicia_agent.pipeline import (
    TIP_TOPICS,
    _choose_recipe_subcategory,
    _choose_tip_topic,
    _validate_tip,
)
from chocolicia_agent.research import research_if_needed
from chocolicia_agent.settings import ConfigurationError, Settings


def _settings(monkeypatch, **overrides):
    values = {
        "TARGET": "producao",
        "SITE_BASE_URL": "https://www.chocolicia.site",
        "RECIPES_AGENT_TOKEN": "token-de-teste",
        "GEMINI_API_KEY": "gemini-test",
        "GROQ_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "PEXELS_API_KEY": "pexels-test",
        "PIXABAY_API_KEY": "",
        "TAVILY_API_KEY": "",
    }
    values.update(overrides)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return Settings.from_env()


def _cover():
    return {
        "source_url": "https://images.pexels.com/photos/123/photo.jpeg",
        "source_page_url": "https://www.pexels.com/photo/123/",
        "provider": "pexels",
        "author": "Autor",
        "license": "Pexels License",
        "license_url": "https://www.pexels.com/license/",
        "attribution_text": "Imagem de Autor via pexels.",
        "alt": "Torta de chocolate em fotografia editorial.",
        "webp_base64": "d2VicA==" * 30,
        "verified_file": {"width": 1600, "height": 1000, "mime": "image/webp", "sha256": "a" * 64},
        "visual_validation": {
            "match": True, "confidence": 0.95, "composition_ok": True,
            "contains_people": False, "contains_text_or_logo": False,
        },
    }


def test_parse_repairs_common_json_syntax_error():
    result = parse_json_object('{"title":"Bolo", "tags":["doce", "festa",],}')
    assert result["title"] == "Bolo"
    assert result["tags"] == ["doce", "festa"]


def test_settings_rejects_production_url_outside_official_domain(monkeypatch):
    with pytest.raises(ConfigurationError):
        _settings(monkeypatch, SITE_BASE_URL="https://example.com")


def test_settings_requires_site_token(monkeypatch):
    with pytest.raises(ConfigurationError):
        _settings(monkeypatch, RECIPES_AGENT_TOKEN="")


def test_recipe_selection_uses_least_used_subcategory():
    history = [
        {"subcategorySlug": "bolos-de-chocolate"},
        {"subcategorySlug": "bolos-de-chocolate"},
    ]
    category, slug = _choose_recipe_subcategory(history)
    assert category == "Bolos"
    assert slug != "bolos-de-chocolate"


def test_tip_selection_uses_known_topic_and_balances_history():
    history = [{"topicSlug": "negocios"} for _ in range(4)]
    assert _choose_tip_topic(history) in TIP_TOPICS
    assert _choose_tip_topic(history) != "negocios"


def test_tip_payload_declares_automatic_publication_and_cover_provenance():
    content = {
        "title": "Como organizar uma vitrine de doces",
        "excerpt": "Dicas para apresentar doces de forma atrativa.",
        "content": "Organize os produtos por tipo, cor e tamanho.",
        "topicSlug": "negocios",
        "tags": [],
    }
    payload = tip_payload(content, _cover(), "gemini")
    assert payload["status"] == "published"
    assert payload["generationMeta"]["editorial"] == {
        "automated_validation": "passed",
        "publication_mode": "automatic",
    }
    assert payload["generationMeta"]["cover"]["visualValidation"]["confidence"] == 0.95
    assert payload["coverImageDataBase64"]


def test_recipe_payload_matches_site_category_and_cover_contract():
    content = {
        "title": "Torta de chocolate cremosa",
        "excerpt": "Uma torta cremosa para servir em ocasiões especiais.",
        "category": "Tortas",
        "subcategorySlug": "tortas-doces",
        "tags": ["chocolate"],
        "ingredients": [{"name": "Massa", "items": [{"quantity": "200", "unit": "g", "name": "farinha"}]}],
        "steps": [{"instruction": "Misture os ingredientes."}, {"instruction": "Asse até firmar."}],
        "tips": [],
        "storageNotes": "",
        "faq": [],
        "prepTimeMin": 30,
        "cookTimeMin": 25,
        "servings": 8,
        "difficulty": "Média",
    }
    payload = recipe_payload(content, _cover(), "gemini")
    assert payload["status"] == "published"
    assert payload["category"] == "Tortas"
    assert payload["subcategorySlug"] == "tortas-doces"
    assert payload["generationMeta"]["cover"]["verifiedFile"]["mime"] == "image/webp"


def test_research_is_skipped_for_non_sensitive_topics(monkeypatch):
    settings = _settings(monkeypatch)
    assert research_if_needed(settings, "Como decorar uma vitrine de doces") == []


def test_sensitive_content_requires_technical_search_key(monkeypatch):
    settings = _settings(monkeypatch)
    with pytest.raises(RuntimeError, match="TAVILY_API_KEY"):
        research_if_needed(settings, "Como conservar alimentos com segurança")


def test_settings_requires_image_provider_key(monkeypatch):
    with pytest.raises(ConfigurationError, match="PEXELS_API_KEY"):
        _settings(monkeypatch, PEXELS_API_KEY="", PIXABAY_API_KEY="")
