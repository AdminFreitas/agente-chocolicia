from __future__ import annotations

import base64
import hashlib
import unittest
from unittest.mock import patch

from chocolicia_agent.pipeline import _build_payload, _is_sensitive, _sensitive_content_fields, _has_source_citations, TIP_TOPIC_POOL


class CleanPipelinePayloadTests(unittest.TestCase):
    def cover_result(self):
        raw=b"fake-webp-payload-for-unit-test-"*8
        encoded=base64.b64encode(raw).decode()
        url="https://images.pexels.com/photos/123/photo.webp"
        meta={"provider":"pexels","page_url":"https://www.pexels.com/photo/123/",
              "license_url":"https://www.pexels.com/license/","author":"Photographer",
              "license":"Pexels License","attribution":"Photo by Photographer",
              "width":1600,"height":1000,"title":"Confeitaria",
              "verifiedFile":{"width":1600,"height":1000,"mime":"image/webp","sha256":hashlib.sha256(raw).hexdigest()},
              "visualValidation":{"match":True,"confidence":0.95,"composition_ok":True,
                  "contains_people":False,"contains_text_or_logo":False}}
        return url,encoded,"Capa de confeitaria",meta,"image/webp"

    @patch("chocolicia_agent.pipeline.find_cover")
    def test_builds_published_recipe_payload(self, find_cover):
        find_cover.return_value=self.cover_result()
        content={"title":"Torta de nozes com doce de leite",
          "excerpt":"Uma torta festiva com nozes e recheio cremoso de doce de leite.",
          "category":"Tortas","subcategorySlug":"tortas-doces","ingredients":[
            {"name":"Massa","items":[{"quantity":"200","unit":"g","name":"farinha"}]}],
          "steps":[{"instruction":"Misture os ingredientes."},{"instruction":"Asse até firmar."}],
          "prepTimeMin":25,"cookTimeMin":40,"servings":8,"difficulty":"Média"}
        payload=_build_payload("receita","torta de nozes","tortas-doces",content,{"provider":"groq","model":"test-model"})
        self.assertEqual(payload["status"],"published")
        self.assertEqual(payload["subcategorySlug"],"tortas-doces")
        self.assertEqual(payload["generationMeta"]["editorial"]["publication_mode"],"automatic")

    @patch("chocolicia_agent.pipeline.find_cover")
    def test_builds_published_tip_with_requested_topic(self, find_cover):
        find_cover.return_value=self.cover_result()
        content={"title":"Como montar caixas presenteáveis",
          "excerpt":"Organize os produtos e proteja os doces na embalagem.",
          "content":"Escolha uma caixa firme, organize os doces e confira o fechamento antes da entrega.",
          "topicSlug":"preparo","coverImageAlt":"Caixa presenteável com doces de confeitaria"}
        payload=_build_payload("dica","negocios","",content,{"provider":"gemini","model":"test-model"},"produtos de confeitaria para vender no Natal")
        self.assertEqual(payload["status"],"published")
        self.assertEqual(payload["topicSlug"],"negocios")
        self.assertEqual(payload["generationMeta"]["editorial"]["automated_validation"],"passed")
        self.assertEqual(payload["generationMeta"]["editorial"]["topic"],"produtos de confeitaria para vender no Natal")

    def test_sensitive_topic_detection_is_specific(self):
        self.assertFalse(_is_sensitive("como conservar espátulas de confeitaria"))
        self.assertFalse(_is_sensitive("assar a torta em temperatura do forno de 180 graus"))
        self.assertTrue(_is_sensitive("como armazenar recheios com segurança"))

    def test_detects_only_sensitive_recipe_fields_not_oven_temperature(self):
        generated={
            "steps":[{"instruction":"Asse em temperatura do forno de 180 graus."}],
            "storageNotes":"Mantenha o recheio refrigerado após o preparo."
        }
        fields=_sensitive_content_fields("receita",generated)
        self.assertEqual(list(fields),["storageNotes"])

    def test_each_sensitive_field_requires_its_own_source_citation(self):
        research=[{"url":"https://www.gov.br/anvisa/guia"}]
        self.assertTrue(_has_source_citations({"storageNotes":"Consulte https://www.gov.br/anvisa/guia"},research))
        self.assertFalse(_has_source_citations({
            "storageNotes":"Consulte https://www.gov.br/anvisa/guia",
            "tips":"Mantenha refrigerado sem referência"
        },research))
        self.assertIn("produtos de confeitaria para vender no Natal",TIP_TOPIC_POOL["negocios"])


if __name__=="__main__":
    unittest.main()
