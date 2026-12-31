"""Admin catalogue changes, separation and rollback. Isolated test SQLite only."""
import os
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
import httpx

os.environ["BOT_TOKEN"] = ""
from app import config, db, jobs
from app.main import app


class AdminProjects(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.patches=[patch.object(config,"DB_PATH",os.path.join(self.dir.name,"test.db")),
                      patch.object(config,"DEV_MODE",True),patch.object(config,"ADMIN_IDS",{10}),
                      patch("app.api.approve_project",new=AsyncMock(side_effect=self.approve))]
        for p in self.patches:p.start()
        await db.init()
        self.c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://localhost")
        self.body={"name":"Demo","category":"tasks","short_desc":"Demo tasks","url":"https://t.me/demo_bot?start=owner","tg_url":"","description":"Terms"}
        for u in (10,20):await self.q(u,"GET","/api/me")
        self.pid=(await self.q(10,"POST","/api/projects",self.body))["id"]

    async def approve(self,pid):
        await db.run("UPDATE projects SET status='approved' WHERE id=?",(pid,))

    async def asyncTearDown(self):
        await self.c.aclose();await db.close()
        for p in reversed(self.patches):p.stop()
        self.dir.cleanup()

    async def q(self,uid,method,path,body=None,status=200):
        r=await self.c.request(method,path,json=body,headers={"X-Dev-User":str(uid)})
        self.assertEqual(r.status_code,status,r.text)
        return r.json()

    async def test_public_promo_feed_without_sources_or_moderation(self):
        now=int(time.time())
        for code,service,age in [('NEW7','t.me/example_bot',0),('OLD7','t.me/example_bot',8*86400),('OTHER','t.me/unrelated_bot',100)]:
            await db.run("INSERT INTO promo_codes(code,service,url,context,first_ts,last_ts,chans,src) VALUES(?,?,?,?,?,?,?,?)",
                         (code,service,'https://t.me/example_bot?start=someone','Чужой пост',now-age,now-age,3,'https://t.me/foreign_channel/5'))
        r=await self.q(20,'GET','/api/promos')
        self.assertEqual([p['code'] for p in r['promos']],['NEW7','OTHER'])
        self.assertTrue(all(set(p)=={'code','service','last_ts'} for p in r['promos']))
        r=await self.q(20,'GET','/api/promos?q=@example_bot')
        self.assertEqual([p['code'] for p in r['promos']],['NEW7','OLD7'])
        self.assertNotIn('foreign_channel',str(r))
        await self.q(20,'GET','/api/radar',status=403)
        await self.q(20,'POST','/api/radar/run',status=403)
        await self.q(10,'GET','/api/radar')

    async def test_manual_owner_submission_reuses_pending_and_keeps_referral(self):
        pending=await db.run("INSERT INTO projects(name,category,short_desc,url,status,created_at) VALUES('Candidate','tasks','Old description','https://t.me/new_bot?start=stranger','pending',0)")
        body={**self.body,"name":"Owner's project","url":"https://t.me/new_bot?start=owner_123"}
        await self.q(20,"POST","/api/projects",body,403)
        r=await self.q(10,"POST","/api/projects",body)
        self.assertEqual(r,{"id":pending,"status":"approved"})
        p=await self.q(20,"GET",f"/api/projects/{pending}")
        self.assertEqual(p["url"],body["url"])
        self.assertEqual(p["name"],body["name"])
        await self.q(10,"POST","/api/projects",body,409)

    async def test_scheduled_radar_collects_promos_not_candidates(self):
        with patch.object(config,"RADAR",True), patch("app.tgindex.count",new=AsyncMock(return_value=1)), patch("app.radar.collect_promos",new=AsyncMock(return_value=4)) as codes, patch("app.radar.run",new=AsyncMock()) as projects:
            await jobs.refresh_indexed_promos()
            codes.assert_awaited_once()
            projects.assert_not_awaited()

    async def test_archive_restore_preserves_id_ref_reviews(self):
        pid=self.pid; await self.q(20,"POST",f"/api/projects/{pid}/comments",{"text":"Тестовый отзыв"})
        await self.q(20,"POST",f"/api/admin/projects/{pid}/status",{"action":"archive"},403)
        await self.q(10,"POST",f"/api/admin/projects/{pid}/status",{"action":"archive"})
        self.assertEqual((await self.q(20,"GET","/api/projects"))["items"],[])
        await self.q(20,"GET",f"/api/projects/{pid}",status=404)
        await self.q(20,"GET","/api/admin/projects/archived",status=403)
        self.assertEqual((await self.q(10,"GET","/api/admin/projects/archived"))["items"][0]["id"],pid)
        await self.q(10,"POST","/api/projects",self.body,409)
        await self.q(10,"POST",f"/api/admin/projects/{pid}/status",{"action":"restore"})
        p=await self.q(20,"GET",f"/api/projects/{pid}")
        self.assertEqual(p["url"],self.body["url"]);self.assertEqual(p["comments"],1)

    async def test_edit_link_scope_and_admin_access(self):
        pid=self.pid; body={**self.body,"name":"Changed","url":"https://t.me/demo_bot?start=own_new"}
        await self.q(20,"PATCH",f"/api/admin/projects/{pid}",body,403)
        await self.q(10,"PATCH",f"/api/admin/projects/{pid}",body)
        self.assertEqual((await self.q(20,"GET",f"/api/projects/{pid}"))["url"],body["url"])
        await self.q(10,"PATCH",f"/api/admin/projects/{pid}",{**body,"url":"https://t.me/another_bot"},400)

    async def test_author_projects_migration_and_isolation(self):
        original=await db.run("INSERT INTO projects(name,category,short_desc,url,status,created_at) VALUES('negadaibot','bots','Some data','https://t.me/NeGaDaiBot?start=owner','approved',0)")
        await db.close(); await db.init()
        catalog=await self.q(20,"GET","/api/projects")
        self.assertEqual([p["id"] for p in catalog["items"]],[self.pid])
        author=catalog["author_projects"][0]
        self.assertEqual(author["id"],original)
        self.assertEqual(author["name"],"Не гадай")
        self.assertEqual(author["url"],"https://t.me/NeGaDaiBot?start=owner")
        self.assertNotIn("trust",author)
        self.assertNotIn("proofs",author)
        await self.q(20,"POST","/api/projects",{**self.body,"category":"author","url":"https://t.me/other_bot"},403)
        await self.q(10,"PATCH",f"/api/admin/projects/{self.pid}",{**self.body,"category":"author"})
        catalog=await self.q(20,"GET","/api/projects")
        self.assertEqual(catalog["items"],[])
        self.assertEqual({p["id"] for p in catalog["author_projects"]},{self.pid,original})

    async def test_community_chat_is_separate_and_admin_managed(self):
        body={"name":"Чат по играм","category":"community","short_desc":"Обсуждение игр","url":"https://t.me/example_games_chat","tg_url":"","description":""}
        await self.q(20,"POST","/api/projects",body,403)
        await self.q(10,"POST","/api/projects",{**body,"url":"https://example.org"},400)
        cid=(await self.q(10,"POST","/api/projects",body))["id"]
        p=await self.q(20,"GET","/api/projects")
        self.assertEqual([x["id"] for x in p["items"]],[self.pid])
        self.assertEqual([x["id"] for x in p["community_chats"]],[cid])
        self.assertNotIn("trust",p["community_chats"][0])
        await self.q(10,"PATCH",f"/api/admin/projects/{cid}",{**body,"url":"https://t.me/example_games_new"})
        p=await self.q(20,"GET","/api/projects")
        self.assertEqual(p["community_chats"][0]["url"],"https://t.me/example_games_new")

    async def test_suggestion_only_private_chat_and_rate_limit(self):
        body={"url":"https://t.me/suggested_bot?start=someone","name":"Demo <b>","note":"Test"}
        fake=SimpleNamespace(send_message=AsyncMock(),get_chat=AsyncMock(return_value=SimpleNamespace(type="supergroup",username=None)))
        with patch("app.api.bot",fake):
            self.assertFalse((await self.q(20,"GET","/api/me"))["support_ready"])
            await self.q(20,"POST","/api/suggestions",body,503)
            await db.run("INSERT INTO support_chat(singleton,chat_id) VALUES(1,-10012345)")
            self.assertTrue((await self.q(20,"GET","/api/me"))["support_ready"])
            await self.q(20,"POST","/api/suggestions",{**body,"url":"https://user:pass@example.com"},400)
            for _ in range(3):
                await self.q(20,"POST","/api/suggestions",body)
            await self.q(20,"POST","/api/suggestions",body,429)
            self.assertEqual(fake.send_message.await_count,3)
            args,kw=fake.send_message.await_args
            self.assertEqual(args[0],-10012345)
            self.assertIn(body["url"],args[1]);self.assertIn("Demo <b>",args[1]);self.assertIsNone(kw["parse_mode"])
            self.assertTrue(kw["disable_web_page_preview"])
            self.assertEqual([p["id"] for p in (await self.q(20,"GET","/api/projects"))["items"]],[self.pid])
            fake.get_chat.return_value=SimpleNamespace(type="supergroup",username="public_group")
            await self.q(10,"POST","/api/suggestions",body,503)
            self.assertEqual(fake.send_message.await_count,3)
            fake.get_chat.return_value=SimpleNamespace(type="supergroup",username=None)
            fake.send_message.side_effect=RuntimeError("unavailable")
            await self.q(10,"POST","/api/suggestions",body,503)

    async def test_supportchat_command_requires_owner_and_private_group_admin(self):
        from app.bot import cmd_supportchat
        reply=AsyncMock()
        member=AsyncMock(return_value=SimpleNamespace(status="administrator"))
        m=SimpleNamespace(from_user=SimpleNamespace(id=20),chat=SimpleNamespace(type="supergroup",username=None,id=-10012345),bot=SimpleNamespace(get_chat_member=member),answer=reply)
        await cmd_supportchat(m)
        self.assertIsNone(await db.q1("SELECT * FROM support_chat"));reply.assert_not_awaited()
        m.from_user.id=10;m.chat.username="public_group"
        await cmd_supportchat(m)
        self.assertIsNone(await db.q1("SELECT * FROM support_chat"))
        m.chat.username=None;member.return_value=SimpleNamespace(status="member")
        await cmd_supportchat(m)
        self.assertIsNone(await db.q1("SELECT * FROM support_chat"))
        member.return_value=SimpleNamespace(status="creator")
        await cmd_supportchat(m)
        self.assertEqual((await db.q1("SELECT chat_id FROM support_chat"))["chat_id"],-10012345)
