"""Dentro Jarvis: inoltra gli eventi all'HUD (e al pannello) e avvia la finestra dell'HUD.

Gli eventi arrivano alle pagine con Server-Sent Events su /api/events del pannello
(solo 127.0.0.1 e solo col token del pannello: un sito aperto nel browser non puo leggere
cosa dici). Ogni pagina collegata ha una sua coda; se una pagina non legge, i suoi
eventi vecchi si buttano invece di riempire la memoria.
"""

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from typing import Optional

from jarvis import events, hud
from jarvis.config import PROJECT_DIR

log = logging.getLogger(__name__)

# Eventi che interessano le pagine (gli altri restano dentro Jarvis)
FORWARDED = {"state", "conversation", "heard", "said", "speech", "card", "stats", "boot", "hud_config", "settings"}


class HudHub:
    def __init__(self, config: dict):
        self.config = config
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()
        self._process: Optional[subprocess.Popen] = None
        self._active_until = 0.0  # fino a quando mandare le statistiche (HUD visibile)
        self._connected = threading.Event()
        self._stop = threading.Event()
        events.subscribe(self._on_event)
        threading.Thread(target=self._stats_loop, name="jarvis-hud-stats", daemon=True).start()

    # ------------------------------------------------------------------ #
    @property
    def settings(self) -> dict:
        return hud.settings(self.config)

    def snapshot(self) -> dict:
        """Primo messaggio per chi si collega: impostazioni dell'HUD."""
        return {"event": "hud_config", "data": self.settings}

    def _on_event(self, event: str, data: dict) -> None:
        if event not in FORWARDED:
            return
        if event in ("state", "boot", "card", "heard", "said"):
            state = data.get("state")
            # Sfera visibile: si mandano le statistiche per i widget, per un po'
            self._active_until = time.monotonic() + (3 if state == "conversation_end" else 45)
        self.broadcast(event, data)

    def broadcast(self, event: str, data: dict) -> None:
        message = json.dumps({"event": event, "data": data}, ensure_ascii=False, default=str)
        with self._lock:
            clients = list(self._clients)
        for q in clients:
            try:
                q.put_nowait(message)
            except queue.Full:
                try:
                    q.get_nowait()  # la pagina e indietro: si butta il piu vecchio
                    q.put_nowait(message)
                except (queue.Empty, queue.Full):
                    pass

    # --- Server-Sent Events (usato da panel/server.py) ----------------- #
    def stream(self, write, alive=lambda: True) -> None:
        """Manda gli eventi a una pagina finche resta collegata. write(bytes) solleva se la pagina chiude."""
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._clients.append(q)
        self._connected.set()
        try:
            write(f"data: {json.dumps(self.snapshot(), ensure_ascii=False)}\n\n".encode())
            while alive() and not self._stop.is_set():
                try:
                    message = q.get(timeout=15)
                    write(f"data: {message}\n\n".encode())
                except queue.Empty:
                    write(b": ping\n\n")  # tiene viva la connessione
        finally:
            with self._lock:
                if q in self._clients:
                    self._clients.remove(q)

    def wait_connected(self, timeout: float) -> bool:
        """All'avvio: aspetta che l'HUD sia pronto, cosi vede la sequenza di accensione."""
        return self._connected.wait(timeout)

    @property
    def clients(self) -> int:
        with self._lock:
            return len(self._clients)

    # ------------------------------------------------------------------ #
    def _stats_loop(self) -> None:
        from jarvis.hud import stats

        while not self._stop.is_set():
            if self.clients and self.settings["widgets"] and time.monotonic() < self._active_until:
                try:
                    self.broadcast("stats", stats.collect(self.config))
                except Exception as e:  # noqa: BLE001 - psutil mancante o simili: i widget restano vuoti
                    log.debug("Statistiche HUD: %s", e)
                self._stop.wait(2)
            else:
                self._stop.wait(1)  # HUD nascosto: niente letture inutili

    # --- finestra dell'HUD (processo a parte) --------------------------- #
    def start_window(self, url: str) -> bool:
        if not self.settings["enabled"]:
            return False
        if self._process and self._process.poll() is None:
            return True
        env = dict(os.environ, JARVIS_HUD_URL=url, JARVIS_PARENT_PID=str(os.getpid()),
                   JARVIS_HUD_HIDE_FROM_CAPTURE="1" if self.settings["hide_from_capture"] else "0")
        try:
            self._process = subprocess.Popen(
                [sys.executable, "-m", "jarvis.hud"], cwd=str(PROJECT_DIR), env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as e:
            log.warning("HUD non avviato: %s", e)
            return False
        log.info("HUD avviato (processo %d)", self._process.pid)
        return True

    def stop_window(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
        self._process = None

    def apply(self) -> None:
        """Impostazioni cambiate (pannello o voce): la pagina si aggiorna, la finestra si accende o spegne."""
        self.broadcast("hud_config", self.settings)
        if not self.settings["enabled"]:
            self.stop_window()

    def close(self) -> None:
        self._stop.set()
        events.unsubscribe(self._on_event)
        self.stop_window()


_hub: Optional[HudHub] = None


def get(config: Optional[dict] = None) -> Optional[HudHub]:
    """L'hub di questo Jarvis (creato al primo uso con un config)."""
    global _hub
    if _hub is None and config is not None:
        _hub = HudHub(config)
    return _hub
