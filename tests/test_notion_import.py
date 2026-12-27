import csv
import io
import os
import tempfile
import unittest
import httpx
import zipfile
from unittest.mock import AsyncMock, patch

from app import config, db, notion_import


def export(rows):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Проект", "Дата поста", "Пост", "Раздел", "Ссылка"])
    w.writerows(rows)
    return out.getvalue().encode("utf-8-sig")


class NotionParse(unittest.TestCase):
    def test_zip_prefers_all_and_orders_recent(self):
        z = io.BytesIO()
        a = ["Old", "December 1, 2026", "https://t.me/source/1", "Сайт", "https://example.org/?ref=old"]
        b = ["New", "December 25, 2026", "https://t.me/source/2", "Бот / игра", "https://t.me/demo_bot?start=abc"]
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("view.csv", export([a]))
            f.writestr("view_all.csv", export([a, b]))
        r = notion_import.parse_export(z.getvalue())
        self.assertEqual([x["name"] for x in r], ["New", "Old"])
        self.assertEqual(r[0]["url"], b[-1])
        self.assertEqual(notion_import._target(b[-1])[0], "https://t.me/demo_bot")

    def test_bad_columns_and_dangerous_url(self):
        with self.assertRaises(ValueError):
            notion_import.parse_export(b"name,url\nhello,world")
        r = notion_import.parse_export(export([["Bad", "", "", "Сайт", "https://admin:pass@example.org"]]))
        self.assertFalse(r[0]["valid"])

    def test_report_formula(self):
        r = {"name": "=1+1", "category": "Сайт", "date": "", "source": "", "state": "invalid", "reason": "x"}
        data = notion_import.report_csv([r]).decode("utf-8-sig")
        self.assertIn("'=1+1", data)


