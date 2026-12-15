"""Jarvis in background, con un'icona nella barra delle icone (vicino all'orologio).

Niente console: i messaggi finiscono in data/jarvis.log ("Mostra registro" nel menu).
Menu col tasto destro: pausa ascolto, registro, config, avvio con Windows, esci.
"""

import ctypes
import logging
import os
import subprocess
import sys
import threading
import traceback
from datetime import datetime

import pystray
from PIL import Image, ImageDraw

from jarvis import autostart
from jarvis.config import DEFAULT_CONFIG_PATH, PROJECT_DIR, ConfigError, load_config

LOG_PATH = PROJECT_DIR / "data" / "jarvis.log"
MAX_LOG_BYTES = 2_000_000
MUTEX_NAME = "Local\\JarvisVoiceAssistant"

# Colori dell'anello dell'icona per ogni stato
COLORS = {
    "loading": (255, 176, 32),   # arancio: caricamento
    "listening": (0, 200, 255),  # azzurro: in ascolto
    "conversation": (40, 255, 140),  # verde: conversazione attiva (non serve ridire "Jarvis")
    "paused": (120, 120, 120),   # grigio: in pausa
    "error": (230, 60, 60),      # rosso: qualcosa non va
}
STATUS_TEXT = {
    "loading": "Jarvis: avvio in corso...",
    "listening": "Jarvis: in ascolto",
    "conversation": "Jarvis: conversazione attiva",
    "paused": "Jarvis: in pausa",
    "error": "Jarvis: errore (vedi registro)",
}

log = logging.getLogger("jarvis.tray")


# ---------------------------------------------------------------------- #
def make_icon(state: str) -> Image.Image:
    """Icona disegnata al volo: cerchio scuro con anello colorato e punto centrale."""
    size = 64
    color = COLORS[state]
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, size - 2, size - 2), fill=(18, 22, 30, 255))
    d.ellipse((8, 8, size - 8, size - 8), outline=color, width=6)
    d.ellipse((24, 24, size - 24, size - 24), fill=color)
    return img


class _StampedWriter:
    """Al posto della console: scrive su file aggiungendo l'ora alle righe di print()."""

    def __init__(self, f):
        self._f = f
        self._lock = threading.Lock()
        self._line_start = True

    def write(self, text: str) -> int:
        with self._lock:
            for part in text.splitlines(keepends=True):
                if self._line_start and part.strip():
                    self._f.write(datetime.now().strftime("%H:%M:%S "))
                self._f.write(part)
                self._line_start = part.endswith("\n")
            self._f.flush()
        return len(text)

    def flush(self) -> None:
        self._f.flush()


