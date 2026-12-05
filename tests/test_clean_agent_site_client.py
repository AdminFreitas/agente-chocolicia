from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from chocolicia_agent.site_client import SiteClient, SitePublishError


class SiteClientTests(unittest.TestCase):
    def setUp(self):
        self.client=SiteClient(base_url="https://www.chocolicia.site",token="test-token")
        self.payload={"agentIdempotencyKey":"chocolicia-receita-123456","title":"Teste"}

    @patch("chocolicia_agent.site_client.httpx.post")
    def test_accepts_new_publication_http_201(self, post):
        response=Mock(status_code=201,headers={})
        response.json.return_value={"id":"recipe-1","slug":"teste"}
        post.return_value=response
        result=self.client._post("/api/recipes",self.payload)
        self.assertEqual(result["http_status"],201)
        self.assertFalse(result["idempotent"])

    @patch("chocolicia_agent.site_client.httpx.post")
    def test_accepts_tip_idempotent_replay_http_200(self, post):
        response=Mock(status_code=200,headers={})
        response.json.return_value={"id":"tip-1","slug":"teste","idempotent":True}
        post.return_value=response
        result=self.client._post("/api/tips",self.payload)
        self.assertTrue(result["idempotent"])

    @patch("chocolicia_agent.site_client.httpx.post")
    def test_rejects_unconfirmed_http_200(self, post):
        response=Mock(status_code=200,headers={})
        response.json.return_value={"id":"x","slug":"teste"}
        post.return_value=response
        with self.assertRaises(SitePublishError):
            self.client._post("/api/recipes",self.payload)


if __name__=="__main__":
    unittest.main()
