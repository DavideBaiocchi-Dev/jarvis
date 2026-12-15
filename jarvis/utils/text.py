"""Funzioni di supporto per ripulire e confrontare il testo trascritto."""

import re
import unicodedata
from difflib import SequenceMatcher

# Parole "di riempimento" che non cambiano il senso del comando e vengono tolte
# prima del confronto (articoli, preposizioni articolate, cortesie).
FILLER_WORDS = {
    "il", "lo", "la", "i", "gli", "le", "l", "un", "uno", "una", "un'",
    "del", "dello", "della", "dei", "degli", "delle",
    "per", "favore", "piacere", "cortesia", "grazie",
    "mi", "me", "ti", "puoi", "potresti", "riesci", "a", "ad", "ora", "adesso", "subito",
    "programma", "applicazione", "app", "gioco", "sito", "pagina", "web",
}


def strip_accents(text: str) -> str:
    """Toglie gli accenti: 'sì' -> 'si', 'attività' -> 'attivita'."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def normalize(text: str) -> str:
    """Minuscole, senza accenti, senza punteggiatura, spazi singoli.

    I punti tra lettere (es. 'youtube.com') vengono mantenuti, cosi un dominio
    detto a voce resta riconoscibile.
    """
    text = strip_accents(text.lower())
    text = text.replace("'", " ").replace("’", " ")
    # tiene lettere, numeri, spazi e i punti interni alle parole
    text = re.sub(r"[^\w\s.]", " ", text)
    text = re.sub(r"(?<!\w)\.|\.(?!\w)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def remove_fillers(text: str) -> str:
    """Toglie articoli e parole di cortesia da un testo gia normalizzato."""
    return " ".join(w for w in text.split() if w not in FILLER_WORDS)


def starts_with_phrase(text: str, phrase: str) -> bool:
    """Vero se 'text' inizia con 'phrase' come parole intere (non 'avvia' dentro 'riavvia')."""
    return text == phrase or text.startswith(phrase + " ")


def contains_phrase(text: str, phrase: str) -> bool:
    """Vero se 'phrase' compare in 'text' come sequenza di parole intere."""
    return f" {phrase} " in f" {text} "


def similarity(a: str, b: str) -> float:
    """Somiglianza 0-1 tra due stringhe, ignorando gli spazi.

    Ignorare gli spazi aiuta con Whisper, che a volte scrive 'you tube' o 'git hub'.
    """
    return SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()
