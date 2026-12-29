"""Private admin import of Notion's project table. No paid searches, no automatic publishing."""
import asyncio
import csv
import io
import ipaddress
import re
import time
import zipfile
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit

import httpx

from . import blocklist, db, identity, ingest, monitor, services, siteinfo, tgindex, webintel

MAX_FILE = 2_000_000
MAX_ROWS = 1000
FINANCIAL_CATEGORIES = {"Банк": "banks", "Криптокарта": "crypto_cards"}
FIELDS = {"Проект", "Дата поста", "Пост", "Раздел", "Ссылка"}
POST = re.compile(r"https://(?:t\.me|telegram\.me)/([A-Za-z0-9_]{1,64})/(\d+)$", re.I)


def _valid_url(url):
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        if host.endswith((".local", ".localhost", ".internal", ".home.arpa")):
            return False
        try:
            if not ipaddress.ip_address(host).is_global:
                return False
        except ValueError:
            pass
        return (p.scheme in ("http", "https") and p.hostname and "." in p.hostname
                and not p.username and not p.password and p.port in (None, 80, 443)
                and not any(c.isspace() for c in url) and len(url) <= 1000
                and (p.hostname.lower() not in ("t.me", "telegram.me") or bool(identity.telegram_target(url))))
    except ValueError:
        return False


