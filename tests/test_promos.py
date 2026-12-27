import os
import tempfile
import asyncio
import time
import unittest
from unittest.mock import patch, AsyncMock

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

    async def test_target_search_excludes_unrelated_projects(self):
        now = int(time.time())
        posts = [
            ("demo_channel", 1, now, "PONSCAT gift code: CAT2026 https://t.me/ponscatbot"),
            ("other_channel", 2, now, "OtherCat promo: OTHER2026 https://t.me/othercatbot"),
            ("similar_channel", 3, now, "Ponscatbot2 promo: FAKE2026 https://t.me/ponscatbot2"),
            ("old_channel", 4, now - 30 * 86400, "PONSCAT promo: OLD2026"),
            ("mixed_channel", 5, now, "PONSCAT https://t.me/ponscatbot OtherCat gift code: WRONG22 https://t.me/othercatbot"),
            ("named_channel", 6, now, "PONSCAT промо: CATGIFT"),
            ("named_channel", 7, now, "OtherCat promo: WRONG33. PONSCAT упоминается https://t.me/othercatbot"),
        ]
        for channel, mid, ts, text in posts:
            await db.run("INSERT INTO tg_index(username,mid,ts,text,links,blob) VALUES(?,?,?,?,?,?)",
                         (channel, mid, ts, text, "", text.lower()))
        result = await radar.search_promos("PONSCAT", public=False)
        self.assertEqual({r["code"] for r in result["promos"]}, {"CAT2026", "CATGIFT"})
        exact = await radar.search_promos("@ponscatbot", public=False)
        self.assertEqual({r["code"] for r in exact["promos"]}, {"CAT2026"})

    async def test_named_apps_and_optional_free_public_search(self):
        now = int(time.time())
        with patch("app.userbot.CLIENT", object()), patch("app.webintel._public_posts", new_callable=AsyncMock) as search:
            search.return_value = [
                ("gift code: APPGAME", "https://t.me/example_bot/one", "demo_channel", 10, 1, now),
                ("gift code: OTHERGAME", "https://t.me/example_bot/one2", "demo_channel", 11, 1, now),
                ("gift code: OTHERGAME", "https://t.me/example_bot/two", "demo_channel", 12, 1, now),
            ]
            report = await radar.search_promos("https://t.me/example_bot/one", web=False)
            self.assertEqual([r["code"] for r in report["promos"]], ["APPGAME"])
            self.assertTrue(all(c.kwargs["free_only"] for c in search.await_args_list))

    async def test_giftkombat_variants_and_real_post_style(self):
        now = int(time.time())
        text = "🔑Шифр для Gift Kombat\nШифр на сегодня : `123450`\nПромокод для подписчиков : `EXAMPLE12-115631`\nhttps://t.me/gift_kombat_bot?startapp=123"
        await db.run("INSERT INTO tg_index(username,mid,ts,text,links,blob) VALUES(?,?,?,?,?,?)",
                     ("demo_channel", 80, now, text, "", text.lower()))
        for q in ("giftkombat", "Gift Kombat", "@gift_kombat_bot"):
            r = await radar.search_promos(q, public=False)
            self.assertEqual({x["code"]: x["kind"] for x in r["promos"]}, {"EXAMPLE12-115631": "promo", "123450": "cipher"})

    async def test_web_fallback_extracts_real_post_and_excludes_unrelated(self):
        from datetime import datetime, timezone
        stamp = datetime.now(timezone.utc).isoformat()
        html = f"""<div class="tgme_widget_message" data-post="demo_channel/99">
            <div class="tgme_widget_message_text">Gift Kombat<br>Промокод для подписчиков: <code>EXAMPLE2026-15</code><br><a href="https://t.me/gift_kombat_bot?startapp=77">Играть</a></div>
            <time datetime="{stamp}"></time></div>
            <div class="tgme_widget_message" data-post="demo_channel/100">
            <div class="tgme_widget_message_text">OtherGame<br>Promo code: <code>NOTMINE2026</code><a href="https://t.me/other_game_bot">Play</a></div>
            <time datetime="{stamp}"></time></div>"""
        with patch("app.userbot.CLIENT", None), patch("app.webintel._search", new_callable=AsyncMock) as search, patch("app.siteinfo.fetch_html", new_callable=AsyncMock) as fetch:
            search.return_value = [{"href":"https://t.me/s/demo_channel?before=101"}, {"href":"https://evil.example/x"}]
            fetch.return_value = html
            r = await radar.search_promos("giftkombat")
            self.assertEqual([x["code"] for x in r["promos"]], ["EXAMPLE2026-15"])
            self.assertEqual(r["promos"][0]["source"], "https://t.me/demo_channel/99")
            self.assertEqual(r["web_pages"], 1)
            self.assertTrue(all(c.args[0].startswith("https://t.me/s/") for c in fetch.await_args_list))

    async def test_local_codes_do_not_wait_for_network(self):
        now = int(time.time())
        text = "Gift Kombat gift code: CATLOCAL-115631 https://t.me/gift_kombat_bot"
        await db.run("INSERT INTO tg_index(username,mid,ts,text,links,blob) VALUES(?,?,?,?,?,?)",
                     ("demo_channel", 100, now, text, "", text.lower()))
        with patch("app.radar._web_promo_posts", new_callable=AsyncMock) as web, patch("app.userbot.CLIENT", object()), patch("app.webintel._public_posts", new_callable=AsyncMock) as public:
            r = await radar.search_promos("Gift Kombat")
            self.assertEqual([x["code"] for x in r["promos"]], ["CATLOCAL-115631"])
            web.assert_not_awaited()
            public.assert_not_awaited()

    async def test_network_degrades_gracefully_at_deadline(self):
        local = {"query":"Nothing", "checked":0,"promos":[],"public_attempted":False,"web_pages":0}
        async def slow(raw, limit, *, public, web):
            if not public:
                return local
            await asyncio.sleep(30)
        with patch("app.radar._search_promos", side_effect=slow), patch.object(radar,"PROMO_NETWORK_TIMEOUT",0.02):
            r = await asyncio.wait_for(radar.search_promos("Nothing"),timeout=1.0)
            self.assertEqual(r["promos"], [])
            self.assertTrue(r["network_timeout"])
