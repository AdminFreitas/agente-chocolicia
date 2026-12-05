from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chocolicia_agent.llm import ProviderExhausted, generate_json


class CleanLLMTests(unittest.TestCase):
    def test_fallback_when_first_provider_rate_limited(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = Path(folder) / "models.json"
            catalog.write_text(json.dumps({"criacao": [
                {"provedor": "gemini", "modelo": "gemini-test"},
                {"provedor": "groq", "modelo": "groq-test"}]}), encoding="utf-8")
            calls = []
            def request(provider, model, prompt, key, timeout):
                calls.append(provider)
                if provider == "gemini":
                    raise RuntimeError("simulated 429")
                return '{"title":"Dica de teste"}'
            with patch.dict("os.environ", {"GEMINI_API_KEY": "x", "GROQ_API_KEY": "y"}):
                # Erro não HTTP também avança para o próximo provedor.
                result, meta = generate_json("prompt", catalog_path=catalog, request_fn=request)
            self.assertEqual(result["title"], "Dica de teste")
            self.assertEqual(meta["provider"], "groq")
            self.assertEqual(calls, ["gemini", "groq"])

    def test_reports_all_missing_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            catalog = Path(folder) / "models.json"
            catalog.write_text(json.dumps({"criacao": [{"provedor": "gemini", "modelo": "x"}]}), encoding="utf-8")
            with patch.dict("os.environ", {"GEMINI_API_KEY": ""}):
                with self.assertRaises(ProviderExhausted):
                    generate_json("prompt", catalog_path=catalog)


if __name__ == "__main__":
    unittest.main()