def _date(raw):
    for fmt in ("%B %d, %Y", "%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def parse_export(raw):
    """Read the all-rows CSV when Notion includes both current-view and full files."""
    if len(raw) > MAX_FILE:
        raise ValueError("Файл больше 2 МБ")
    if zipfile.is_zipfile(io.BytesIO(raw)):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            candidates = [i for i in z.infolist() if i.filename.lower().endswith(".csv") and not i.is_dir()]
            if not candidates:
                raise ValueError("В ZIP нет таблицы CSV")
            if len(candidates) > 20 or sum(i.file_size for i in candidates) > MAX_FILE:
                raise ValueError("Слишком большой экспорт; выгрузи только таблицу")
            csvdata = None
            for i in sorted(candidates, key=lambda i: (not i.filename.lower().endswith("_all.csv"), i.filename)):
                with z.open(i) as f:
                    data = f.read(MAX_FILE + 1)
                if len(data) > MAX_FILE:
                    raise ValueError("Таблица слишком большая")
                try:
                    decoder = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
                    if FIELDS <= set(decoder.fieldnames or []):
                        csvdata = data
                        break
                except UnicodeError:
                    continue
            if csvdata is None:
                raise ValueError("В ZIP не найдена таблица проектов")
            raw = csvdata
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        if not FIELDS <= set(reader.fieldnames or []):
            raise ValueError("Нужны столбцы: Проект, Дата поста, Пост, Раздел, Ссылка")
        rows = []
        for i, r in enumerate(reader):
            if i >= MAX_ROWS:
                raise ValueError("До 1000 строк за один импорт")
            name = (r.get("Проект") or "").strip()[:80]
            url = (r.get("Ссылка") or "").strip()
            source = (r.get("Пост") or "").strip()
            rows.append({
                "name": name, "url": url, "category": (r.get("Раздел") or "").strip()[:30],
                "date": _date((r.get("Дата поста") or "").strip()),
                "source": source if POST.fullmatch(source) else "",
                "valid": bool(name and _valid_url(url)),
            })
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Не удалось прочитать CSV в UTF-8") from exc
    if not rows:
        raise ValueError("В таблице нет проектов")
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def _match_key(url):
    # Normalize Telegram handles/mini-app paths and known referral parameters.
    try:
        return ingest.dup_key(url)
    except (ValueError, TypeError, AttributeError):
        return url or ""


def _target(url):
    tg = identity.telegram_target(url)
    if tg:
        return "https://" + tg, tg
    clean, _ = ingest.strip_ref(url)
    return clean, (urlsplit(clean).hostname or "").lower().removeprefix("www.")


async def _audit(client, row):
    target, subject = _target(row["url"])
    # Website domain blocklist is local. We deliberately do not call paid API services.
    if not identity.telegram_target(target) and await blocklist.local_hit(urlsplit(target).hostname or ""):
        return {"state": "risk", "reason": "Домен в локальном списке фишинга", "mentions": 0}
    try:
        ok, _, code = await asyncio.wait_for(monitor.probe(client, target), 18)
    except asyncio.TimeoutError:
        ok, code = False, None
    # 401/403/429 can be anti-bot protection; not proof the project works.
    if not ok or code is None or code >= 400:
        return {"state": "uncertain", "reason": f"Нет подтверждения доступности ({code or 'таймаут/ошибка'}); повторить вручную", "mentions": 0}
    # Existing index: exact target avoids risky substring/short project name matches.
    needles = [subject] if subject.startswith("t.me/") else [subject]
    if subject.startswith("t.me/") and "/" not in subject.removeprefix("t.me/"):
        needles.append("@" + subject.removeprefix("t.me/"))
    msgs = await tgindex.search(needles, limit=150)
    # The owner's own source channel/post is evidence of a listing, not independent reviews.
    owner = POST.fullmatch(row["source"])
    if owner:
        msgs = [m for m in msgs if m.get("chan", "").casefold() != ("@" + owner.group(1)).casefold()]
    report = webintel.classify_posts(msgs, needles)
    sources = " | ".join(s["url"] for s in report["sources"]
                         if s["tone"] in ("neg", "mixed", "pos") and POST.fullmatch(s["url"]))
    if report["neg30"] or report["neg"] >= 2 or report["scheme"]:
        return {"state": "risk", "reason": "Есть тревожные упоминания в базе каналов; нужна отдельная проверка", "mentions": report["found"], "evidence": sources}
    cutoff = (datetime.now(timezone.utc).date() - timedelta(days=60)).isoformat()
    if (not row["date"] or row["date"] < cutoff) and not report["pos60"]:
        return {"state": "uncertain", "reason": "Страница доступна, но новых независимых сведений об активности за 60 дней нет",
                "mentions": report["found"], "evidence": sources}
    return {"state": "reachable", "reason": "Публичная страница отвечает; независимые выплаты не подтверждены", "mentions": report["found"], "evidence": sources}


async def _source_texts(rows):
    """Read exact public source posts, using the existing index first and Telethon in small batches."""
    from . import userbot
    missing = {}
    texts = {}
    for row in rows:
        m = POST.fullmatch(row["source"])
        if not m:
            continue
        user, mid = m.group(1).lower(), int(m.group(2))
        source = await db.q1("SELECT text FROM tg_index WHERE username=? AND mid=?", (user, mid))
        if source and source["text"]:
            texts[row["source"]] = source["text"]
        else:
            missing.setdefault(user, {})[mid] = row["source"]
    client = userbot.CLIENT
    if client:
        for user, ids in list(missing.items())[:10]:
            keys = list(ids)
            for i in range(0, len(keys), 100):
                try:
                    posts = await asyncio.wait_for(client.get_messages(user, ids=keys[i:i+100]), 20)
                    for msg in posts:
                        if msg and getattr(msg, "message", None) and msg.id in ids:
                            texts[ids[msg.id]] = msg.message
                except Exception:
                    # Missing/inaccessible posts stay unknown; we never join the channel.
                    break
                await asyncio.sleep(0.5)
    return texts


def _source_description(raw, url):
    if not raw:
        return "", "", ""
    parsed = ingest.heuristic_parse(raw, [url]) or {}
    short = " ".join(services.hide_links(parsed.get("short_desc") or raw).split())
    body = " ".join(services.hide_links(parsed.get("description") or raw).split())
    return short[:100], body[:600], parsed.get("category", "")


async def _add(row, result, admin_id, source_text=""):
    url = row["url"]
    key = _match_key(url)
    # Re-check at insertion to avoid duplicate rows if another import/radar ran meanwhile.
    have = await db.q("SELECT url FROM projects")
    if key in {_match_key(p["url"]) for p in have}:
        return None
    short, body, category_hint = _source_description(source_text, url)
    if short:
        short = "Из поста: " + short
    else:
        short = "Из списка Notion; условия заработка требуют проверки."
    category = FINANCIAL_CATEGORIES.get(row["category"]) or (category_hint if category_hint and category_hint != "other" else ("tgapps" if identity.telegram_target(url) else "other"))
    description = ("По исходному посту (не подтверждено): " + body + "\n\n" if body else "")
    if row["source"]:
        description += f"Исходный пост: {row['source']}\n"
    if row["date"]:
        description += f"Дата поста в таблице: {row['date']}\n"
    reachable = result["state"] == "reachable"
    checked = "Публичная страница отвечает. Выплаты не подтверждены." if reachable else result["reason"]
    if row["category"] in FINANCIAL_CATEGORIES:
        checked += " Тарифы, страны, KYC, комиссии и условия бонуса требуют отдельной проверки."
    description += checked
    now = int(time.time())
    pid = await db.run(
        """INSERT INTO projects(name, category, short_desc, description, url, status, submitted_by, created_at, online, last_check, checked, checked_at)
           VALUES(?,?,?,?,?,'pending',?,?,?,?,?,?)""",
        (row["name"], category, short[:120], description, url, admin_id, now, 1 if reachable else None, now if reachable else None,
         checked, now),
    )
    return pid


async def review_queue(mode="all", limit=10):
    """Manual review only. Cards are never silently filtered out for lack of fresh evidence."""
    extra = {"all": "", "cards": " AND p.category IN ('banks','crypto_cards')",
             "uncertain": " AND n.kind='manual'"}.get(mode, "")
    sql = """SELECT p.*,n.post_date,n.source,n.reason,n.mentions,n.kind FROM notion_review n
             JOIN projects p ON p.id=n.project_id WHERE p.status='pending' AND n.kind!='risk'""" + extra
    sql += " ORDER BY CASE WHEN n.kind='ready' THEN 0 ELSE 1 END,n.post_date DESC,p.id"
    if limit is not None:
        sql += " LIMIT ?"
        return await db.q(sql, (limit,))
    return await db.q(sql)


async def run(rows, admin_id, progress=None):
    """Check every unique eligible row, including existing projects; preserve moderation decisions."""
    seen, results, todo, queue = set(), [], [], []
    for row in rows:
        if not row["valid"]:
            results.append({**row, "state": "invalid", "reason": "Некорректное название или ссылка", "mentions": 0})
            continue
        key = _match_key(row["url"])
        if key in seen:
            results.append({**row, "state": "duplicate", "reason": "Повтор в таблице; оставлена самая свежая ссылка", "mentions": 0})
            continue
        seen.add(key)
        changed = await ingest.save_project_ref(row["url"])
        row = {**row, "ref_fixed": changed}
        todo.append(row)
    if todo:
        sources = await _source_texts(todo)
        sem = asyncio.Semaphore(4)
        async with httpx.AsyncClient() as client:
            async def guarded(row):
                async with sem:
                    try:
                        return row, await _audit(client, row)
                    except Exception:
                        return row, {"state": "uncertain", "reason": "Ошибка проверки; повторить вручную", "mentions": 0}
            for i in range(0, len(todo), 12):
                for row, result in await asyncio.gather(*(guarded(r) for r in todo[i:i+12])):
                    matches = [p for p in await db.q("SELECT id,url,status FROM projects ORDER BY id")
                               if _match_key(p["url"]) == _match_key(row["url"])]
                    # Avoid reintroducing a rejected project or changing the status of a published card.
                    if result["state"] in ("reachable", "uncertain"):
                        audit_state = result["state"]
                        financial = row["category"] in FINANCIAL_CATEGORIES
                        kind = "manual" if financial or audit_state == "uncertain" else "ready"
                        if financial:
                            result["reason"] += "; тарифы, KYC, страны, комиссии и условия бонуса не проверены"
                        approved = next((p for p in matches if p["status"] == "approved"), None)
                        pending = next((p for p in matches if p["status"] == "pending"), None)
                        if approved:
                            if financial:
                                await db.run("UPDATE projects SET category=? WHERE id=? AND status='approved' AND category NOT IN ('author','community')",
                                             (FINANCIAL_CATEGORIES[row["category"]], approved["id"]))
                            result.update(state="approved", pid=approved["id"])
                        elif pending:
                            result.update(state="pending_existing", pid=pending["id"])
                        elif matches:
                            result.update(state="rejected", pid=matches[0]["id"])
                        else:
                            # An unreachable private/non-resolving host cannot be offered as a clickable card.
                            public = audit_state == "reachable" or identity.telegram_target(row["url"]) or await asyncio.to_thread(siteinfo._public_ip, urlsplit(row["url"]).hostname or "")
                            pid = await _add(row, result, admin_id, sources.get(row["source"], "")) if public else None
                            if pid:
                                result.update(state="pending", pid=pid)
                            else:
                                result.update(state="uncertain", reason=result["reason"] + "; не удалось подтвердить публичный адрес либо карточка появилась параллельно")
                        if result["state"] in ("pending", "pending_existing"):
                            if financial:
                                await db.run("UPDATE projects SET category=? WHERE id=? AND status='pending'",
                                             (FINANCIAL_CATEGORIES[row["category"]], result["pid"]))
                            queue.append((result["pid"], row["date"], row["source"], result["reason"], result["mentions"], kind))
                            if kind == "manual":
                                result["state"] = "manual_pending"
                    elif matches:
                        result["pid"] = matches[0]["id"]
                        result["reason"] += "; статус существующей карточки не менялся"
                        for match in matches:
                            if match["status"] == "pending":
                                queue.append((match["id"], row["date"], row["source"], result["reason"], result["mentions"], "risk"))
                    results.append({**row, **result})
                if progress and (i == 0 or i + 12 >= len(todo) or (i + 12) % 60 == 0):
                    await progress(len(results), len(rows))
    # Replace review selection only after the complete import, never touch unrelated Radar cards.
    await db.run("DELETE FROM notion_review")
    for args in queue:
        await db.run("INSERT INTO notion_review(project_id,post_date,source,reason,mentions,kind) VALUES(?,?,?,?,?,?)", args)
    return sorted(results, key=lambda r: r["date"], reverse=True)


def report_csv(results):
    """Private review file. Escape Excel formula prefixes in untrusted cells."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Проект", "Дата поста", "Раздел", "Исходный пост", "Статус", "Причина", "Упоминаний", "Ссылки на отзывы из базы (не подтверждены)", "ID карточки", "Ссылок исправлено"])
    states = {"pending": "На модерации", "pending_existing": "На модерации (был в базе)",
              "manual_pending": "На ручной модерации (условия/актуальность неясны)", "approved": "Уже опубликован", "rejected": "Ранее отклонён", "duplicate": "Дубль", "uncertain": "Активность неясна",
              "risk": "Нужна проверка риска", "invalid": "Ошибка ссылки", "manual": "Отдельная проверка"}
    def safe(v):
        s = str(v)
        return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s
    for r in results:
        writer.writerow([safe(v) for v in (r["name"], r["date"], r["category"], r["source"], states[r["state"]],
                                            r["reason"], r.get("mentions", 0), r.get("evidence", ""), r.get("pid", ""), r.get("ref_fixed", 0))])
    return out.getvalue().encode("utf-8-sig")
