"""Modalita conversazione: dopo il primo "Jarvis" si continua a parlare senza ripeterlo.

Qui c'e solo la logica pura (facile da testare): durata della finestra, frasi d'uscita,
riconoscimento di rumori, frasi senza senso e voci di sottofondo.
"""

import re
from typing import Optional

from jarvis.utils.text import normalize

DEFAULT_EXIT_PHRASES = [
    "basta", "basta cosi", "ok basta", "a posto cosi", "apposto cosi", "sono a posto", "grazie e tutto",
    "e tutto", "e tutto grazie", "niente grazie", "nient altro", "fine conversazione", "puoi andare",
    "ho finito", "a posto grazie",
]

# Frasi che Whisper "inventa" sul silenzio o sul rumore (allucinazioni note)
HALLUCINATIONS = (
    "sottotitoli", "amara org", "grazie per la visione", "grazie per l ascolto", "iscriviti al canale", "qtss",
)
# ...e parole che da sole sono quasi sempre rumore trascritto ("[Musica]", "Applausi")
NOISE_WORDS = {"musica", "applausi", "risate", "sigla", "silenzio", "fine"}
FILLERS = {"eh", "ehm", "mh", "mmh", "mmm", "boh", "ah", "oh", "uh", "uhm", "beh", "ok", "okay", "si", "no", "allora", "cioe"}


class Conversation:
    def __init__(self, config: dict):
        cfg = config.get("conversation", {})
        self.enabled = bool(cfg.get("enabled", True))
        self.window = float(cfg.get("window_seconds", 30))
        self.game_mode = bool(cfg.get("game_mode", False))
        self.game_window = float(cfg.get("game_window_seconds", 10))
        self.min_level_ratio = float(cfg.get("min_level_ratio", 0.35))
        phrases = cfg.get("exit_phrases") or DEFAULT_EXIT_PHRASES
        self.exit_phrases = sorted({normalize(p) for p in phrases if normalize(p)}, key=len, reverse=True)

    @property
    def window_seconds(self) -> float:
        """Finestra di ascolto: piu corta in modalita gioco/chiamata (si parla con altri)."""
        return self.game_window if self.game_mode else self.window

    def is_exit(self, text: str) -> bool:
        """"basta", "a posto così, grazie": frase corta che e solo un saluto d'uscita."""
        words = normalize(text).split()
        norm = " ".join(w for w in words if w not in ("jarvis", "allora", "ok", "okay", "va", "bene")) or " ".join(words)
        for phrase in self.exit_phrases:
            if norm == phrase:
                return True
            # "basta così grazie", "grazie è tutto per ora": la frase d'uscita piu al massimo 2 parole
            if norm.startswith(phrase + " ") or norm.endswith(" " + phrase):
                if len(norm.split()) <= len(phrase.split()) + 2:
                    return True
        return False

    def is_noise(self, text: str, level: Optional[float] = None, wake_level: Optional[float] = None) -> bool:
        """True per rumori, frasi senza senso o voci di sottofondo da ignorare in silenzio."""
        norm = normalize(text)
        if not norm or len(norm.replace(" ", "")) < 2:
            return True
        words = norm.split()
        if all(w in FILLERS for w in words):
            return True
        if norm in NOISE_WORDS or (any(h in norm for h in HALLUCINATIONS) and len(words) <= 8):
            return True
        # Parole ripetute in loop ("la la la la", tipico di Whisper sulla musica)
        if len(words) >= 4 and len(set(words)) <= max(1, len(words) // 4):
            return True
        if not re.search(r"[a-z]{2}", norm):
            return True
        # Voce molto piu bassa di quando hai detto "Jarvis": e qualcuno in sottofondo (TV, call)
        if level is not None and wake_level and level < wake_level * self.min_level_ratio:
            return True
        return False


def is_unclear_ai_reply(intent) -> bool:
    """Il cervello AI ha risposto "Non ho capito": nella conversazione si resta zitti."""
    if intent is None or intent.name != "ai_plan":
        return False
    reply = normalize(intent.params.get("reply", ""))
    return not intent.params.get("commands") and (not reply or reply.startswith("non ho capito"))
