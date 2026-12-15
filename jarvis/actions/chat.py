"""Chiacchiere a regole: saluti, "come stai", ora, data, qualche battuta.

Le frasi stanno in config.json -> chat.topics, cosi si cambiano senza toccare
il codice. Quando arrivera l'AI locale, le chiacchiere libere passeranno a lei;
queste restano come risposte istantanee per le frasi piu comuni.
"""

import random
from datetime import datetime

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent

GIORNI = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre"]


def _saluto(now: datetime) -> str:
    if 5 <= now.hour < 13:
        return "Buongiorno"
    if 13 <= now.hour < 18:
        return "Buon pomeriggio"
    return "Buonasera"


def _ora(now: datetime) -> str:
    """Frase completa: 'Sono le 14 e 5', 'È l'una', 'È mezzanotte e 20'."""
    minutes = f" e {now.minute}" if now.minute else ""
    if now.hour == 0:
        return f"È mezzanotte{minutes}"
    if now.hour == 1:
        return f"È l'una{minutes}"
    return f"Sono le {now.hour}{minutes}"


def address_of(chat_cfg: dict) -> str:
    """Come Jarvis si rivolge a te: 'signore' (chat.address), altrimenti uno dei tuoi nomi a caso."""
    address = str(chat_cfg.get("address") or "").strip()
    if address:
        return address
    names = chat_cfg.get("user_name", "")
    return (random.choice(names) if isinstance(names, list) and names else str(names or "")).strip()


def fill_placeholders(reply: str, chat_cfg: dict, now: datetime | None = None) -> str:
    now = now or datetime.now()
    name = address_of(chat_cfg)
    text = reply.format(
        nome=name,
        saluto=_saluto(now),
        ora=_ora(now),
        data=f"{GIORNI[now.weekday()]} {now.day} {MESI[now.month - 1]}",
    )
    # Senza nome restano spazi o virgole di troppo: "Ciao , eccomi" -> "Ciao, eccomi"
    return " ".join(text.replace(" ,", ",").replace(" !", "!").replace(" .", ".").split())


def chat(intent: Intent, ctx: ActionContext) -> ActionResult:
    chat_cfg = ctx.config.get("chat", {})
    topics = chat_cfg.get("topics", [])
    topic = intent.params.get("topic")
    if topic is None or not (0 <= topic < len(topics)) or not topics[topic].get("replies"):
        return ActionResult(False, "Non so bene cosa risponderti.")
    reply = fill_placeholders(random.choice(topics[topic]["replies"]), chat_cfg)
    # Se Jarvis fa una domanda, ascolta la risposta senza bisogno di ridire "Jarvis"
    return ActionResult(True, reply, follow_up=reply.rstrip().endswith("?"))
