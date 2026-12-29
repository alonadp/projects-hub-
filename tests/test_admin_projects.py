"""Admin catalogue changes, separation and rollback. Isolated test SQLite only."""
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import httpx

os.environ["BOT_TOKEN"] = ""
from app import config, db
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
        await self.q(20,"POST","/api/projects",{**self.body,"category":"author","url":"https://t.me/other_bot"},400)
        await self.q(10,"PATCH",f"/api/admin/projects/{self.pid}",{**self.body,"category":"author"})
        catalog=await self.q(20,"GET","/api/projects")
        self.assertEqual(catalog["items"],[])
        self.assertEqual({p["id"] for p in catalog["author_projects"]},{self.pid,original})

    async def test_community_chat_is_separate_and_admin_managed(self):
        body={"name":"Чат по играм","category":"community","short_desc":"Обсуждение игр","url":"https://t.me/example_games_chat","tg_url":"","description":""}
        await self.q(20,"POST","/api/projects",body,400)
        await self.q(10,"POST","/api/projects",{**body,"url":"https://example.org"},400)
        cid=(await self.q(10,"POST","/api/projects",body))["id"]
        p=await self.q(20,"GET","/api/projects")
        self.assertEqual([x["id"] for x in p["items"]],[self.pid])
        self.assertEqual([x["id"] for x in p["community_chats"]],[cid])
        self.assertNotIn("trust",p["community_chats"][0])
        await self.q(10,"PATCH",f"/api/admin/projects/{cid}",{**body,"url":"https://t.me/example_games_new"})
        p=await self.q(20,"GET","/api/projects")
        self.assertEqual(p["community_chats"][0]["url"],"https://t.me/example_games_new")
