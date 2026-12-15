"""Apertura dei programmi installati.

Ogni programma in config.json puo indicare UNO di questi modi di avvio:
- "path":    percorso dell'eseguibile (le variabili tipo %LOCALAPPDATA% vengono espanse),
             con eventuali "args";
- "command": nome di un comando conosciuto da Windows (es. "notepad", "chrome"),
             come quando lo scrivi in Esegui (Win+R);
- "uri":     un link di protocollo (es. "steam://rungameid/359550", "ms-settings:").

Se il programma non e nel config, Jarvis cerca un collegamento con quel nome
nel menu Start e sul Desktop.
"""

import logging
import os
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent
from jarvis.utils.text import normalize, similarity

log = logging.getLogger(__name__)


def open_program(intent: Intent, ctx: ActionContext) -> ActionResult:
    say = intent.params.get("say", intent.target or "il programma")

    if intent.target:
        entry = ctx.config["programs"][intent.target]
        try:
            _launch(entry)
            return ActionResult(True, "Aperto.")
        except Exception as e:  # noqa: BLE001
            log.warning("Avvio di %s fallito: %s", intent.target, e)
            return ActionResult(False, f"Non sono riuscito ad aprire {say}. Controlla il percorso in config.json.")

    # Non configurato: ricerca nel menu Start
    query = intent.params.get("query", "")
    threshold = float(ctx.config.get("matching", {}).get("fuzzy_threshold", 0.78))
    shortcut = find_shortcut(query, threshold)
    if shortcut is None:
        if ctx.config.get("modules", {}).get("browser_control"):
            from jarvis.actions.browser import browser_task
            from jarvis.nlu.base import BROWSER_TASK

            # 1) Un link con quel titolo nella pagina aperta (es. un video tra i risultati)
            link = browser_task(Intent(BROWSER_TASK, params={"steps": [{"op": "open_link", "text": query}]}), ctx)
            if link.success:
                return link
            # 2) Nome breve sconosciuto (es. un sito non in config): lo si cerca su Google
            if 0 < len(query.split()) <= 3:
                search = Intent(BROWSER_TASK, params={"steps": [{"op": "search", "site": "google", "query": query}]})
                result = browser_task(search, ctx)
                if result.success:
                    return ActionResult(True, "L'ho cercato su Google.")
                return result
            return ActionResult(False, f"Non trovo {say} né tra i programmi né nella pagina aperta.")
        return ActionResult(False, f"Non ho trovato {say} tra i programmi. Puoi aggiungerlo in config.json.")
    try:
        os.startfile(shortcut)
        return ActionResult(True, "Aperto.")
    except OSError as e:
        log.warning("Apertura di %s fallita: %s", shortcut, e)
        return ActionResult(False, f"Ho trovato {shortcut.stem} ma non sono riuscito ad aprirlo.")


def type_in_app(intent: Intent, ctx: ActionContext) -> ActionResult:
    """'scrivi su Claude: ciao' -> porta l'app davanti e scrive. Non invia: per quello si dice 'invia'."""
    from jarvis.actions.discord import _ask_text
    from jarvis.input import keyboard as kb

    entry = ctx.config["programs"].get(intent.target, {})
    say = entry.get("say", intent.target)
    names = entry.get("process", [])
    windows = _visible_windows(names)
    if not windows:
        try:
            _launch(entry)
        except Exception:  # noqa: BLE001
            return ActionResult(False, f"Non riesco ad aprire {say}.")
        for _ in range(40):
            time.sleep(0.25)
            windows = _visible_windows(names)
            if windows:
                time.sleep(0.8)
                break
    if not windows:
        return ActionResult(False, f"Non trovo la finestra di {say}.")
    text = intent.params.get("text", "").strip()
    if not text:
        text = _ask_text(ctx, f"Cosa scrivo su {say}?")
        if not text:
            return ActionResult(True, "Va bene.")
    if not kb.focus(windows[0]):
        return ActionResult(False, f"Non riesco a portare {say} in primo piano.")
    time.sleep(0.25)
    # Le app Chromium/Electron (come Claude) prendono i tasti solo dopo un clic vero nella casella
    from jarvis.input import uia

    if not uia.click_text_box(windows[0]):
        log.info("Casella di testo di %s non trovata: scrivo dove c'e il cursore", say)
    kb.type_text(text)
    target = windows[0]

    def send() -> str:
        # Controllo sempre attivo: si preme invio solo se davanti c'e ancora la finestra dell'app
        if kb.foreground() != target:
            return f"Non sono più su {say}: non invio niente."
        kb.press("enter")
        return "Inviato."

    from jarvis import confirmations

    if not confirmations.required(ctx.config, "type_in_app_send"):
        time.sleep(0.15)
        return ActionResult(True, send())
    # follow_up: per qualche secondo basta dire "si" o "invia", senza "Jarvis"
    return ActionResult(True, "Scritto. Lo invio?", follow_up=True, on_yes=send)


