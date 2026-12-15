"""Comandi di navigazione: dalla frase ai "passi" che il browser esegue.

Ogni passo e un dizionario con "op" (operazione) e i suoi dati, per esempio:
    {"op": "search", "site": "youtube", "query": "lofi"}
    {"op": "open_result", "index": 1, "kind": "video"}
    {"op": "click", "text": "iscriviti"}

Una frase puo contenere piu passi separati da virgole, "poi", "e poi" o
"e" + verbo: "apri YouTube, cerca lofi e apri il primo video".
"""

import re
from typing import Optional

from jarvis.utils.text import normalize, similarity, starts_with_phrase

ORDINALS = {
    "primo": 1, "prima": 1, "1": 1, "uno": 1,
    "secondo": 2, "seconda": 2, "2": 2, "due": 2,
    "terzo": 3, "terza": 3, "3": 3, "tre": 3,
    "quarto": 4, "quarta": 4, "4": 4, "quattro": 4,
    "quinto": 5, "quinta": 5, "5": 5, "cinque": 5,
    "sesto": 6, "sesta": 6, "6": 6, "settimo": 7, "settima": 7, "7": 7,
    "ottavo": 8, "ottava": 8, "8": 8, "nono": 9, "nona": 9, "9": 9, "decimo": 10, "decima": 10, "10": 10,
    "ultimo": -1, "ultima": -1,
}
RESULT_WORDS = {"video", "risultato", "link", "canzone", "brano", "elemento", "articolo", "prodotto", "canale",
                "voce", "sito", "notizia", "risultati"}
ARTICLES = {"il", "lo", "la", "i", "gli", "le", "l", "un", "uno", "una", "questa", "questo", "quella", "quello"}

# Verbi che, dopo una "e", fanno iniziare un nuovo passo ("cerca tom e jerry" resta intero)
CHAIN_VERBS = {"apri", "cerca", "cerchia","clicca", "scrivi", "premi", "scorri", "torna", "chiudi", "leggi", "leggimi",
               "metti", "vai", "avvia", "lancia", "digita", "ricarica", "guarda", "fai", "trova", "cercami"}

HERE = "_here"  # "cerca qui ...": il sito della scheda aperta

# Parole simili a "invia" che pero vogliono dire altro: mai trattarle come invio
NOT_SEND = {"avvia", "riavvia", "avvio", "riavvio", "via", "vai", "invidia", "inizia", "invita", "indietro", "in giu"}

DEFAULT_VERBS = {
    # "cerchia", "cerchi": come Whisper sente spesso "cerca"
    "search": ["cerca su", "cercami", "cerca", "cerchia", "cerchi", "trova", "ricerca", "cercare"],
    "click": ["clicca su", "clicca", "cliccami", "premi su", "premi il pulsante", "schiaccia", "tocca", "seleziona"],
    "type": ["scrivi", "scrivimi", "digita", "inserisci"],
    "open_result": ["apri", "clicca su", "clicca", "guarda", "metti", "fai partire", "avvia", "vai su", "seleziona"],
    "enter": ["premi invio", "invio", "dai invio", "manda invio", "invia", "invialo", "mandalo", "manda",
              "invia messaggio", "manda messaggio", "in via", "in vio", "in via messaggio", "invii", "inviare",
              "invia pure", "manda pure", "spedisci", "simbio", "simbia", "imbio", "imbia", "in bio", "in via la",
              "e invia", "ok invia", "si invia"],
    "scroll_down": ["scorri giu", "scorri in basso", "vai giu", "scendi", "scorri", "piu giu"],
    "scroll_up": ["scorri su", "scorri in alto", "vai su", "sali", "torna su", "piu su"],
    "back": ["torna indietro", "indietro", "pagina precedente", "vai indietro"],
    "forward": ["vai avanti", "avanti", "pagina successiva"],
    "reload": ["ricarica", "ricarica pagina", "aggiorna pagina"],
    "new_tab": ["nuova scheda", "apri nuova scheda", "apri una nuova scheda"],
    "close_tab": ["chiudi scheda", "chiudi questa scheda", "chiudi pagina", "chiudi questa pagina"],
    "read_title": ["leggi titolo", "leggimi titolo", "che pagina e", "dove sono", "che sito e"],
    "read_page": ["leggi pagina", "leggimi pagina", "leggi", "leggimi", "cosa c e scritto", "cosa dice"],
    "media_pause": ["pausa", "metti pausa", "metti in pausa", "ferma video", "ferma", "stop video", "fermalo",
                    "blocca video", "blocca", "bloccalo", "stoppa", "stoppa video", "stop", "metti pausa video"],
    "media_play": ["riprendi", "riprendi video", "play", "fai ripartire", "riparti", "continua video",
                   "vai avanti col video", "sblocca video", "fai partire video", "rimetti video"],
}


def strip_articles(text: str) -> str:
    return " ".join(w for w in text.split() if w not in ARTICLES)


def split_segments(text: str) -> list[str]:
    """Divide una frase in passi. Lavora sul testo originale, prima di togliere la punteggiatura."""
    parts = re.split(r"\s*[,;]\s*|\s+e poi\s+|\s+poi\s+|\s+dopo di che\s+|\s+quindi\s+", text, flags=re.I)
    segments: list[str] = []
    for part in parts:
        # " e " divide solo se la parola dopo e un verbo di navigazione
        words = part.split()
        current: list[str] = []
        for i, word in enumerate(words):
            nxt = normalize(words[i + 1]) if i + 1 < len(words) else ""
            if normalize(word) == "e" and current and nxt in CHAIN_VERBS:
                segments.append(" ".join(current))
                current = []
                continue
            current.append(word)
        if current:
            segments.append(" ".join(current))
    segments = [s.strip() for s in segments if s.strip()]
    # Un verbo da solo e la virgola di Whisper dopo ("apri, proviamo i prodotti..."): si riunisce
    merged: list[str] = []
    for seg in segments:
        if merged and normalize(merged[-1]) in CHAIN_VERBS:
            merged[-1] = f"{merged[-1]} {seg}"
        else:
            merged.append(seg)
    return merged


