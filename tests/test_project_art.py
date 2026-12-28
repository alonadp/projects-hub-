import unittest
from unittest.mock import patch, AsyncMock

from app import project_art as art


class ProjectArtTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        art._cache.clear()

    def test_canonical_public_profile_drops_referral(self):
        self.assertEqual(art.public_profile("https://t.me/Gift_Kombat_Bot?start=private"), "gift_kombat_bot")
        self.assertEqual(art.public_profile("https://example.org", "https://t.me/demo_bot/app?startapp=secret"), "demo_bot")
        self.assertEqual(art.public_profile("https://example.org"), "")
        self.assertEqual(art.public_profile("https://t.me/+private"), "")

    def test_only_known_public_cdn(self):
        def html(url):
            return f'<meta property="og:image" content="{url}">'
        valid = "https://cdn4.telesco.pe/file/example.jpg"
        self.assertEqual(art.picture_url(html(valid)), valid)
        for url in ["http://cdn4.telesco.pe/file/a", "https://127.0.0.1/x",
                    "https://cdn4.telesco.pe.evil.net/x", "https://cdn4.telesco.pe:8080/x",
                    "https://user@cdn4.telesco.pe/x"]:
            self.assertEqual(art.picture_url(html(url)), "")

    async def test_cache_success_and_missing(self):
        with patch.object(art, "_fetch", AsyncMock(return_value=(b"image","image/jpeg"))) as fetch:
            self.assertEqual(await art.artwork("demo"), (b"image","image/jpeg"))
            self.assertEqual(await art.artwork("demo"), (b"image","image/jpeg"))
            self.assertEqual(fetch.await_count, 1)
        with patch.object(art, "_fetch", AsyncMock(return_value=None)) as fetch:
            self.assertIsNone(await art.artwork("notfound"))
            self.assertIsNone(await art.artwork("notfound"))
            self.assertEqual(fetch.await_count, 1)
