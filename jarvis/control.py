"""Comandi del pannello: leggono lo stato di Jarvis e cambiano le impostazioni a caldo."""

import json
import logging
import threading
import time
from typing import Any, Optional

from jarvis import autostart, settings
from jarvis.hud import settings as hud_settings
from jarvis.actions.chat import fill_placeholders

log = logging.getLogger(__name__)
current: Optional["JarvisControl"] = None  # il controllo di questo Jarvis (None in console o nei test)

VOICES = [
    {"id": "en-AU-WilliamMultilingualNeural", "name": "William", "engine": "edge", "desc": "accento inglese, da maggiordomo"},
    {"id": "it-IT-DiegoNeural", "name": "Diego", "engine": "edge", "desc": "uomo, naturale"},
    {"id": "it-IT-GiuseppeMultilingualNeural", "name": "Giuseppe", "engine": "edge", "desc": "uomo, profondo"},
    {"id": "it-IT-IsabellaNeural", "name": "Isabella", "engine": "edge", "desc": "donna, naturale"},
    {"id": "it-IT-ElsaNeural", "name": "Elsa", "engine": "edge", "desc": "donna, chiara"},
    {"id": "sapi", "name": "Windows", "engine": "sapi", "desc": "offline, robotica"},
]


def common_phrases(config: dict) -> list[str]:
    """Le risposte che Jarvis dice piu spesso, da preparare in anticipo nella cache della voce."""
    chat_cfg = config.get("chat", {})
    address = str(chat_cfg.get("address") or "").strip()
    short = ["Fatto.", "Aperto.", "Chiuso.", "Chiusa.", "L'ho aperto.", "Ecco.", "Scritto.", "Inviato.",
             "Alzato.", "Abbassato.", "Prossima.", "Precedente.", "Segnato.", "Copiato.", "Incollato.",
             "Torno indietro.", "In pausa.", "Riprendo.", "Bloccato."]
    phrases = ["Jarvis pronto.", "Dimmi.", "Scusa, non ho capito il comando.", "A presto.",
               "Ok, cosa intendevi?", "Va bene, mi fermo qui.", *short]
    if address:
        phrases += [f"{p[:-1]}, {address}." for p in short]  # le versioni "Fatto, signore."
    names = [address] if address else (chat_cfg.get("user_name") or [""])
    names = names if isinstance(names, list) else [names]
    for topic in chat_cfg.get("topics", []):
        for reply in topic.get("replies", []):
            if "{ora}" in reply or "{data}" in reply:
                continue
            for name in names:
                for hour in (9, 15, 21):  # buongiorno, buon pomeriggio, buonasera
                    from datetime import datetime

                    phrases.append(fill_placeholders(reply, dict(chat_cfg, user_name=name),
                                                     datetime.now().replace(hour=hour)))
    return phrases