def _setup_logging() -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if LOG_PATH.exists() and LOG_PATH.stat().st_size > MAX_LOG_BYTES:
        LOG_PATH.replace(LOG_PATH.with_suffix(".old.log"))
    f = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    f.write(f"\n===== Avvio {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
    sys.stdout = _StampedWriter(f)  # le righe "Sentito: ..." e "Jarvis: ..."
    sys.stderr = f
    logging.basicConfig(
        level=logging.INFO, stream=f,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S",
    )
    for noisy in ("faster_whisper", "httpx", "httpx2", "huggingface_hub", "comtypes", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _already_running() -> bool:
    """Un solo Jarvis alla volta: due insieme risponderebbero entrambi a ogni comando."""
    global _MUTEX
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _MUTEX = kernel32.CreateMutexW(None, False, MUTEX_NAME)  # resta aperto finche Jarvis gira
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


_MUTEX = None


# ---------------------------------------------------------------------- #
class TrayApp:
    def __init__(self):
        self.state = "loading"
        self.assistant = None
        self.listener = None
        self.panel = None
        self.hub = None
        self.icon = pystray.Icon("jarvis", make_icon("loading"), STATUS_TEXT["loading"], menu=self._menu())

    def _menu(self) -> pystray.Menu:
        item = pystray.MenuItem
        return pystray.Menu(
            item(lambda _: STATUS_TEXT[self.state], None, enabled=False),
            pystray.Menu.SEPARATOR,
            # default=True: anche il doppio clic sull'icona apre il pannello
            item("Pannello di controllo", self._open_panel, default=True,
                 enabled=lambda _: self.panel is not None),
            item("Pausa ascolto", self._toggle_pause, checked=lambda _: self.state == "paused",
                 enabled=lambda _: self.listener is not None),
            item("Mostra registro", self._open_log),
            item("Apri config.json", self._open_config),
            item("Avvia con Windows", self._toggle_autostart, checked=lambda _: self._autostart_on),
            pystray.Menu.SEPARATOR,
            item("Esci", self._quit),
        )

    # --- stato ---------------------------------------------------------- #
    def set_state(self, state: str) -> None:
        self.state = state
        self.icon.icon = make_icon(state)
        self.icon.title = STATUS_TEXT[state]
        self.icon.update_menu()

    def notify(self, message: str) -> None:
        try:
            self.icon.notify(message, "Jarvis")
        except Exception:  # noqa: BLE001 - le notifiche sono un di piu
            log.warning("Notifica non mostrata: %s", message)

    # --- voci del menu -------------------------------------------------- #
    def _toggle_pause(self, icon, item) -> None:
        if self.listener is None:
            return
        self.listener.paused = not self.listener.paused
        self.set_state("paused" if self.listener.paused else "listening")
        log.info("Ascolto %s", "in pausa" if self.listener.paused else "ripreso")

    def _open_panel(self, icon=None, item=None) -> None:
        if self.panel is not None:
            self.panel.open()

    def _open_log(self, icon, item) -> None:
        subprocess.Popen(["notepad.exe", str(LOG_PATH)])

    def _open_config(self, icon, item) -> None:
        subprocess.Popen(["notepad.exe", str(DEFAULT_CONFIG_PATH)])

    def _toggle_autostart(self, icon, item) -> None:
        # In un thread a parte: puo aspettare che tu risponda al prompt UAC
        def work():
            if self._autostart_on:
                ok = autostart.disable()
                self.notify("Non partirò più con Windows." if ok else "Non sono riuscito a togliere l'avvio automatico.")
            else:
                ok = autostart.enable()
                self.notify("Da ora parto da solo all'accensione, come amministratore."
                            if ok else "Avvio automatico non attivato (prompt UAC rifiutato?).")
            self._autostart_on = autostart.is_enabled()
            self.icon.update_menu()

        threading.Thread(target=work, daemon=True).start()

    def _quit(self, icon=None, item=None) -> None:
        log.info("Uscita dal menu")
        if self.assistant is not None:
            self.assistant.stop_requested = True
        if self.listener is not None:
            self.listener.paused = True  # sblocca l'attesa del microfono
        if self.hub is not None:
            self.hub.close()  # chiude anche la finestra dell'HUD
        self.icon.stop()

    # --- avvio ---------------------------------------------------------- #
    def _worker(self) -> None:
        """Carica Jarvis e lo fa girare; in un thread, cosi l'icona resta reattiva."""
        try:
            config = load_config()
            from jarvis.app import build_voice_assistant
            from jarvis.tts.speaker import Speaker

            speaker = Speaker(config["tts"])
            self.assistant, self.listener = build_voice_assistant(config, speaker, on_status=log.info)

            # Pannello di controllo (127.0.0.1) e frasi ricorrenti preparate in anticipo
            from jarvis.control import JarvisControl
            from jarvis.panel.server import PanelServer

            from jarvis.hud import hub as hud_hub

            hub = hud_hub.get(config)
            self.hub = hub
            control = JarvisControl(
                config, speaker, self.listener, self.assistant,
                on_pause_change=lambda paused: self.set_state("paused" if paused else "listening"),
            )
            panel = PanelServer(control, int(config.get("panel", {}).get("port", 47116)), hub=hub)
            if panel.start():
                self.panel = panel
                control.panel = panel  # "accendi la sfera" a voce riapre la finestra dell'HUD
                # Interfaccia 3D: processo a parte; si aspetta un attimo che sia pronta per l'avvio animato
                if hub is not None and hub.start_window(panel.hud_url):
                    hub.wait_connected(8)
            control.start_precache()
            self.set_state("paused" if self.listener.paused else "listening")

            from jarvis import events

            def on_event(event: str, data: dict) -> None:
                if event == "conversation" and self.state in ("listening", "conversation"):
                    self.set_state("conversation" if data.get("active") else "listening")

            events.subscribe(on_event)
            self.notify("Sono in ascolto. Di' \"Jarvis\" e un comando.")
            self.assistant.run()
        except ConfigError as e:
            self.set_state("error")
            self.notify(f"Errore in config.json: {e}")
            log.error("Configurazione: %s", e)
            return
        except Exception as e:  # noqa: BLE001 - qualunque errore va mostrato, non c'e console
            self.set_state("error")
            self.notify(f"Non riesco ad avviarmi: {e}")
            log.error("Errore all'avvio:\n%s", traceback.format_exc())
            return
        # Il ciclo e finito: comando vocale "esci" oppure "Esci" dal menu
        if not self.assistant.stop_requested:
            self.icon.stop()

    def run(self) -> None:
        self._autostart_on = autostart.is_enabled()

        def on_ready(icon):
            icon.visible = True
            threading.Thread(target=self._worker, daemon=True).start()

        self.icon.run(setup=on_ready)
        if self.listener is not None:
            try:
                self.listener.stop()
            except Exception:  # noqa: BLE001
                pass


def main() -> int:
    os.chdir(PROJECT_DIR)
    _setup_logging()
    if _already_running():
        log.info("Jarvis e gia in esecuzione: esco.")
        ctypes.windll.user32.MessageBoxW(None, "Jarvis è già in esecuzione (icona vicino all'orologio).",
                                         "Jarvis", 0x40)
        return 0
    log.info("Jarvis in background (amministratore: %s)", autostart.is_admin())
    TrayApp().run()
    log.info("Jarvis chiuso.")
    # Chiusura netta: thread audio e di Whisper non devono tenere vivo il processo
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
