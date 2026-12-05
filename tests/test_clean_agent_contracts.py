from __future__ import annotations

import unittest

from chocolicia_agent.contracts import ContractError, validate_recipe, validate_tip
from chocolicia_agent.site_client import stable_idempotency_key


class CleanContractTests(unittest.TestCase):
    def recipe(self):
        return {
            "title": "Torta de nozes com doce de leite",
            "excerpt": "Uma torta festiva com nozes e recheio cremoso de doce de leite.",
            "category": "Tortas", "subcategorySlug": "tortas-doces",
            "coverImageUrl": "https://images.example.test/torta.webp",
            "coverImageAlt": "Fatia de torta de nozes com doce de leite",
            "ingredients": [{"name": "Massa", "items": [{"name": "farinha", "quantity": "200", "unit": "g"}]}],
            "steps": [{"instruction": "Misture os ingredientes."}, {"instruction": "Asse até firmar."}],
            "prepTimeMin": 25, "servings": 8, "difficulty": "Média",
            "agentIdempotencyKey": "chocolicia-receita-123456", "status": "published",
        }

    def test_recipe_contract(self):
        validate_recipe(self.recipe())

    def test_recipe_rejects_draft(self):
        payload = self.recipe(); payload["status"] = "draft"
        with self.assertRaises(ContractError): validate_recipe(payload)

    def test_idempotency_key_is_stable(self):
        content = {"title": "Torta", "topic": "tortas-doces"}
        self.assertEqual(stable_idempotency_key("receita", "torta", content),
                         stable_idempotency_key("receita", "torta", content))

    def test_tip_requires_automatic_validation(self):
        payload = {
            "title": "Como organizar a bancada de confeitaria",
            "content": "Organize a bancada antes de iniciar cada etapa de produção. " * 3,
            "topicSlug": "negocios", "agentIdempotencyKey": "chocolicia-dica-123456",
            "coverImageUrl": "https://images.example.test/bancada.webp",
            "coverImageAlt": "Bancada organizada com utensílios de confeitaria",
            "coverImageDataBase64": "A" * 120, "status": "published",
            "generationMeta": {"editorial": {"automated_validation": "passed", "publication_mode": "automatic"},
              "cover": {"provider": "pexels", "sourcePageUrl": "https://www.pexels.com/photo/123/",
                "licenseUrl": "https://www.pexels.com/license/", "author": "Photographer",
                "license": "Pexels License", "attributionText": "Photo by Photographer",
                "verifiedFile": {"width": 1600, "height": 1000, "mime": "image/webp", "sha256": "a" * 64},
                "visualValidation": {"match": True, "confidence": 0.95, "composition_ok": True,
                  "contains_people": False, "contains_text_or_logo": False}}}}
        validate_tip(payload)
        payload["generationMeta"]["editorial"]["automated_validation"] = "pending"
        with self.assertRaises(ContractError): validate_tip(payload)


if __name__ == "__main__":
    unittest.main()
