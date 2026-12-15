"""Piccoli giochi e utilita: moneta, dado, numeri a caso, scelte, compleanni, sillabare."""

import random
import re
from datetime import date

from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.utils.numbers import words_to_digits


@skill("coin",
       r"(lancia|tira|lanciami) (una )?moneta",
       r"testa o croce")
def coin(m, raw, ctx):
    return ActionResult(True, random.choice(["Testa!", "Croce!"]))


@skill("dice",
       r"(lancia|tira|lanciami|tirami) (un |il |(?P<k>\w+) )?(dado|dadi)( da (?P<f>\w+))?( facce)?")
def dice(m, raw, ctx):
    count = int(words_to_digits(m.group("k") or "1")) if (m.group("k") or "1").isdigit() or words_to_digits(m.group("k") or "1").isdigit() else 1
    faces = int(words_to_digits(m.group("f") or "6")) if words_to_digits(m.group("f") or "6").isdigit() else 6
    count, faces = max(1, min(count, 10)), max(2, min(faces, 1000))
    rolls = [random.randint(1, faces) for _ in range(count)]
    if count == 1:
        return ActionResult(True, f"È uscito {rolls[0]}.")
    return ActionResult(True, f"Sono usciti {', '.join(map(str, rolls))}: totale {sum(rolls)}.")


@skill("random_number",
       r"(dammi|dimmi|scegli|pensa) (un )?numero( a caso| casuale)?( (tra|da) (?P<a>\w+) (e|a) (?P<b>\w+))?")
def random_number(m, raw, ctx):
    a = words_to_digits(m.group("a") or "1")
    b = words_to_digits(m.group("b") or "100")
    if not (a.isdigit() and b.isdigit()):
        return ActionResult(False, "Dimmi due numeri, per esempio: numero a caso tra 1 e 10.")
    lo, hi = sorted((int(a), int(b)))
    return ActionResult(True, f"{random.randint(lo, hi)}.")


@skill("choose",
       r"(scegli|decidi|scegli tu|cosa scelgo) (tra|fra) (?P<opts>.+)")
def choose(m, raw, ctx):
    options = [o.strip() for o in re.split(r",| oppure | o | e ", m.group("opts")) if o.strip()]
    if len(options) < 2:
        return ActionResult(False, "Dammi almeno due opzioni.")
    return ActionResult(True, f"Scelgo {random.choice(options)}.")


@skill("spell",
       r"(come si scrive|sillaba|fai lo spelling di|spelling di|spellami) (?P<w>\w+)")
def spell(m, raw, ctx):
    word = m.group("w")
    return ActionResult(True, ", ".join(word.upper()) + ".")


@skill("days_until",
       r"quanti giorni mancano (a|al|alla|all) (?P<what>natale|capodanno|pasqua|ferragosto|halloween|san valentino|fine anno)")
def days_until(m, raw, ctx):
    what = m.group("what")
    days = days_to(what, date.today())
    return ActionResult(True, "È oggi!" if days == 0 else f"Mancano {days} giorni a {what}.")


_FIXED_DAYS = {"natale": (12, 25), "capodanno": (1, 1), "ferragosto": (8, 15), "halloween": (10, 31),
               "san valentino": (2, 14), "fine anno": (12, 31)}


def days_to(what: str, today: date) -> int:
    """Giorni da oggi alla prossima ricorrenza (0 = e oggi; se e gia passata, quella dell'anno prossimo)."""

    def on(year: int) -> date:
        return easter(year) if what == "pasqua" else date(year, *_FIXED_DAYS[what])

    target = on(today.year)
    if target < today:
        target = on(today.year + 1)
    return (target - today).days


def easter(y: int) -> date:
    """Data della Pasqua (algoritmo di Gauss/Meeus, calendario gregoriano)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    weekday = (32 + 2 * e + 2 * i - h - k) % 7
    mm = (a + 11 * h + 22 * weekday) // 451
    month, day = divmod(h + weekday - 7 * mm + 114, 31)
    return date(y, month, day + 1)


@skill("motivation",
       r"(motivami|dammi la carica|dimmi qualcosa di motivante|incoraggiami|ho bisogno di motivazione)")
def motivation(m, raw, ctx):
    return ActionResult(True, random.choice([
        "Un passo alla volta: oggi conta solo il prossimo.",
        "Il codice che non funziona oggi è il bug che hai risolto domani.",
        "Hai già fatto cose più difficili di questa.",
        "Ricorda perché hai iniziato.",
    ]))
