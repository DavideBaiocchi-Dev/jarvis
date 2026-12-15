"""Timer, sveglie, promemoria e cronometro.

I promemoria e le sveglie restano in data/reminders.json: se riavvii Jarvis non si perdono
(e quelli scaduti mentre era spento te li dice appena riparte). I timer brevi no.
"""

import json
import logging
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Optional

from jarvis.actions.base import ActionResult
from jarvis.config import PROJECT_DIR
from jarvis.skills import skill
from jarvis.utils.numbers import parse_clock, parse_duration, say_duration

log = logging.getLogger(__name__)

STORE = PROJECT_DIR / "data" / "reminders.json"
_lock = threading.Lock()
_items: dict[str, dict] = {}  # id -> {"due": ts, "text": ..., "kind": "timer"|"reminder"|"alarm"}
_ctx = None
_stopwatch_start: Optional[float] = None


def start(ctx) -> None:
    """Avvia il controllo dei promemoria (chiamato una volta all'avvio di Jarvis)."""
    global _ctx
    _ctx = ctx
    with _lock:
        for item in _load():
            _items[item["id"]] = item
    threading.Thread(target=_loop, name="jarvis-timers", daemon=True).start()


def _load() -> list[dict]:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _save() -> None:
    keep = [i for i in _items.values() if i["kind"] != "timer"]  # i timer brevi non sopravvivono al riavvio
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")


def _add(due: float, text: str, kind: str) -> dict:
    item: dict[str, Any] = {"id": uuid.uuid4().hex[:8], "due": due, "text": text, "kind": kind}
    with _lock:
        _items[item["id"]] = item
        _save()
    from jarvis import events

    events.card("timer", timer_kind=kind, text=text, due=due, seconds=max(0, round(due - time.time())))
    return item


def _loop() -> None:
    while True:
        time.sleep(1)
        now = time.time()
        with _lock:
            due = [i for i in _items.values() if i["due"] <= now]
            for i in due:
                del _items[i["id"]]
            if due:
                _save()
        for item in due:
            late = now - item["due"] > 120
            if item["kind"] == "timer":
                msg = f"Il timer di {item['text']} è finito!"
            elif item["kind"] == "alarm":
                msg = "Sveglia! " + (item["text"] or "È ora.")
            else:
                msg = f"Promemoria{' in ritardo, ero spento' if late else ''}: {item['text']}."
            log.info("Avviso: %s", msg)
            if _ctx is not None:
                try:
                    _ctx.say(msg)
                    if item["kind"] in ("timer", "alarm"):
                        time.sleep(1.5)
                        _ctx.say(msg)  # due volte: se eri distratto lo senti
                except Exception:  # noqa: BLE001
                    log.exception("Avviso non detto")


