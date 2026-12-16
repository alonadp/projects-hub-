"""Импорт проектов из seed/projects.json в каталог (повторный запуск безопасен).

Запуск вручную:  python -m scripts.import_projects
Автоматически:   вызывается из deploy/install.sh при каждом обновлении.
Совпадение проекта определяется по ссылке (url): существующий обновляется, новый добавляется.
"""
import asyncio
import json
import time
from pathlib import Path

from app import config, db, services

FILE = Path(__file__).resolve().parent.parent / "seed" / "projects.json"


async def main() -> None:
    items = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []
    await db.init()
    added = updated = skipped = 0
    for it in items:
        try:
            name = it["name"].strip()
            cat = it.get("category", "other")
            if cat not in config.CATEGORY_KEYS:
                print(f"⚠ {name}: неизвестная категория «{cat}», пропускаю")
                skipped += 1
                continue
            url = services.normalize_url(it["url"])
            tg = services.normalize_url(it["tg_url"]) if it.get("tg_url") else ""
            short = it["short_desc"].strip()[:120]
            desc = it.get("description", "").strip()[:1500]
        except (KeyError, AttributeError) as e:
            print(f"⚠ пропускаю запись без поля {e}: {it}")
            skipped += 1
            continue

        row = await db.q1("SELECT id FROM projects WHERE url=?", (url,))
        if row:
            await db.run(
                "UPDATE projects SET name=?, category=?, short_desc=?, description=?, tg_url=?, status='approved' WHERE id=?",
                (name, cat, short, desc, tg, row["id"]),
            )
            updated += 1
        else:
            pid = await db.run(
                """INSERT INTO projects(name, category, short_desc, description, url, tg_url, status, created_at)
                   VALUES(?,?,?,?,?,?, 'approved', ?)""",
                (name, cat, short, desc, url, tg, int(time.time())),
            )
            await services.add_event("project_added", pid)
            added += 1
    await db.close()
    print(f"Импорт проектов: добавлено {added}, обновлено {updated}, пропущено {skipped}")


if __name__ == "__main__":
    asyncio.run(main())
