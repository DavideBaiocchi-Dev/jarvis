"""Il ciclo principale di Jarvis: ascolta -> "Jarvis?" -> capisce -> esegue -> risponde."""

import logging
import time
from typing import Callable, Optional

from jarvis import events
from jarvis.actions import ACTIONS, ActionResult
from jarvis.conversation import Conversation, is_unclear_ai_reply
from jarvis.nlu import base as intents
from jarvis.nlu import build_interpreter
from jarvis.nlu.base import Intent
from jarvis.utils.text import contains_phrase, normalize, similarity, starts_with_phrase

log = logging.getLogger(__name__)
dialog = logging.getLogger("jarvis.dialog")  # le frasi sentite e dette

# Saluti che possono precedere la parola di attivazione ("Ehi Jarvis, ...")
GREETING_PREFIXES = {"ciao", "ehi", "ehy", "hey", "ei", "salve", "buongiorno", "buonasera", "buon", "pomeriggio"}
WAKE_PREFIXES = GREETING_PREFIXES | {"ok", "okay", "allora", "senti"}

# Funzione che restituisce la prossima frase sentita (o None se scade il tempo)
HearFn = Callable[[Optional[float]], Optional[str]]


class Assistant:
    def __init__(self, config: dict, hear: HearFn, speaker, after_speaking: Callable[[], None] = lambda: None,
                 require_wake_word: bool = True, history=None,
                 level: Callable[[], Optional[float]] = lambda: None):
        self.config = config
        self._level = level  # volume dell'ultima frase sentita (None = non disponibile, es. modalita testo)
        self.conversation = Conversation(config)
        self.wake_level: Optional[float] = None
        self.in_conversation = False
        self.history = history  # jarvis.memory.history.History, oppure None = niente registro
        self.stop_requested = False  # messo a True da fuori (es. "Esci" nel menu dell'icona)
        self._hear = hear
        self.speaker = speaker
        self._after_speaking = after_speaking  # es. svuota il microfono dopo che Jarvis ha parlato
        self.require_wake_word = require_wake_word
        self.interpreter = build_interpreter(config)
        self.wake_words = [normalize(w) for w in config["wake_words"]]
        confirm_cfg = config.get("confirm", {})
        self.yes_words = [normalize(w) for w in confirm_cfg.get("yes", ["si"])]
        self.no_words = [normalize(w) for w in confirm_cfg.get("no", ["no"])]
        self.confirm_timeout = float(confirm_cfg.get("timeout_seconds", 7))
        self.follow_up_seconds = float(config.get("chat", {}).get("follow_up_seconds", 8))
        # Frasi con cui correggi l'ultimo comando ("no, intendevo Spotify"), le piu lunghe prima
        self.correction_phrases = sorted(
            {normalize(p) for p in config.get("verbs", {}).get("correction", [])}, key=len, reverse=True
        )

    # ------------------------------------------------------------------ #
    def say(self, text: str) -> None:
        if not text:
            return  # l'azione ha gia parlato da sola (es. traduzione con voce inglese)
        events.emit("state", state="speaking")
        events.emit("said", text=text)
        try:
            self.speaker.say(text)
        finally:
            self._after_speaking()
            events.emit("state", state="listening" if self.in_conversation else "idle")

    def hear(self, timeout: Optional[float] = None, echo: bool = True) -> Optional[str]:
        """echo=False: non scrive la frase nel registro (le frasi non rivolte a Jarvis restano private)."""
        if self.in_conversation:
            events.emit("state", state="listening")
        text = self._hear(timeout)
        if text and echo:
            dialog.info("Sentito: %s", text)
        return text

    def confirm(self, question: str) -> bool:
        """Domanda a voce; True solo se la risposta contiene un 'si' e nessun 'no'."""
        self.say(question)
        answer = self.hear(self.confirm_timeout)
        if not answer:
            self.say("Non ho sentito risposta.")
            return False
        _, rest = self.split_wake_word(answer)
        text = rest if rest is not None else normalize(answer)
        if any(contains_phrase(text, w) for w in self.no_words):
            return False
        return any(contains_phrase(text, w) for w in self.yes_words)

    # ------------------------------------------------------------------ #
    def split_wake_word(self, text: str) -> tuple[bool, Optional[str]]:
        """Se la frase inizia con 'Jarvis' restituisce (True, resto della frase normalizzato)."""
        words = normalize(text).split()
        prefixes = []
        while words and words[0] in WAKE_PREFIXES:
            prefixes.append(words.pop(0))
        if not words:
            return False, None
        first = words[0]
        if first in self.wake_words or similarity(first, "jarvis") >= 0.8:
            rest = " ".join(words[1:])
            # "Ciao Jarvis" da solo: il saluto diventa il comando, cosi risponde "Ciao" e non "Dimmi"
            greetings = [p for p in prefixes if p in GREETING_PREFIXES]
            if not rest and greetings:
                rest = " ".join(greetings)
            return True, rest
        return False, None

    def polite(self, result: ActionResult) -> str:
        """Ogni tanto aggiunge 'signore' alle risposte brevi ("Fatto, signore."), come il vero Jarvis."""
        import random

        msg = result.message or ""
        address = str(self.config.get("chat", {}).get("address") or "").strip()
        if (result.success and address and msg.endswith(".") and len(msg.split()) <= 3
                and address.lower() not in msg.lower() and random.random() < 0.45):
            return f"{msg[:-1]}, {address}."
        return msg

    def raw_command(self, text: str, fallback: str) -> str:
        """Il comando dopo 'Jarvis' con la punteggiatura originale.

        Le virgole servono a dividere le catene ("apri YouTube, cerca lofi, apri il primo video"),
        e normalize() le toglie. Se non resta niente si usa il comando normalizzato (es. il saluto).
        """
        tokens = text.split()
        while tokens and normalize(tokens[0]) in WAKE_PREFIXES:
            tokens.pop(0)
        if tokens:
            tokens.pop(0)  # la parola di attivazione
        raw = " ".join(tokens).strip(" ,.;:!?")
        return raw if normalize(raw) else fallback

    def handle(self, command: str) -> ActionResult:
        """Interpreta ed esegue un comando (gia senza la parola di attivazione)."""
        return self.execute(self.interpreter.interpret(command))

    def execute(self, intent: Optional[Intent]) -> ActionResult:
        if intent is None:
            return ActionResult(False, "Scusa, non ho capito il comando.")
        log.info("Intent: %s target=%s params=%s", intent.name, intent.target, intent.params)
        action = ACTIONS.get(intent.name)
        if action is None:
            return ActionResult(False, "Questo comando non lo so ancora fare.")
        try:
            return action(intent, self)
        except Exception as e:  # noqa: BLE001 - Jarvis non deve mai bloccarsi per un'azione
            log.exception("Errore durante %s", intent.name)
            return ActionResult(False, f"Si è verificato un errore: {e}")

    # ------------------------------------------------------------------ #
    def split_correction(self, command: str) -> tuple[bool, str]:
        """'no intendevo spotify' -> (True, 'spotify'). Un 'no' da solo conta come correzione."""
        norm = normalize(command)
        if norm in ("no", "no no"):
            return True, ""
        for phrase in self.correction_phrases:
            if starts_with_phrase(norm, phrase):
                return True, norm[len(phrase):].strip()
        return False, command

    def _log(self, heard: str, command: str, intent: Optional[Intent], result: ActionResult,
             corrects: Optional[str] = None) -> Optional[dict]:
        if self.history is None:
            return None
        try:
            return self.history.log_command(heard, command, intent, result.success, result.message, corrects)
        except OSError as e:  # il registro non deve mai fermare Jarvis
            log.warning("Registro comandi non scrivibile: %s", e)
            return None

    def process(self, heard: str, command: str) -> ActionResult:
        """Esegue un comando, gestendo le correzioni e registrando tutto."""
        result = self.try_process(heard, command)
        return result if result is not None else ActionResult(False, "Scusa, non ho capito il comando.")

    def try_process(self, heard: str, command: str, strict: bool = False) -> Optional[ActionResult]:
        """Come process(); con strict=True (dentro la conversazione) se il comando non si capisce
        restituisce None e non fa niente, cosi rumori e voci di sottofondo non aprono cose a caso.
        """
        events.emit("state", state="thinking")
        is_correction, rest = self.split_correction(command)
        wrong = self.history.last_correctable() if (is_correction and self.history) else None

        if wrong is None:
            # Comando normale (o correzione senza niente da correggere: si esegue il resto)
            if is_correction and rest:
                command = rest
            intent = self.interpreter.interpret(command)
            if strict and (intent is None or intent.name == intents.CLARIFY or is_unclear_ai_reply(intent)):
                log.info("Conversazione: ignoro %r (non chiaro)", command)
                return None
            result = self.execute(intent)
            self._log(heard, command, intent, result)
            return result

        # --- Correzione dell'ultimo comando ---
        if not rest:
            self.say("Ok, cosa intendevi?")
            follow_up = self.hear(self.confirm_timeout)
            if follow_up:
                woke, after_wake = self.split_wake_word(follow_up)
                rest = (after_wake or "") if woke else normalize(follow_up)
        if not rest:
            self.history.log_feedback(wrong["id"], None)
            return ActionResult(True, "Va bene, l'ho segnato come errore.")

        intent = self.interpreter.interpret(rest)
        # "intendevo Spotify" dopo un "apri ...": si riprova come "apri Spotify"
        last_name = (wrong.get("intent") or {}).get("name")
        if intent is None and last_name in (intents.OPEN_PROGRAM, intents.OPEN_WEBSITE):
            intent = self.interpreter.interpret(f"apri {rest}")
        result = self.execute(intent)
        fixed = self._log(heard, rest, intent, result, corrects=wrong["id"])
        self.history.log_feedback(wrong["id"], rest, fixed_by=fixed["id"] if fixed else None)
        return result

    # ------------------------------------------------------------------ #
    def converse(self, pending: Optional[ActionResult] = None) -> bool:
        """Sessione di conversazione: si ascolta senza "Jarvis" finche c'e dialogo.

        La finestra (conversation.window_seconds) riparte dopo ogni risposta di Jarvis
        e ogni frase utile; finisce con "basta" / "grazie è tutto" o col silenzio.
        pending: risposta con un'azione in attesa di "si" ("Lo invio?").
        Restituisce True se bisogna chiudere Jarvis ("esci").
        """
        self.in_conversation = True
        events.emit("conversation", active=True)
        deadline = time.monotonic() + self.conversation.window_seconds
        try:
            while not self.stop_requested:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                answer = self.hear(remaining, echo=False)
                if self.stop_requested:
                    break
                if not answer:
                    break  # silenzio fino alla fine della finestra
                if self.conversation.is_noise(answer, self._level(), self.wake_level):
                    log.debug("Conversazione: rumore o voce di sottofondo ignorati: %r", answer)
                    continue  # la finestra NON riparte: il rumore non tiene viva la conversazione
                dialog.info("Sentito: %s", answer)
                events.emit("heard", text=answer)
                woke, rest = self.split_wake_word(answer)
                command = self.raw_command(answer, rest) if (woke and rest) else (rest if woke else answer.strip(" ,.;:!?"))
                if woke:
                    self.wake_level = self._level() or self.wake_level
                if not command:
                    self.say("Dimmi.")
                    deadline = time.monotonic() + self.conversation.window_seconds
                    continue
                if self.conversation.is_exit(command):
                    self.say(self.polite(ActionResult(True, "Va bene.")))
                    break

                # Domanda con azione pronta ("Scritto. Lo invio?"): un "si" la esegue, un "no" la lascia
                if pending is not None and pending.on_yes is not None:
                    words = normalize(command)
                    action, pending = pending.on_yes, None
                    if any(contains_phrase(words, w) for w in self.no_words):
                        self.say("Va bene.")
                        deadline = time.monotonic() + self.conversation.window_seconds
                        continue
                    if any(contains_phrase(words, w) for w in self.yes_words):
                        self.say(action())
                        deadline = time.monotonic() + self.conversation.window_seconds
                        continue

                result = self.try_process(answer, command, strict=True)
                if result is None:
                    continue  # non capito: in conversazione si resta zitti, la finestra non riparte
                self.say(self.polite(result))
                if result.stop:
                    return True
                pending = result if result.on_yes is not None else None
                deadline = time.monotonic() + self.conversation.window_seconds
        finally:
            self.in_conversation = False
            events.emit("conversation", active=False)
            events.emit("state", state="conversation_end")
        return False

    def greet(self) -> None:
        """All'avvio: sequenza "Sistemi online" nell'HUD (se attiva), altrimenti "Jarvis pronto"."""
        from jarvis import hud
        from jarvis.actions.chat import _saluto, address_of

        cfg = hud.settings(self.config)
        if cfg["enabled"] and cfg["boot_animation"]:
            from datetime import datetime

            address = address_of(self.config.get("chat", {}))
            text = f"Sistemi online. {_saluto(datetime.now())}{', ' + address if address else ''}."
            events.emit("boot", text="Sistemi online")
            self.say(text)
        else:
            self.say("Jarvis pronto.")

    def run(self) -> None:
        self.greet()
        while not self.stop_requested:
            # Non si scrive niente finche non si sa se la frase e per Jarvis:
            # quello che dici ad altri (in call, in partita) non finisce nel registro
            text = self.hear(None, echo=False)
            if not text or self.stop_requested:
                continue

            woke, command = self.split_wake_word(text)
            if not woke:
                if self.require_wake_word:
                    continue  # frase non rivolta a Jarvis: ignorata e non registrata
                command = text.strip()
            elif command:
                command = self.raw_command(text, command)
            dialog.info("Sentito: %s", text)
            self.wake_level = self._level()
            events.emit("state", state="wake")
            events.emit("heard", text=text)

            # Modalita conversazione: dopo "Jarvis" si continua a parlare senza ripeterlo
            # (non in modalita testo: li ogni riga e gia un comando per Jarvis)
            if self.conversation.enabled and self.require_wake_word:
                pending = None
                if command:
                    result = self.process(text, command)
                    self.say(self.polite(result))
                    if result.stop:
                        return
                    pending = result if result.on_yes is not None else None
                else:
                    self.say("Dimmi.")
                if self.converse(pending):
                    return
                continue

            # Solo "Jarvis": chiede cosa fare e ascolta senza bisogno di ripetere il nome
            if not command:
                self.say("Dimmi.")
                follow_up = self.hear(self.confirm_timeout)
                if not follow_up:
                    continue
                woke, rest = self.split_wake_word(follow_up)
                command = rest if woke else normalize(follow_up)
                if not command:
                    continue

            result = self.process(text, command)
            self.say(self.polite(result))
            if result.stop:
                return

            # Jarvis ha fatto una domanda ("Come stai?"): ascolta la risposta senza "Jarvis"
            while result.follow_up:
                answer = self.hear(self.follow_up_seconds)
                if not answer:
                    break
                woke, rest = self.split_wake_word(answer)
                reply_command = rest if woke else normalize(answer)
                if not reply_command:
                    break
                # Domanda con azione pronta ("Scritto. Lo invio?"): un "si" la esegue, un "no" la lascia
                if result.on_yes is not None:
                    words = normalize(reply_command)
                    if any(contains_phrase(words, w) for w in self.no_words):
                        self.say("Va bene.")
                        break
                    if any(contains_phrase(words, w) for w in self.yes_words):
                        self.say(result.on_yes())
                        break
                result = self.process(answer, reply_command)
                self.say(self.polite(result))
                if result.stop:
                    return
