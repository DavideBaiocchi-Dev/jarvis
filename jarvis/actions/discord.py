"""Discord dall'app desktop, con la tastiera (come faresti tu). Niente bot e niente token.

- muto / assordati: scorciatoie di Discord (Ctrl+Shift+M, Ctrl+Shift+D). Se in Discord
  hai impostato una scorciatoia GLOBALE (funziona anche in gioco), mettila in
  config.json -> discord.mute_hotkey / deafen_hotkey e Jarvis non tocca le finestre.
- vai su un canale / una chat / un vocale: cambio rapido di Discord (Ctrl+K).
- scrivi a qualcuno: ti rilegge il messaggio e lo invia SOLO col tuo si; prima di
  scrivere controlla dal titolo della finestra di essere nella chat giusta.
"""

import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.actions.programs import _visible_windows, running_processes
from jarvis.input import keyboard as kb
from jarvis.nlu.base import Intent
from jarvis.utils.text import normalize, similarity

log = logging.getLogger(__name__)

# Prefissi del cambio rapido (Ctrl+K) di Discord: filtrano il tipo di risultato
PREFIX = {"user": "@", "channel": "#", "voice": "!", "any": ""}
KIND_SAY = {"user": "la chat con", "channel": "il canale", "voice": "il vocale", "any": ""}


def _cfg(ctx) -> dict:
    return ctx.config.get("discord", {})


def _process(ctx) -> str:
    return _cfg(ctx).get("process", "Discord.exe")


def _window(ctx, open_if_needed: bool = True):
    """La finestra principale di Discord; se e chiuso o nella barra delle icone, la apre."""
    windows = _visible_windows([_process(ctx)])
    if windows or not open_if_needed:
        return windows[0] if windows else None
    entry = ctx.config.get("programs", {}).get("discord", {})
    path = os.path.expandvars(entry.get("path", ""))
    if not path or not Path(path).exists():
        return None
    # Update.exe --processStart riporta in primo piano Discord anche se e nella barra delle icone
    subprocess.Popen([path, *entry.get("args", [])], creationflags=subprocess.DETACHED_PROCESS)
    end = time.monotonic() + (20 if _process(ctx).lower() not in running_processes() else 8)
    while time.monotonic() < end:
        time.sleep(0.4)
        windows = _visible_windows([_process(ctx)])
        if windows:
            time.sleep(1.0)  # l'interfaccia ci mette un attimo a rispondere ai tasti
            return windows[0]
    return None


def _focus_discord(ctx):
    hwnd = _window(ctx)
    if hwnd is None:
        raise RuntimeError("Non riesco ad aprire Discord.")
    if not kb.focus(hwnd):
        raise RuntimeError("Non riesco a portare Discord in primo piano.")
    time.sleep(0.15)
    return hwnd


def _parse_hotkey(text: str) -> list[str]:
    return [k.strip().lower() for k in text.replace(" ", "").split("+") if k.strip()]


def _toggle(ctx, global_key: str, default_keys: tuple, what: str) -> ActionResult:
    custom = _cfg(ctx).get(global_key)
    if custom:
        # Scorciatoia globale impostata in Discord: funziona senza toccare le finestre (anche in gioco)
        kb.hotkey(*_parse_hotkey(custom))
        return ActionResult(True, "Fatto.")
    previous = kb.foreground()
    try:
        _focus_discord(ctx)
    except RuntimeError as e:
        return ActionResult(False, str(e))
    kb.hotkey(*default_keys)
    time.sleep(0.15)
    if _cfg(ctx).get("restore_focus", True) and previous:
        kb.focus(previous)  # si torna dov'eri (es. il gioco)
    return ActionResult(True, "Fatto.")


def _switch_to(ctx, kind: str, name: str) -> str:
    """Ctrl+K, nome, invio. Restituisce il titolo della finestra dopo il cambio."""
    hwnd = _focus_discord(ctx)
    kb.hotkey("ctrl", "k")
    time.sleep(0.35)
    kb.type_text(PREFIX.get(kind, "") + name)
    time.sleep(float(_cfg(ctx).get("switch_delay", 0.7)))  # Discord filtra i risultati mentre scrivi
    kb.press("enter")
    time.sleep(0.9)
    return kb.window_title(hwnd)


def _title_matches(title: str, name: str) -> bool:
    """Il titolo della finestra contiene il nome cercato (tollerando una lettera di differenza)."""
    t = normalize(title)
    n = normalize(name)
    if not n:
        return False
    if n in t or n.replace(" ", "") in t.replace(" ", ""):
        return True
    words = t.split()
    return any(similarity(n, " ".join(words[i:i + len(n.split())])) >= 0.8 for i in range(len(words)))


def _title_dest(title: str) -> str:
    """'@Pvvrq - Discord' -> 'Pvvrq'; '#generale | Server - Discord' -> 'generale'."""
    m = re.match(r"^\s*(?:Discord\s*\|\s*)?[@#]?\s*(.+?)\s*(?:\|.*)?\s*-\s*Discord\s*$", title or "")
    dest = m.group(1).strip() if m else ""
    return "" if normalize(dest) in ("", "discord", "amici", "friends") else dest


