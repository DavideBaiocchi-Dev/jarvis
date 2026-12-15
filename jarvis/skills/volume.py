"""Volume intelligente: generale, del video in Chrome e delle singole app (come il mixer di Windows).

- "alza il volume": alza quello di Windows; se e gia al 100% e in Chrome suona un video,
  alza il volume del video (YouTube compreso). Lo stesso con "abbassa" quando e a zero.
- "alza il volume di Discord", "abbassa Spotify", "metti Chrome al 30", "muta Discord":
  volume della sola app nel mixer di Windows.
"""

import logging
from typing import Optional

from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.skills.system import PC, VK_VOLUME_DOWN, VK_VOLUME_MUTE, VK_VOLUME_UP, _num, _tap
from jarvis.utils.text import normalize

log = logging.getLogger(__name__)

DEFAULT_STEP = 10  # punti percentuali per "alza" / "abbassa" senza numero
ARTICLES = {"il", "lo", "la", "l", "i", "gli", "le", "di", "del", "della", "dello", "dei", "su", "a", "al"}
# Programmi che suonano dentro il browser: il loro volume e quello di Chrome
BROWSER_PROCESSES = ["chrome.exe"]
# Nomi "di sistema" che non sono app: lasciati alle frasi del volume generale
NOT_APPS = {"volume", "audio", "pc", "computer", "sistema", "tutto", "musica", "un po", "ancora", "tanto"}


# ---------------------------------------------------------------------- #
# Da nome detto a processi
# ---------------------------------------------------------------------- #
def resolve_app(spoken: str, config: dict) -> Optional[tuple[str, list[str]]]:
    """'discord' -> ('Discord', ['Discord.exe']); 'youtube' -> ('Chrome', ['chrome.exe']). None se non e un'app nota."""
    words = [w for w in normalize(spoken).split() if w not in ARTICLES]
    name = " ".join(words)
    if not name or name in NOT_APPS or name.isdigit():
        return None
    for key, entry in config.get("programs", {}).items():
        if key.startswith("_") or not isinstance(entry, dict):
            continue
        aliases = {normalize(a) for a in [key, *entry.get("aliases", [])]}
        if name in aliases and entry.get("process"):
            return entry.get("say", key), list(entry["process"])
    for key, entry in config.get("websites", {}).items():
        if key.startswith("_") or not isinstance(entry, dict):
            continue
        aliases = {normalize(a) for a in [key, *entry.get("aliases", [])]}
        if name in aliases:
            return entry.get("say", key), BROWSER_PROCESSES
    return None


def _app_check(config_getter):
    def check(m) -> bool:
        return resolve_app(m.group("app"), config_getter()) is not None

    return check


def _config() -> dict:
    # Il controllo delle frasi avviene prima di avere il contesto: si usa il config caricato
    from jarvis.config import load_config

    global _CACHED
    if _CACHED is None:
        try:
            _CACHED = load_config()
        except Exception:  # noqa: BLE001 - config rotto: nessuna app riconosciuta
            _CACHED = {}
    return _CACHED


_CACHED: Optional[dict] = None


def set_config(config: dict) -> None:
    """Usato all'avvio (e dai test) per riconoscere le app del config giusto."""
    global _CACHED
    _CACHED = config


# ---------------------------------------------------------------------- #
# Volume del video in Chrome (tramite l'estensione)
# ---------------------------------------------------------------------- #
def _video_volume(ctx, delta: Optional[int] = None, value: Optional[int] = None) -> Optional[dict]:
    from jarvis.actions import browser

    session = browser._session
    bridge = getattr(session, "bridge", None)
    if bridge is None or not bridge.connected:
        return None
    try:
        return bridge.request("video_volume", timeout=6, delta=delta, set=value)
    except Exception as e:  # noqa: BLE001 - estensione vecchia, scheda chiusa...
        log.info("Volume del video non cambiato: %s", e)
        return None


def change_volume(ctx, delta: int) -> ActionResult:
    """Alza/abbassa il volume generale; al limite passa al video che suona in Chrome."""
    from jarvis.audio import mixer

    try:
        current = mixer.master_volume()
    except mixer.MixerUnavailable:
        current = None
    except Exception as e:  # noqa: BLE001 - errore COM: si usano i tasti come prima
        log.info("Mixer non disponibile: %s", e)
        current = None

    at_limit = current is not None and ((delta > 0 and current >= 0.995) or (delta < 0 and current <= 0.005))
    if at_limit:
        video = _video_volume(ctx, delta=delta)
        if video and video.get("volume") != video.get("before"):
            return ActionResult(True, f"Il volume del PC è già al {'massimo' if delta > 0 else 'minimo'}: "
                                      f"ho messo il video al {video['volume']}.")
        if video:
            return ActionResult(True, "È già tutto al massimo." if delta > 0 else "È già tutto al minimo.")
        return ActionResult(True, "Il volume è già al massimo." if delta > 0 else "Il volume è già a zero.")

    if current is None:
        _tap(VK_VOLUME_UP if delta > 0 else VK_VOLUME_DOWN, max(1, round(abs(delta) / 2)))
    else:
        mixer.set_master_volume(current + delta / 100)
    return ActionResult(True, "Alzato." if delta > 0 else "Abbassato.")


