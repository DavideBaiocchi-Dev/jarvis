"""Finestra dell'HUD: trasparente, sempre davanti, non prende i clic, fuori dalla barra delle applicazioni.

Si avvia da sola con Jarvis (jarvis/hud/hub.py), con:
    JARVIS_HUD_URL     indirizzo della pagina (pannello locale, col token)
    JARVIS_PARENT_PID  il processo di Jarvis: se si chiude, si chiude anche l'HUD

Usa pywebview (motore Edge WebView2, gia presente in Windows 10/11).
Con giochi o video a schermo intero la finestra si nasconde e la pagina smette di disegnare.
"""

import ctypes
import logging
import os
import sys
import threading
import time

from jarvis.hud import POSITIONS, content_box

log = logging.getLogger("jarvis.hud")
TITLE = "Jarvis HUD"

GWL_EXSTYLE = -20
WS_EX_LAYERED, WS_EX_TRANSPARENT = 0x00080000, 0x00000020
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE, WS_EX_TOPMOST = 0x00000080, 0x08000000, 0x00000008
WS_EX_APPWINDOW = 0x00040000
SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
WDA_NONE, WDA_EXCLUDEFROMCAPTURE = 0x00, 0x11
DESKTOP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]


def _user32():
    return ctypes.windll.user32


def overlay_style(style: int) -> int:
    """Stile esteso da sovrimpressione: clic passanti, niente barra/Alt+Tab, niente focus, sempre davanti."""
    style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
    return style & ~WS_EX_APPWINDOW


def make_click_through(hwnd: int) -> None:
    """I clic passano attraverso la finestra, che non compare nella barra e non ruba il focus."""
    user32 = _user32()
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, overlay_style(user32.GetWindowLongW(hwnd, GWL_EXSTYLE)))


def make_overlay(hwnd: int, hide_from_capture: bool, previous_foreground: int = 0) -> None:
    """Trasforma la finestra gia mostrata in una vera sovrimpressione.

    - Lo stile da finestra strumento arriva dopo che pywebview l'ha mostrata: la barra delle
      applicazioni e Alt+Tab rileggono lo stile solo quando la finestra ricompare, quindi la si
      nasconde e rimostra senza attivarla.
    - pywebview chiama Activate() per far funzionare la trasparenza: il focus torna a chi lo aveva.
    - Esclusa dalle catture: screenshot, Strumento di cattura e registrazioni non la vedono
      (e nemmeno la vista dello schermo di Jarvis).
    """
    user32 = _user32()
    make_click_through(hwnd)
    if user32.IsWindowVisible(hwnd):
        user32.ShowWindow(hwnd, SW_HIDE)
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    if not user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE if hide_from_capture else WDA_NONE):
        log.warning("Esclusione dalle catture non riuscita (errore %d)", ctypes.GetLastError())
    if previous_foreground and previous_foreground != hwnd and user32.GetForegroundWindow() == hwnd:
        user32.SetForegroundWindow(previous_foreground)


def other_window_fullscreen(own_hwnd: int) -> bool:
    """La finestra davanti (non l'HUD, non il desktop) copre tutto il monitor: gioco o video a schermo intero."""
    user32 = _user32()
    fg = user32.GetForegroundWindow()
    if not fg or fg == own_hwnd:
        return False
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(fg, cls, 64)
    if cls.value in DESKTOP_CLASSES:
        return False
    rect = RECT()
    if not user32.GetWindowRect(fg, ctypes.byref(rect)):
        return False
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(fg, 2), ctypes.byref(info)):
        return False
    m = info.rcMonitor
    return rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom


class Api:
    """Funzioni che la pagina puo chiamare (window.pywebview.api...).

    Gli attributi con '_' davanti restano nascosti alla pagina: pywebview esplora quelli pubblici
    per esporli in JavaScript, e dentro la finestra (window.native...) girerebbe all'infinito.
    """

    def __init__(self):
        self._window = None
        self.hide_fullscreen = True

    def place(self, position: str, size: int, hide_fullscreen: bool = True) -> list[int]:
        """La finestra copre tutto il monitor; torna il riquadro dove la pagina mette sfera e widget."""
        import webview

        self.hide_fullscreen = bool(hide_fullscreen)
        if position not in POSITIONS:
            position = "bottom-right"
        screen = webview.screens[0]
        rect = (screen.x, screen.y, screen.width, screen.height)
        if self._window is not None:
            self._window.resize(screen.width, screen.height)
            self._window.move(screen.x, screen.y)
        return list(content_box(position, int(size), rect))

    def quit(self) -> None:
        if self._window is not None:
            self._window.destroy()


