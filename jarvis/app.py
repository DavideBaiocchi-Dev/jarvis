"""Montaggio dei pezzi di Jarvis, usato sia dalla console (main.py) sia dall'icona (tray.py)."""

import os
import time
from typing import Callable, Optional

from jarvis.assistant import Assistant
from jarvis.memory.history import History

# La cache dei modelli Whisper funziona anche senza symlink: niente avviso a ogni avvio
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def make_history(config: dict, mode: str) -> Optional[History]:
    history_cfg = config.get("history", {})
    return History(history_cfg, mode=mode) if history_cfg.get("enabled", True) else None


def build_voice_assistant(config: dict, speaker, on_status: Callable[[str], None] = lambda s: None):
    """Carica Whisper, apre il microfono e restituisce (assistant, listener).

    on_status riceve messaggi di avanzamento ("Carico Whisper...") per chi vuole mostrarli.
    """
    from jarvis.audio.listener import Listener
    from jarvis.stt.transcriber import Transcriber

    on_status("Carico il riconoscimento vocale...")
    # I nomi dei contatti Discord imparati aiutano Whisper a scriverli giusti ("Pvvrq", non "VWR Q")
    from jarvis.actions.discord import contacts

    stt_cfg = dict(config["stt"])
    known = contacts.known()
    if known:
        stt_cfg["initial_prompt"] = (stt_cfg.get("initial_prompt") or "") + " Jarvis, scrivi a " + ", ".join(known[:15]) + "."
    transcriber = Transcriber(stt_cfg, config["wake_words"])
    listener = Listener(config["audio"])
    on_status("Calibro il microfono, resta in silenzio un secondo...")
    listener.start()

    def hear_voice(timeout):
        if listener.paused:
            time.sleep(0.3)  # in pausa: nessun ascolto, e niente giri a vuoto della CPU
            return None
        audio = listener.listen(timeout)
        if audio is None or listener.paused:
            return None
        return transcriber.transcribe(audio)

    assistant = Assistant(
        config, hear_voice, speaker, after_speaking=listener.flush, history=make_history(config, "voice"),
        level=lambda: listener.last_level,
    )
    start_browser_bridge(config)
    from jarvis.skills import timers

    timers.start(assistant)  # promemoria e sveglie: parlano con la voce dell'assistente

    ai = getattr(assistant.interpreter, "ai", None)
    if ai is not None:
        import threading

        # Il modello AI si carica sulla scheda video in background: la prima frase libera e subito veloce
        threading.Thread(target=ai.warm_up, name="jarvis-ai-warmup", daemon=True).start()
    return assistant, listener


def start_browser_bridge(config: dict) -> None:
    """Con l'estensione di Chrome il ponte va acceso subito, cosi si collega prima del primo comando."""
    from jarvis.actions import browser

    if browser.enabled(config) and config.get("browser", {}).get("mode", "extension") == "extension":
        browser.get_session(config)