class NotionRun(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.patch = patch.object(config, "DB_PATH", os.path.join(self.dir.name, "test.db"))
        self.patch.start()
        await db.init()

    async def asyncTearDown(self):
        await db.close()
        self.patch.stop()
        self.dir.cleanup()

    async def test_idempotent_pending_not_approved_exact_ref(self):
        rows = notion_import.parse_export(export([
            ["Good", "2026-12-25", "https://t.me/source/1", "Бот / игра", "https://t.me/demo_bot?start=myref"],
            ["Duplicate", "2026-12-24", "", "Бот / игра", "https://telegram.me/demo_bot?start=other"],
            ["Risk", "2026-12-23", "", "Сайт", "https://unsafe.example"],
            ["Unknown", "2026-12-22", "", "Сайт", "https://offline.example"],
            ["Bank", "2026-12-21", "", "Банк", "https://bank.example"],
            ["Card", "2026-11-22", "", "Криптокарта", "https://t.me/cryptocard_bot?start=mine"],
        ]))
        async def probe(_client, target):
            if "offline" in target:
                return False, None, None
            return True, 10, 200
        async def local_hit(host):
            return host if "unsafe" in host else None
        client_factory = httpx.AsyncClient
        with patch("app.notion_import.siteinfo._public_ip",return_value=True), patch("app.notion_import.monitor.probe", side_effect=probe), patch("app.notion_import.blocklist.local_hit", side_effect=local_hit), patch("app.notion_import.httpx.AsyncClient", side_effect=lambda: client_factory(transport=httpx.MockTransport(lambda req: httpx.Response(200)))):
            result = await notion_import.run(rows, 10)
            self.assertEqual({r["name"]: r["state"] for r in result},
                             {"Good": "pending", "Duplicate": "duplicate", "Risk": "risk", "Unknown": "manual_pending", "Bank": "manual_pending", "Card": "manual_pending"})
            again = await notion_import.run(rows, 10)
        saved = await db.q("SELECT * FROM projects")
        self.assertEqual(len(saved), 4)
        by_name = {x["name"]:x for x in saved}
        self.assertTrue(all(x["status"] == "pending" and x["verified"] == 0 for x in saved))
        self.assertEqual(by_name["Good"]["checked"], "Публичная страница отвечает. Выплаты не подтверждены.")
        self.assertEqual(by_name["Good"]["url"], "https://t.me/demo_bot?start=myref")
        self.assertIsNone(by_name["Unknown"]["online"])
        self.assertEqual(by_name["Bank"]["category"],"banks")
        self.assertEqual(by_name["Card"]["category"],"crypto_cards")
        self.assertEqual(by_name["Card"]["url"],"https://t.me/cryptocard_bot?start=mine")
        self.assertEqual({x["name"] for x in await notion_import.review_queue("cards")},{"Bank","Card"})
        self.assertEqual({x["name"] for x in await notion_import.review_queue("uncertain")},{"Bank","Card","Unknown"})
        self.assertEqual((await db.q1("SELECT link FROM ref_rules WHERE key='t.me/demo_bot'"))["link"], by_name["Good"]["url"])
        self.assertEqual(next(r for r in again if r["name"] == "Good")["state"], "pending_existing")

    async def test_reimport_replaces_existing_links_and_rules_without_publishing(self):
        from app import ingest
        async def add(url, status="pending", tg="", original=""):
            return await db.run("INSERT INTO projects(name,category,short_desc,url,status,created_at,tg_url,ref_orig) VALUES('p','c','d',?,?,1,?,?)",
                                (url,status,tg,original))
        old = "https://t.me/demo_bot?start=foreign"
        mine = "https://t.me/demo_bot?start=MY-CODE"
        first = await add(old, "approved", old, old)
        second = await add(old, "pending", "https://t.me/demo_news", old)
        rejected = await add(old, "rejected")
        different = await add("https://t.me/demo_bot/app?startapp=other")
        w1 = await add("https://example.org/game1?ref=foreign")
        w2 = await add("https://example.org/game2?ref=other")
        await db.run("INSERT INTO ref_rules(key,link) VALUES(?,?)", ("t.me/demo_bot",old))
        rows = notion_import.parse_export(export([
            ["Demo","2026-12-25","","Бот / игра",mine],
            ["Old demo","2026-12-24","","Бот / игра",old],
            ["Game","2026-12-23","","Сайт","https://example.org/game1?ref=mine"],
        ]))
        client_factory = httpx.AsyncClient
        async def good(*args):
            return {"state":"reachable","reason":"public page responds","mentions":0}
        with patch("app.notion_import._audit", side_effect=good) as audit, patch("app.notion_import.httpx.AsyncClient", side_effect=lambda: client_factory(transport=httpx.MockTransport(lambda req: httpx.Response(200)))):
            r = await notion_import.run(rows,10)
            self.assertEqual(audit.call_count,2)
            again = await notion_import.run(rows,10)
        self.assertEqual([x["state"] for x in r], ["approved","duplicate","pending_existing"])
        self.assertEqual([x.get("ref_fixed",0) for x in r], [2,0,1])
        self.assertEqual([x["state"] for x in again], ["approved","duplicate","pending_existing"])
        self.assertEqual([x["id"] for x in await notion_import.review_queue()], [w1])
        saved = {x["id"]:x for x in await db.q("SELECT * FROM projects")}
        self.assertEqual(saved[first]["url"],mine)
        self.assertEqual(saved[first]["tg_url"],mine)
        self.assertEqual(saved[first]["status"],"approved")
        self.assertEqual(saved[second]["url"],mine)
        self.assertEqual(saved[second]["tg_url"],"https://t.me/demo_news")
        self.assertEqual(saved[second]["status"],"pending")
        self.assertEqual(saved[second]["ref_orig"],"")
        self.assertEqual(saved[rejected]["url"],old)
        self.assertEqual(saved[different]["url"],"https://t.me/demo_bot/app?startapp=other")
        self.assertEqual(saved[w1]["url"],"https://example.org/game1?ref=mine")
        self.assertEqual(saved[w2]["url"],"https://example.org/game2?ref=other")
        self.assertEqual((await ingest.apply_ref(old))[0],mine)
        self.assertEqual((await ingest.apply_ref("https://example.org/game1?ref=bad"))[0],"https://example.org/game1?ref=mine")
        self.assertEqual((await ingest.apply_ref("https://example.org/game2?ref=bad"))[0],"https://example.org/game2")

    async def test_old_reachable_page_without_recent_evidence_is_uncertain(self):
        r = notion_import.parse_export(export([["Old","2025-09-01","","Бот / игра","https://t.me/old_bot"]]))[0]
        with patch("app.notion_import.monitor.probe", new_callable=AsyncMock, return_value=(True, 10, 200)), patch("app.notion_import.tgindex.search", new_callable=AsyncMock, return_value=[]):
            self.assertEqual((await notion_import._audit(None,r))["state"], "uncertain")

    async def test_recent_negative_and_owner_excluded(self):
        r = notion_import.parse_export(export([["Test", "2026-12-25", "https://t.me/source/1", "Бот / игра", "https://t.me/demo_bot"]]))[0]
        import time
        msg = {"text": "@demo_bot не платит уже несколько дней, вывод не пришел", "chan": "@source", "url": "https://t.me/source/1", "ts": int(time.time())}
        with patch("app.notion_import.monitor.probe", new_callable=AsyncMock, return_value=(True, 10, 200)), patch("app.notion_import.tgindex.search", new_callable=AsyncMock, return_value=[msg]):
            self.assertEqual((await notion_import._audit(None, r))["state"], "reachable")
        msg.update(chan="@independent",url="https://t.me/independent/2")
        with patch("app.notion_import.monitor.probe", new_callable=AsyncMock, return_value=(True, 10, 200)), patch("app.notion_import.tgindex.search", new_callable=AsyncMock, return_value=[msg]):
            self.assertEqual((await notion_import._audit(None, r))["state"], "risk")
