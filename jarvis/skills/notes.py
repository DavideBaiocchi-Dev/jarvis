"""Note veloci, lettura degli appunti, dettatura nella finestra aperta."""

import re
from datetime import datetime

from jarvis.actions.base import ActionResult
from jarvis.config import PROJECT_DIR
from jarvis.input import keyboard as kb
from jarvis.skills import skill

NOTES = PROJECT_DIR / "data" / "note.txt"


def _raw_after(raw: str, pattern: str) -> str:
    m = re.search(pattern, raw, re.I)
    return raw[m.end():].strip(" :,") if m else ""


@skill("note_add",
       r"(prendi nota|prendi appunti|annota|annotati|segna|segnati|scrivi nelle note|aggiungi alle note|nota)( che| di)? (?P<t>.+)")
def note_add(m, raw, ctx):
    text = _raw_after(raw, r"(prendi nota|prendi appunti|annota(ti)?|segna(ti)?|scrivi nelle note|aggiungi alle note|nota)\s*(che|di)?\s*")
    text = text.rstrip(".") or m.group("t")
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    with NOTES.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%d/%m %H:%M}  {text}\n")
    return ActionResult(True, "Segnato.")


@skill("note_read",
       r"(leggimi|leggi|dimmi|quali sono|che cosa c e nelle|cosa c e nelle) (le |le mie )?note",
       r"(cosa|che) (ho segnato|ho annotato|c e nelle note)")
def note_read(m, raw, ctx):
    if not NOTES.exists() or not NOTES.read_text(encoding="utf-8").strip():
        return ActionResult(True, "Non hai note.")
    lines = [line.split("  ", 1)[-1] for line in NOTES.read_text(encoding="utf-8").splitlines() if line.strip()]
    last = lines[-5:]
    intro = f"Hai {len(lines)} note. " + ("Le ultime: " if len(lines) > 5 else "")
    return ActionResult(True, intro + ". ".join(last) + ".")


@skill("note_clear",
       r"(cancella|elimina|svuota|pulisci) (tutte )?(le |le mie )?note")
def note_clear(m, raw, ctx):
    if not NOTES.exists():
        return ActionResult(True, "Non hai note.")
    if not ctx.confirm("Cancello tutte le note? Rispondi sì o no."):
        return ActionResult(True, "Va bene, le tengo.")
    NOTES.write_text("", encoding="utf-8")
    return ActionResult(True, "Note cancellate.")


@skill("note_open",
       r"(apri|aprimi|mostrami|fammi vedere) (le |le mie )?note")
def note_open(m, raw, ctx):
    import os

    NOTES.parent.mkdir(parents=True, exist_ok=True)
    NOTES.touch(exist_ok=True)
    os.startfile(NOTES)
    return ActionResult(True, "Aperte.")


@skill("clipboard_read",
       r"(leggimi|leggi|dimmi|cosa c e (ne)?gli|cosa ho (negli|copiato( negli)?)) (gli )?(appunti|copiato)",
       r"cosa ho copiato")
def clipboard_read(m, raw, ctx):
    from jarvis.input.clipboard import read_text

    text = " ".join(read_text().split())
    if not text:
        return ActionResult(True, "Gli appunti sono vuoti.")
    return ActionResult(True, text[:400] + (" … e continua." if len(text) > 400 else ""))


@skill("dictate",
       r"(detta|dettatura|scrivi qui|scrivi qua|digita qui|scrivi nella finestra)( che)? (?P<t>.+)")
def dictate(m, raw, ctx):
    """Scrive il testo nella finestra che hai davanti (chat, documento, ricerca...)."""
    text = _raw_after(raw, r"(detta(tura)?|scrivi qui|scrivi qua|digita qui|scrivi nella finestra)\s*(che)?\s*")
    if not text:
        return ActionResult(False, "Cosa devo scrivere?")
    text = text.rstrip(".") if text.count(".") == 1 else text
    kb.type_in_foreground(text)
    return ActionResult(True, "Scritto.")


@skill("copy_paste",
       r"(copia|copiami)( tutto| il testo| questo)?",
       r"(incolla|incollami)( qui| qua)?",
       r"(seleziona tutto)",
       r"(annulla|undo|ctrl z)")
def copy_paste(m, raw, ctx):
    norm = m.group(0)
    if norm.startswith("copia"):
        if "tutto" in norm:
            kb.hotkey("ctrl", "a")
        kb.hotkey("ctrl", "c")
        return ActionResult(True, "Copiato.")
    if norm.startswith("incolla"):
        kb.hotkey("ctrl", "v")
        return ActionResult(True, "Incollato.")
    if norm.startswith("seleziona"):
        kb.hotkey("ctrl", "a")
        return ActionResult(True, "Fatto.")
    kb.hotkey("ctrl", "z")
    return ActionResult(True, "Annullato.")
