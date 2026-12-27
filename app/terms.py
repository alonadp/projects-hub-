"""Не смешиваем бесплатный вход, платные условия и доказанный доход.

Только признаки в найденных текстах, не подтверждение выплат и не баллы скама.
"""
import re

_DEPOSIT = re.compile(
    r"(?:депозит\w*|deposit|пополнени\w*)\s*(?:по заявлению проекта|по словам проекта)?\s*(?:[:—-]|от|from|of)?\s*(\d+(?:[.,]\d+)?)\s*(?:USD[TC]?|SOL|TON|BTC|ETH|TRX|руб|₽|\$|€)", re.I)
_FREE = re.compile(r"бесплатн\w*\s+(?:старт|вход|режим|шахт)|без\s+(?:вложени\w*|депозит\w*)|free[- ]to[- ](?:start|play)|free\s+(?:start|entry|mode)|no\s+deposit", re.I)
_NUM = r"\d{1,4}(?:[.,]\d{1,4})?"
_RATE = re.compile(
    rf"(?<![\d.,])({_NUM})\s*%\s*(?:за|каждые|в|per|every|a|/)\s*"
    rf"(?:(?P<period>{_NUM})\s*[-–—]?\s*)?"
    r"(?P<unit>час\w*|hours?\b|сутк\w*|день\b|дн\w*|days?\b)", re.I)
_DAILY = re.compile(rf"(?<![\d.,])({_NUM})\s*%\s*(?:ежедневно|daily)\b", re.I)
_CYCLE_RATE = re.compile(rf"(?<![\d.,])({_NUM})\s*%\s*(?:за|per|every)\s*(?:цикл\w*|cycle\b)", re.I)
_CYCLE_HOURS = re.compile(rf"(?<![\d.,])({_NUM})\s*[-–—]?\s*(?:час\w*|hours?\b)", re.I)
# Доходность не равна комиссии, реферальному проценту или скидке.
_OTHER = re.compile(r"комисси\w*|fee\b|скидк\w*|discount\b|кешб[эе]к|cashback|реферал\w*|referral", re.I)


def _strings(value):
    return [x[:500] for x in value if isinstance(x, str)] if isinstance(value, list) else []


def _number(text):
    return float(text.replace(",", "."))


def _rate(text):
    if _OTHER.search(text):
        return None
    # Work with each short statement; never combine rate and duration from unrelated sources.
    m = _RATE.search(text)
    if m:
        rate, period = _number(m.group(1)), _number(m.group("period") or "1")
        hours = period if m.group("unit").lower().startswith(("час", "hour")) else period * 24
    elif (m := _DAILY.search(text)):
        rate, hours = _number(m.group(1)), 24
    elif (m := _CYCLE_RATE.search(text)) and (cycle := _CYCLE_HOURS.search(text)):
        rate, hours = _number(m.group(1)), _number(cycle.group(1))
    else:
        return None
    if not 0 < rate <= 1000 or not 0 < hours <= 24 * 365:
        return None
    daily = rate * 24 / hours
    if daily < 1 or daily > 10000:
        return None
    return {"percent": round(rate, 4), "hours": round(hours, 4), "daily_percent": round(daily, 4), "evidence": text[:180]}


def inspect(site=None, web=None):
    site = site or {}
    web = web or {}
    site_text = [site.get("how"), site.get("claimed_income"), site.get("investment_details")]
    excerpts = [x for x in site_text if isinstance(x, str)] + _strings(web.get("withdrawals"))
    excerpts += [x.get("title", "")[:500] for x in (web.get("sources") or [])[:20]
                 if isinstance(x, dict) and isinstance(x.get("title"), str)]
    declared_free = site.get("needs_investment") is False or any(_FREE.search(x) for x in excerpts)
    required = site.get("needs_investment") is True
    deposits = [x for x in excerpts if (m := _DEPOSIT.search(x)) and _number(m.group(1)) > 0]
    if declared_free and (deposits or required):
        mode = "mixed"
        label = "Бесплатный старт заявлен; упоминается депозит или платные условия"
    elif required:
        mode, label = "required", "Проект заявляет, что вложения нужны"
    elif deposits:
        mode, label = "deposit", "Упоминается депозит; обязательность не подтверждена"
    elif declared_free:
        mode, label = "free", "Бесплатный старт заявлен; условия платных функций неясны"
    else:
        mode, label = "unknown", "Не удалось установить условия входа"
    candidates = [r for x in excerpts if (r := _rate(x))]
    return {"investment": mode, "investment_label": label,
            "deposit_evidence": deposits[0][:180] if deposits else None,
            "high_return": max(candidates, key=lambda r: r["daily_percent"]) if candidates else None}
