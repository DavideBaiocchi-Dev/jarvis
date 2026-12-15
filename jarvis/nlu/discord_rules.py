"""Comandi per Discord: muto, assordati, vai su un canale o una chat, scrivi a qualcuno.

Si lavora sul testo originale (con la punteggiatura): in "scrivi a Marco: arrivo"
i due punti dicono dove finisce il nome e inizia il messaggio.
"""

import re
from typing import Optional

from jarvis.nlu.base import Intent
from jarvis.utils.text import normalize

DISCORD = "discord"

MUTE_RE = re.compile(
    r"^(muta(mi)?|smuta(mi)?|mutare|smutare|spegni|accendi|attiva|disattiva|riattiva|togli|rimetti|apri|chiudi)"
    r"( il| l| mio| il mio)* (microfono|micro|mic)( di| su| in)?( discord)?$"
    r"|^(mutami|smutami|muta discord|smuta discord|mettimi muto|toglimi muto)$"
)
DEAFEN_RE = re.compile(
    r"^(silenzia|assordami|assordati|disattiva|riattiva|togli|rimetti|spegni|accendi)( l| il| mio)* "
    r"(audio|cuffie|cuffia)( di| su| in)?( discord)?$"
    r"|^(assordami|assordati|silenzia discord|silenziami|deafen|togli audio discord)$"
)
VOICE_RE = re.compile(
    r"^(entra|vai|collegati|connettiti|unisciti|portami|metti(mi)?) (nel|nella|in|al|sul|sulla|dentro)"
    r"( canale)? (vocale|chat vocale|stanza) (.+)$"
)
CHANNEL_RE = re.compile(r"^(vai|passa|spostati|apri|portami) (nel|sul|al|in|nella|sulla) canale (.+)$")
DM_RE = re.compile(
    r"^(apri|vai (nella|sulla|in)|portami (nella|sulla|in)) (la |i |una )?"
    r"(chat|messaggi|messaggio|dm|privata|privato|conversazione) (con|di|a|ad) (.+)$"
)
EXPLICIT_RE = re.compile(r"^(vai|apri|passa|portami) (su|a|in|da) (.+) su discord$")
SEND_RE = re.compile(
    r"^\s*(scrivi|scrivere|scrivo|manda(re)?( un)? messaggio|mando( un)? messaggio|invia(re)?( un)? messaggio"
    r"|manda|mando|di'?|dì|dici|rispondi)\s+"
    r"(?P<prep>a|ad|al|alla|allo|agli|su|in|nel|nella|sul|sulla)\s+(?P<rest>.+)$",
    re.I | re.S,
)


def _clean_name(name: str) -> str:
    name = re.sub(r"^(canale|chat|vocale|server)\s+", "", name.strip(), flags=re.I)
    # "Pvvrq su Discord", "Marco in privato": il nome e solo la prima parte
    name = re.sub(r"\s+(su|in|nel|sul)( di)?\s+(discord|privato|chat)\b.*$", "", name, flags=re.I)
    return name.strip(" .,:;!?\"'")


def parse(raw: str) -> Optional[Intent]:
    norm = normalize(raw)
    if MUTE_RE.match(norm):
        return Intent(DISCORD, params={"op": "toggle_mute"}, raw=raw)
    if DEAFEN_RE.match(norm):
        return Intent(DISCORD, params={"op": "toggle_deafen"}, raw=raw)

    m = VOICE_RE.match(norm)
    if m:
        return Intent(DISCORD, params={"op": "goto", "kind": "voice", "name": _clean_name(m.group(m.lastindex or 0))}, raw=raw)
    m = CHANNEL_RE.match(norm)
    if m:
        return Intent(DISCORD, params={"op": "goto", "kind": "channel", "name": _clean_name(m.group(3))}, raw=raw)
    m = DM_RE.match(norm)
    if m:
        return Intent(DISCORD, params={"op": "goto", "kind": "user", "name": _clean_name(m.group(m.lastindex or 0))}, raw=raw)
    m = EXPLICIT_RE.match(norm)
    if m:
        return Intent(DISCORD, params={"op": "goto", "kind": "any", "name": _clean_name(m.group(3))}, raw=raw)

    m = SEND_RE.match(raw.strip())
    if m:
        prep = m.group("prep").lower()
        rest = m.group("rest").strip()
        kind = "user" if prep in ("a", "ad", "al", "alla", "allo", "agli") else "channel"
        name, text = _split_name_text(rest)
        text = text.rstrip(".").strip()  # Whisper chiude le frasi col punto, in chat di solito no
        if text:
            text = text[0].upper() + text[1:]
        if name:
            if kind == "user" and normalize(name).startswith("canale "):
                kind = "channel"
            # Senza testo ("manda un messaggio a Marco") Jarvis chiede cosa scrivere
            return Intent(DISCORD, params={"op": "send", "kind": kind, "name": _clean_name(name), "text": text}, raw=raw)
    return None


def _split_name_text(rest: str) -> tuple[str, str]:
    """'Marco: arrivo tra 10 minuti' / 'Marco, arrivo' / 'Marco che arrivo' / 'Marco arrivo' -> (nome, testo)."""
    if ":" in rest:
        name, text = rest.split(":", 1)
        return name.strip(), text.strip()
    # Le formule piu chiare prima: "con scritto ciao", "che dice ciao", "dicendo ciao"
    m = re.match(r"^(.+?)\s+(con (su )?scritto|che dice|che c'?è scritto|dicendo(gli|le)?|scrivendo(gli|le)?)\s+(.+)$",
                 rest, re.I | re.S)
    if m:
        return m.group(1).strip(), m.group(m.lastindex or 0).strip()
    if "," in rest:
        name, text = rest.split(",", 1)
        return name.strip(), text.strip()
    m = re.match(r"^(.+?)\s+che\s+(.+)$", rest, re.I | re.S)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    # "Pvvrq su Discord" senza testo: niente da scrivere
    if re.match(r"^\S+(\s+(su|in)( di)?\s+(discord|privato))?\s*\.?$", rest, re.I):
        return rest.strip(" ."), ""
    parts = rest.split(None, 1)
    return (parts[0], parts[1].strip()) if len(parts) == 2 else (rest, "")
