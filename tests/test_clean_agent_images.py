from __future__ import annotations

import io
import unittest
from unittest.mock import patch

from PIL import Image

from chocolicia_agent.images import _to_webp, tip_queries, ImagePipelineError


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

    def test_rejects_vertical_photo(self):
        buffer=io.BytesIO()
        Image.new("RGB",(900,1400),(230,180,120)).save(buffer,format="JPEG")
        with self.assertRaises(ImagePipelineError):
            _to_webp(buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