# ---------------------------------------------------------------------- #
# Chiusura
# ---------------------------------------------------------------------- #
# Processi che non vanno mai terminati: senza di loro sparisce la barra di Windows o peggio
PROTECTED_PROCESSES = {"explorer.exe", "winlogon.exe", "csrss.exe", "lsass.exe", "svchost.exe",
                       "dwm.exe", "services.exe", "smss.exe", "wininit.exe", "python.exe", "pythonw.exe"}
GRACEFUL_WAIT_SECONDS = 4


def running_processes() -> set[str]:
    """Nomi (minuscoli) degli .exe in esecuzione."""
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    names = set()
    for line in out.splitlines():
        if line.startswith('"'):
            names.add(line.split('","', 1)[0].strip('"').lower())
    return names


def _pids_by_name() -> dict[int, str]:
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    pids = {}
    for line in out.splitlines():
        parts = line.strip('"').split('","')
        if len(parts) > 1 and parts[1].isdigit():
            pids[int(parts[1])] = parts[0].lower()
    return pids


def _visible_windows(names: list[str]) -> list[int]:
    """Finestre principali visibili (con titolo) dei processi indicati."""
    import ctypes
    from ctypes import wintypes

    wanted = {n.lower() for n in names}
    pid_names = _pids_by_name()
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid_names.get(pid.value) in wanted:
                found.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    return found


def has_visible_windows(names: list[str]) -> bool:
    """Vero se uno dei processi ha ancora una finestra visibile.

    Serve per programmi come Chrome: chiuse le finestre, alcuni processi restano
    in background, ma per l'utente il programma e chiuso.
    """
    return bool(_visible_windows(names))


def close_windows(names: list[str]) -> int:
    """Chiude le finestre come il pulsante X (messaggio WM_CLOSE). Restituisce quante."""
    import ctypes

    WM_CLOSE = 0x0010
    windows = _visible_windows(names)
    for hwnd in windows:
        ctypes.windll.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return len(windows)


def _taskkill(names: list[str], force: bool) -> None:
    cmd = ["taskkill", "/T"] + (["/F"] if force else [])
    for name in names:
        cmd += ["/IM", name]
    subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)


