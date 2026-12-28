"""Проверки того, что уже ломалось. Запуск из папки проекта: python -m unittest discover tests"""
import asyncio
import os
import tempfile
import unittest
from unittest import mock

# отдельная временная база: настоящую тесты не трогают (задаётся до импорта app)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["BOT_TOKEN"] = ""

from app import check, db, ingest, check, lapsha, risk, services, starter  # noqa: E402


class Trust(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await db.init()
        for table in ("projects", "check_log", "ref_rules"):
            await db.run(f"DELETE FROM {table}")

    async def asyncTearDown(self):
        await db.close()

    def test_links_in_notifications_are_hidden(self):
        for text in ("жми https://evil.example/login", "t.me/fake_bot", "evil.com"):
            self.assertNotIn(text.split()[-1], services.hide_links(text))

    async def test_foreign_ref_is_removed(self):
        self.assertEqual((await ingest.apply_ref("https://site.example/?ref=STRANGER&id=1"))[0], "https://site.example/?id=1")

    async def test_old_projects_are_cleaned_only_on_go(self):
        for url in ("https://a.example/?ref=X#/app", "https://b.example/#/start"):
            await db.run("INSERT INTO projects(name, category, short_desc, url, status, created_at) VALUES('p','c','d',?,'approved',0)", (url,))
        urls = lambda: db.q("SELECT url FROM projects ORDER BY id")
        self.assertEqual(len(await ingest.clean_refs()), 1)
        self.assertEqual((await urls())[0]["url"], "https://a.example/?ref=X#/app")
        await ingest.clean_refs(apply=True)
        self.assertEqual([r["url"] for r in await urls()], ["https://a.example/#/app", "https://b.example/#/start"])

    async def test_failed_check_is_not_charged(self):
        with mock.patch.object(check, "_collect", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                await check.run("example.com", 5)
        self.assertEqual((await db.q1("SELECT COUNT(*) n FROM check_log"))["n"], 0)

    def test_proof_is_not_counted_twice(self):
        # три человека: каждый отметил «платит» и приложил пруф
        r = risk.compute(up=0, down=0, paid=3, unpaid=3, scam=0, proofs=3, uptime=None, online=1, verified=False,
                         url="https://site.example", domain_created=0, ssl_state=0)
        self.assertIn("3 из 6 отзывов о выплатах негативные", [x["t"] for x in r["reasons"]])

    async def test_quick_unknown_never_means_safe(self):
        with mock.patch("app.tgindex.search", new=mock.AsyncMock(return_value=[])), \
             mock.patch("app.monitor.probe", new=mock.AsyncMock(return_value=(True, 2, 200))):
            r = await check.run_quick("https://t.me/demo_bot", 5)
        self.assertEqual(r["status"], "unknown")
        self.assertTrue(r["quick"])
        self.assertIn("Подтверждённых выплат в каталоге нет", " ".join(r["facts"]))

    async def test_experience_screenshot_is_not_payout_proof(self):
        pid = await db.run("INSERT INTO projects(name,category,short_desc,url,status,created_at) VALUES('demo','tasks','d','https://t.me/demo_bot','approved',0)")
        await db.run("INSERT INTO proofs(project_id,user_id,file,kind,status,created_at) VALUES(?,5,'demo.png','experience','approved',0)", (pid,))
        self.assertEqual((await services.get_project(pid, 5))["proofs"], 0)
        await db.run("INSERT INTO proofs(project_id,user_id,file,kind,status,created_at) VALUES(?,5,'paid.png','payout','approved',0)", (pid,))
        self.assertEqual((await services.get_project(pid, 5))["proofs"], 1)

    def test_post_tricks_are_found(self):
        post = "Успей! Осталось 5 мест. Гарантированный доход $100 в день без риска. Пополни депозит от 10$ и приглашай друзей."
        keys = {x["key"] for x in lapsha.analyze(post, ["https://t.me/bot?start=ref_1"])}
        self.assertLessEqual({"hurry", "guarantee", "norisk", "easy", "deposit", "refs", "ref"}, keys)

    async def test_starter_keeps_owner_links(self):
        added = await starter.run(1)
        self.assertEqual(len(added), len(starter.PROJECTS))
        self.assertEqual(await starter.run(1), [])
        self.assertEqual(await ingest.clean_refs(), [])  # свои реф-ссылки не считаются чужими

    async def test_slow_step_does_not_lose_the_check(self):
        self.assertEqual(await check._within(0.01, asyncio.sleep(1), "нет ответа"), "нет ответа")

    def test_more_post_tricks(self):
        post = "Для вывода пригласите 5 друзей или купите VIP. Токен даст x100! Партнёр Binance. Подключи кошелек и забери дроп."
        self.assertLessEqual({"lock_out", "moon", "partner", "wallet"}, {x["key"] for x in lapsha.analyze(post)})
        self.assertEqual(lapsha.analyze("Аудитория вырастет. Размер экрана 1920x1080, версия 2.0. Не подключай кошелек незнакомым сайтам."), [])

    def test_warnings_are_not_tricks(self):
        for text in ("Мы не гарантируем доход. Никогда не вводи пароль и не отправляй сид-фразу никому.",
                     "Проект без вложений, платить комиссию для вывода не нужно.", "Сегодня в канале обзор новостей."):
            self.assertEqual(lapsha.analyze(text), [], text)


if __name__ == "__main__":
    unittest.main()
