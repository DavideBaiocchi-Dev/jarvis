"""Interprete a regole: niente AI, solo parole chiave definite in config.json.

Come funziona, in breve:
1. la frase viene normalizzata (minuscole, niente accenti/punteggiatura) e
   ripulita da articoli e parole di cortesia ("per favore apri il Discord" -> "apri discord");
2. si cerca il verbo all'inizio della frase (apri / avvia / parti / spegni ...),
   provando prima i verbi piu lunghi ("fai partire" prima di "parti");
3. quello che resta e il "bersaglio", che viene confrontato con gli alias di
   programmi e siti: prima corrispondenza esatta, poi approssimata (Whisper
   sbaglia spesso di una lettera).
"""

import re
from typing import Optional

from jarvis.browser.commands import BrowserParser, split_segments
from jarvis.nlu import base, discord_rules
from jarvis.nlu.base import Intent, Interpreter
from jarvis.utils.text import (
    contains_phrase,
    normalize,
    remove_fillers,
    similarity,
    starts_with_phrase,
)

# Dominio detto a voce o trascritto, es. "youtube.com" o "repubblica.it"
DOMAIN_RE = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")

# Parole che suggeriscono se l'utente intende un sito o un programma
SITE_HINTS = ("sito", "pagina", "web", "online")
PROGRAM_HINTS = ("programma", "applicazione", "app", "gioco")


def _clean(phrase: str) -> str:
    """Prepara verbi e alias del config allo stesso modo del testo detto."""
    return remove_fillers(normalize(phrase))


