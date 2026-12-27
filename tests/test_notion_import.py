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
        ]))
        async def probe(_client, target):
            if "offline" in target:
                return False, None, None
            return True, 10, 200
        async def local_hit(host):
            return host if "unsafe" in host else None
        client_factory = httpx.AsyncClient
        with patch("app.notion_import.monitor.probe", side_effect=probe), patch("app.notion_import.blocklist.local_hit", side_effect=local_hit), patch("app.notion_import.httpx.AsyncClient", side_effect=lambda: client_factory(transport=httpx.MockTransport(lambda req: httpx.Response(200)))):
            result = await notion_import.run(rows, 10)
            self.assertEqual({r["name"]: r["state"] for r in result},
                             {"Good": "pending", "Duplicate": "duplicate", "Risk": "risk", "Unknown": "uncertain", "Bank": "manual"})
            again = await notion_import.run(rows, 10)
        saved = await db.q("SELECT * FROM projects")
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["status"], "pending")
        self.assertEqual(saved[0]["verified"], 0)
        self.assertEqual(saved[0]["checked"], "Публичная страница отвечает. Выплаты не подтверждены.")
        self.assertEqual(saved[0]["url"], "https://t.me/demo_bot?start=myref")
        self.assertEqual((await db.q1("SELECT link FROM ref_rules"))["link"], saved[0]["url"])
        self.assertEqual(next(r for r in again if r["name"] == "Good")["state"], "duplicate")

    async def test_recent_negative_and_owner_excluded(self):
        r = notion_import.parse_export(export([["Test", "2026-12-25", "https://t.me/source/1", "Бот / игра", "https://t.me/demo_bot"]]))[0]
        import time
        msg = {"text": "@demo_bot не платит уже несколько дней, вывод не пришел", "chan": "@source", "url": "https://t.me/source/1", "ts": int(time.time())}
        with patch("app.notion_import.monitor.probe", new_callable=AsyncMock, return_value=(True, 10, 200)), patch("app.notion_import.tgindex.search", new_callable=AsyncMock, return_value=[msg]):
            self.assertEqual((await notion_import._audit(None, r))["state"], "reachable")
        msg.update(chan="@independent",url="https://t.me/independent/2")
        with patch("app.notion_import.monitor.probe", new_callable=AsyncMock, return_value=(True, 10, 200)), patch("app.notion_import.tgindex.search", new_callable=AsyncMock, return_value=[msg]):
            self.assertEqual((await notion_import._audit(None, r))["state"], "risk")