def close_program(intent: Intent, ctx: ActionContext) -> ActionResult:
    say = intent.params.get("say", intent.target or "il programma")

    # Un sito e una scheda del browser: chiuderla da sola arrivera col controllo del browser
    if intent.params.get("website"):
        return ActionResult(
            False,
            f"Non posso ancora chiudere solo la scheda di {say}. Se vuoi chiudo tutto Chrome: di' chiudi Chrome.",
        )

    entry = ctx.config["programs"].get(intent.target, {}) if intent.target else {}
    names = [n for n in entry.get("process", []) if n.lower() not in PROTECTED_PROCESSES]
    if not names:
        return ActionResult(
            False, f"Non so come chiudere {say}. Aggiungi il nome del processo in config.json, alla voce process."
        )

    running = running_processes()
    targets = [n for n in names if n.lower() in running]
    if not targets:
        return ActionResult(True, f"Non vedo {say} tra i programmi aperti.")

    # Prima la chiusura gentile (come la X della finestra): il programma puo chiedere di salvare.
    # WM_CLOSE alle finestre funziona anche con Chrome; taskkill senza /F per gli altri casi.
    if close_windows(targets) == 0:
        _taskkill(targets, force=False)
    deadline = time.monotonic() + GRACEFUL_WAIT_SECONDS
    while time.monotonic() < deadline:
        time.sleep(0.5)
        if not has_visible_windows(targets):
            break
    still = [n for n in targets if n.lower() in running_processes()]

    # Finestre chiuse: per te e chiuso, anche se resta qualche processo in background
    # (Chrome). Per chi ha force_close si va avanti e si termina anche il resto.
    if still and not entry.get("force_close") and not has_visible_windows(still):
        return ActionResult(True, "Chiuso.")

    # Discord, Spotify, Steam con la X vanno nella barra delle icone: per loro si termina a forza
    if still and entry.get("force_close"):
        _taskkill(still, force=True)
        time.sleep(0.5)
        still = [n for n in still if n.lower() in running_processes()]

    if not still:
        return ActionResult(True, "Chiuso.")
    if entry.get("force_close"):
        # Succede se il programma e stato avviato come amministratore e Jarvis no
        return ActionResult(False, f"Non riesco a chiudere {say}. Forse serve avviarmi come amministratore.")
    return ActionResult(True, f"Ho chiesto di chiudere {say}. Se ti chiede di salvare, rispondi tu.")


def _launch(entry: dict) -> None:
    args = [str(a) for a in entry.get("args", [])]
    if "path" in entry:
        path = os.path.expandvars(entry["path"])
        if not Path(path).exists():
            raise FileNotFoundError(path)
        # Processo staccato: il programma resta aperto anche se Jarvis si chiude
        subprocess.Popen(
            [path, *args],
            cwd=str(Path(path).parent),
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    elif "command" in entry:
        # os.startfile usa la stessa ricerca di Win+R (PATH e "App Paths" del registro)
        if args:
            os.startfile(entry["command"], arguments=subprocess.list2cmdline(args))
        else:
            os.startfile(entry["command"])
    elif "uri" in entry:
        os.startfile(entry["uri"])
    else:
        raise ValueError("voce senza path, command o uri")


# ---------------------------------------------------------------------- #
# Ricerca nel menu Start
# ---------------------------------------------------------------------- #
def _shortcut_dirs() -> list[Path]:
    env = os.environ
    dirs = [
        Path(env.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(env.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path(env.get("USERPROFILE", "")) / "Desktop",
        Path(env.get("PUBLIC", "C:/Users/Public")) / "Desktop",
    ]
    return [d for d in dirs if d.is_dir()]


@lru_cache(maxsize=1)
def _shortcut_index() -> tuple[tuple[str, Path], ...]:
    """Elenco (nome normalizzato, percorso) di tutti i collegamenti .lnk e .url."""
    found: dict[str, Path] = {}
    for directory in _shortcut_dirs():
        for pattern in ("*.lnk", "*.url"):
            for path in directory.rglob(pattern):
                name = normalize(path.stem)
                # Salta disinstallatori e simili
                if any(w in name for w in ("uninstall", "disinstalla", "readme", "help")):
                    continue
                found.setdefault(name, path)
    return tuple(found.items())


def find_shortcut(query: str, threshold: float) -> Path | None:
    query = normalize(query)
    if not query:
        return None
    best, best_score = None, 0.0
    for name, path in _shortcut_index():
        if name == query:
            return path
        score = similarity(name, query)
        # "photoshop" deve trovare "Adobe Photoshop 2025"
        if len(query) >= 4 and query in name:
            score = max(score, 0.9)
        if score > best_score:
            best, best_score = path, score
    return best if best_score >= threshold else None