# ---------------------------------------------------------------------- #
# Volume per singola app (registrate per prime: "alza il volume di discord" non e "alza il volume di 20")
# ---------------------------------------------------------------------- #
APP = r"(?P<app>[a-z][a-z0-9 ]*?)"
AMOUNT = r"( (di|del) (?P<n>[a-z0-9 ]+?)( per cento)?)?( un po| ancora| tanto)?"


def _app_result(ctx, m, change) -> ActionResult:
    from jarvis.audio import mixer

    resolved = resolve_app(m.group("app"), ctx.config)
    if resolved is None:
        return ActionResult(False, "Non conosco questa app.")
    say, processes = resolved
    try:
        value = change(mixer, processes)
    except mixer.MixerUnavailable:
        return ActionResult(False, "Il volume delle singole app si può cambiare solo su Windows con pycaw installato.")
    if value is None:
        return ActionResult(True, f"{say} non sta usando l'audio in questo momento.")
    if isinstance(value, bool):
        return ActionResult(True, f"{say} {'mutato' if value else 'riattivato'}.")
    return ActionResult(True, f"{say} al {round(value * 100)} per cento.")


@skill("app_volume_up",
       rf"(alza|aumenta) (il )?(volume|audio) (di|del|della|dello|su|a) {APP}{AMOUNT}",
       rf"(alza|aumenta) {APP}{AMOUNT}",
       check=_app_check(_config))
def app_volume_up(m, raw, ctx):
    n = _num(m.group("n") or "", DEFAULT_STEP)
    return _app_result(ctx, m, lambda mixer, p: mixer.change_app_volume(p, n / 100))


@skill("app_volume_down",
       rf"(abbassa|diminuisci) (il )?(volume|audio) (di|del|della|dello|su|a) {APP}{AMOUNT}",
       rf"(abbassa|diminuisci) {APP}{AMOUNT}",
       check=_app_check(_config))
def app_volume_down(m, raw, ctx):
    n = _num(m.group("n") or "", DEFAULT_STEP)
    return _app_result(ctx, m, lambda mixer, p: mixer.change_app_volume(p, -n / 100))


@skill("app_volume_set",
       rf"(metti|imposta|porta|setta) (il )?(volume (di|del|della|dello) )?{APP} (a|al) (?P<n>[a-z0-9 ]+?)( per cento| %)?",
       rf"(il )?volume (di|del|della|dello) {APP} (a|al) (?P<n>[a-z0-9 ]+?)( per cento| %)?",
       check=_app_check(_config))
def app_volume_set(m, raw, ctx):
    n = _num(m.group("n"), -1)
    if not 0 <= n <= 100:
        return ActionResult(False, "Dimmi un volume tra 0 e 100.")
    return _app_result(ctx, m, lambda mixer, p: mixer.set_app_volume(p, n / 100))


@skill("app_volume_mute",
       rf"(?P<verb>muta|silenzia|zittisci|smuta|riattiva|togli l audio (a|di|del)|rimetti l audio (a|di|del)) {APP}",
       check=_app_check(_config))
def app_volume_mute(m, raw, ctx):
    mute = not m.group("verb").startswith(("smuta", "riattiva", "rimetti"))
    return _app_result(ctx, m, lambda mixer, p: mixer.set_app_mute(p, mute))


# ---------------------------------------------------------------------- #
# Volume generale
# ---------------------------------------------------------------------- #
@skill("volume_set",
       r"(metti|imposta|porta|setta)? ?(il )?volume (a|al) (?P<n>.+?)( per cento| %)?",
       r"volume (?!su$|giu$|alto$|basso$)(?P<n>\S+)( per cento)?")
def volume_set(m, raw, ctx):
    n = _num(m.group("n"), -1)
    if not 0 <= n <= 100:
        return ActionResult(False, "Dimmi un volume tra 0 e 100.")
    from jarvis.audio import mixer

    try:
        mixer.set_master_volume(n / 100)
    except Exception:  # noqa: BLE001 - niente mixer: tasti del volume come prima
        _tap(VK_VOLUME_DOWN, 50)  # da zero...
        _tap(VK_VOLUME_UP, round(n / 2))  # ...fino al valore chiesto
    return ActionResult(True, f"Volume al {n} per cento.")


@skill("volume_up",
       r"(alza|aumenta|su) (il )?(volume|audio)( (di|del) (?P<n>.+?)( per cento)?)?( un po| ancora| tanto)?",
       r"(piu forte|volume su|alza|alzalo|piu volume|non sento)")
def volume_up(m, raw, ctx):
    return change_volume(ctx, _num(m.groupdict().get("n") or "", DEFAULT_STEP))


@skill("volume_down",
       r"(abbassa|diminuisci|giu) (il )?(volume|audio)( (di|del) (?P<n>.+?)( per cento)?)?( un po| ancora| tanto)?",
       r"(piu piano|volume giu|abbassa|abbassalo|meno volume)")
def volume_down(m, raw, ctx):
    return change_volume(ctx, -_num(m.groupdict().get("n") or "", DEFAULT_STEP))


@skill("volume_mute",
       rf"(muta|smuta|silenzia|zittisci|togli l audio (del|al)|rimetti l audio (del|al)|riattiva l audio (del|al)) {PC}",
       r"(togli|rimetti) (l )?audio",
       r"(muto|smuto) (il )?(pc|computer)")
def volume_mute(m, raw, ctx):
    _tap(VK_VOLUME_MUTE)
    return ActionResult(True, "Fatto.")
