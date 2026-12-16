import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import config, db, jobs, monitor, userbot
from .api import router
from .seo import router as seo_router
from .bot import bot, notify_users, run_bot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init()
    tasks = [asyncio.create_task(run_bot()), asyncio.create_task(monitor.loop(notify_users)),
             asyncio.create_task(userbot.run_userbot()), asyncio.create_task(jobs.run_scheduler(bot))]
    yield
    for t in tasks:
        t.cancel()
    if bot:
        await bot.session.close()
    await db.close()


class NoCacheStatic(StaticFiles):
    """Webview Telegram агрессивно кеширует — отдаём статику с revalidate."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "no-cache"
        return resp


app = FastAPI(title="Projects Hub", lifespan=lifespan, docs_url="/api/docs" if config.DEV_MODE else None, redoc_url=None)
app.include_router(router)
app.include_router(seo_router)
app.mount("/", NoCacheStatic(directory=Path(__file__).resolve().parent.parent / "webapp", html=True), name="web")
