"""Публичные HTML-страницы для поисковиков: каталог, страница проекта, sitemap.xml, robots.txt."""
import datetime as dt
import html

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, Response

from . import config, services

router = APIRouter()
CAT = {k: (n, ic) for k, n, ic in config.CATEGORIES}
CACHE = {"Cache-Control": "public, max-age=300"}
LEVEL = {"good": ("#c9f26b", "Высокое доверие"), "mid": ("#ffc247", "Среднее доверие"), "bad": ("#ff6b5e", "Низкое доверие")}


def e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def base(request: Request) -> str:
    return config.WEBAPP_URL or str(request.base_url).rstrip("/")


def page(request: Request, *, title: str, desc: str, path: str, body: str, ld: str = "", noindex: bool = False) -> HTMLResponse:
    b = base(request)
    robots = '<meta name="robots" content="noindex,follow">' if noindex else ""
    head = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)}</title>
<meta name="description" content="{e(desc)}"><link rel="canonical" href="{e(b + path)}">{robots}
<meta property="og:type" content="website"><meta property="og:site_name" content="Radarapps">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{e(b + path)}">
<meta name="twitter:card" content="summary"><meta name="theme-color" content="#050505">
<style>
@font-face{{font-family:Oswald;font-weight:700;font-display:swap;src:url(/fonts/oswald-cyrillic-700-normal.woff2) format('woff2');unicode-range:U+0400-045F,U+0490-0491,U+2116}}
@font-face{{font-family:Oswald;font-weight:700;font-display:swap;src:url(/fonts/oswald-latin-700-normal.woff2) format('woff2');unicode-range:U+0000-00FF,U+2000-206F}}
*{{box-sizing:border-box}}body{{margin:0;background:#050505;color:#eee;font:16px/1.55 -apple-system,Segoe UI,Roboto,sans-serif}}
a{{color:#c9f26b}}.w{{max-width:760px;margin:0 auto;padding:20px 16px 56px}}
nav{{display:flex;gap:14px;align-items:center;margin-bottom:22px;font-size:14px}}nav b{{font:700 20px Oswald,sans-serif;text-transform:uppercase;letter-spacing:.5px;color:#c9f26b}}
h1,h2{{font-family:Oswald,sans-serif;text-transform:uppercase;line-height:1.1;margin:0 0 12px}}h1{{font-size:34px}}h2{{font-size:22px;margin-top:28px}}
.card{{background:#111112;border-radius:14px;padding:16px;margin:10px 0}}.muted{{color:#9a9aa0;font-size:14px}}
.row{{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}}.btn{{display:inline-block;padding:12px 18px;border-radius:12px;background:#c9f26b;color:#0a0a0a;font-weight:700;text-decoration:none}}
.btn.alt{{background:#1b1b1e;color:#eee}}.score{{font:700 44px Oswald,sans-serif}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}}
.k{{background:#1b1b1e;border-radius:12px;padding:12px}}.k b{{display:block;font-size:20px}}.tag{{display:inline-block;background:#1b1b1e;border-radius:99px;padding:3px 10px;font-size:13px;margin-right:6px}}
.item{{display:block;text-decoration:none;color:inherit}}.item h3{{margin:0 0 4px;font-size:18px}}
</style>{ld}</head><body><div class="w"><nav><b>Radarapps</b><a href="/catalog">Каталог</a></nav>{body}
<p class="muted" style="margin-top:36px">Radarapps: каталог проектов для заработка с проверкой выплат и мониторингом доступности. Рейтинг строится на отзывах пользователей, подтверждениях выплат и автоматических проверках, это не финансовая рекомендация.</p>
</div></body></html>"""
    return HTMLResponse(head, headers=CACHE)


def tg_link(pid: int | None = None) -> str:
    if not config.BOT_USERNAME:
        return ""
    return f"https://t.me/{config.BOT_USERNAME}" + (f"?start=p_{pid}" if pid else "")


def item_html(p: dict) -> str:
    col = LEVEL[p["level"]][0]
    return (f'<a class="card item" href="/p/{p["id"]}"><h3>{e(p["name"])}'
            f'{" ✅" if p["verified"] else ""}</h3><div class="muted">{e(CAT.get(p["category"], ("", ""))[0])} · '
            f'<span style="color:{col}">доверие {p["trust"]}/100</span></div><div>{e(p["short_desc"])}</div></a>')


@router.get("/catalog", include_in_schema=False)
@router.get("/catalog/{cat}", include_in_schema=False)
async def catalog(request: Request, cat: str = "all"):
    if cat != "all" and cat not in CAT:
        raise HTTPException(404)
    items = await services.list_projects(0, cat=cat)
    items = [p for p in items if not p["flag"]]
    chips = '<a class="tag" href="/catalog">Все</a>' + "".join(
        f'<a class="tag" href="/catalog/{k}">{e(n)}</a>' for k, (n, _) in CAT.items())
    name = "Все проекты" if cat == "all" else CAT[cat][0]
    tail = f' <a class="btn" href="{e(tg_link())}">Открыть в Telegram</a>' if tg_link() else ""
    body = (f"<h1>{e(name)}: проекты для заработка</h1><p class='muted'>Проверенные проекты с рейтингом доверия, "
            f"отзывами о выплатах и мониторингом доступности.{tail}</p><div class='row'>{chips}</div>"
            + ("".join(item_html(p) for p in items) or "<p class='muted'>Пока пусто.</p>"))
    path = "/catalog" if cat == "all" else f"/catalog/{cat}"
    return page(request, title=f"{name}: проекты для заработка с проверкой выплат | Radarapps",
                desc=f"{name}: {len(items)} проектов для заработка с рейтингом доверия, отзывами и пруфами выплат.",
                path=path, body=body)


@router.get("/p/{pid}", include_in_schema=False)
async def project_page(request: Request, pid: int):
    p = await services.get_project(pid, 0)
    if not p or p["status"] != "approved":
        raise HTTPException(404)
    if p["category"] in ("author","community"):
        return page(request,title=f"{p['name']} | Авторские проекты Radarapps", desc=p["short_desc"],path=f"/p/{pid}",body=f'<h1>{e(p["name"])}</h1><p>Рекомендация автора Radarapps · не проект для заработка</p><p>{e(p["short_desc"])}</p><a class="btn" href="{e(p["url"])}" rel="noopener">Открыть</a>')
    col, label = LEVEL[p["level"]]
    cname = CAT.get(p["category"], ("Другое", ""))[0]
    status = {1: "доступен", 0: "сейчас недоступен"}.get(p["online"], "ещё не проверялся")
    warn = "<div class='card' style='border:1px solid #ff6b5e'>⚠️ По проекту много жалоб на невыплаты. Будь осторожен.</div>" if p["flag"] else ""
    desc_html = "<br>".join(e(x) for x in (p["description"] or "").splitlines() if x.strip())
    btns = ""
    if tg_link():
        btns += f'<a class="btn" href="{e(tg_link(pid))}">Отзывы и обсуждение в Telegram</a>'
    btns += f'<a class="btn alt" href="{e(p["url"])}" rel="nofollow sponsored noopener" target="_blank">Перейти на сайт проекта</a>'
    body = f"""<p class="muted"><a href="/catalog">Каталог</a> › <a href="/catalog/{e(p['category'])}">{e(cname)}</a></p>
<h1>{e(p['name'])}{' ✅' if p['verified'] else ''}</h1><p>{e(p['short_desc'])}</p>{warn}
<div class="card"><div class="score" style="color:{col}">{p['trust']}<span class="muted">/100</span></div><div>{label}</div>
<div class="muted">Индекс строится из голосов пользователей, подтверждений выплат и доступности сайта.</div></div>
<div class="grid"><div class="k"><b>{p['paid']}</b>платит</div><div class="k"><b>{p['unpaid'] + p['scam']}</b>не платит</div>
<div class="k"><b>{p['proofs']}</b>пруфов выплат</div><div class="k"><b>{p['up']}</b>голосов «за»</div>
<div class="k"><b>{'—' if p['uptime'] is None else str(p['uptime']) + '%'}</b>доступность за 7 дней</div><div class="k"><b>{status}</b>сейчас</div></div>
<h2>Индекс риска скама</h2><div class="card"><div class="muted">{ {"low":"Низкий","mid":"Средний","high":"Высокий","unknown":"Мало данных"}[p['risk']['level']] }{'' if p['risk']['level']=='unknown' else ', ' + str(p['risk']['score']) + '/100'}</div><ul>{''.join('<li>' + e(x['t']) + '</li>' for x in p['risk']['reasons'])}</ul></div>
{('<h2>Как зарабатывать</h2><p>' + desc_html + '</p>') if desc_html else ''}
<div class="row">{btns}</div>
<p class="muted">Категория: <span class="tag">{e(cname)}</span>{'<span class="tag">Проверено командой</span>' if p['verified'] else ''}</p>"""
    b = base(request)
    ld = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":"BreadcrumbList","itemListElement":['
          f'{{"@type":"ListItem","position":1,"name":"Каталог","item":"{b}/catalog"}},'
          f'{{"@type":"ListItem","position":2,"name":"{e(cname)}","item":"{b}/catalog/{e(p["category"])}"}},'
          f'{{"@type":"ListItem","position":3,"name":{__import__("json").dumps(p["name"], ensure_ascii=False).replace("<", "")}}}]}}</script>')
    return page(request, title=f"{p['name']}: отзывы, выплаты и проверка | Radarapps",
                desc=f"{p['short_desc']} Доверие {p['trust']}/100, пруфов выплат: {p['proofs']}, доступность за 7 дней: "
                     f"{'нет данных' if p['uptime'] is None else str(p['uptime']) + '%'}."[:300],
                path=f"/p/{pid}", body=body, ld=ld, noindex=p["flag"] or p["risk"]["level"] == "high")


@router.get("/robots.txt", include_in_schema=False)
async def robots(request: Request):
    return PlainTextResponse(f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {base(request)}/sitemap.xml\n", headers=CACHE)


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(request: Request):
    b = base(request)
    items = [p for p in await services.list_projects(0) if not p["flag"]]
    urls = [f"<url><loc>{b}/catalog</loc></url>"] + [f"<url><loc>{b}/catalog/{k}</loc></url>" for k in CAT]
    for p in items:
        ts = p["last_check"] or p["created_at"]
        urls.append(f"<url><loc>{b}/p/{p['id']}</loc><lastmod>{dt.datetime.utcfromtimestamp(ts).strftime('%Y-%m-%d')}</lastmod></url>")
    xml = '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(urls) + "</urlset>"
    return Response(xml, media_type="application/xml", headers=CACHE)
