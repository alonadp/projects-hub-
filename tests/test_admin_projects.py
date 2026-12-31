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

    async def test_owner_can_edit_all_passport_fields_without_changing_evidence(self):
        pid=self.pid
        await self.q(20,"POST",f"/api/projects/{pid}/comments",{"text":"Отзыв участника"})
        await self.q(20,"POST",f"/api/projects/{pid}/verdict",{"verdict":"paid"})
        before=await self.q(20,"GET",f"/api/projects/{pid}")
        facts={"payouts":"Автор вывела 3 USDT","min_out":"5 USDT","invest":"none",
               "history":"С мая 2025","pay_speed":"до суток","countries":"Украина и Польша",
               "how":"Выполнить задания","checked":"Регистрация проверена"}
        update={**self.body,"editor_facts":facts}
        await self.q(20,"PATCH",f"/api/admin/projects/{pid}",update,403)
        await self.q(10,"PATCH",f"/api/admin/projects/{pid}",update)
        after=await self.q(20,"GET",f"/api/projects/{pid}")
        self.assertEqual(after["editor_facts"],facts)
        for k in ("url","paid","unpaid","scam","proofs","comments","verified","risk"):
            self.assertEqual(after[k],before[k])
        self.assertEqual(after["min_out"],"5 USDT")
        self.assertEqual(after["invest"],"none")
        self.assertEqual(after["pay_speed"],"до суток")
        self.assertEqual(after["checked"],"Регистрация проверена")
        # An older client or automatic scan must not erase manual corrections.
        await self.q(10,"PATCH",f"/api/admin/projects/{pid}",{**self.body,"name":"Renamed"})
        await db.run("UPDATE projects SET site_info=? WHERE id=?", ('{"how":"Автоматический текст","min_withdrawal":{"amount":50,"currency":"USDT"}}',pid))
        self.assertEqual((await self.q(20,"GET",f"/api/projects/{pid}"))["min_out"],"5 USDT")
        self.assertEqual((await self.q(20,"GET",f"/api/projects/{pid}"))["editor_facts"],facts)
        # Clearing only one field restores its source fallback; other notes survive.
        await self.q(10,"PATCH",f"/api/admin/projects/{pid}",{**self.body,"editor_facts":{"min_out":""}})
        restored=await self.q(20,"GET",f"/api/projects/{pid}")
        self.assertNotIn("min_out",restored["editor_facts"])
        self.assertEqual(restored["min_out"],"50 USDT")
        self.assertEqual(restored["editor_facts"]["how"],facts["how"])
        # Owner may enter facts before publication.
        result=await self.q(10,"POST","/api/projects",{**self.body,"url":"https://t.me/new_card_bot","editor_facts":facts})
        self.assertEqual((await self.q(20,"GET",f"/api/projects/{result['id']}"))["editor_facts"],facts)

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

    async def test_permanent_delete_is_confirmed_admin_only_and_scoped(self):
        pid=self.pid
        other=(await self.q(10,'POST','/api/projects',{**self.body,'name':'Другой','url':'https://t.me/another_bot'}))['id']
        await self.q(20,'POST',f'/api/projects/{pid}/comments',{'text':'Удаляемый отзыв'})
        await self.q(10,'POST',f'/api/projects/{other}/comments',{'text':'Сохраняемый отзыв'})
        cid=(await db.q1('SELECT id FROM comments WHERE project_id=?',(pid,)))['id']
        await db.run('INSERT INTO comment_likes(comment_id,user_id) VALUES(?,?)',(cid,10))
        await db.run('INSERT INTO favorites(project_id,user_id) VALUES(?,?)',(pid,20))
        await db.run('INSERT INTO votes(project_id,user_id,value) VALUES(?,?,?)',(pid,20,1))
        await db.run("INSERT INTO payments(user_id,kind,project_id,stars,status,ts) VALUES(?, 'feature7', ?, 300, 'paid', 1)",(20,pid))
        await db.run("INSERT INTO notion_review(project_id) VALUES(?)",(pid,))
        rid=await db.run("INSERT INTO proofs(project_id,user_id,file,created_at,status) VALUES(?,20,'tmp',1,'approved')",(pid,))
        sid=await db.run("INSERT INTO project_shots(project_id,file,created_at) VALUES(?,'',1)",(pid,))
        await db.run('UPDATE proofs SET file=? WHERE id=?',(f'{rid}.jpg',rid))
        await db.run('UPDATE project_shots SET file=? WHERE id=?',(f'{sid}.jpg',sid))
        proofdir=os.path.join(self.dir.name,'proofs');shotdir=os.path.join(self.dir.name,'shots')
        os.mkdir(proofdir);os.mkdir(shotdir)
        for directory,fid in [(proofdir,rid),(shotdir,sid)]:
            with open(os.path.join(directory,f'{fid}.jpg'),'wb') as f:f.write(b'test')
        confirmation={'confirm_name':self.body['name']}
        await self.q(20,'DELETE',f'/api/admin/projects/{pid}',confirmation,403)
        await self.q(10,'DELETE',f'/api/admin/projects/{pid}',{'confirm_name':'wrong'},409)
        await db.run('UPDATE projects SET featured_until=? WHERE id=?',(int(time.time())+86400,pid))
        await self.q(10,'DELETE',f'/api/admin/projects/{pid}',confirmation,409)
        await db.run('UPDATE projects SET featured_until=0,verify_requested=1 WHERE id=?',(pid,))
        await self.q(10,'DELETE',f'/api/admin/projects/{pid}',confirmation,409)
        await db.run('UPDATE projects SET verify_requested=0 WHERE id=?',(pid,))
        await self.q(10,'POST',f'/api/admin/projects/{pid}/status',{'action':'archive'})
        with patch('app.api.PROOF_DIR',proofdir),patch('app.api.SHOT_DIR',shotdir):
            await self.q(20,'GET',f'/api/proofs/{rid}/img',status=404)
            await self.q(10,'DELETE',f'/api/admin/projects/{pid}',confirmation)
            self.assertFalse(os.path.exists(os.path.join(proofdir,f'{rid}.jpg')))
            self.assertFalse(os.path.exists(os.path.join(shotdir,f'{sid}.jpg')))
        await self.q(20,'GET',f'/api/projects/{pid}',status=404)
        self.assertEqual((await self.q(10,'GET','/api/admin/projects/archived'))['items'],[])
        self.assertEqual((await self.q(20,'GET',f'/api/projects/{other}'))['comments'],1)
        for table in ['comments','favorites','votes','proofs','project_shots','notion_review']:
            self.assertIsNone(await db.q1(f'SELECT 1 FROM {table} WHERE project_id=?',(pid,)),table)
        self.assertIsNone(await db.q1('SELECT 1 FROM comment_likes WHERE comment_id=?',(cid,)))
        self.assertIsNotNone(await db.q1('SELECT 1 FROM payments WHERE project_id=?',(pid,)))
        self.assertNotEqual((await self.q(10,'POST','/api/projects',self.body))['id'],pid)
        from app.bot import pre_checkout
        checkout=SimpleNamespace(invoice_payload=f'feature7:{pid}',answer=AsyncMock())
        await pre_checkout(checkout)
        self.assertFalse(checkout.answer.await_args.kwargs['ok'])

    async def test_admin_user_list_is_private_searchable_paginated(self):
        await self.q(20,'GET','/api/admin/users',status=403)
        await self.q(30,'GET','/api/me')
        r=await self.q(10,'GET','/api/admin/users?limit=1')
        self.assertEqual(r['total'],3);self.assertTrue(r['has_more']);self.assertEqual(len(r['items']),1)
        self.assertEqual(set(r['items'][0]),{'id','username','first_name','created_at'})
        next_page=await self.q(10,'GET','/api/admin/users?offset=1&limit=1')
        self.assertNotEqual(r['items'][0]['id'],next_page['items'][0]['id'])
        r=await self.q(10,'GET','/api/admin/users?q=%40dev20')
        self.assertEqual(r['matched'],1);self.assertEqual(r['items'][0]['id'],20)
        self.assertEqual((await self.q(10,'GET','/api/admin/users?q=%25'))['matched'],0)
