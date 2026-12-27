"""Social radar acceptance and conservative scam-evidence checks."""
import asyncio
import os
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

os.environ["BOT_TOKEN"] = ""
from app import agent, bot, check, config, db, ingest, risk, webintel
from app.main import app
import httpx


class RadarTrust(unittest.TestCase):
    def test_different_named_apps_do_not_share_key(self):
        a = "https://t.me/example_bot/one?startapp=old"
        b = "https://telegram.me/example_bot/two?startapp=other"
        self.assertNotEqual(check.parse_target(a)[1], check.parse_target(b)[1])
        self.assertEqual(check.parse_target(a)[1], ingest.dup_key(a))
        self.assertNotEqual(ingest.rule_key(a), ingest.rule_key(b))
        self.assertEqual(webintel._host(a), check.parse_target(a)[1])
        self.assertEqual(check.parse_target("https://t.me/example_channel/123")[1], "t.me/example_channel")
        self.assertEqual(webintel._aliases("one", "t.me/example_bot/one")[0], ["t.me/example_bot/one", "example_bot/one"])

    def test_no_sources_never_means_confirmed(self):
        r = agent.clean({"verdict": "positive", "positive_reports": 2, "sources": []}, {}, "")
        self.assertEqual(r["verdict"], "no_data")
        self.assertEqual(r["positive_reports"], 0)
        self.assertEqual(check.status_of("low", r, 0), "unknown")

    def test_multiple_pages_of_one_publisher_do_not_prove_payouts(self):
        urls = ["https://foo.example/a", "https://foo.example/b"]
        r = agent.clean({"verdict":"positive","positive_reports":2,"sources":[{"url":u,"tone":"pos"} for u in urls]},
                        dict.fromkeys(urls, "Source"), "", "project.example")
        self.assertEqual(r["positive_reports"], 1)
        self.assertEqual(check.status_of("low",r,0), "unknown")

    def test_paid_badge_does_not_reduce_risk(self):
        kwargs=dict(up=0,down=0,paid=0,unpaid=2,scam=3,proofs=0,uptime=None,online=1,url="https://example.com",domain_created=0,ssl_state=1)
        self.assertEqual(risk.compute(**kwargs,verified=True)["score"],risk.compute(**kwargs,verified=False)["score"])

    def test_independent_positive_sources_required(self):
        w={"verdict":"positive","positive_reports":2,"sources":[{"url":"https://one.example/a","tone":"pos"},{"url":"https://two.example/b","tone":"pos"}]}
        self.assertEqual(check.status_of("low",w,0),"confirmed")
        w["sources"][1]["tone"]="promo"
        self.assertEqual(check.status_of("low",w,0),"unknown")


class LiveRadar(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.patches=[patch.object(config,"DB_PATH",os.path.join(self.dir.name,"test.db")),patch.object(config,"DEV_MODE",True),
                      patch.object(config,"ADMIN_IDS",{10}),patch("app.api.notify_users",new_callable=AsyncMock)]
        for p in self.patches: p.start()
        await db.init()
        self.c=httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://localhost")
        self.pid=await db.run("INSERT INTO projects(name,category,short_desc,url,status,created_at) VALUES('Test','tasks','test project','https://example.com','approved',0)")
        for u in (10,20,30): await self.q(u,"GET","/api/me")
    async def asyncTearDown(self):
        await self.c.aclose(); await db.close()
        for p in reversed(self.patches): p.stop()
        self.dir.cleanup()
    async def q(self, uid, method, path, body=None, status=200):
        r=await self.c.request(method,path,json=body,headers={"X-Dev-User":str(uid)})
        self.assertEqual(r.status_code,status,r.text)
        return r.json()
    async def test_moderation_and_follow(self):
        p=self.pid
        empty=(await self.q(20,"GET","/api/live-radar"))["items"][0]
        self.assertEqual(empty["state"],"stale")
        await self.q(30,"POST",f"/api/projects/{p}/live-watch",{"on":True})
        self.assertTrue((await self.q(30,"GET",f"/api/projects/{p}"))["live_watching"])
        s=await self.q(20,"POST",f"/api/projects/{p}/signals",{"kind":"withdrawal","note":"Test withdrawal problem on the service"})
        self.assertEqual(s["status"],"pending")
        await self.q(20,"POST",f"/api/projects/{p}/signals",{"kind":"withdrawal","note":"Another duplicate signal"},status=409)
        r=await self.q(30,"GET","/api/live-radar")
        self.assertNotIn("pending",r);self.assertEqual(r["items"][0]["signals"],[])
        self.assertEqual(len((await self.q(10,"GET","/api/live-radar"))["pending"]),1)
        await self.q(30,"POST",f"/api/signals/{s['id']}/approve",status=403)
        await self.q(10,"POST",f"/api/signals/{s['id']}/approve")
        self.assertEqual((await self.q(30,"GET","/api/live-radar"))["items"][0]["state"],"alert")
        await self.q(10,"POST",f"/api/signals/{s['id']}/approve",status=404)
        await asyncio.sleep(0)
        from app import api
        self.assertTrue(any(args[0] == [30] for args,kwargs in api.notify_users.call_args_list))
    async def test_fresh_proof_only_after_moderation(self):
        p=self.pid
        now=int(time.time())
        rid=await db.run("INSERT INTO proofs(project_id,user_id,file,status,created_at) VALUES(?,20,'fake.png','pending',?)",(p,now))
        self.assertEqual((await self.q(20,"GET","/api/live-radar"))["items"][0]["state"],"stale")
        await db.run("UPDATE proofs SET status='approved' WHERE id=?",(rid,))
        self.assertEqual((await self.q(20,"GET","/api/live-radar"))["items"][0]["state"],"proof")
        await db.run("UPDATE proofs SET created_at=? WHERE id=?",(now-31*86400,rid))
        self.assertEqual((await self.q(20,"GET","/api/live-radar"))["items"][0]["state"],"stale")
