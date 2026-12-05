from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse


class ConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    site_base_url: str
    site_token: str
    target: str
    gemini_api_key: str
    groq_api_key: str
    openrouter_api_key: str
    pexels_api_key: str
    pixabay_api_key: str
    tavily_api_key: str
    request_timeout_seconds: float = 45.0

    @classmethod
    def from_env(cls) -> "Settings":
        target = os.getenv("TARGET", "producao").strip().lower()
        base_url = os.getenv("SITE_BASE_URL", "https://www.chocolicia.site").strip().rstrip("/")
        token = os.getenv("RECIPES_AGENT_TOKEN", "").strip()
        parsed = urlparse(base_url)

        if target not in {"producao", "production", "preview"}:
            raise ConfigurationError("TARGET deve ser producao ou preview.")
        if parsed.scheme != "https" or not parsed.hostname:
            raise ConfigurationError("SITE_BASE_URL deve ser uma URL HTTPS válida.")
        if target in {"producao", "production"} and parsed.hostname not in {
            "chocolicia.site", "www.chocolicia.site"
        }:
            raise ConfigurationError("Production só pode publicar no domínio oficial da Chocolícia.")
        if target == "preview" and parsed.hostname in {"chocolicia.site", "www.chocolicia.site"}:
            raise ConfigurationError("Preview não pode apontar para o domínio Production.")
        if not token:
            raise ConfigurationError("RECIPES_AGENT_TOKEN ausente.")
        if not any(os.getenv(key, "").strip() for key in (
            "GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY"
        )):
            raise ConfigurationError("Configure ao menos um provedor de IA.")

        return cls(
            site_base_url=base_url,
            site_token=token,
            target=target,
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
            pixabay_api_key=os.getenv("PIXABAY_API_KEY", "").strip(),
            tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
        )