class RuleInterpreter(Interpreter):
    def __init__(self, config: dict):
        verbs = config.get("verbs", {})
        # Ogni lista di verbi e ordinata dal piu lungo al piu corto
        self.verbs = {
            name: sorted({_clean(v) for v in phrases if _clean(v)}, key=len, reverse=True)
            for name, phrases in verbs.items()
        }
        self.power_objects = {_clean(o) for o in config.get("power_objects", [])}
        self.threshold = float(config.get("matching", {}).get("fuzzy_threshold", 0.78))
        self.search_start_menu = bool(config.get("matching", {}).get("search_start_menu", True))

        # Indice alias -> chiave, separato per programmi e siti
        self.programs = self._build_index(config.get("programs", {}))
        self.websites = self._build_index(config.get("websites", {}))
        # Chiacchiere: (pattern normalizzato, indice dell'argomento), i pattern piu lunghi prima
        self.chat_patterns = sorted(
            (
                (normalize(p), i)
                for i, topic in enumerate(config.get("chat", {}).get("topics", []))
                for p in topic.get("patterns", [])
            ),
            key=lambda item: len(item[0]),
            reverse=True,
        )
        self._config = config
        from jarvis.skills import volume

        volume.set_config(config)  # "abbassa Discord": le app si riconoscono dal config in uso
        # Navigazione web (Fase 2): solo se attiva in config.json
        self.browser_enabled = bool(config.get("modules", {}).get("browser_control"))
        self.browser_parser = BrowserParser(config, self.websites) if self.browser_enabled else None
        self.discord_enabled = bool(config.get("discord", {}).get("enabled", True))

    @staticmethod
    def _build_index(entries: dict) -> dict[str, str]:
        index: dict[str, str] = {}
        for key, entry in entries.items():
            if key.startswith("_"):
                continue
            for alias in [key, *entry.get("aliases", [])]:
                cleaned = _clean(alias)
                if cleaned:
                    index.setdefault(cleaned, key)
        return index

    # ------------------------------------------------------------------ #
    def interpret(self, text: str) -> Optional[Intent]:
        # Discord per primo, sulla frase intera: "scrivi a Marco, arrivo" non va spezzata alla virgola
        intent = discord_rules.parse(text) if self.discord_enabled else None
        if intent is not None and intent.params.get("op") == "send":
            # "scrivi su Claude: ..." e un'app del PC (o un sito), non una chat di Discord
            program = self._program_named(intent.params.get("name", ""))
            site = None if program else (self._site_named(intent.params.get("name", "")) if self.browser_enabled else None)
            if program and program != "discord":
                intent = Intent(base.TYPE_IN_APP, target=program, raw=text,
                                params={"text": intent.params.get("text", "")})
            elif site:
                intent = Intent(base.BROWSER_TASK, raw=text, params={"steps": [
                    {"op": "focus_site", "site": site},
                    {"op": "type", "text": intent.params.get("text", ""), "ask": True},
                ]})
        if intent is None:
            # Abilita (volume, timer, meteo, calcoli, traduzioni...): frasi specifiche, vanno prima
            from jarvis import skills

            intent = skills.match(text)
        if intent is None:
            intent = self._interpret_browser(text) if self.browser_enabled else self._interpret(text)
        if intent is not None:
            intent.source = "rules"
        return intent

    # ------------------------------------------------------------------ #
    def _interpret_browser(self, text: str) -> Optional[Intent]:
        """Con la navigazione attiva: una frase puo essere una catena di passi.

        "apri YouTube, cerca lofi e apri il primo video" -> BROWSER_TASK con 3 passi.
        Un comando normale da solo ("apri Discord", "che ore sono") resta com'e.
        """
        if self.browser_parser is None:
            return None
        segments = split_segments(text)
        steps: list[dict] = []
        for segment in segments:
            step = self.browser_parser.parse(segment)
            if step is not None:
                steps.append(step)
                continue
            intent = self._interpret(segment)
            if intent is None:
                return None  # un pezzo non capito: meglio non eseguire la catena a meta
            step = self._intent_to_step(intent)
            if len(segments) == 1 and step["op"] == "intent":
                return intent
            steps.append(step)
        if not steps:
            return None
        return Intent(base.BROWSER_TASK, params={"steps": steps}, raw=text)

    def _intent_to_step(self, intent: Intent) -> dict:
        """Siti e schede passano dal Chrome di Jarvis; il resto si esegue come comando normale."""
        if intent.name == base.OPEN_WEBSITE:
            url = self._config["websites"][intent.target]["url"] if intent.target else intent.params["url"]
            return {"op": "goto", "url": url, "say": intent.params.get("say", url)}
        if intent.name == base.CLOSE_PROGRAM and intent.params.get("website"):
            return {"op": "close_tab", "site": intent.params["website"]}
        return {"op": "intent", "intent": intent}

    def _interpret(self, text: str) -> Optional[Intent]:
        normalized = normalize(text)
        words = set(normalized.split())
        wants_site = any(h in words for h in SITE_HINTS)
        wants_program = any(h in words for h in PROGRAM_HINTS)

        cleaned = remove_fillers(normalized)

        # Chiacchiere ("ciao", "come stai", "grazie"), solo se la frase non e un comando
        if not self._starts_with_command(cleaned):
            topic = self._match_chat(normalized)
            if topic is not None:
                return Intent(base.CHAT, params={"topic": topic}, raw=text)

        if not cleaned:
            return None

        # Uscita da Jarvis: va controllata prima di "spegni" ("spegni jarvis").
        # Solo il verbo da solo: "termina" esce, "termina Discord" chiude Discord.
        if self._match_verb("exit", cleaned) == "":
            return Intent(base.EXIT, raw=text)

        # Annullare uno spegnimento gia programmato
        if any(contains_phrase(cleaned, p) for p in self.verbs.get("cancel_power", [])):
            return Intent(base.CANCEL_POWER, raw=text)

        # Spegnimento / riavvio: verbo + (niente oppure "pc", "computer", ...)
        for power_intent in (base.RESTART, base.SHUTDOWN):
            rest = self._match_verb(power_intent, cleaned)
            if rest is not None and (rest == "" or rest in self.power_objects):
                return Intent(power_intent, raw=text)

        # Chiusura: "chiudi Discord", e anche "spegni Spotify" (spegni + un programma)
        rest = self._match_verb("close", cleaned)
        if rest:
            return self._resolve_close(rest, text, known_only=False)
        rest = self._match_verb(base.SHUTDOWN, cleaned)
        if rest:  # "spegni X": vale solo se X e un programma conosciuto ("spegni la luce" no)
            closing = self._resolve_close(rest, text, known_only=True)
            if closing is not None:
                return closing

        # Apertura di programmi o siti
        rest = self._match_verb("open", cleaned)
        if rest is not None:
            return self._resolve_open(rest, text, wants_site, wants_program, allow_search=True)

        # Nessun verbo: "Jarvis, YouTube" apre solo se la frase e esattamente un nome.
        # Se c'e un nome con altre parole ("che YouTube", cioe un "chiudi" sentito male)
        # meglio chiedere che indovinare: aprire al posto di chiudere e l'errore peggiore.
        exact = self._resolve_open(cleaned, text, wants_site, wants_program, allow_search=False, exact_only=True)
        if exact is not None:
            return exact
        name = self._find_known_name(cleaned)
        if name is not None:
            return Intent(base.CLARIFY, params={"say": name}, raw=text)
        return None

    # ------------------------------------------------------------------ #
    def _starts_with_command(self, cleaned: str) -> bool:
        return any(
            self._match_verb(g, cleaned) is not None for g in ("exit", "open", "close", "shutdown", "restart")
        )

    def _program_named(self, name: str) -> Optional[str]:
        """Chiave del programma (che si sa chiudere/trovare, cioe con "process") se il nome e il suo."""
        key = _clean(name)
        prog, score = (self.programs[key], 1.0) if key in self.programs else self._best_match(key, self.programs)
        if prog and score >= 0.85 and self._config["programs"].get(prog, {}).get("process"):
            return prog
        return None

    def _site_named(self, name: str) -> Optional[str]:
        """Chiave del sito se il nome e quello di un sito conosciuto ('cloud' -> claude)."""
        key = _clean(name)
        if key in self.websites:
            return self.websites[key]
        site, score = self._best_match(key, self.websites)
        return site if score >= 0.85 else None

    def _find_known_name(self, text: str) -> Optional[str]:
        """Nome di un programma o sito contenuto nella frase (come parole intere), per chiedere chiarimenti."""
        for index, section in ((self.programs, "programs"), (self.websites, "websites")):
            for alias in sorted(index, key=len, reverse=True):
                if len(alias) >= 3 and contains_phrase(text, alias):
                    key = index[alias]
                    return self._config[section][key].get("say", key)
        return None

    def _resolve_close(self, target: str, raw: str, known_only: bool) -> Optional[Intent]:
        """'chiudi discord' -> programma da chiudere; 'chiudi youtube' -> sito (scheda del browser)."""
        prog_key, prog_score = self._best_match(target, self.programs)
        site_key, site_score = self._best_match(target, self.websites)
        if prog_key and prog_score >= self.threshold and prog_score >= site_score:
            say = self._config["programs"][prog_key].get("say", prog_key)
            return Intent(base.CLOSE_PROGRAM, target=prog_key, params={"say": say}, raw=raw)
        if site_key and site_score >= self.threshold:
            say = self._config["websites"][site_key].get("say", site_key)
            return Intent(base.CLOSE_PROGRAM, params={"say": say, "website": site_key}, raw=raw)
        if known_only:
            return None
        return Intent(base.CLOSE_PROGRAM, params={"say": target}, raw=raw)

    def _match_chat(self, normalized: str) -> Optional[int]:
        """Argomento di chiacchiera della frase: uguale a un pattern, o frase breve che lo contiene."""
        short = len(normalized.split()) <= 6
        for pattern, topic in self.chat_patterns:  # dal pattern piu lungo: "non bene" prima di "bene"
            if normalized == pattern or (short and contains_phrase(normalized, pattern)):
                return topic
        # Trascrizione un po' storta ("che ora e solo"): somiglianza con le frasi di almeno 2 parole
        best_topic, best_score = None, 0.0
        for pattern, topic in self.chat_patterns:
            if " " in pattern:
                score = similarity(pattern, normalized)
                if score > best_score:
                    best_topic, best_score = topic, score
        return best_topic if best_score >= 0.8 else None

    def _match_verb(self, group: str, text: str) -> Optional[str]:
        """Se il testo inizia con un verbo del gruppo, restituisce il resto (anche "")."""
        for verb in self.verbs.get(group, []):
            if starts_with_phrase(text, verb):
                return text[len(verb):].strip()
        return None

    def _resolve_open(
        self,
        target: str,
        raw: str,
        wants_site: bool,
        wants_program: bool,
        allow_search: bool,
        exact_only: bool = False,
    ) -> Optional[Intent]:
        if not target:
            return None

        # "youtube punto com" -> "youtube.com"
        domain = target.replace(" punto ", ".").replace(" ", "") if " punto " in target else target
        if DOMAIN_RE.match(domain):
            url = domain if domain.startswith("http") else f"https://{domain}"
            return Intent(base.OPEN_WEBSITE, params={"url": url, "say": domain}, raw=raw)

        prog_key, prog_score = self._best_match(target, self.programs)
        site_key, site_score = self._best_match(target, self.websites)

        # Ordine di preferenza: se l'utente ha detto "sito", prima i siti
        options = [
            (base.OPEN_PROGRAM, prog_key, prog_score, "programs"),
            (base.OPEN_WEBSITE, site_key, site_score, "websites"),
        ]
        if wants_site and not wants_program:
            options.reverse()

        # Corrispondenza esatta nella categoria preferita, poi la migliore in assoluto
        for name, key, score, section in options:
            if key is not None and score == 1.0:
                return self._intent_for(name, key, section, raw)
        if exact_only:
            return None
        name, key, score, section = max(options, key=lambda o: o[2])
        if key and score >= self.threshold:
            return self._intent_for(name, key, section, raw)

        # Non e nel config: il modulo programmi provera a cercarlo nel menu Start
        if allow_search and self.search_start_menu:
            return Intent(base.OPEN_PROGRAM, params={"query": target, "say": target}, raw=raw)
        return None

    @staticmethod
    def _best_match(target: str, index: dict[str, str]) -> tuple[Optional[str], float]:
        best_key, best_score = None, 0.0
        for alias, key in index.items():
            score = 1.0 if alias == target else similarity(alias, target)
            if score > best_score:
                best_key, best_score = key, score
        return best_key, best_score

    def _intent_for(self, name: str, key: str, section: str, raw: str) -> Intent:
        entry = self._config.get(section, {}).get(key, {})
        return Intent(name, target=key, params={"say": entry.get("say", key)}, raw=raw)