def _when(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    day = "" if d.date() == datetime.now().date() else " domani"
    return f"alle {d.hour}{':%02d' % d.minute if d.minute else ''}{day}"


# ---------------------------------------------------------------------- #
@skill("timer",
       r"(imposta |metti |avvia |fai partire |fammi |crea )?(un )?(timer|conto alla rovescia)( di| da| per)? (?P<d>.+)",
       r"(?P<d>.+) di timer")
def timer(m, raw, ctx):
    seconds = parse_duration(m.group("d"))
    if not seconds:
        return ActionResult(False, "Di quanto? Per esempio: timer di 5 minuti.")
    label = say_duration(seconds)
    _add(time.time() + seconds, label, "timer")
    return ActionResult(True, f"Timer di {label} partito.")


@skill("reminder",
       r"(ricordami|ricordamelo|ricorda(mi)? che|fammi ricordare|avvisami) (?P<rest>.+)",
       r"(metti|imposta|crea) (un )?promemoria (?P<rest>.+)")
def reminder(m, raw, ctx):
    rest = m.group("rest")
    seconds = parse_duration(rest) if " tra " in f" {rest} " or rest.startswith("tra ") or " fra " in f" {rest} " else None
    due = time.time() + seconds if seconds else None
    if due is None:
        clock = parse_clock(rest)
        due = clock.timestamp() if clock else None
    if due is None:
        return ActionResult(False, "Quando te lo ricordo? Per esempio: ricordami tra 20 minuti di chiamare Marco.")
    # Il testo del promemoria: tolto "tra 20 minuti" / "alle 18" e i "di"/"che" iniziali
    import re

    text = re.sub(r"\b(tra|fra) .*?\b(secondi|secondo|minuti|minuto|ore|ora|giorni|giorno|mezz ora|mezzora|quarto d ora)\b( e mezz[oa])?", " ", rest)
    text = re.sub(r"\b(alle|all|per le) \S+( e \S+| meno \S+)?( di sera| del pomeriggio| di mattina| domani)?", " ", text)
    text = re.sub(r"^\s*(di|che|a|ad)\s+", "", " ".join(text.split())).strip() or "quello che mi hai chiesto"
    item = _add(due, text, "reminder")
    return ActionResult(True, f"Ok, te lo ricordo {_when(item['due'])}: {text}.")


@skill("alarm",
       r"(metti|imposta|crea|punta) (una |la )?sveglia (?P<rest>.+)",
       r"svegliami (?P<rest>.+)",
       r"sveglia (?P<rest>(alle|all|tra|fra|domani) .+)")
def alarm(m, raw, ctx):
    rest = m.group("rest")
    if rest.startswith(("tra ", "fra ")):
        seconds = parse_duration(rest)
        due = time.time() + seconds if seconds else None
    else:
        clock = parse_clock(rest if rest.startswith(("alle", "all", "per le", "a mezz", "domani")) else "alle " + rest)
        due = clock.timestamp() if clock else None
    if not due:
        return ActionResult(False, "A che ora? Per esempio: sveglia alle 7 e mezza.")
    item = _add(due, "", "alarm")
    return ActionResult(True, f"Sveglia {_when(item['due'])}. Ricorda: suona solo se il PC è acceso.")


@skill("list_timers",
       r"(che|quali|quanti) (timer|promemoria|sveglie)( ho| ci sono| hai)?( attivi| impostati)?",
       r"quanto manca( al timer| alla sveglia)?",
       r"(timer|promemoria|sveglie) attiv[ie]")
def list_timers(m, raw, ctx):
    with _lock:
        items = sorted(_items.values(), key=lambda i: i["due"])
    if not items:
        return ActionResult(True, "Non hai timer né promemoria attivi.")
    now = time.time()
    parts = []
    for i in items[:4]:
        if i["kind"] == "timer":
            parts.append(f"timer di {i['text']}, mancano {say_duration(i['due'] - now)}")
        elif i["kind"] == "alarm":
            parts.append(f"sveglia {_when(i['due'])}")
        else:
            parts.append(f"{i['text']} {_when(i['due'])}")
    return ActionResult(True, "Hai: " + "; ".join(parts) + ".")


@skill("cancel_timers",
       r"(cancella|annulla|elimina|togli|ferma|stoppa|spegni) (il |i |la |le |tutti i |tutte le )?(timer|promemoria|sveglia|sveglie)( attivi)?")
def cancel_timers(m, raw, ctx):
    with _lock:
        n = len(_items)
        _items.clear()
        _save()
    return ActionResult(True, "Cancellati." if n else "Non c'era niente da cancellare.")


@skill("stopwatch_start",
       r"(avvia|fai partire|parti|inizia|start) (il |un )?cronometro",
       r"cronometro (via|start|parti)")
def stopwatch_start(m, raw, ctx):
    global _stopwatch_start
    _stopwatch_start = time.time()
    return ActionResult(True, "Cronometro partito.")


@skill("stopwatch_stop",
       r"(ferma|stoppa|stop|blocca) (il )?cronometro",
       r"quanto segna( il cronometro)?",
       r"quanto tempo e passato( col cronometro| dal cronometro)?",
       r"cronometro (stop|fermo)")
def stopwatch_stop(m, raw, ctx):
    global _stopwatch_start
    if "cronometro" not in raw.lower() and _stopwatch_start is None:
        return ActionResult(False, "Il cronometro non è partito.")
    if _stopwatch_start is None:
        return ActionResult(False, "Il cronometro non è partito. Di': avvia il cronometro.")
    elapsed = time.time() - _stopwatch_start
    if "quanto" not in raw.lower():
        _stopwatch_start = None
    return ActionResult(True, f"{say_duration(elapsed)}.")
