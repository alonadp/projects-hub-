"""Подбор заработка по ответам на 3 вопроса при первом входе: чего хочешь, готов ли вкладывать, сколько времени есть."""
import json

GOALS = {
    "play": ("Поиграть", {"games": 3, "tgapps": 3, "bots": 1}),
    "idle": ("Ничего не делать", {"mining": 3, "sms": 3, "airdrop": 2, "traffic": 2}),
    "tasks": ("Выполнять задания", {"tasks": 3, "traffic": 2, "sms": 1, "bots": 1}),
    "crypto": ("Крипта и дропы", {"airdrop": 3, "mining": 2, "tgapps": 1}),
    "tg": ("Боты и Mini Apps", {"tgapps": 3, "bots": 3}),
    "any": ("Всё равно, лишь бы платили", {}),
}
INVEST = {"none", "small"}
TIME = {"5": 1, "30": 2, "60": 3}  # сколько усилий в день готов тратить
EFFORT = {"sms": 1, "mining": 1, "traffic": 1, "airdrop": 2, "tgapps": 2, "bots": 2, "games": 2, "other": 2, "tasks": 3}
IDLE_WORDS = ("пассив", "автомат", "без действий", "само", "фоном", "фоновый")


def clean_answers(d: dict) -> dict | None:
    if not isinstance(d, dict):
        return None
    goal, inv, tm = d.get("goal"), d.get("invest"), str(d.get("time"))
    if goal not in GOALS or inv not in INVEST or tm not in TIME:
        return None
    return {"goal": goal, "invest": inv, "time": tm}


def rank(items: list[dict], a: dict, limit: int = 12) -> list[dict]:
    """Проекты под ответы. Скам, флаги и высокий риск не показываем. Чем выше доверие и совпадение, тем выше в списке."""
    label, weights = GOALS[a["goal"]]
    budget = TIME[a["time"]]
    out = []
    for p in items:
        if p.get("flag") or (p.get("risk") or {}).get("level") == "high" or p["trust"] < 35 or p.get("online") == 0:
            continue
        site = p.get("site") or {}
        needs = site.get("needs_investment")
        mode = (p.get("terms") or {}).get("investment")
        if a["invest"] == "none" and (needs is True or mode in ("mixed", "deposit", "required")):
            continue
        w = weights.get(p["category"], 0 if weights else 1)
        text = f"{p['short_desc']} {p['description']}".lower()
        if a["goal"] == "idle" and any(x in text for x in IDLE_WORDS):
            w += 1
        if w <= 0:
            continue
        why = [f"подходит под «{label}»"] if weights else []
        fit = min(w, 3) / 3 * 100
        eff = EFFORT.get(p["category"], 2)
        if eff <= budget:
            fit += 15
            if budget == 1:
                why.append("займёт пару минут в день")
        else:
            fit -= 25 * (eff - budget)
        if a["invest"] == "none":
            why.append("заявлен бесплатный старт" if needs is False else "")
        if p.get("verified"):
            why.append("проверено командой")
        why = [x for x in why if x][:3]
        score = round(0.55 * max(fit, 0) + 0.45 * p["trust"])
        out.append({**p, "match": min(score, 99), "why": why})
    out.sort(key=lambda p: (-p["match"], -p["trust"], p["id"]))
    return out[:limit]


def dumps(a: dict | None) -> str:
    return json.dumps(a, ensure_ascii=False) if a else ""
