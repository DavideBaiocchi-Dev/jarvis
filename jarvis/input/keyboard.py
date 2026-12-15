"""Tastiera simulata e finestre (Windows, solo ctypes).

Serve per comandare app che non hanno altri comandi (Discord): portare la finestra
davanti, premere scorciatoie, scrivere testo (anche accenti ed emoji) come se lo
facessi tu. Niente di nascosto: e la stessa tastiera, solo premuta da Jarvis.
"""

import ctypes
import time
from ctypes import wintypes

from jarvis.utils.winapi import dll

user32 = dll("user32")
kernel32 = dll("kernel32")

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
SW_RESTORE = 9

VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "esc": 0x1B, "tab": 0x09,
    "backspace": 0x08, "delete": 0x2E, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "home": 0x24, "end": 0x23, "space": 0x20, "pageup": 0x21, "pagedown": 0x22,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):  # serve solo per la dimensione giusta della union
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send(inputs: list[INPUT]) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def _key(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    return INPUT(type=INPUT_KEYBOARD, u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)))


def _vk_of(name: str) -> int:
    name = name.lower()
    if name in VK:
        return VK[name]
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    raise ValueError(f"tasto sconosciuto: {name}")


def hotkey(*keys: str) -> None:
    """Preme una combinazione, es. hotkey("ctrl", "shift", "m")."""
    codes = [_vk_of(k) for k in keys]
    _send([_key(vk=c) for c in codes] + [_key(vk=c, flags=KEYEVENTF_KEYUP) for c in reversed(codes)])
    time.sleep(0.05)


def press(key: str) -> None:
    hotkey(key)


def type_text(text: str, delay: float = 0.004) -> None:
    """Scrive testo con caratteri Unicode (non dipende dalla tastiera italiana o inglese)."""
    for ch in text:
        if ch == "\n":
            hotkey("shift", "enter")  # a capo senza inviare (chat)
            continue
        units = ch.encode("utf-16-le")
        for i in range(0, len(units), 2):  # emoji = due unita UTF-16
            code = int.from_bytes(units[i:i + 2], "little")
            _send([_key(scan=code, flags=KEYEVENTF_UNICODE), _key(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)])
        if delay:
            time.sleep(delay)


def paste_text(text: str) -> None:
    """Scrive incollando (Ctrl+V): funziona anche nelle app Chromium/Electron (Claude, Discord, Chrome),
    che ignorano i caratteri simulati uno a uno. Gli appunti vengono rimessi com'erano subito dopo."""
    from jarvis.input import clipboard

    previous = clipboard.read_text()
    if not clipboard.write_text(text):
        type_text(text)  # appunti occupati: si prova lettera per lettera
        return
    time.sleep(0.05)
    hotkey("ctrl", "v")
    time.sleep(0.25)  # l'app deve leggere gli appunti prima che li rimettiamo a posto
    clipboard.write_text(previous)


# ---------------------------------------------------------------------- #
# Finestre
# ---------------------------------------------------------------------- #
def is_chromium(hwnd: int) -> bool:
    """Finestra di un'app Chromium/Electron (Chrome, Discord, Claude...): vuole un clic prima dei tasti."""
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls, 64)
    return cls.value.startswith("Chrome_WidgetWin")


def type_in_foreground(text: str) -> None:
    """Scrive nella finestra davanti; per le app Chromium prima clicca la casella di testo in basso."""
    hwnd = foreground()
    if hwnd and is_chromium(hwnd):
        from jarvis.input import uia

        uia.click_text_box(hwnd)
    type_text(text)


def foreground() -> int:
    return user32.GetForegroundWindow()


def window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def focus(hwnd: int, timeout: float = 2.0) -> bool:
    """Porta una finestra davanti. Windows lo vieta ai programmi in background, quindi si usa
    il trucco standard: ci si "aggancia" al thread della finestra attiva per un attimo."""
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    me = kernel32.GetCurrentThreadId()
    attached = fg_thread and fg_thread != me and user32.AttachThreadInput(me, fg_thread, True)
    try:
        # Un Alt "a vuoto" sblocca SetForegroundWindow nei casi in cui Windows lo rifiuta
        _send([_key(vk=VK["alt"]), _key(vk=VK["alt"], flags=KEYEVENTF_KEYUP)])
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(me, fg_thread, False)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return False