def _set_color_key(window) -> None:
    """Trasparenza col nero come colore chiave sul fondo della finestra.

    pywebview 6 rende trasparente solo la pagina: senza chiave sotto si vedrebbe il grigio del form.
    La chiave vale solo per il fondo del form, non per i pixel che WebView2 disegna con la GPU:
    per questo la pagina deve avere lo sfondo trasparente (hud.css), non nero.
    """
    try:
        from System import Action
        from System.Drawing import Color

        form = window.native

        def apply():
            form.BackColor = Color.Black
            form.TransparencyKey = Color.Black

        form.Invoke(Action(apply))
    except Exception as e:  # noqa: BLE001 - pywebview diverso: resta la sua trasparenza
        log.warning("Colore di trasparenza non impostato: %s", e)


def _watch(window, api: Api, parent_pid: int, hide_from_capture: bool, previous_foreground: int) -> None:
    """Chiude l'HUD se Jarvis non c'e piu; lo nasconde con le app a schermo intero; non gli lascia il focus."""
    import psutil

    user32 = _user32()
    hwnd = 0
    hidden = False
    last_other = previous_foreground  # l'ultima finestra (non l'HUD) che aveva il focus
    while True:
        time.sleep(1.0)
        if parent_pid and not psutil.pid_exists(parent_pid):
            window.destroy()
            return
        if not hwnd:
            hwnd = user32.FindWindowW(None, TITLE)
            continue
        fg = user32.GetForegroundWindow()
        if fg and fg != hwnd:
            last_other = fg
        elif fg == hwnd:
            make_overlay(hwnd, hide_from_capture, last_other)  # pywebview l'ha riattivata (Activate)
        full = api.hide_fullscreen and other_window_fullscreen(hwnd)
        if full != hidden:
            hidden = full
            try:
                window.evaluate_js(f"window.hud && window.hud.setSuppressed({'true' if full else 'false'})")
                (window.hide if full else window.show)()
                if not full:
                    make_overlay(hwnd, hide_from_capture, last_other)  # show() puo ripristinare lo stile
            except Exception as e:  # noqa: BLE001
                log.debug("HUD: %s", e)


def main() -> int:
    # Con pythonw non c'e console: senza file gli avvisi dell'HUD andrebbero persi
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        from jarvis.config import PROJECT_DIR

        (PROJECT_DIR / "data").mkdir(exist_ok=True)
        handlers.append(logging.FileHandler(PROJECT_DIR / "data" / "hud.log", mode="w", encoding="utf-8"))
    except OSError:
        pass
    logging.basicConfig(level=logging.INFO, format="%(asctime)s HUD %(levelname)s: %(message)s", handlers=handlers)
    url = os.environ.get("JARVIS_HUD_URL")
    if not url:
        print("Questo modulo lo avvia Jarvis (manca JARVIS_HUD_URL).")
        return 2
    try:
        import webview
    except ImportError:
        log.error("pywebview non installato: pip install pywebview")
        return 1
    parent = int(os.environ.get("JARVIS_PARENT_PID") or 0)
    hide_from_capture = os.environ.get("JARVIS_HUD_HIDE_FROM_CAPTURE", "1") != "0"
    previous_foreground = _user32().GetForegroundWindow()  # a chi ridare il focus dopo l'apertura
    api = Api()
    try:  # tutto il monitor principale da subito: la pagina poi mette la sfera nel suo riquadro
        s = webview.screens[0]
        x, y, width, height = s.x, s.y, s.width, s.height
    except Exception:  # noqa: BLE001 - schermi non ancora leggibili: ci pensa place()
        x, y, width, height = 0, 0, 780, 750
    window = webview.create_window(
        TITLE, url, js_api=api, width=width, height=height, x=x, y=y,
        frameless=True, on_top=True, transparent=True, focus=False, resizable=False,
        easy_drag=False, background_color="#000000",
    )
    api._window = window

    def on_shown():
        _set_color_key(window)
        for _ in range(20):
            hwnd = _user32().FindWindowW(None, TITLE)
            if hwnd:
                make_overlay(hwnd, hide_from_capture, previous_foreground)
                log.info("HUD pronto (esclusa dalle catture: %s)", hide_from_capture)
                break
            time.sleep(0.1)
        threading.Thread(target=_watch, args=(window, api, parent, hide_from_capture, previous_foreground),
                         daemon=True).start()

    window.events.shown += on_shown
    webview.start(gui="edgechromium", private_mode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
