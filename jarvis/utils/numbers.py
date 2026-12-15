"""Numeri, durate e orari detti in italiano ("cinque minuti", "un'ora e mezza", "alle sette e un quarto")."""

import re
from datetime import datetime, timedelta
from typing import Optional

_UNITS = {
    "zero": 0, "un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
    "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13,
    "quattordici": 14, "quindici": 15, "sedici": 16, "diciassette": 17, "diciotto": 18, "diciannove": 19,
}
_TENS = {"venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50, "sessanta": 60, "settanta": 70,
         "ottanta": 80, "novanta": 90}
_SMALL = {"uno": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9}


def word_to_number(word: str) -> Optional[int]:
    """'ventitre' -> 23, 'cento' -> 100, 'duecentocinquanta' -> 250 (fino a 9999)."""
    w = word.lower().replace("tré", "tre")
    if w.isdigit():
        return int(w)
    if w in _UNITS:
        return _UNITS[w]
    if w == "cento":
        return 100
    if w == "mille":
        return 1000
    for thousands_word, mult in (("mila", 1000),):
        if thousands_word in w:
            left, right = w.split(thousands_word, 1)
            lv = word_to_number(left) if left else 1
            rv = word_to_number(right) if right else 0
            return lv * mult + rv if lv is not None and rv is not None else None
    if w.startswith("mille"):
        rest = word_to_number(w[5:])
        return 1000 + rest if rest is not None else None
    if "cento" in w:
        left, right = w.split("cento", 1)
        lv = _SMALL.get(left, 1 if left == "" else None)
        rv = word_to_number(right) if right else 0
        return lv * 100 + rv if lv is not None and rv is not None else None
    for tens, value in _TENS.items():
        for stem in (tens, tens[:-1]):  # "venti", "vent" (ventuno, ventotto)
            if w.startswith(stem):
                units = w[len(stem):]
                if units == "":
                    return value
                if units in _SMALL or units in ("uno", "otto", "tre"):
                    return value + _SMALL.get(units, 0)
    return None


def words_to_digits(text: str) -> str:
    """Sostituisce i numeri scritti in lettere con le cifre, parola per parola."""
    out = []
    for token in text.split():
        n = word_to_number(token)
        # "un"/"una" restano parole quando non sono numeri ("una canzone"): li tocca chi li usa
        out.append(str(n) if n is not None and token not in ("un", "una") else token)
    return " ".join(out)


_UNIT_SECONDS = {
    "secondo": 1, "secondi": 1, "sec": 1,
    "minuto": 60, "minuti": 60, "min": 60,
    "ora": 3600, "ore": 3600,
    "giorno": 86400, "giorni": 86400,
}


def parse_duration(text: str) -> Optional[int]:
    """'5 minuti', 'un'ora e mezza', 'mezz'ora', 'un quarto d'ora', '1 ora e 20 minuti' -> secondi."""
    t = " " + words_to_digits(text.lower().replace("'", " ")) + " "
    t = re.sub(r"\b(un|una|uno)\b", "1", t)
    total: float = 0
    found = False
    if re.search(r"\bmezz ?ora\b|\bmezzora\b", t):
        total += 1800
        found = True
    if re.search(r"\b(1 )?quarto d ?ora\b", t):
        total += 900
        found = True
    for num, unit in re.findall(r"(\d+(?:[.,]\d+)?)\s*(secondi|secondo|sec|minuti|minuto|min|ore|ora|giorni|giorno)\b", t):
        total += float(num.replace(",", ".")) * _UNIT_SECONDS[unit]
        found = True
        # "un'ora e mezza", "2 minuti e mezzo"
        if re.search(rf"{re.escape(num)}\s*{unit}\s+e\s+mezz[oa]\b", t):
            total += _UNIT_SECONDS[unit] / 2
    return int(total) if found and total > 0 else None


def parse_clock(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    """'alle 18', 'alle 7 e 30', 'alle 18:30', 'alle sette e un quarto', 'alle 9 di sera' -> prossimo orario."""
    now = now or datetime.now()
    t = words_to_digits(text.lower().replace("'", " "))
    m = re.search(r"\b(?:alle|all|per le|a mezzogiorno|a mezzanotte)\s*(\d{1,2})?(?:[:.](\d{2})|\s+e\s+(\d{1,2}|mezza|1 quarto|un quarto|quarto)|\s+meno\s+(1 quarto|un quarto|\d{1,2}))?", t)
    if "mezzogiorno" in t:
        hour, minute = 12, 0
    elif "mezzanotte" in t:
        hour, minute = 0, 0
    elif m and m.group(1):
        hour = int(m.group(1))
        minute = 0
        if m.group(2):
            minute = int(m.group(2))
        elif m.group(3):
            g = m.group(3)
            minute = 30 if g == "mezza" else 15 if "quarto" in g else int(g)
        elif m.group(4):
            g = m.group(4)
            minute = 60 - (15 if "quarto" in g else int(g))
            hour -= 1
        if re.search(r"\b(di sera|del pomeriggio|di pomeriggio|stasera)\b", t) and hour < 12:
            hour += 12
    else:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if "domani" in t:
        target += timedelta(days=1)
    elif target <= now:
        # "alle 7" alle 20: domani; ma "alle 8" alle 7 di sera potrebbe essere stasera
        if hour < 12 and now.hour >= 12 and target.replace(hour=hour + 12) > now and "mattina" not in t:
            target = target.replace(hour=hour + 12)
        else:
            target += timedelta(days=1)
    return target


def say_duration(seconds: int) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if h:
        parts.append("un'ora" if h == 1 else f"{h} ore")
    if m:
        parts.append("un minuto" if m == 1 else f"{m} minuti")
    if s and not h:
        parts.append("un secondo" if s == 1 else f"{s} secondi")
    if not parts:
        return "0 secondi"
    return " e ".join(parts) if len(parts) <= 2 else ", ".join(parts[:-1]) + " e " + parts[-1]
