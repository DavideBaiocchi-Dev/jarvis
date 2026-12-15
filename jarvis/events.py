"""Bacheca degli eventi di Jarvis: chi vuole sapere cosa succede (icona, HUD, pannello) si iscrive.

Eventi usati:
- "state":  {"state": "idle" | "wake" | "listening" | "thinking" | "speaking" | "conversation_end" | "boot"}
- "conversation": {"active": bool}
- "heard":  {"text": ...}             la frase sentita (solo quelle rivolte a Jarvis)
- "said":   {"text": ...}             la risposta detta
- "level":  {"value": 0..1}           volume della voce di Jarvis mentre parla (per l'HUD)
- "card":   {"kind": ..., "data": {}} scheda olografica (meteo, mail, speed test...)

Chi ascolta non deve mai bloccare Jarvis: gli errori vengono scritti nel registro e ignorati.
"""

import logging
import threading
from typing import Any, Callable

log = logging.getLogger(__name__)

Listener = Callable[[str, dict], None]
_listeners: list[Listener] = []
_lock = threading.Lock()


def subscribe(fn: Listener) -> Listener:
    with _lock:
        if fn not in _listeners:
            _listeners.append(fn)
    return fn


def unsubscribe(fn: Listener) -> None:
    with _lock:
        if fn in _listeners:
            _listeners.remove(fn)


def emit(event: str, **data: Any) -> None:
    with _lock:
        targets = list(_listeners)
    for fn in targets:
        try:
            fn(event, data)
        except Exception:  # noqa: BLE001 - un ascoltatore rotto non deve fermare Jarvis
            log.exception("Ascoltatore di eventi fallito su %s", event)


def card(kind: str, **data: Any) -> None:
    """Scorciatoia per mostrare una scheda nell'HUD."""
    emit("card", kind=kind, data=data)
