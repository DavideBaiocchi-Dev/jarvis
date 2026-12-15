"""Abilita di Jarvis: tante piccole funzioni, ognuna con i suoi modi di dirla.

Ogni modulo di questa cartella registra le sue abilita con @skill(nome, *frasi):
le frasi sono espressioni regolari sul testo normalizzato (minuscole, senza accenti
ne punteggiatura). La prima abilita la cui frase corrisponde vince.

Per aggiungerne una: scrivi la funzione in un modulo qui (o in uno nuovo, poi
importalo in fondo a questo file) e decorala con @skill.
"""

import re
from dataclasses import dataclass
from typing import Callable, Optional

from jarvis.nlu.base import Intent
from jarvis.utils.text import normalize

SKILL = "skill"


@dataclass
class Skill:
    name: str
    patterns: list[re.Pattern]
    handler: Callable  # handler(m: re.Match, raw: str, ctx) -> ActionResult
    check: Optional[Callable] = None  # check(m) -> bool: controllo in piu prima di accettare la frase


REGISTRY: list[Skill] = []


def skill(name: str, *patterns: str, check: Optional[Callable] = None):
    """Decoratore: registra una funzione come abilita, con le sue frasi."""
    compiled = [re.compile(p if p.startswith("^") else rf"^{p}$") for p in patterns]

    def wrap(fn):
        REGISTRY.append(Skill(name, compiled, fn, check))
        return fn

    return wrap


def match(text: str) -> Optional[Intent]:
    norm = normalize(text)
    if not norm:
        return None
    for sk in REGISTRY:
        for pattern in sk.patterns:
            m = pattern.match(norm)
            if m and (sk.check is None or sk.check(m)):
                return Intent(SKILL, target=sk.name, params={"groups": m.groupdict(), "raw": text}, raw=text)
    return None


def run(intent: Intent, ctx):
    from jarvis.actions.base import ActionResult

    for sk in REGISTRY:
        if sk.name == intent.target:
            norm = normalize(intent.params.get("raw", ""))
            for pattern in sk.patterns:
                m = pattern.match(norm)
                if m:
                    return sk.handler(m, intent.params.get("raw", ""), ctx)
            return sk.handler(None, intent.params.get("raw", ""), ctx)
    return ActionResult(False, "Questa abilità non la trovo.")


def count() -> tuple[int, int]:
    """(abilita, frasi) registrate: per il pannello e il README."""
    return len(REGISTRY), sum(len(s.patterns) for s in REGISTRY)


# Ordine = priorita: le abilita piu specifiche prima
from jarvis.skills import timers, prefs, screen, diagnostics, analysis, teach  # noqa: E402,F401
from jarvis.actions import claude_bridge, email  # noqa: E402,F401 - Claude e Gmail (le frasi stanno con l'azione)
from jarvis.skills import discord_digest, volume, system, mathx, info, notes, fun  # noqa: E402,F401
