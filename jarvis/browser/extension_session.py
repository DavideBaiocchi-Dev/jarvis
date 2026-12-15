"""Navigazione nel TUO Chrome, tramite l'estensione Jarvis (chrome-extension/).

Stessi passi e stesse regole della versione Playwright (session.py), ma le azioni
avvengono nelle tue schede, col tuo profilo: login, password e cronologia sono
quelli di sempre.

Se l'estensione non e collegata, aprire siti e cercare funziona lo stesso (si apre
il link nel browser predefinito); le azioni dentro la pagina invece servono l'estensione.
"""

import logging
import os
import time
from typing import Optional
from urllib.parse import quote_plus, urlparse

from jarvis import confirmations
from jarvis.browser.bridge import BridgeError, ExtensionBridge
from jarvis.browser.commands import HERE
from jarvis.browser.session import DEFAULT_RESULT_SELECTORS, SENSITIVE_RE, BrowserError, _short

log = logging.getLogger(__name__)

NOT_CONNECTED = (
    "Non sento l'estensione di Jarvis in Chrome. Controlla che Chrome sia aperto e che l'estensione sia attiva."
)


def _foreground_is_chrome() -> bool:
    """La finestra che hai davanti e Chrome? (se no, "scrivi" e "invio" vanno a quella finestra)."""
    try:
        import ctypes

        import psutil

        from jarvis.input import keyboard as kb

        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(kb.foreground(), ctypes.byref(pid))
        return psutil.Process(pid.value).name().lower() == "chrome.exe"
    except Exception:  # noqa: BLE001 - nel dubbio si usa Chrome come prima
        return True


def _domain(url: str) -> str:
    return urlparse(url).netloc.replace("www.", "")


