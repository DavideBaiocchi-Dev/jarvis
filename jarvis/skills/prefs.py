"""Impostazioni del pannello cambiate a voce: "metti la voce William", "parla più lento",
"spegni il cervello AI", "togli la conferma per Discord", "sposta la sfera in alto a destra"...

Tutto passa da control.build_changes, come il pannello: si salva in data/settings.json
e vale subito. Jarvis conferma cosa ha cambiato.
"""

import logging
import re

from jarvis import confirmations
from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.utils.numbers import words_to_digits

log = logging.getLogger(__name__)

SPHERE = r"(la )?(sfera|interfaccia( 3d)?|hud|palla)"
OFF_VERBS = ("togli", "disattiva", "leva", "elimina", "spegni", "nascondi", "non", "esci", "chiudi")


def is_off(verb: str) -> bool:
    return verb.startswith(OFF_VERBS)


def apply(ctx, data: dict, said: str) -> ActionResult:
    """Applica le impostazioni come il pannello. Con Jarvis in console (senza pannello) le salva e basta."""
    from jarvis import control, settings

    try:
        if control.current is not None:
            control.current.update(data)
        else:
            changes = control.build_changes(data)
            settings.save_overrides(changes)
            for section, values in settings.clean(changes).items():
                ctx.config.setdefault(section, {}).update(values)
    except (OSError, ValueError) as e:
        log.warning("Impostazione non salvata: %s", e)
        return ActionResult(False, "Non sono riuscito a salvare l'impostazione.")
    return ActionResult(True, said)


def _current(ctx, section: str, key: str, default):
    return ctx.config.get(section, {}).get(key, default)


def _signed(value: str) -> int:
    m = re.match(r"([+-]?\d+)", str(value))
    return int(m.group(1)) if m else 0


# ---------------------------------------------------------------------- #
# Voce
# ---------------------------------------------------------------------- #
@skill("pref_voice",
       r"(metti|usa|cambia|imposta|voglio) (la )?voce (a |di |in |con )?(?P<name>[a-z]+)",
       r"parla con la voce (di )?(?P<name>[a-z]+)")
def pref_voice(m, raw, ctx):
    from jarvis.control import VOICES

    name = m.group("name")
    for v in VOICES:
        if v["name"].lower() == name or (name == "windows" and v["id"] == "sapi"):
            return apply(ctx, {"voice": v["id"]}, f"Fatto, ora parlo con la voce {v['name']}.")
    names = ", ".join(v["name"] for v in VOICES)
    return ActionResult(False, f"Non conosco la voce {name}. Posso usare: {names}.")


@skill("pref_rate",
       r"parla (un po )?(piu )?(?P<dir>lento|lentamente|piano|adagio|veloce|velocemente|rapido|in fretta)",
       r"(rallenta|accelera)( la voce| quando parli)?")
def pref_rate(m, raw, ctx):
    word = m.groupdict().get("dir") or m.group(1)
    slower = word in ("lento", "lentamente", "piano", "adagio", "rallenta")
    rate = _signed(_current(ctx, "tts", "edge_rate", "+0%")) + (-10 if slower else 10)
    rate = max(-50, min(60, rate))
    return apply(ctx, {"rate": rate}, f"Va bene, parlo più {'lento' if slower else 'veloce'}.")


@skill("pref_pitch",
       r"(voce|parla) (un po )?piu (?P<dir>grave|profonda|bassa|acuta|alta)",
       r"(abbassa|alza) il tono( della voce)?")
def pref_pitch(m, raw, ctx):
    word = m.groupdict().get("dir") or m.group(1)
    lower = word in ("grave", "profonda", "bassa", "abbassa")
    pitch = _signed(_current(ctx, "tts", "edge_pitch", "+0Hz")) + (-6 if lower else 6)
    pitch = max(-40, min(30, pitch))
    return apply(ctx, {"pitch": pitch}, f"Fatto, voce più {'grave' if lower else 'acuta'}.")


@skill("pref_voice_volume",
       r"parla (un po )?piu (?P<dir>forte|basso|sottovoce)",
       r"(?P<dir>alza|abbassa) la tua voce")
def pref_voice_volume(m, raw, ctx):
    louder = m.group("dir") in ("forte", "alza")
    volume = round(float(_current(ctx, "tts", "volume", 1.0)) * 100) + (15 if louder else -15)
    volume = max(10, min(100, volume))
    return apply(ctx, {"volume": volume}, f"Voce al {volume} per cento.")


@skill("pref_effect",
       r"(?P<verb>attiva|metti|accendi|togli|disattiva|spegni|leva) (l )?effetto (voce|robot|assistente|metallico)")