class JarvisControl:
    def __init__(self, config: dict, speaker, listener, assistant, on_pause_change=lambda paused: None):
        self.config = config
        self.speaker = speaker
        self.listener = listener
        self.assistant = assistant
        self._on_pause_change = on_pause_change
        self._lock = threading.Lock()
        self._test_gen = 0
        self.panel: Any = None  # PanelServer, impostato dall'icona
        global current
        current = self  # le impostazioni dette a voce passano da qui (skills/prefs.py)

    # ------------------------------------------------------------------ #
    def _sample_phrase(self) -> str:
        from jarvis.actions.chat import address_of

        name = address_of(self.config.get("chat", {})) or "signore"
        return f"Ai suoi ordini, {name}. Questa è la mia voce."

    def start_precache(self) -> None:
        def work():
            # Prima la frase di prova di OGNI voce, con velocita e tono attuali:
            # cosi nel pannello il cambio voce suona subito, senza aspettare internet
            from jarvis.tts.speaker import EdgeVoice

            sample = self._sample_phrase()
            for v in VOICES:
                if v["engine"] != "edge":
                    continue
                try:
                    voice = EdgeVoice(dict(self.config["tts"], edge_voice=v["id"]))
                    if not voice._cache_path(sample).exists():
                        voice.synthesize(sample)
                except Exception:  # noqa: BLE001 - senza internet si salta
                    break
            self.speaker.precache(common_phrases(self.config))

        threading.Thread(target=work, name="jarvis-precache", daemon=True).start()

    def state(self) -> dict:
        tts = self.config.get("tts", {})
        from jarvis.actions import browser

        session = browser._session
        bridge = getattr(session, "bridge", None)
        names = self.config.get("chat", {}).get("user_name") or []
        conv = self.config.get("conversation", {})
        return {
            "paused": bool(self.listener and self.listener.paused),
            "muted": bool(self.speaker.muted),
            "voice": tts.get("edge_voice") if tts.get("engine", "edge") == "edge" else "sapi",
            "voices": VOICES,
            "rate": _parse_signed(tts.get("edge_rate", "+0%")),
            "pitch": _parse_signed(tts.get("edge_pitch", "+0Hz")),
            "volume": round(float(tts.get("volume", 1.0)) * 100),
            "effect": tts.get("effect", "none") == "assistant",
            "names": names if isinstance(names, list) else [names],
            "city": self.config.get("chat", {}).get("city", ""),
            "address": self.config.get("chat", {}).get("address", ""),
            "skills": _skill_count(),
            "browser_enabled": browser.enabled(self.config),
            "ai_enabled": self.config.get("interpreter", {}).get("mode", "rules") != "rules",
            "ai_model": self.config.get("interpreter", {}).get("ai", {}).get("model", ""),
            "extension_connected": bool(bridge and bridge.connected),
            "autostart": autostart.is_enabled(),
            "admin": autostart.is_admin(),
            "threshold": round(float(self.listener.threshold or 0), 4) if self.listener else None,
            "silence": float(self.config.get("audio", {}).get("silence_seconds", 0.8)),
            "recent": self._recent_commands(),
            "confirmations": _confirmations(self.config),
            "hud": hud_settings(self.config),
            "conversation": {
                "enabled": bool(conv.get("enabled", True)),
                "window": float(conv.get("window_seconds", 30)),
                "game_mode": bool(conv.get("game_mode", False)),
                "game_window": float(conv.get("game_window_seconds", 10)),
                "active": bool(getattr(self.assistant, "in_conversation", False)),
            },
        }

    def _recent_commands(self, n: int = 12) -> list[dict]:
        history = getattr(self.assistant, "history", None)
        if history is None or not history.path.exists():
            return []
        events = history.load()
        wrong = {e.get("ref") for e in events if e.get("type") == "feedback"}
        out = []
        for e in reversed(events):
            if e.get("type") != "command":
                continue
            out.append({"time": e.get("ts", "")[11:16], "heard": e.get("command") or e.get("heard"),
                        "reply": e.get("reply"), "ok": bool(e.get("success")) and e.get("id") not in wrong})
            if len(out) >= n:
                break
        return out

    # ------------------------------------------------------------------ #
    def update(self, data: dict) -> dict:
        """Applica e salva le impostazioni arrivate dal pannello (o dette a voce)."""
        with self._lock:
            changes = build_changes(data)
            settings.save_overrides(changes)
            for section, values in settings.clean(changes).items():
                self.config.setdefault(section, {}).update(values)
            self._apply(changes)
        from jarvis import events

        events.emit("settings", changed=sorted(changes))  # il pannello aperto si aggiorna da solo
        return self.state()

    def _apply(self, changes: dict) -> None:
        tts = changes.get("tts", {})
        if set(tts) - {"muted"}:
            self.speaker.configure(self.config["tts"])  # voce, velocita, tono o volume cambiati
            self.start_precache()
        elif "muted" in tts:
            self.speaker.muted = tts["muted"]
        if "audio" in changes and self.listener:
            audio = changes["audio"]
            if "silence_seconds" in audio:
                self.listener.silence_seconds = audio["silence_seconds"]
            if "energy_threshold" in audio:
                self.listener.threshold = audio["energy_threshold"]
        if "hud" in changes:
            from jarvis.hud import hub

            h = hub.get()
            if h is not None:
                h.apply()
        if "conversation" in changes and self.assistant is not None:
            from jarvis.conversation import Conversation

            self.assistant.conversation = Conversation(self.config)
        if "chat" in changes or "modules" in changes or "interpreter" in changes:
            # Interprete rifatto: nomi nuovi e navigazione accesa/spenta valgono subito
            from jarvis.nlu import build_interpreter

            self.assistant.interpreter = build_interpreter(self.config)
            ai = getattr(self.assistant.interpreter, "ai", None)
            if ai is not None and "interpreter" in changes:
                threading.Thread(target=ai.warm_up, daemon=True).start()  # carica il modello subito
            if changes.get("modules", {}).get("browser_control"):
                from jarvis.app import start_browser_bridge

                start_browser_bridge(self.config)

    # ------------------------------------------------------------------ #
    def set_paused(self, paused: bool) -> dict:
        if self.listener:
            self.listener.paused = paused
            self._on_pause_change(paused)
        return self.state()

    def test_voice(self, text: Optional[str] = None) -> None:
        """Fa sentire la voce. Una prova nuova interrompe quella in corso invece di mettersi in coda."""
        phrase = (text or self._sample_phrase())[:200]
        self._test_gen += 1
        gen = self._test_gen

        def speak():
            self.speaker.stop_playback()
            if gen == self._test_gen:  # nel frattempo hai cliccato un'altra voce: questa si salta
                self.speaker.say(phrase, force=True)

        threading.Thread(target=speak, daemon=True).start()

    def recalibrate(self) -> dict:
        """Rimisura il rumore di fondo (resta in silenzio un secondo)."""
        if not self.listener:
            return self.state()
        was_paused = self.listener.paused
        self.listener.paused = True  # l'assistente smette di leggere il microfono
        time.sleep(0.6)
        try:
            threshold = self.listener.calibrate()
            settings.save_overrides({"audio": {"energy_threshold": threshold}})
            self.config.setdefault("audio", {})["energy_threshold"] = threshold
        finally:
            self.listener.paused = was_paused
        return self.state()

    def set_autostart(self, enabled: bool) -> dict:
        (autostart.enable if enabled else autostart.disable)()
        return self.state()