class BrowserParser:
    def __init__(self, config: dict, site_index: dict[str, str]):
        user_verbs = config.get("browser", {}).get("verbs", {})
        self.verbs = {
            group: sorted({normalize(v) for v in user_verbs.get(group, defaults)}, key=len, reverse=True)
            for group, defaults in DEFAULT_VERBS.items()
        }
        self.site_index = site_index  # alias normalizzato -> chiave del sito

    def _match(self, group: str, text: str) -> Optional[str]:
        for verb in self.verbs[group]:
            if starts_with_phrase(text, verb):
                return text[len(verb):].strip()
        return None

    def _exact(self, group: str, text: str) -> bool:
        return text in self.verbs[group]

    def _site(self, text: str) -> Optional[str]:
        """Chiave del sito se il testo e il nome di un sito conosciuto."""
        if text in self.site_index:
            return self.site_index[text]
        best, score = None, 0.0
        for alias, key in self.site_index.items():
            s = similarity(alias, text)
            if s > score:
                best, score = key, s
        return best if score >= 0.85 else None

    # ------------------------------------------------------------------ #
    def parse(self, segment: str) -> Optional[dict]:
        """Passo di navigazione per un pezzo di frase, oppure None se non e un comando del browser."""
        norm = normalize(segment)
        text = strip_articles(norm)
        if not text:
            return None

        # "invia" storpiato da Whisper ("simbio", "imbio", "in bio"): parola singola molto simile
        if (len(text.split()) <= 2 and text not in NOT_SEND
                and max(similarity(text, w) for w in ("invia", "invio", "invialo")) >= 0.6):
            return {"op": "press", "key": "Enter"}

        # Frasi fisse (devono coincidere: "leggi" da solo, non "leggi la mail di Marco")
        for group, op in (("enter", {"op": "press", "key": "Enter"}),
                          ("scroll_down", {"op": "scroll", "dir": "down"}),
                          ("scroll_up", {"op": "scroll", "dir": "up"}),
                          ("back", {"op": "back"}), ("forward", {"op": "forward"}),
                          ("reload", {"op": "reload"}), ("new_tab", {"op": "new_tab"}),
                          ("close_tab", {"op": "close_tab"}),
                          ("read_title", {"op": "read", "what": "title"}),
                          ("read_page", {"op": "read", "what": "page"}),
                          ("media_pause", {"op": "media_toggle", "mode": "pause"}),
                          ("media_play", {"op": "media_toggle", "mode": "play"})):
            if self._exact(group, text):
                return dict(op)

        # "apri il primo video", "clicca sul terzo risultato", "metti l'ultima canzone"
        rest = self._match("open_result", text)
        if rest is not None:
            words = [w for w in rest.split() if w not in {"su", "sul", "sulla", "sullo", "numero"}]
            if words and words[0] in ORDINALS and all(w in RESULT_WORDS for w in words[1:]):
                kind = words[1] if len(words) > 1 else "risultato"
                return {"op": "open_result", "index": ORDINALS[words[0]], "kind": kind}
            if len(words) >= 2 and words[0] in RESULT_WORDS and words[-1] in ORDINALS:  # "video numero 2"
                return {"op": "open_result", "index": ORDINALS[words[-1]], "kind": words[0]}

        # "cerca su YouTube lofi", "cerca lofi su YouTube", "cerca lofi"
        rest = self._match("search", norm)
        if rest:
            return self._parse_search(rest)

        # "scrivi ciao a tutti" (testo libero: si usa la frase senza togliere gli articoli)
        rest = self._match("type", norm)
        if rest:
            return {"op": "type", "text": rest}

        # "clicca su Iscriviti"
        rest = self._match("click", norm)
        if rest:
            target = strip_articles(re.sub(r"^(sul|sulla|sullo|sui|sugli|sulle|su)\s+", "", rest))
            target = re.sub(r"^(pulsante|bottone|tasto|link|voce)\s+", "", target)
            if target:
                return {"op": "click", "text": target}
        return None

    def _parse_search(self, rest: str) -> dict:
        # "cerca qui lofi", "cerca lofi su questo sito": sul sito della scheda aperta.
        # Senza sito detto si cerca su Google (prima si usava il sito aperto, e "cerca Facebook"
        # mentre eri su YouTube cercava Facebook dentro YouTube).
        here = re.search(r"(^|\s)(qui|qua|su questo sito|in questo sito|su questa pagina|in questa pagina|"
                         r"nel sito|sul sito)(\s|$)", rest)
        if here:
            query = (rest[: here.start()] + " " + rest[here.end():]).strip()
            return {"op": "search", "site": HERE, "query": query}
        rest = re.sub(r"^(su|sul|in|nel)\s+", "", rest) if rest.split()[0] in {"su", "sul", "in", "nel"} else rest
        words = rest.split()
        # Sito all'inizio: "youtube lofi" (dopo "cerca su")
        for n in (3, 2, 1):
            if len(words) > n:
                site = self._site(" ".join(words[:n]))
                if site:
                    return {"op": "search", "site": site, "query": " ".join(words[n:])}
        # Sito alla fine: "lofi su youtube"
        m = re.match(r"^(.+?)\s+(?:su|sul|in|nel)\s+(.+)$", rest)
        if m:
            site = self._site(m.group(2))
            if site:
                return {"op": "search", "site": site, "query": m.group(1)}
        return {"op": "search", "site": None, "query": rest}