class _Contacts:
    """Nomi di Discord imparati: 'come lo dici' -> 'come si chiama davvero' (data/discord_contacts.json)."""

    def __init__(self):
        from jarvis.config import PROJECT_DIR

        self.path = PROJECT_DIR / "data" / "discord_contacts.json"
        self._data = None

    @property
    def data(self) -> dict:
        if self._data is None:
            try:
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._data = {}
            self._data.setdefault("aliases", {})
            self._data.setdefault("known", [])
        return self._data

    def known(self) -> list[str]:
        return list(self.data["known"])

    def resolve(self, spoken: str) -> str:
        key = normalize(spoken)
        if key in self.data["aliases"]:
            return self.data["aliases"][key]
        # Somiglianza col nome vero di un contatto gia visto ("pvrq" -> "Pvvrq")
        best, score = None, 0.0
        for real in self.data["known"]:
            s = similarity(key.replace(" ", ""), normalize(real).replace(" ", ""))
            if s > score:
                best, score = real, s
        return best if best and score >= 0.75 else spoken

    def learn(self, spoken: str, real: str) -> None:
        if not real:
            return
        changed = False
        if real not in self.data["known"]:
            self.data["known"].append(real)
            changed = True
        key = normalize(spoken)
        if key and normalize(real) != key and self.data["aliases"].get(key) != real:
            self.data["aliases"][key] = real
            changed = True
        if changed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")


contacts = _Contacts()


def _ask_text(ctx, question: str) -> str:
    """Fa una domanda e restituisce la risposta detta (senza 'Jarvis' davanti)."""
    if not hasattr(ctx, "hear"):
        return ""
    ctx.say(question)
    answer = ctx.hear(12)
    if not answer:
        return ""
    if hasattr(ctx, "split_wake_word"):
        woke, _rest = ctx.split_wake_word(answer)
        if woke:
            answer = ctx.raw_command(answer, answer)
    norm = normalize(answer)
    if norm in ("niente", "lascia stare", "annulla", "no", "nulla"):
        return ""
    # Se rispondi ripetendo il comando ("scrivi su Claude che per ora funziona") si tiene solo il messaggio
    text = re.sub(
        r"^\s*(scrivi|scrivigli|scrivile|manda|mandagli|dì|di'?|digli|dille)\b[^:]*?"
        r"(:|\bche\b|\bcon scritto\b|\bdicendo\b)\s*",
        "", answer, count=1, flags=re.I,
    ) if re.match(r"^\s*(scrivi|scrivigli|scrivile|manda|mandagli|dì|di'?|digli|dille)\b", answer, re.I) else answer
    text = re.sub(r"^\s*(scrivi|scrivigli|scrivile)\s+", "", text, flags=re.I)
    text = text.strip().rstrip(".").strip()
    return text[0].upper() + text[1:] if text else ""


def discord(intent: Intent, ctx: ActionContext) -> ActionResult:
    p = intent.params
    op = p.get("op")
    if op == "toggle_mute":
        return _toggle(ctx, "mute_hotkey", ("ctrl", "shift", "m"), "ho premuto muto microfono su Discord")
    if op == "toggle_deafen":
        return _toggle(ctx, "deafen_hotkey", ("ctrl", "shift", "d"), "ho premuto silenzia audio su Discord")

    spoken = p.get("name", "")
    name, kind = contacts.resolve(spoken), p.get("kind", "any")
    if op == "send" and kind == "channel" and "canale" not in normalize(intent.raw):
        kind = "any"  # "scrivi su Pvvrq": puo essere una persona o un canale, Discord cerca tra tutti
    if op == "goto":
        try:
            title = _switch_to(ctx, kind, name)
        except RuntimeError as e:
            return ActionResult(False, str(e))
        where = f"{KIND_SAY[kind]} {name}".strip()
        log.info("Discord dopo il cambio: titolo finestra %r (cercavo %r)", title, name)
        if _title_matches(title, name) or kind == "voice":
            contacts.learn(spoken, _title_dest(title))
            return ActionResult(True, "Fatto.")
        return ActionResult(True, f"Ho provato ad aprire {where}: controlla che sia quella giusta.")

    if op == "send":
        text = p.get("text", "").strip()
        dest = f"a {name}" if kind in ("user", "any") else f"su {name}"
        if not text:
            # "manda un messaggio a Marco": si chiede cosa scrivere e si ascolta la risposta
            text = _ask_text(ctx, f"Cosa scrivo {dest}?")
            if not text:
                return ActionResult(True, "Va bene, niente messaggio.")
        # Conferma (confirmations.discord_send): un messaggio inviato non si ritira
        from jarvis import confirmations

        if not confirmations.ask(ctx, "discord_send", f"Mando {dest} su Discord: {text}. Confermo?"):
            return ActionResult(True, "Va bene, non lo mando.")
        previous = kb.foreground()
        try:
            title = _switch_to(ctx, kind, name)
        except RuntimeError as e:
            return ActionResult(False, str(e))
        actual = _title_dest(title)
        # Controllo SEMPRE attivo, anche senza conferma: si scrive solo nella chat giusta
        if not _title_matches(title, name):
            log.info("Chat non verificata: cercavo %r, titolo finestra %r", name, title)
            # Il nome sentito non coincide (Whisper sbaglia i nomi strani): si chiede usando quello VERO a schermo
            if not actual or not ctx.confirm(f"Sono nella chat di {actual}. È quella giusta? Invio lì?"):
                kb.press("esc")
                return ActionResult(True, "Va bene, non ho inviato niente.")
        contacts.learn(spoken, actual)  # la prossima volta "VWR Q" porta subito a Pvvrq
        from jarvis.input import uia

        uia.click_text_box(_window(ctx, open_if_needed=False) or kb.foreground())  # Electron vuole un clic vero
        kb.type_text(text)
        time.sleep(0.2)
        kb.press("enter")
        time.sleep(0.2)
        if _cfg(ctx).get("restore_focus_after_send", False) and previous:
            kb.focus(previous)
        return ActionResult(True, "Inviato.")

    return ActionResult(False, "Questo comando di Discord non lo so ancora fare.")
