"""Trova i campi di testo nelle finestre con l'interfaccia di accessibilita di Windows (UI Automation).

Le app Chromium/Electron (Claude, Discord, Chrome) accettano i tasti simulati solo dopo un
clic vero nel campo: qui si trova la casella dove scrivere e la si clicca, come faresti tu.
"""

import ctypes
import logging
import time
from typing import Optional

log = logging.getLogger(__name__)
_uia = None


def _client():
    global _uia
    if _uia is None:
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation

        _uia = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
    return _uia


def find_text_box(hwnd: int, tries: int = 4) -> Optional[tuple[int, int, int, int]]:
    """Rettangolo (left, top, right, bottom) della casella di testo piu in basso nella finestra:
    nelle chat e la casella del messaggio. None se non la trova."""
    _client()  # genera i tipi di comtypes prima di importarli
    from comtypes.gen.UIAutomationClient import (
        TreeScope_Descendants,
        UIA_ControlTypePropertyId,
        UIA_DocumentControlTypeId,
        UIA_EditControlTypeId,
    )

    uia = _client()
    for _attempt in range(tries):
        try:
            root = uia.ElementFromHandle(hwnd)
            win = root.CurrentBoundingRectangle
            # Solo caselle nella parte bassa della finestra: le chat hanno il messaggio in fondo,
            # e cosi non si clicca per sbaglio la barra degli indirizzi o una ricerca in alto
            min_top = win.top + (win.bottom - win.top) * 0.45
            cond = uia.CreateOrCondition(
                uia.CreatePropertyCondition(UIA_ControlTypePropertyId, UIA_EditControlTypeId),
                uia.CreatePropertyCondition(UIA_ControlTypePropertyId, UIA_DocumentControlTypeId),
            )
            found = root.FindAll(TreeScope_Descendants, cond)
            best = None
            for i in range(found.Length):
                el = found.GetElement(i)
                try:
                    if el.CurrentIsOffscreen or not el.CurrentIsEnabled or not el.CurrentIsKeyboardFocusable:
                        continue
                    r = el.CurrentBoundingRectangle
                except Exception:  # noqa: BLE001
                    continue
                w, h = r.right - r.left, r.bottom - r.top
                if w < 80 or h < 12 or h > 600:  # il documento intero della pagina non e una casella
                    continue
                if r.top < min_top or r.bottom > win.bottom + 5:
                    continue
                if best is None or r.bottom > best[3]:
                    best = (r.left, r.top, r.right, r.bottom)
            if best:
                return best
        except Exception as e:  # noqa: BLE001
            log.debug("UI Automation: %s", e)
        time.sleep(0.4)  # la prima volta Chromium accende l'accessibilita: serve un attimo
    return None


def click(x: int, y: int) -> None:
    """Clic in coordinate fisiche dello schermo (quelle di UI Automation), anche con lo schermo scalato al 125/150%."""
    user32 = ctypes.windll.user32
    user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    previous = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2: pixel veri
    try:
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.05)
        user32.mouse_event(0x0002, 0, 0, 0, 0)  # sinistro giu
        user32.mouse_event(0x0004, 0, 0, 0, 0)  # sinistro su
    finally:
        if previous:
            user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(previous))
    time.sleep(0.15)


def click_text_box(hwnd: int) -> bool:
    """Clicca la casella di testo della finestra (fine della casella, cosi il cursore va in fondo)."""
    rect = find_text_box(hwnd)
    if rect is None:
        return False
    left, top, right, bottom = rect
    click(right - 30 if right - left > 120 else (left + right) // 2, (top + bottom) // 2)
    return True


# ---------------------------------------------------------------------- #
# "Jarvis, impara": elemento sotto il mouse e ricerca per nome
# ---------------------------------------------------------------------- #
CONTROL_TYPES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "hyperlink", 50007: "listitem",
    50011: "menuitem", 50013: "radiobutton", 50019: "tabitem", 50020: "text", 50021: "toolbar", 50024: "treeitem",
    50026: "group", 50030: "document", 50031: "splitbutton", 50032: "window", 50033: "pane",
}
CONTROL_IDS = {v: k for k, v in CONTROL_TYPES.items()}


def _top_window(hwnd: int) -> int:
    return ctypes.windll.user32.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT


def _process_of(hwnd: int) -> str:
    try:
        import psutil

        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return psutil.Process(pid.value).name()
    except Exception:  # noqa: BLE001
        return ""


def element_at(x: int, y: int) -> Optional[dict]:
    """Descrive l'elemento sotto il punto (x, y): nome, tipo di controllo, finestra e programma.
    None se non si riesce a leggere. Le coordinate NON vengono salvate: servono solo a trovarlo adesso."""
    try:
        from ctypes import wintypes

        uia = _client()
        point = wintypes.POINT(int(x), int(y))
        el = uia.ElementFromPoint(point)
        if el is None:
            return None
        hwnd = _top_window(ctypes.windll.user32.WindowFromPoint(point))
        from jarvis.input import keyboard as kb

        return {
            "name": (el.CurrentName or "").strip()[:120],
            "control": CONTROL_TYPES.get(el.CurrentControlType, str(el.CurrentControlType)),
            "automation_id": (el.CurrentAutomationId or "")[:80],
            "is_password": bool(el.CurrentIsPassword),
            "window": kb.window_title(hwnd)[:120],
            "process": _process_of(hwnd),
            "hwnd": hwnd,
        }
    except Exception as e:  # noqa: BLE001
        log.debug("Elemento sotto il mouse non leggibile: %s", e)
        return None


def find_element(hwnd: int, name: str, control: str = "", automation_id: str = "",
                 timeout: float = 5.0) -> Optional[tuple[int, int, int, int]]:
    """Cerca nella finestra un elemento con quel nome (e tipo); rettangolo sullo schermo o None."""
    _client()
    from comtypes.gen.UIAutomationClient import (
        TreeScope_Descendants,
        UIA_AutomationIdPropertyId,
        UIA_ControlTypePropertyId,
        UIA_NamePropertyId,
    )

    uia = _client()
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            root = uia.ElementFromHandle(hwnd)
            if automation_id:
                cond = uia.CreatePropertyCondition(UIA_AutomationIdPropertyId, automation_id)
            else:
                cond = uia.CreatePropertyCondition(UIA_NamePropertyId, name)
                if control in CONTROL_IDS:
                    cond = uia.CreateAndCondition(cond, uia.CreatePropertyCondition(UIA_ControlTypePropertyId, CONTROL_IDS[control]))
            found = root.FindAll(TreeScope_Descendants, cond)
            for i in range(found.Length):
                el = found.GetElement(i)
                if el.CurrentIsOffscreen:
                    continue
                r = el.CurrentBoundingRectangle
                if r.right - r.left > 0 and r.bottom - r.top > 0:
                    return (r.left, r.top, r.right, r.bottom)
        except Exception as e:  # noqa: BLE001
            log.debug("Ricerca elemento %r: %s", name, e)
        time.sleep(0.4)
    return None