def pref_effect(m, raw, ctx):
    on = not is_off(m.group("verb"))
    return apply(ctx, {"effect": on}, "Effetto voce attivo." if on else "Effetto voce spento.")


# ---------------------------------------------------------------------- #
# Cervello AI e moduli
# ---------------------------------------------------------------------- #
@skill("pref_ai",
       r"(?P<verb>spegni|disattiva|accendi|attiva|riaccendi) (il )?(cervello( ai| artificiale)?|ai|intelligenza artificiale)")
def pref_ai(m, raw, ctx):
    on = not is_off(m.group("verb"))
    return apply(ctx, {"ai_enabled": on},
                 "Cervello AI acceso." if on else "Cervello AI spento: capisco solo le frasi previste.")


@skill("pref_browser",
       r"(?P<verb>spegni|disattiva|accendi|attiva) (la )?navigazione( web| nel browser)?")
def pref_browser(m, raw, ctx):
    on = not is_off(m.group("verb"))
    return apply(ctx, {"browser_enabled": on}, "Navigazione attiva." if on else "Navigazione spenta.")


# ---------------------------------------------------------------------- #
# Conferme
# ---------------------------------------------------------------------- #
CONFIRM_WHAT = r"(per|di|del|della|dello|dei|delle|degli|sul|sulla|sui|sulle|quando|prima di|prima del|prima della|nell|nelle|nei)? ?(?P<what>.+)"


@skill("pref_confirm",
       rf"(?P<verb>togli|disattiva|leva|elimina|metti|attiva|rimetti|aggiungi) (la |le )?conferm[ae] {CONFIRM_WHAT}",
       rf"(?P<verb>non) chiedermi (piu )?(la )?conferma {CONFIRM_WHAT}",
       rf"(?P<verb>chiedimi|chiedi) (sempre )?(la )?conferma {CONFIRM_WHAT}",
       check=lambda m: confirmations.key_from_speech(m.group("what")) is not None)
def pref_confirm(m, raw, ctx):
    key = confirmations.key_from_speech(m.group("what"))
    on = not is_off(m.group("verb"))
    label = confirmations.LABELS[key]
    return apply(ctx, {"confirmations": {key: on}},
                 f"Fatto: ti chiederò conferma per {label}." if on else f"Fatto: niente più conferma per {label}.")


# ---------------------------------------------------------------------- #
# Conversazione
# ---------------------------------------------------------------------- #
@skill("pref_game_mode",
       r"(?P<verb>attiva |metti |entra in |accendi )?(la )?modalita (gioco|chiamata|partita|call)",
       r"(?P<verb>disattiva|togli|esci dalla|spegni|leva) (la )?modalita (gioco|chiamata|partita|call)",
       r"(?P<verb>sto giocando|sono in chiamata|sono in call|ho finito di giocare|non sono piu in chiamata)")
def pref_game_mode(m, raw, ctx):
    verb = (m.groupdict().get("verb") or "").strip()
    on = not (is_off(verb) or verb.startswith(("ho finito", "non sono")))
    window = round(float(_current(ctx, "conversation", "game_window_seconds", 10)))
    return apply(ctx, {"game_mode": on},
                 f"Modalità gioco attiva: ti ascolto per {window} secondi dopo ogni risposta." if on
                 else "Modalità gioco spenta.")


@skill("pref_window",
       r"(ascoltami|resta in ascolto|rimani in ascolto|conversazione|finestra di ascolto) (per|di|a) (?P<n>[a-z0-9 ]+?) secondi")
def pref_window(m, raw, ctx):
    tokens = [t for t in words_to_digits(m.group("n")).split() if t.isdigit()]
    if not tokens:
        return ActionResult(False, "Quanti secondi?")
    n = max(5, min(120, int(tokens[0])))
    return apply(ctx, {"conversation_window": n}, f"Va bene, resto in ascolto {n} secondi.")


@skill("pref_conversation",
       r"(?P<verb>attiva|disattiva|spegni|accendi|togli) (la )?modalita conversazione")
def pref_conversation(m, raw, ctx):
    on = not is_off(m.group("verb"))
    return apply(ctx, {"conversation_enabled": on},
                 "Modalità conversazione attiva." if on else "Modalità conversazione spenta: dimmi Jarvis ogni volta.")


