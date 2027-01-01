"""Stars: только временная база SQLite и заглушки Telegram, без реальных оплат."""
import asyncio
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ["BOT_TOKEN"] = ""
from app import bot, config, db


class StarsIdempotency(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = patch.object(config, "DB_PATH", os.path.join(self.tmp.name, "test.db"))
        self.config.start()
        self.addCleanup(self.config.stop)
        self.admin = patch.object(config, "ADMIN_IDS", {10})
        self.admin.start()
        self.addCleanup(self.admin.stop)
        self.fake_bot = AsyncMock()
        self.mock_bot = patch.object(bot, "bot", self.fake_bot)
        self.mock_bot.start()
        self.addCleanup(self.mock_bot.stop)
        await db.init()
        self.addAsyncCleanup(db.close)
        self.now = int(time.time())
        for uid in (10, 20, 30):
            await db.run("INSERT INTO users(id,first_name,created_at) VALUES(?,?,?)",
                         (uid, "Тест", self.now))
        self.pid = await db.run(
            "INSERT INTO projects(name,category,short_desc,url,status,created_at) VALUES(?,?,?,?,?,?)",
            ("Demo", "tasks", "Тестовая карточка", "https://example.com", "approved", self.now)
        )

    async def purchased(self, charge_id):
        return await db.q("SELECT * FROM payments WHERE charge_id=? ORDER BY id", (charge_id,))

    async def user(self, uid=20):
        return await db.q1("SELECT * FROM users WHERE id=?", (uid,))

    async def project(self):
        return await db.q1("SELECT * FROM projects WHERE id=?", (self.pid,))

    def message(self, charge_id, kind="pro", pid=None, uid=20, stars=None):
        return SimpleNamespace(
            successful_payment=SimpleNamespace(invoice_payload=f"{kind}:{pid or 0}",
                                               total_amount=config.PRICES[kind] if stars is None else stars,
                                               telegram_payment_charge_id=charge_id),
            from_user=SimpleNamespace(id=uid, first_name="Тест"),
            answer=AsyncMock(),
        )

    async def test_same_charge_sequential(self):
        await bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "same")
        first = (await self.user())["pro_until"]
        await bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "same")
        self.assertEqual(len(await self.purchased("same")), 1)
        self.assertEqual((await self.user())["pro_until"], first)

    async def test_same_charge_concurrent(self):
        await asyncio.gather(*(
            bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "parallel") for _ in range(3)
        ))
        self.assertEqual(len(await self.purchased("parallel")), 1)
        until = (await self.user())["pro_until"]
        self.assertTrue(self.now + 30*86400 <= until < self.now + 31*86400)

    async def test_distinct_pro_charges_extend_separately(self):
        old = self.now + 9*86400
        await db.run("UPDATE users SET pro_until=? WHERE id=20", (old,))
        await asyncio.gather(*(
            bot.apply_purchase(20, "pro", None, config.PRICES["pro"], charge)
            for charge in ("first", "second")
        ))
        self.assertEqual((await self.user())["pro_until"], old + 60*86400)
        self.assertEqual(len(await self.purchased("first")), 1)
        self.assertEqual(len(await self.purchased("second")), 1)
        self.assertEqual((await self.user(30))["pro_until"], 0)

    async def test_feature7_and_feature30_apply_once(self):
        expiry = self.now + 86400
        await db.run("UPDATE projects SET featured_until=? WHERE id=?", (expiry, self.pid))
        before = await self.project()
        for kind, days in (("feature7", 7), ("feature30", 30)):
            for _ in range(2):
                await bot.got_payment(self.message(kind, kind, self.pid))
            expiry += days*86400
            self.assertEqual((await self.project())["featured_until"], expiry)
            rows = await self.purchased(kind)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["stars"], config.PRICES[kind])
        after = await self.project()
        self.assertEqual({k: v for k, v in before.items() if k != "featured_until"},
                         {k: v for k, v in after.items() if k != "featured_until"})
        self.assertEqual(self.fake_bot.send_message.await_count, 2)  # две продажи, не четыре
        self.assertEqual((await self.user())["pro_until"], 0)

    async def test_verify_notification_after_commit_and_refunded_replay(self):
        # Мок проверяет внешним соединением, что и оплата, и заявка уже зафиксированы.
        observed = []

        async def committed(*args, **kwargs):
            observed.append((len(await self.purchased("verify")),
                             (await self.project())["verify_requested"]))

        self.fake_bot.send_message.side_effect = committed
        msg = self.message("verify", "verify", self.pid)
        await bot.got_payment(msg)
        self.assertEqual(self.fake_bot.send_message.await_count, 2)  # заявка и продажа
        self.assertEqual(observed, [(1, 1), (1, 1)])
        await bot.got_payment(self.message("verify", "verify", self.pid))
        self.assertEqual(self.fake_bot.send_message.await_count, 2)
        self.fake_bot.send_message.side_effect = None
        # Имитируем уже обработанный администратором возврат, не вызывая возврат.
        await db.run("UPDATE payments SET status='refunded' WHERE charge_id='verify'")
        await db.run("UPDATE projects SET verify_requested=0 WHERE id=?", (self.pid,))
        duplicate = self.message("verify", "verify", self.pid)
        await bot.got_payment(duplicate)
        self.assertEqual(self.fake_bot.send_message.await_count, 2)
        self.assertEqual((await self.project())["verify_requested"], 0)
        self.assertEqual((await self.purchased("verify"))[0]["status"], "refunded")
        self.assertEqual(len(await self.purchased("verify")), 1)
        self.assertIn("уже обработана", duplicate.answer.await_args.args[0])
        self.fake_bot.refund_star_payment.assert_not_awaited()

    async def test_legacy_duplicates_and_refunded_rows_remain(self):
        # Существующая база может содержать дубли с одинаковым ID либо пустые ID.
        # Миграция не нужна, история и уже начисленное не меняются.
        for charge, status in (("legacy", "paid"), ("legacy", "refunded"), ("", "paid"), ("", "paid")):
            await db.run("INSERT INTO payments(user_id,kind,stars,charge_id,status,ts) VALUES(?,?,?,?,?,?)",
                         (20, "pro", config.PRICES["pro"], charge, status, self.now))
        await db.run("UPDATE users SET pro_until=? WHERE id=20", (self.now + 60*86400,))
        before = await db.q("SELECT * FROM payments ORDER BY id")
        first = (await self.user())["pro_until"]
        await bot.got_payment(self.message("legacy"))
        self.assertEqual(await db.q("SELECT * FROM payments ORDER BY id"), before)
        self.assertEqual((await self.user())["pro_until"], first)
        self.fake_bot.send_message.assert_not_awaited()

    async def test_conflicting_duplicate_and_invalid_input(self):
        await bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "known")
        original = await self.purchased("known")
        for uid, kind, pid, stars, charge in (
            (30, "pro", None, config.PRICES["pro"], "known"),
            (20, "pro", None, config.PRICES["pro"] + 1, "known"),
            (20, "feature7", self.pid, config.PRICES["feature7"], "known"),
            (20, "pro", None, config.PRICES["pro"], ""),
            (20, "pro", None, config.PRICES["pro"], "  "),
            (20, "not-a-product", self.pid, 1, "bad-kind"),
            (20, "feature7", None, config.PRICES["feature7"], "bad-project"),
            (20, "feature7", 999, config.PRICES["feature7"], "missing-project"),
            (999, "pro", None, config.PRICES["pro"], "missing-user"),
            (20, "pro", None, 0, "bad-amount"),
        ):
            with self.subTest(charge=charge, uid=uid, kind=kind, stars=stars):
                with self.assertRaises(ValueError):
                    await bot.apply_purchase(uid, kind, pid, stars, charge)
        self.assertEqual(await db.q("SELECT * FROM payments ORDER BY id"), original)
        self.assertEqual((await self.user(30))["pro_until"], 0)
        self.assertEqual((await self.project())["featured_until"], 0)
        self.fake_bot.send_message.assert_not_awaited()
        # Обработчик сообщения даёт общий ответ, не раскрывает конфликт.
        msg = self.message("known", uid=30)
        with self.assertLogs("bot", level="ERROR"):
            await bot.got_payment(msg)
        self.assertIn("возникла ошибка", msg.answer.await_args.args[0])
        self.assertNotIn("повторного платежа", msg.answer.await_args.args[0])
        self.fake_bot.send_message.assert_not_awaited()

    async def test_rollback_and_retry_through_payment_handler(self):
        # Триггер прерывает UPDATE после INSERT, так что без транзакции
        # оплата уже записалась бы. После снятия сбоя тот же charge применится.
        await db.run("""CREATE TRIGGER test_abort_pro BEFORE UPDATE OF pro_until ON users
                      BEGIN SELECT RAISE(ABORT, 'test only'); END""")
        broken = self.message("retry")
        with self.assertLogs("bot", level="ERROR"):
            await bot.got_payment(broken)
        self.assertEqual(await self.purchased("retry"), [])
        self.assertEqual((await self.user())["pro_until"], 0)
        self.assertIn("возникла ошибка", broken.answer.await_args.args[0])
        self.fake_bot.send_message.assert_not_awaited()
        await db.run("DROP TRIGGER test_abort_pro")
        good = self.message("retry")
        await bot.got_payment(good)
        self.assertEqual(len(await self.purchased("retry")), 1)
        until = (await self.user())["pro_until"]
        self.assertTrue(self.now + 30*86400 <= until < self.now + 31*86400)
        self.assertIn("PRO активирован", good.answer.await_args.args[0])
        self.fake_bot.send_message.assert_awaited_once()
        await bot.got_payment(self.message("retry"))
        self.fake_bot.send_message.assert_awaited_once()
        self.assertEqual((await self.user())["pro_until"], until)

    async def test_network_failure_after_commit_does_not_reapply(self):
        self.fake_bot.send_message.side_effect = RuntimeError("test network interruption")
        await bot.got_payment(self.message("network", "verify", self.pid))
        self.assertEqual(len(await self.purchased("network")), 1)
        self.assertEqual((await self.project())["verify_requested"], 1)
        self.assertEqual(self.fake_bot.send_message.await_count, 2)
        self.fake_bot.send_message.side_effect = None
        await bot.got_payment(self.message("network", "verify", self.pid))
        self.assertEqual(self.fake_bot.send_message.await_count, 2)
        self.assertEqual(len(await self.purchased("network")), 1)

    async def test_purchase_and_verification_permissions_and_prices(self):
        # Настоящий локальный API создания счёта, но Telegram заменён заглушкой.
        import httpx
        from app.main import app
        self.fake_bot.create_invoice_link.return_value = "https://example.com/invoice"
        await db.run("UPDATE projects SET owner_id=20 WHERE id=?", (self.pid,))
        with patch("app.api.bot", self.fake_bot), patch.object(config, "DEV_MODE", True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://localhost") as c:
                async def pay(uid, kind, pid=None):
                    return await c.post("/api/pay", json={"kind": kind, "project_id": pid},
                                        headers={"X-Dev-User": str(uid)})

                forbidden = await pay(30, "feature7", self.pid)
                self.assertEqual(forbidden.status_code, 403)
                self.fake_bot.create_invoice_link.assert_not_awaited()
                for uid, kind, pid in ((30, "pro", None), (20, "feature7", self.pid),
                                       (10, "feature30", self.pid), (20, "verify", self.pid)):
                    response = await pay(uid, kind, pid)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["stars"], config.PRICES[kind])
                    kwargs = self.fake_bot.create_invoice_link.await_args.kwargs
                    self.assertEqual(kwargs["currency"], "XTR")
                    self.assertEqual(kwargs["payload"], f"{kind}:{pid or 0}")
                    self.assertEqual(kwargs["prices"][0].amount, config.PRICES[kind])
        self.assertEqual(await db.q("SELECT * FROM payments"), [])  # одна выдача счёта не покупка
        await bot.apply_purchase(20, "verify", self.pid, config.PRICES["verify"], "badge")
        unauthorized = SimpleNamespace(from_user=SimpleNamespace(id=20),
                                       data=f"ver:ap:{self.pid}", answer=AsyncMock())
        await bot.cb_verify(unauthorized)
        unauthorized.answer.assert_awaited_once_with("Нет доступа", show_alert=True)
        self.assertEqual((await self.project())["verify_requested"], 1)
        self.assertEqual((await self.project())["verified"], 0)
        authorized = SimpleNamespace(from_user=SimpleNamespace(id=10),
                                     data=f"ver:ap:{self.pid}", answer=AsyncMock(),
                                     message=SimpleNamespace(photo=None, html_text="Тест",
                                                             edit_text=AsyncMock()))
        await bot.cb_verify(authorized)
        self.assertEqual((await self.project())["verify_requested"], 0)
        self.assertEqual((await self.project())["verified"], 1)
        # Повтор уже принятой заявки не открывает её снова.
        await bot.got_payment(self.message("badge", "verify", self.pid))
        self.assertEqual((await self.project())["verify_requested"], 0)
        self.assertEqual((await self.project())["verified"], 1)


    async def test_concurrent_handler_delivery_notifies_once(self):
        messages = [self.message("parallel-verify", "verify", self.pid) for _ in range(5)]
        await asyncio.gather(*(bot.got_payment(msg) for msg in messages))
        self.assertEqual(len(await self.purchased("parallel-verify")), 1)
        self.assertEqual((await self.project())["verify_requested"], 1)
        sent = [call.args[1] for call in self.fake_bot.send_message.await_args_list]
        self.assertEqual(sum("Запрос значка" in x for x in sent), 1)
        self.assertEqual(sum("💰" in x for x in sent), 1)
        self.assertEqual(len(sent), 2)
        self.assertEqual(sum("уже обработана" in msg.answer.await_args.args[0]
                             for msg in messages), 4)

    async def test_cancellation_after_insert_rolls_back(self):
        # Отмена между INSERT и UPDATE не оставляет запись о применённой оплате.
        import aiosqlite
        original_execute = aiosqlite.Connection.execute

        def cancel_on_update(conn, sql, *args, **kwargs):
            if sql.startswith("UPDATE users SET pro_until"):
                async def cancelled():
                    raise asyncio.CancelledError()
                return cancelled()
            return original_execute(conn, sql, *args, **kwargs)

        with patch.object(aiosqlite.Connection, "execute", cancel_on_update):
            with self.assertRaises(asyncio.CancelledError):
                await bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "cancelled")
        self.assertEqual(await self.purchased("cancelled"), [])
        self.assertEqual((await self.user())["pro_until"], 0)
        await bot.apply_purchase(20, "pro", None, config.PRICES["pro"], "cancelled")
        self.assertEqual(len(await self.purchased("cancelled")), 1)
        self.assertGreater((await self.user())["pro_until"], self.now)
