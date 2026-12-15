"""Registro dei comandi: la "memoria" da cui Jarvis imparera le tue abitudini.

Ogni riga di data/history.jsonl e un evento JSON, e il file si scrive solo in
coda (mai riscritto), cosi un crash non rovina i dati gia raccolti. Due tipi:

- "command":  una frase rivolta a Jarvis, con cosa ha capito e com'e andata
    {"type": "command", "id": "...", "ts": "...", "mode": "voice",
     "heard": "Jarvis, apri Discord.", "command": "apri discord",
     "intent": {"name": "open_program", "target": "discord", "params": {...}, "source": "rules"},
     "success": true, "reply": "Fatto, ho aperto Discord.", "corrects": null}

- "feedback": una correzione detta dopo ("no Jarvis, intendevo Spotify")
    {"type": "feedback", "ref": "<id del comando sbagliato>", "ts": "...",
     "verdict": "wrong", "correction": "spotify", "fixed_by": "<id del comando giusto>"}

Questi dati servono per le scorciatoie automatiche, per gli esempi da dare
all'AI e, piu avanti, per l'allenamento (fine-tuning). Restano solo sul tuo PC.
"""

import json
import threading
import time
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from jarvis.config import PROJECT_DIR
from jarvis.nlu.base import Intent


class History:
    def __init__(self, history_cfg: dict, mode: str = "voice"):
        path = Path(history_cfg.get("path", "data/history.jsonl"))
        self.path = path if path.is_absolute() else PROJECT_DIR / path
        self.mode = mode
        self.correction_window = float(history_cfg.get("correction_window_seconds", 45))
        self._lock = threading.Lock()
        # Ultimo comando eseguito: e quello che una correzione puo segnare come sbagliato
        self.last: Optional[dict] = None
        self._last_time = 0.0

    # ------------------------------------------------------------------ #
    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")

    def log_command(
        self,
        heard: str,
        command: str,
        intent: Optional[Intent],
        success: bool,
        reply: str,
        corrects: Optional[str] = None,
    ) -> dict:
        event: dict[str, Any] = {
            "type": "command",
            "id": uuid.uuid4().hex[:12],
            "ts": self._now(),
            "mode": self.mode,
            "heard": heard,
            "command": command,
            "intent": asdict(intent) if intent else None,
            "success": success,
            "reply": reply,
            "corrects": corrects,
        }
        # "raw" e gia in "heard": non serve ripeterlo
        if event["intent"]:
            event["intent"].pop("raw", None)
        self._append(event)
        self.last = event
        self._last_time = time.monotonic()
        return event

    def log_feedback(self, ref: str, correction: Optional[str], fixed_by: Optional[str] = None) -> None:
        self._append({
            "type": "feedback",
            "ref": ref,
            "ts": self._now(),
            "verdict": "wrong",
            "correction": correction,
            "fixed_by": fixed_by,
        })

    def last_correctable(self) -> Optional[dict]:
        """L'ultimo comando, se e abbastanza recente da poter essere corretto."""
        if self.last and time.monotonic() - self._last_time <= self.correction_window:
            return self.last
        return None

    # ------------------------------------------------------------------ #
    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        events = []
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue  # riga rovinata (es. PC spento a meta scrittura): si salta
        return events


def summarize(events: list[dict], top: int = 10) -> str:
    """Riepilogo leggibile del registro, per `python main.py --storia`."""
    commands = [e for e in events if e.get("type") == "command"]
    wrong_ids = {e["ref"] for e in events if e.get("type") == "feedback"}
    if not commands:
        return "Il registro e vuoto: usa Jarvis per un po' e riprova."

    understood = [c for c in commands if c.get("intent")]
    not_understood = [c for c in commands if not c.get("intent")]
    failed = [c for c in understood if not c.get("success")]

    def label(c: dict) -> str:
        i = c["intent"]
        return f"{i['name']} -> {i.get('target') or i.get('params', {}).get('say') or i.get('params', {}).get('url', '')}"

    lines = [
        f"Comandi registrati: {len(commands)} (dal {commands[0]['ts'][:10]} al {commands[-1]['ts'][:10]})",
        f"  capiti: {len(understood)}   non capiti: {len(not_understood)}   "
        f"falliti: {len(failed)}   corretti da te: {len(wrong_ids)}",
        "",
        "Azioni piu frequenti:",
    ]
    for action, n in Counter(label(c) for c in understood if c["id"] not in wrong_ids).most_common(top):
        lines.append(f"  {n:4d}  {action}")

    phrases = Counter(c["command"] for c in commands if c.get("command"))
    lines += ["", "Frasi piu usate:"]
    lines += [f"  {n:4d}  {p}" for p, n in phrases.most_common(top)]

    if not_understood:
        lines += ["", "Ultime frasi non capite (candidati per nuove regole o per l'AI):"]
        lines += [f"  - {c['command'] or c['heard']}" for c in not_understood[-top:]]

    wrong = [c for c in commands if c["id"] in wrong_ids]
    if wrong:
        corrections = {e["ref"]: e.get("correction") for e in events if e.get("type") == "feedback"}
        lines += ["", "Ultimi errori corretti da te:"]
        for c in wrong[-top:]:
            lines.append(f"  - \"{c['command']}\" -> capito {label(c) if c.get('intent') else 'niente'}"
                         f", intendevi: {corrections.get(c['id']) or '?'}")
    return "\n".join(lines)