# ---------------------------------------------------------------------- #
# HUD
# ---------------------------------------------------------------------- #
POSITION_WORDS = [
    (r"a (tutto )?schermo intero|a tutto schermo|full ?screen", "fullscreen"),
    (r"in alto a destra", "top-right"), (r"in alto a sinistra", "top-left"),
    (r"in basso a destra", "bottom-right"), (r"in basso a sinistra", "bottom-left"),
    (r"(al|nel) centro|in mezzo", "center"), (r"in alto|su", "top"), (r"in basso|giu", "bottom"),
    (r"a destra", "right"), (r"a sinistra", "left"),
]
POSITION_SAY = {"top-right": "in alto a destra", "top-left": "in alto a sinistra", "bottom-right": "in basso a destra",
                "bottom-left": "in basso a sinistra", "center": "al centro", "top": "in alto", "bottom": "in basso",
                "right": "a destra", "left": "a sinistra", "fullscreen": "a schermo intero"}


def position_from(text: str) -> str | None:
    for pattern, pos in POSITION_WORDS:
        if re.search(rf"\b({pattern})\b", text):
            return pos
    return None


@skill("pref_hud_position",
       rf"(sposta|metti|porta|muovi) {SPHERE} (?P<where>.+)",
       check=lambda m: position_from(m.group("where")) is not None)
def pref_hud_position(m, raw, ctx):
    pos = position_from(m.group("where")) or "bottom-right"
    return apply(ctx, {"hud": {"position": pos}}, f"Sfera spostata {POSITION_SAY[pos]}.")


@skill("pref_hud_size",
       rf"(?P<verb>ingrandisci|allarga|rimpicciolisci|riduci|restringi) {SPHERE}",
       rf"{SPHERE} (un po )?piu (?P<dir>grande|piccola)")
def pref_hud_size(m, raw, ctx):
    word = m.groupdict().get("verb") or m.groupdict().get("dir") or ""
    bigger = word in ("ingrandisci", "allarga", "grande")
    size = int(_current(ctx, "hud", "size", 300)) + (60 if bigger else -60)
    size = max(160, min(700, size))
    return apply(ctx, {"hud": {"size": size}}, f"Sfera più {'grande' if bigger else 'piccola'}.")


@skill("pref_hud_opacity",
       rf"{SPHERE} (un po )?piu (?P<dir>trasparente|opaca|visibile)")
def pref_hud_opacity(m, raw, ctx):
    clearer = m.group("dir") == "trasparente"
    value = round(float(_current(ctx, "hud", "opacity", 0.95)) + (-0.15 if clearer else 0.15), 2)
    value = max(0.2, min(1.0, value))
    return apply(ctx, {"hud": {"opacity": value}}, "Fatto.")


HUD_PARTS = {
    "widgets": (r"widget|indicatori|statistiche|grafici", "i widget"),
    "cards": (r"schede|schede olografiche|pannelli|riquadri", "le schede"),
    "captions": (r"sottotitoli|scritte|didascalie|frasi|testi", "le scritte"),
}


@skill("pref_hud_parts",
       r"(?P<verb>nascondi|togli|leva|disattiva|spegni|mostra|mostrami|rimetti|fammi vedere|attiva|accendi) "
       r"(i |le |gli )?(?P<what>widget|indicatori|statistiche|grafici|schede( olografiche)?|pannelli|riquadri|sottotitoli|scritte|didascalie|frasi|testi)"
       r"( (della|dell|dell |sulla|intorno alla) (sfera|interfaccia|hud))?")
def pref_hud_parts(m, raw, ctx):
    what = m.group("what")
    on = not is_off(m.group("verb"))
    for key, (pattern, say) in HUD_PARTS.items():
        if re.fullmatch(pattern, what):
            return apply(ctx, {"hud": {key: on}}, f"{'Mostro' if on else 'Nascondo'} {say}.")
    return ActionResult(False, "Non ho capito cosa nascondere.")


@skill("pref_hud_boot",
       r"(?P<verb>disattiva|togli|spegni|leva|attiva|rimetti|accendi) (l )?(avvio animato|animazione (di |d )?avvio|sequenza (di |d )?avvio|avvio da film|intro)")
def pref_hud_boot(m, raw, ctx):
    on = not is_off(m.group("verb"))
    return apply(ctx, {"hud": {"boot_animation": on}},
                 "Avvio animato attivo." if on else "Avvio animato disattivato.")


@skill("pref_hud",
       rf"(?P<verb>spegni|disattiva|nascondi|chiudi|accendi|attiva|mostra|riaccendi) {SPHERE}")
def pref_hud(m, raw, ctx):
    on = not is_off(m.group("verb"))
    if on:
        from jarvis.hud import hub

        h = hub.get()
        result = apply(ctx, {"hud": {"enabled": True}}, "Interfaccia accesa.")
        from jarvis import control

        panel = getattr(control.current, "panel", None) if control.current else None
        if h is not None and panel is not None:
            h.start_window(panel.hud_url)
        return result
    return apply(ctx, {"hud": {"enabled": False}}, "Interfaccia spenta. Dimmi accendi la sfera per riaverla.")
