"""Impara guardandomi: "Jarvis, impara" ... "Jarvis, fatto, chiamala <nome>" ... "Jarvis, fai <nome>".

- Nel browser registra l'estensione: clic e testo scritto, con testo visibile, aria-label, ruolo e
  un selettore CSS di riserva, piu il sito di partenza.
- Nelle app desktop (Discord ecc.) registra jarvis/input/recorder.py: nome, tipo e finestra
  dell'elemento cliccato (UI Automation, niente coordinate) e le scorciatoie da tastiera.
- Mai i campi password.
Le procedure stanno in data/routines.json. Ripetendole, Jarvis cerca ogni elemento per nome:
se non lo trova si ferma e dice quale.
"""

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from jarvis.actions.base import ActionResult
from jarvis.config import PROJECT_DIR
from jarvis.skills import skill
from jarvis.utils.text import normalize, similarity

log = logging.getLogger(__name__)
ROUTINES_PATH = PROJECT_DIR / "data" / "routines.json"
STEP_PAUSE = 0.7

_lock = threading.Lock()
_recording: Optional[dict] = None  # {"started": ts, "desktop": DesktopRecorder | None, "browser": bool}


# ---------------------------------------------------------------------- #
# Archivio
# ---------------------------------------------------------------------- #
def load(path: Path = ROUTINES_PATH) -> dict[str, dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("routines", {}) if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_all(routines: dict[str, dict], path: Path = ROUTINES_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"routines": routines}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def find(name: str, routines: Optional[dict] = None) -> Optional[str]:
    """Chiave della procedura col nome detto (tollerando gli errori di trascrizione)."""
    routines = load() if routines is None else routines
    wanted = normalize(name)
    for word in ("la procedura ", "procedura "):
        if wanted.startswith(word):
            wanted = wanted[len(word):]
    if not wanted:
        return None
    if wanted in routines:
        return wanted
    best, score = None, 0.0
    for key in routines:
        s = similarity(wanted, key)
        if s > score:
            best, score = key, s
    return best if score >= 0.85 else None


def names(routines: Optional[dict] = None) -> list[str]:
    routines = load() if routines is None else routines
    return [r.get("name", k) for k, r in routines.items()]


def merge_steps(browser_steps: list[dict], desktop_steps: list[dict]) -> list[dict]:
    """Passi del browser e delle app in ordine di tempo; si tolgono i dati che non servono a ripeterli."""
    steps = sorted([dict(s, source="browser") for s in browser_steps] + list(desktop_steps), key=lambda s: s.get("t", 0))
    clean = []
    for s in steps:
        if s.get("type") == "type" and not str(s.get("text", "")).strip():
            continue
        clean.append(s)
    return clean


# ---------------------------------------------------------------------- #
# Registrazione
# ---------------------------------------------------------------------- #
def _bridge(ctx):
    from jarvis.actions import browser

    if not browser.enabled(ctx.config):
        return None
    session = browser.get_session(ctx.config)
    bridge = getattr(session, "bridge", None)
    return bridge if bridge is not None and bridge.connected else None


def start_recording(ctx) -> ActionResult:
    global _recording
    with _lock:
        if _recording is not None:
            return ActionResult(True, "Sto già guardando. Quando hai finito dimmi: fatto, chiamala e il nome.")
        bridge = _bridge(ctx)
        browser_on = False
        if bridge is not None:
            try:
                bridge.request("record_start", timeout=5)
                browser_on = True
            except Exception as e:  # noqa: BLE001 - estensione vecchia
                log.info("Registrazione nel browser non disponibile: %s", e)
        desktop = None
        try:
            from jarvis.input.recorder import DesktopRecorder

            desktop = DesktopRecorder(skip_browser=browser_on)
            desktop.start()
        except Exception as e:  # noqa: BLE001 - fuori da Windows
            log.info("Registrazione delle app non disponibile: %s", e)
            desktop = None
        if not browser_on and desktop is None:
            return ActionResult(False, "Non riesco a guardare né il browser né le app.")
        _recording = {"started": time.time(), "desktop": desktop, "browser": browser_on}
    where = "nel browser e nelle app" if browser_on and desktop else ("nel browser" if browser_on else "nelle app")
    return ActionResult(True, f"Ti guardo {where}. Quando hai finito dimmi: Jarvis, fatto, chiamala e il nome.")


def stop_recording(ctx) -> Optional[dict]:
    """Ferma la registrazione e restituisce {"steps": [...], "start_url": ...}, None se non era attiva."""
    global _recording
    with _lock:
        rec, _recording = _recording, None
    if rec is None:
        return None
    browser: dict[str, Any] = {"steps": [], "startUrl": ""}
    if rec["browser"]:
        bridge = _bridge(ctx)
        try:
            browser = (bridge.request("record_stop", timeout=5) if bridge else None) or browser
        except Exception as e:  # noqa: BLE001
            log.warning("Passi del browser persi: %s", e)
    desktop_steps = rec["desktop"].stop() if rec["desktop"] else []
    steps = merge_steps(browser.get("steps", []), desktop_steps)
    # L'ultimo clic e spesso quello per tornare a parlare con Jarvis (icona, pannello): si toglie se su Jarvis
    while steps and steps[-1].get("type") == "desktop_click" and "jarvis" in normalize(steps[-1]["target"].get("window", "")):
        steps.pop()
    return {"steps": steps, "start_url": browser.get("startUrl", "")}


def is_recording() -> bool:
    return _recording is not None


def save_routine(name: str, recorded: dict) -> str:
    key = normalize(name)
    routines = load()
    routines[key] = {"name": name.strip(), "created": time.strftime("%Y-%m-%d %H:%M"),
                     "start_url": recorded.get("start_url", ""), "steps": recorded["steps"]}
    save_all(routines)
    return key


# ---------------------------------------------------------------------- #
# Ripetizione
# ---------------------------------------------------------------------- #
class StepFailed(Exception):
    pass


def _describe(step: dict) -> str:
    t = step.get("target", {})
    return t.get("aria") or t.get("text") or t.get("name") or t.get("placeholder") or "l'elemento"


def _host(url: str) -> str:
    return urlparse(url or "").netloc.replace("www.", "")


def _browser_step(ctx, bridge, step: dict, state: dict) -> None:
    if bridge is None:
        raise StepFailed("Per questa procedura serve l'estensione di Chrome collegata.")
    # Primo passo nel browser: se la scheda e su un altro sito si parte dalla pagina registrata
    if not state.get("browser_ready"):
        current = (bridge.request("state", timeout=8) or {}).get("url", "")
        url = step.get("url") or step.get("tab_url") or ""
        if url and _host(current) != _host(url):
            bridge.request("navigate", timeout=20, url=url, new_tab=False)
            time.sleep(1.5)
        state["browser_ready"] = True
    kind = step.get("type")
    if kind == "click":
        res = bridge.request("replay_click", timeout=12, target=step.get("target", {}), timeout_ms=7000)
    elif kind == "type":
        res = bridge.request("replay_type", timeout=12, target=step.get("target", {}), text=step.get("text", ""), timeout_ms=7000)
    elif kind == "key":
        res = {"ok": bool(bridge.request("press_enter", timeout=8))}
    else:
        return
    if not res or not res.get("ok"):
        raise StepFailed(f"Non trovo {_describe(step)} nella pagina, mi fermo qui.")


def _window_for(target: dict) -> int:
    from jarvis.actions.programs import _visible_windows
    from jarvis.input import keyboard as kb

    process = target.get("process", "")
    windows = _visible_windows([process]) if process else []
    if not windows:
        raise StepFailed(f"Non trovo la finestra di {process.replace('.exe', '') or 'questa app'}: aprila e riprova.")
    title = normalize(target.get("window", ""))
    for hwnd in windows:
        if title and normalize(kb.window_title(hwnd)) == title:
            return hwnd
    return windows[0]


def _desktop_step(step: dict) -> None:
    from jarvis.input import keyboard as kb
    from jarvis.input import uia

    target = step.get("target", {})
    if step.get("type") == "hotkey":
        if target.get("process"):
            kb.focus(_window_for(target))
            time.sleep(0.2)
        kb.hotkey(*step.get("keys", []))
        return
    hwnd = _window_for(target)
    kb.focus(hwnd)
    time.sleep(0.25)
    rect = uia.find_element(hwnd, target.get("name", ""), target.get("control", ""), target.get("automation_id", ""))
    if rect is None:
        raise StepFailed(f"Non trovo {_describe(step)} nella finestra, mi fermo qui.")
    left, top, right, bottom = rect
    uia.click((left + right) // 2, (top + bottom) // 2)


def replay(ctx, routine: dict) -> ActionResult:
    steps = routine.get("steps", [])
    bridge = _bridge(ctx) if any(s.get("source") == "browser" for s in steps) else None
    state: dict[str, Any] = {}
    for i, step in enumerate(steps, 1):
        try:
            if step.get("source") == "browser":
                _browser_step(ctx, bridge, step, state)
            else:
                _desktop_step(step)
        except StepFailed as e:
            log.info("Procedura %r ferma al passo %d: %s", routine.get("name"), i, e)
            return ActionResult(False, f"Passo {i} di {len(steps)}: {e}")
        except Exception as e:  # noqa: BLE001
            log.exception("Procedura %r: errore al passo %d", routine.get("name"), i)
            return ActionResult(False, f"Qualcosa è andato storto al passo {i}: {e}")
        time.sleep(STEP_PAUSE)
    return ActionResult(True, "Fatto.")


# ---------------------------------------------------------------------- #
# Frasi
# ---------------------------------------------------------------------- #
@skill("teach_start",
       r"(impara|imparala|guardami|osservami|guarda cosa faccio|guarda come faccio|ti insegno( una cosa| una procedura| come si fa)?"
       r"|registra( una)? procedura|impara una procedura)")
def teach_start(m, raw, ctx):
    return start_recording(ctx)


@skill("teach_save",
       r"((ho )?(fatto|finito) )?(chiamala|salvala come|salvala con il nome|salvala|il nome e|chiamala pure) (?P<name>.+)",
       r"(ho )?(fatto|finito)( jarvis)?",
       check=lambda m: is_recording())
def teach_save(m, raw, ctx):
    name = (m.groupdict().get("name") or "").strip()
    recorded = stop_recording(ctx)
    if recorded is None:
        return ActionResult(False, "Non stavo registrando niente.")
    if not recorded["steps"]:
        return ActionResult(False, "Non ho visto nessuna azione da ricordare.")
    if not name:
        from jarvis.actions.discord import _ask_text

        name = _ask_text(ctx, "Come la chiamo?") if hasattr(ctx, "hear") else ""
        if not name:
            name = time.strftime("procedura %H %M")
    name = name.strip(" .")
    save_routine(name, recorded)
    n = len(recorded["steps"])
    return ActionResult(True, f"Imparata: {name}, {n} {'passo' if n == 1 else 'passi'}. Per ripeterla dimmi: fai {name}.")


@skill("teach_cancel",
       r"(annulla|ferma|interrompi|lascia perdere) (la )?(registrazione|procedura|lezione)",
       check=lambda m: is_recording())
def teach_cancel(m, raw, ctx):
    stop_recording(ctx)
    return ActionResult(True, "Va bene, non salvo niente.")


@skill("routine_list",
       r"(che|quali) procedure (conosci|sai( fare)?|hai( imparato)?|ricordi)",
       r"(elenca|dimmi|elencami) (le )?(procedure|cose che hai imparato)",
       r"cosa hai imparato")
def routine_list(m, raw, ctx):
    found = names()
    if not found:
        return ActionResult(True, "Non conosco ancora nessuna procedura. Dimmi: Jarvis, impara.")
    return ActionResult(True, "Conosco: " + ", ".join(found) + ".")


@skill("routine_delete",
       r"(cancella|elimina|dimentica|togli) (la )?procedura (?P<name>.+)")
def routine_delete(m, raw, ctx):
    routines = load()
    key = find(m.group("name"), routines)
    if key is None:
        return ActionResult(False, f"Non conosco la procedura {m.group('name')}.")
    name = routines[key].get("name", key)
    del routines[key]
    save_all(routines)
    return ActionResult(True, f"Ho dimenticato la procedura {name}.")


@skill("routine_run",
       r"(fai|esegui|avvia|lancia|ripeti|fammi) (la procedura )?(?P<name>.+)",
       r"procedura (?P<name>.+)",
       check=lambda m: find(m.group("name")) is not None)
def routine_run(m, raw, ctx):
    routines = load()
    key = find(m.group("name"), routines)
    if key is None:
        return ActionResult(False, "Non conosco questa procedura.")
    routine = routines[key]
    if hasattr(ctx, "say"):
        ctx.say(f"Eseguo {routine.get('name', key)}.")
    return replay(ctx, routine)
