from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from PIL import Image

from chocolicia_agent.images import _to_webp, tip_queries, find_cover, ImagePipelineError


class ImagePipelineTests(unittest.TestCase):
    def test_tip_search_uses_only_title(self):
        queries=tip_queries("Como montar caixas presenteáveis")
        self.assertIn("confectionery gift boxes handmade sweets packaging", queries)
        self.assertIn("Como montar caixas presenteáveis", queries)
        self.assertEqual(len(queries), 2)

    def test_converts_horizontal_photo_to_webp_with_hash(self):
        buffer=io.BytesIO()
        Image.new("RGB",(1400,900),(230,180,120)).save(buffer,format="JPEG")
        data,meta=_to_webp(buffer.getvalue())
        self.assertEqual(meta["mime"],"image/webp")
        self.assertEqual(meta["width"],1400)
        self.assertEqual(len(meta["sha256"]),64)
        self.assertGreater(len(data),100)

    @patch("chocolicia_agent.images._public_https")
    @patch("chocolicia_agent.images._download",return_value=b"source-image")
    @patch("chocolicia_agent.images._to_webp",return_value=(b"verified-webp",{
        "width":1600,"height":1000,"mime":"image/webp","sha256":"a"*64,"bytes":512
    }))
    @patch("chocolicia_agent.images._vision")
    @patch("chocolicia_agent.images._search_pixabay")
    @patch("chocolicia_agent.images._search_pexels")
    def test_rejects_incompatible_candidates_then_accepts_matching_cover(
        self, pexels, pixabay, vision, to_webp, download, public_https
    ):
        def candidate(provider,index):
            image_host="images.pexels.com" if provider=="pexels" else "cdn.pixabay.com"
            page_host="www.pexels.com" if provider=="pexels" else "pixabay.com"
            return {
                "provider":provider,"image_url":f"https://{image_host}/{index}.jpg",
                "page_url":f"https://{page_host}/photo/{index}","author":"Autor",
                "license":"licença","license_url":"https://example.com/license",
                "attribution":"Foto por Autor","width":1600,"height":1000,"title":"caixas de doces"
            }
        pixabay.return_value=[candidate("pixabay",i) for i in range(4)]
        pexels.return_value=[candidate("pexels",1)]
        vision.side_effect=[
            {"match":False,"confidence":0.2,"composition_ok":True,"contains_people":False,"contains_text_or_logo":False}
        ]*4+[{"match":True,"confidence":0.95,"composition_ok":True,"contains_people":False,
              "contains_text_or_logo":False,"provider":"gemini"}]
        result=find_cover("Como montar caixas presenteáveis","dica")
        self.assertIn("images.pexels.com",result[0])
        self.assertEqual(result[4],"image/webp")
        self.assertEqual(vision.call_count,5)

    def test_rejects_vertical_photo(self):
        buffer=io.BytesIO()
        Image.new("RGB",(900,1400),(230,180,120)).save(buffer,format="JPEG")
        with self.assertRaises(ImagePipelineError):
            _to_webp(buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
