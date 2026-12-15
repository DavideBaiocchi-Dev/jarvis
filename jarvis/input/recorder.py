"""Registratore delle app desktop per "Jarvis, impara" (Discord, Blocco note, impostazioni...).

A ogni clic salva NOME, TIPO DI CONTROLLO e FINESTRA dell'elemento sotto il mouse (UI Automation),
non le coordinate: cosi la procedura funziona anche se la finestra si sposta o cambia dimensione.
Registra anche le scorciatoie da tastiera (Ctrl/Alt/Win + tasto). NON registra quello che scrivi
(non e un keylogger), e mai i campi password.
I clic dentro Chrome li registra l'estensione (piu precisa), quindi qui si saltano.
"""

import ctypes
import logging
import threading
import time
from typing import Callable, Optional

log = logging.getLogger(__name__)

VK_LBUTTON = 0x01
MODIFIERS = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B}
KEYS = {**{chr(c).lower(): c for c in range(0x41, 0x5B)}, **{str(d): 0x30 + d for d in range(10)},
        **{f"f{i}": 0x6F + i for i in range(1, 13)}, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "space": 0x20,
        "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "delete": 0x2E}
BROWSER_PROCESSES = {"chrome.exe"}
OWN_TITLES = {"Jarvis HUD", "Jarvis"}


class DesktopRecorder:
    def __init__(self, skip_browser: bool = True, describe: Optional[Callable[[int, int], Optional[dict]]] = None):
        self.steps: list[dict] = []
        self.skip_browser = skip_browser
        self._describe = describe
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="jarvis-recorder", daemon=True)
        self._thread.start()

    def stop(self) -> list[dict]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        return list(self.steps)

    # ------------------------------------------------------------------ #
    def on_click(self, info: Optional[dict]) -> None:
        """Un clic su un elemento descritto da uia.element_at (separato per poterlo provare nei test)."""
        if not info or info.get("is_password"):
            return  # i campi password non si registrano mai
        if info.get("window") in OWN_TITLES:
            return
        if self.skip_browser and str(info.get("process", "")).lower() in BROWSER_PROCESSES:
            return
        if not info.get("name") and not info.get("automation_id"):
            return  # elemento senza nome: non si potrebbe ritrovare
        self.steps.append({
            "type": "desktop_click", "t": int(time.time() * 1000),
            "target": {k: info.get(k, "") for k in ("name", "control", "automation_id", "window", "process")},
        })

    def on_hotkey(self, keys: list[str], window: str, process: str) -> None:
        if self.skip_browser and process.lower() in BROWSER_PROCESSES:
            return
        last = self.steps[-1] if self.steps else None
        if last and last.get("type") == "hotkey" and last.get("keys") == keys and int(time.time() * 1000) - last["t"] < 400:
            return  # tasto tenuto premuto
        self.steps.append({"type": "hotkey", "t": int(time.time() * 1000), "keys": keys,
                           "target": {"window": window, "process": process}})

    # ------------------------------------------------------------------ #
    def _loop(self) -> None:
        from ctypes import wintypes

        from jarvis.input import keyboard as kb
        from jarvis.input import uia

        user32 = ctypes.windll.user32
        describe = self._describe or uia.element_at
        was_down = False
        pressed: set[str] = set()
        while not self._stop.is_set():
            down = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
            if down and not was_down:
                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                self.on_click(describe(pt.x, pt.y))
            was_down = down

            mods = [m for m, vk in MODIFIERS.items() if user32.GetAsyncKeyState(vk) & 0x8000]
            if any(m in mods for m in ("ctrl", "alt", "win")):
                for name, vk in KEYS.items():
                    if user32.GetAsyncKeyState(vk) & 0x8000:
                        if name not in pressed:
                            pressed.add(name)
                            hwnd = kb.foreground()
                            self.on_hotkey(mods + [name], kb.window_title(hwnd), uia._process_of(hwnd))
                    else:
                        pressed.discard(name)
            else:
                pressed.clear()
            time.sleep(0.03)