def build_changes(data: dict) -> dict:
    """Dalle chiavi del pannello ("voice", "rate", "hud"...) alle sezioni di config.json da cambiare."""
    changes: dict = {}
    if "voice" in data:
        if data["voice"] == "sapi":
            changes.setdefault("tts", {})["engine"] = "sapi"
        elif any(v["id"] == data["voice"] for v in VOICES):
            changes.setdefault("tts", {}).update(engine="edge", edge_voice=data["voice"])
    if "rate" in data:
        changes.setdefault("tts", {})["edge_rate"] = f"{_clamp(int(data['rate']), -50, 60):+d}%"
    if "pitch" in data:
        changes.setdefault("tts", {})["edge_pitch"] = f"{_clamp(int(data['pitch']), -40, 30):+d}Hz"
    if "volume" in data:
        changes.setdefault("tts", {})["volume"] = _clamp(int(data["volume"]), 0, 100) / 100
    if "effect" in data:
        changes.setdefault("tts", {})["effect"] = "assistant" if data["effect"] else "none"
    if "muted" in data:
        changes.setdefault("tts", {})["muted"] = bool(data["muted"])
    if "city" in data:
        changes.setdefault("chat", {})["city"] = str(data["city"]).strip()[:60]
    if "address" in data:
        changes.setdefault("chat", {})["address"] = str(data["address"]).strip()[:40]
    if "names" in data:
        names = [n.strip() for n in str(data["names"]).split(",") if n.strip()][:5]
        changes.setdefault("chat", {})["user_name"] = names
    if "ai_enabled" in data:
        changes.setdefault("interpreter", {})["mode"] = "rules_then_ai" if data["ai_enabled"] else "rules"
    if "browser_enabled" in data:
        changes.setdefault("modules", {})["browser_control"] = bool(data["browser_enabled"])
    if "silence" in data:
        changes.setdefault("audio", {})["silence_seconds"] = _clamp(float(data["silence"]), 0.3, 1.5)
    if "threshold" in data and data["threshold"]:
        changes.setdefault("audio", {})["energy_threshold"] = _clamp(float(data["threshold"]), 0.002, 0.2)
    if isinstance(data.get("confirmations"), dict):
        from jarvis.confirmations import DEFAULTS

        for key, value in data["confirmations"].items():
            if key in DEFAULTS:
                changes.setdefault("confirmations", {})[key] = bool(value)
    if "conversation_enabled" in data:
        changes.setdefault("conversation", {})["enabled"] = bool(data["conversation_enabled"])
    if "conversation_window" in data:
        changes.setdefault("conversation", {})["window_seconds"] = _clamp(float(data["conversation_window"]), 5, 120)
    if "game_mode" in data:
        changes.setdefault("conversation", {})["game_mode"] = bool(data["game_mode"])
    if "game_window" in data:
        changes.setdefault("conversation", {})["game_window_seconds"] = _clamp(float(data["game_window"]), 3, 60)
    if isinstance(data.get("hud"), dict):
        from jarvis import hud

        h = data["hud"]
        out = changes.setdefault("hud", {})
        for key in ("enabled", "widgets", "cards", "captions", "boot_animation", "hide_fullscreen", "idle_visible"):
            if key in h:
                out[key] = bool(h[key])
        if h.get("position") in hud.POSITIONS:
            out["position"] = h["position"]
        if "size" in h:
            out["size"] = int(_clamp(int(h["size"]), 160, 700))
        if "opacity" in h:
            out["opacity"] = _clamp(float(h["opacity"]), 0.2, 1.0)
        if "fps" in h:
            out["fps"] = int(_clamp(int(h["fps"]), 10, 60))
        if not out:
            changes.pop("hud")
    return changes


def _confirmations(config: dict) -> list[dict]:
    from jarvis.confirmations import DEFAULTS, LABELS, required

    return [{"key": k, "label": LABELS[k], "on": required(config, k)} for k in DEFAULTS]


def _skill_count() -> dict:
    from jarvis import skills

    n_skills, n_patterns = skills.count()
    return {"skills": n_skills, "patterns": n_patterns}


def _parse_signed(value: str) -> int:
    digits = "".join(c for c in str(value) if c in "+-0123456789")
    try:
        return int(digits or 0)
    except ValueError:
        return 0


def _clamp(value, low, high):
    return max(low, min(high, value))


def to_json(data) -> bytes:
    return json.dumps(data, ensure_ascii=False).encode("utf-8")
