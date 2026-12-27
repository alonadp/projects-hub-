import os
import tempfile
import time
import unittest
from unittest.mock import patch

from app import config, db, radar

class PromoExtractor(unittest.TestCase):
    def test_keywords_and_codes(self):
        examples = [
            ("Промо: CAT2026", "CAT2026"), ("Промокод: `welcome`", "welcome"),
            ("promocode DOG-7", "DOG-7"), ("Code: GIFT77", "GIFT77"),
            ("Gift code: winter", "winter"), ("redeem code 🎁 SNOW4", "SNOW4"),
            ("Coupon: BONUS25.", "BONUS25"), ("Подарунковий код: ZIMA12", "ZIMA12"),
            ("код активации: 456789", "456789"), ("bonus code: WELCOME", "WELCOME"),
        ]
        for text, code in examples:
            with self.subTest(text=text):
                self.assertEqual([x["code"] for x in radar.find_codes(text)], [code])

    def test_no_false_codes(self):
        texts = ["Промокоды будут завтра. START123", "промо для нового проекта CAT123",
                 "Код подтверждения: 123456", "Verification code: 123456", "code: https://example.com",
                 "промокод: 10 USDT", "promo: 123456 USDT", "promo: expired",
                 "promo: example.com", "code: 2026.12.27"]
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(radar.find_codes(text), [])

class PromoStore(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.p = patch.object(config, "DB_PATH", os.path.join(self.d.name, "test.db"))
        self.p.start()
        await db.init()

    async def asyncTearDown(self):
        await db.close()
        self.p.stop()
        self.d.cleanup()

    async def test_source_freshness_and_legacy_rows(self):
        now = int(time.time())
        for channel, mid, ts, text in [
            ("demo_channel", 7, now, "Gift code: CAT2026 https://t.me/example_bot?start=123"),
            ("old_channel", 8, now - 30 * 86400, "promo: OLD2026"),
            ("spam_channel", 9, now, "Verification code: 123456"),
            ("two_channel", 10, now, "gift code: OTHER12 https://t.me/a_bot https://t.me/b_bot"),
        ]:
            await db.run("INSERT INTO tg_index(username,mid,ts,text,links,blob) VALUES(?,?,?,?,?,?)",
                         (channel, mid, ts, text, "", text.lower()))
        await db.run("INSERT INTO promo_codes(code,service,url,context,first_ts,last_ts,chans,src) VALUES(?,?,?,?,?,?,?,?)",
                     ("LEGACY","", "", "legacy", now, now, 1, "demo_channel"))
        self.assertEqual(await radar.collect_promos(), 2)
        rows = {r["code"]: r for r in await radar.promo_list()}
        self.assertEqual(set(rows), {"CAT2026", "OTHER12"})
        self.assertEqual(rows["CAT2026"]["source"], "https://t.me/demo_channel/7")
        self.assertNotIn("start=", rows["CAT2026"]["url"])
        self.assertEqual(rows["OTHER12"]["service"], "")
