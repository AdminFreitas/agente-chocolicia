from __future__ import annotations

import base64
import hashlib
import unittest

from chocolicia_agent.contracts import ContractError, validate_recipe, validate_tip
from chocolicia_agent.site_client import stable_idempotency_key


class CleanContractTests(unittest.TestCase):
    def image_bytes(self):
        return b"offline-webp-contract-fixture-" * 8

    def cover(self, provider="pexels"):
        data=self.image_bytes()
        if provider=="pexels":
            image="https://images.pexels.com/photos/123/photo.webp"
            page="https://www.pexels.com/photo/123/"
            license_url="https://www.pexels.com/license/"
        else:
            image="https://cdn.pixabay.com/photo/2026/01/photo.webp"
            page="https://pixabay.com/photos/photo-123/"
            license_url="https://pixabay.com/service/license-summary/"
        return image, base64.b64encode(data).decode(), {
            "provider":provider,"sourceImageUrl":image,"sourcePageUrl":page,
            "licenseUrl":license_url,"author":"Photographer","license":"Provider License",
            "attributionText":"Photo by Photographer",
            "verifiedFile":{"width":1600,"height":1000,"mime":"image/webp","sha256":hashlib.sha256(data).hexdigest()},
            "visualValidation":{"match":True,"confidence":0.95,"composition_ok":True,
                "contains_people":False,"contains_text_or_logo":False}}

    def recipe(self):
        image,b64,cover=self.cover()
        return {
            "title":"Torta de nozes com doce de leite",
            "excerpt":"Uma torta festiva com nozes e recheio cremoso de doce de leite.",
            "category":"Tortas","subcategorySlug":"tortas-doces",
            "coverImageUrl":image,"coverImageDataBase64":b64,
            "coverImageAlt":"Fatia de torta de nozes com doce de leite",
            "ingredients":[{"name":"Massa","items":[{"name":"farinha","quantity":"200","unit":"g"}]}],
            "steps":[{"instruction":"Misture os ingredientes."},{"instruction":"Asse até firmar."}],
            "prepTimeMin":25,"servings":8,"difficulty":"Média",
            "agentIdempotencyKey":"chocolicia-receita-123456","status":"published",
            "generationMeta":{"cover":cover}}

    def tip(self):
        image,b64,cover=self.cover()
        return {
            "title":"Como organizar a bancada de confeitaria",
            "content":"Organize a bancada antes de iniciar cada etapa de produção. " * 3,
            "topicSlug":"negocios","agentIdempotencyKey":"chocolicia-dica-123456",
            "coverImageUrl":image,"coverImageAlt":"Bancada organizada com utensílios de confeitaria",
            "coverImageDataBase64":b64,"status":"published",
            "generationMeta":{"editorial":{"automated_validation":"passed","publication_mode":"automatic"},"cover":cover}}

    def test_recipe_contract(self):
        validate_recipe(self.recipe())

    def test_recipe_rejects_draft(self):
        payload=self.recipe(); payload["status"]="draft"
        with self.assertRaises(ContractError): validate_recipe(payload)

    def test_recipe_rejects_image_hash_mismatch(self):
        payload=self.recipe(); payload["coverImageDataBase64"]=base64.b64encode(b"different bytes").decode()
        with self.assertRaises(ContractError): validate_recipe(payload)

    def test_tip_requires_automatic_validation(self):
        payload=self.tip()
        validate_tip(payload)
        payload["generationMeta"]["editorial"]["automated_validation"]="pending"
        with self.assertRaises(ContractError): validate_tip(payload)

    def test_tip_rejects_unrelated_provider_domain(self):
        payload=self.tip(); payload["generationMeta"]["cover"]["sourceImageUrl"]="https://example.com/image.webp"
        payload["coverImageUrl"]="https://example.com/image.webp"
        with self.assertRaises(ContractError): validate_tip(payload)

    def test_idempotency_key_is_stable(self):
        content={"title":"Torta","topic":"tortas-doces"}
        self.assertEqual(stable_idempotency_key("receita","torta",content),
                         stable_idempotency_key("receita","torta",content))


if __name__=="__main__":
    unittest.main()