class ExtensionSession:
    def __init__(self, config: dict):
        self.config = config
        cfg = config.get("browser", {})
        self.captcha_wait = float(cfg.get("captcha_wait_seconds", 180))
        self.bridge = ExtensionBridge(int(cfg.get("bridge_port", 47115)), cfg.get("extension_ids") or None)
        self.bridge.start()

    # ------------------------------------------------------------------ #
    def _req(self, op: str, timeout: float = 20.0, **data):
        try:
            return self.bridge.request(op, timeout=timeout, **data)
        except BridgeError as e:
            reason = str(e)
            if reason == "not_connected":
                raise BrowserError(NOT_CONNECTED) from None
            if reason == "timeout":
                raise BrowserError("Chrome non ha risposto in tempo.") from None
            if reason == "restricted_page":
                raise BrowserError("Su questa pagina di Chrome non posso fare niente. Apri un sito e riprova.") from None
            if "Cannot access" in reason or "Frame with ID" in reason or "No tab with id" in reason:
                raise BrowserError("La pagina non è ancora pronta, riprova tra un attimo.") from None
            log.warning("Estensione: %s", reason)
            raise BrowserError("Chrome ha dato un errore con questo comando.") from None

    def run(self, step: dict, ctx) -> str:
        op = step["op"]
        handler = getattr(self, f"_op_{op}", None)
        if handler is None:
            raise BrowserError("Questo comando del browser non lo so ancora fare.")
        message = handler(step, ctx)
        if op in ("goto", "search", "open_result", "click", "press", "back", "forward", "reload") and self.bridge.connected:
            self._after_navigation(ctx)
        return message

    # ------------------------------------------------------------------ #
    def _navigate(self, url: str, new_tab: bool) -> None:
        if not self.bridge.connected:
            # Senza estensione: il link si apre comunque nel browser predefinito (il tuo Chrome)
            os.startfile(url)
            return
        self._req("navigate", timeout=30, url=url, new_tab=new_tab)

    def _op_goto(self, step, ctx) -> str:
        self._navigate(step["url"], new_tab=True)
        return "Aperto."

    def _site_entry(self, key: Optional[str], current_url: str) -> tuple[str, dict]:
        """Sito detto -> quello; "qui" -> il sito della scheda aperta (se sa cercare); altrimenti Google."""
        websites = self.config.get("websites", {})
        if key and key in websites:
            return key, websites[key]
        if key == HERE:
            host = urlparse(current_url).netloc
            for k, entry in websites.items():
                if entry.get("search_url") and _domain(entry.get("url", "")) and _domain(entry["url"]) in host:
                    return k, entry
        return "google", websites.get("google", {"search_url": "https://www.google.com/search?q={q}", "say": "Google"})

    def _op_search(self, step, ctx) -> str:
        query = step.get("query", "").strip()
        if not query:
            raise BrowserError("Cosa devo cercare?")
        current = self._req("state")["url"] if self.bridge.connected else ""
        key, entry = self._site_entry(step.get("site"), current)
        say = entry.get("say", key)
        template = entry.get("search_url")
        if not template:
            raise BrowserError(f"Non so cercare su {say}. Aggiungi search_url in config.json.")
        same_site = bool(current) and _domain(entry.get("url", "")) in urlparse(current).netloc
        self._navigate(template.replace("{q}", quote_plus(query)), new_tab=not same_site)
        return "Ecco."

    def _need_extension(self) -> None:
        if not self.bridge.connected:
            raise BrowserError(NOT_CONNECTED)

    def _selectors_for(self, url: str) -> list[str]:
        host = urlparse(url).netloc
        selectors = []
        for entry in self.config.get("websites", {}).values():
            if entry.get("result_selector") and _domain(entry.get("url", "")) in host:
                selectors.append(entry["result_selector"])
        selectors += [s for k, s in DEFAULT_RESULT_SELECTORS.items() if k in host]
        return selectors

    def _op_open_result(self, step, ctx) -> str:
        self._need_extension()
        state = self._req("state")
        selectors = self._selectors_for(state["url"])
        found = None
        for _ in range(6):  # i risultati possono arrivare un attimo dopo il caricamento
            found = self._req("find_results", selectors=selectors, index=step.get("index", 1))
            if found and found.get("title") is not None:
                break
            time.sleep(0.7)
        if not found or not found.get("count"):
            raise BrowserError("Non trovo risultati in questa pagina.")
        if found.get("title") is None:
            raise BrowserError(f"Vedo solo {found['count']} risultati.")
        self._req("click_marked")
        changed = self._req("wait_change", timeout=15, old_url=state["url"], old_title=state["title"], timeout_ms=8000)
        if not changed.get("changed") and found.get("href"):
            self._navigate(found["href"], new_tab=False)  # il clic non ha portato da nessuna parte
        return "L'ho aperto."

    def _op_click(self, step, ctx) -> str:
        self._need_extension()
        text = step["text"]
        found = self._req("find_clickable", text=text)
        if not found:
            raise BrowserError(f"Non trovo {text} nella pagina.")
        label = _short(found.get("label") or text)
        if SENSITIVE_RE.search(f"{text} {label}"):
            if not confirmations.ask(ctx, "browser_purchase",
                                     f"Attenzione, sembra un acquisto o un invio: {label}. Procedo? Rispondi sì o no."):
                raise BrowserError("Va bene, mi fermo qui.")
        state = self._req("state")
        self._req("click_marked")
        self._req("wait_change", timeout=8, old_url=state["url"], old_title=state["title"], timeout_ms=2500)
        return "Fatto."

    def _op_focus_site(self, step, ctx) -> str:
        """Porta davanti la scheda del sito (o la apre): serve a "scrivi su ChatGPT: ...". """
        entry = self.config.get("websites", {}).get(step.get("site"), {})
        if not entry:
            raise BrowserError("Non conosco quel sito.")
        if not self.bridge.connected:
            self._navigate(entry["url"], new_tab=True)
            raise BrowserError(NOT_CONNECTED)
        try:
            self._req("focus_site", timeout=15, domain=_domain(entry["url"]), url=entry["url"])
        except BrowserError:
            self._navigate(entry["url"], new_tab=True)  # estensione vecchia (senza focus_site): si apre e basta
        time.sleep(0.5)
        return "Fatto."

    def _op_open_link(self, step, ctx) -> str:
        """Apre il link della pagina che corrisponde al titolo detto ("apri la mia prima volta in Giappone")."""
        self._need_extension()
        state = self._req("state")
        try:
            found = self._req("find_link", text=step["text"])
        except BrowserError:
            found = None
        if not found:
            raise BrowserError(f"Non trovo {step['text']} nella pagina.")
        self._req("click_marked")
        changed = self._req("wait_change", timeout=15, old_url=state["url"], old_title=state["title"], timeout_ms=8000)
        if not changed.get("changed") and found.get("href"):
            self._navigate(found["href"], new_tab=False)
        return "L'ho aperto."

    def _op_type(self, step, ctx) -> str:
        if not step.get("text") and step.get("ask"):
            from jarvis.actions.discord import _ask_text

            step = dict(step, text=_ask_text(ctx, "Cosa scrivo?"))
            if not step["text"]:
                return "Va bene."
        # "scrivi ciao" mentre sei su Discord (o un'altra app): si scrive li, non nella pagina di Chrome
        if not _foreground_is_chrome():
            from jarvis.input import keyboard as kb

            kb.type_in_foreground(step["text"])
            return "Scritto."
        self._need_extension()
        result = self._req("type_text", text=step["text"])
        if not result or not result.get("ok"):
            if result and result.get("reason") == "password":
                raise BrowserError("Le password non le scrivo io: inseriscila tu.")
            raise BrowserError("Non trovo un campo dove scrivere.")
        return "Scritto."

    def _op_press(self, step, ctx) -> str:
        if not _foreground_is_chrome():
            # "invia" / "premi invio" nella finestra che stai usando (es. il messaggio scritto su Discord)
            from jarvis.input import keyboard as kb

            kb.press("enter")
            return "Inviato."
        self._need_extension()
        state = self._req("state")
        text = f"{state['url']} {state['title']}"
        if SENSITIVE_RE.search(text) or any(w in text.lower() for w in ("checkout", "pagamento", "payment", "carrello", "cart")):
            if not confirmations.ask(ctx, "browser_purchase",
                                     "Sei in una pagina di acquisto o pagamento. Premo invio? Rispondi sì o no."):
                raise BrowserError("Va bene, mi fermo qui.")
        result = self._req("press_enter")
        if result and result.get("reason") == "password_form":
            raise BrowserError("È un modulo con password: invialo tu.")
        changed = self._req("wait_change", timeout=8, old_url=state["url"], old_title=state["title"], timeout_ms=2500)
        if not changed.get("changed") and not (result or {}).get("submitted"):
            # Il sito ha intercettato il tasto senza cambiare pagina: si invia il modulo della ricerca
            if (self._req("submit_form") or {}).get("submitted"):
                self._req("wait_change", timeout=8, old_url=state["url"], old_title=state["title"], timeout_ms=3000)
        return "Fatto."

    def _op_scroll(self, step, ctx) -> str:
        self._need_extension()
        self._req("scroll", dy=800 if step.get("dir") == "down" else -800)
        return "Fatto."

    def _op_back(self, step, ctx) -> str:
        self._need_extension()
        self._req("back")
        return "Torno indietro."

    def _op_forward(self, step, ctx) -> str:
        self._need_extension()
        self._req("forward")
        return "Vado avanti."

    def _op_reload(self, step, ctx) -> str:
        self._need_extension()
        self._req("reload", timeout=30)
        return "Ricaricata."

    def _op_new_tab(self, step, ctx) -> str:
        self._need_extension()
        self._req("new_tab")
        return "Fatto."

    def _op_close_tab(self, step, ctx) -> str:
        self._need_extension()
        site = step.get("site")
        if site:
            entry = self.config.get("websites", {}).get(site, {})
            say = entry.get("say", site)
            closed = self._req("close_tab", domain=_domain(entry.get("url", "")) or site).get("closed", 0)
            if not closed:
                raise BrowserError(f"Non vedo schede di {say} aperte.")
            return "Chiuso."
        self._req("close_tab")
        return "Chiusa."

    def _op_read(self, step, ctx) -> str:
        self._need_extension()
        if step.get("what") == "title":
            state = self._req("state")
            return f"Sei su: {state['title'] or _domain(state['url'])}."
        import re

        text = self._req("read", what="page")
        if not text:
            raise BrowserError("Non trovo testo da leggere in questa pagina.")
        sentences = re.split(r"(?<=[.!?])\s+", text)
        return " ".join(sentences[:2])[:350]

    def _op_media_toggle(self, step, ctx) -> str:
        self._need_extension()
        state = None
        for _ in range(6):  # il lettore puo comparire un attimo dopo
            state = self._req("media_toggle", mode=step.get("mode", "toggle"))
            if state:
                break
            time.sleep(0.6)
        if not state:
            raise BrowserError("Non vedo nessun video in questa pagina.")
        return "Riprendo." if state == "play" else "In pausa."

    # ------------------------------------------------------------------ #
    def _blocked(self) -> bool:
        # Prima l'indirizzo (la pagina di blocco di Google si riconosce subito), poi il contenuto
        if "/sorry/" in self._req("state", timeout=8).get("url", ""):
            return True
        return bool(self._req("check_blocked", timeout=8))

    def _after_navigation(self, ctx) -> None:
        time.sleep(0.3)
        try:
            if "/sorry/" not in self._req("state", timeout=8).get("url", "") and self._req("reject_consent", timeout=8):
                log.info("Avviso cookie: rifiutati i cookie non necessari")
                time.sleep(0.8)
            blocked = self._blocked()
        except BrowserError:
            return  # pagina speciale o non pronta: niente controlli
        if not blocked:
            return
        ctx.say("C'è un captcha o un controllo antibot. Risolvilo tu, io aspetto.")
        end = time.monotonic() + self.captcha_wait
        while time.monotonic() < end:
            time.sleep(2)
            try:
                if not self._blocked():
                    ctx.say("Grazie, continuo.")
                    return
            except BrowserError:
                continue
        raise BrowserError("Il controllo è ancora lì, mi fermo.")
