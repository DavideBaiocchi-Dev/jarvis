"""Controllo di Chrome con Playwright.

Jarvis usa il Chrome installato (channel="chrome") con un PROFILO SUO in
data/chrome-profile: Chrome non permette di comandare il profilo principale
dell'utente. La prima volta fai il login sui siti che ti servono in quella
finestra e restano salvati.

Regole:
- gli elementi si trovano leggendo la pagina (ruoli, testi, etichette),
  non con coordinate fisse;
- acquisti, pagamenti e invii chiedono conferma a voce;
- davanti a un captcha o a un blocco antibot Jarvis non fa niente da solo:
  avvisa e aspetta che lo risolva tu;
- niente scrittura nei campi password.

Playwright "sync" va usato sempre dallo stesso thread: tutte le chiamate
arrivano dal thread dell'assistente.
"""

import logging
import re
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus, urljoin, urlparse

from jarvis.config import PROJECT_DIR
from jarvis.utils.text import normalize, similarity

log = logging.getLogger(__name__)

NAV_TIMEOUT_MS = 20_000
FIND_TIMEOUT_MS = 2_500

# Parole che indicano un'azione delicata: prima di cliccarle Jarvis chiede conferma
SENSITIVE_RE = re.compile(
    r"\b(acquista|compra|paga|pagamento|paga ora|ordina|ordine|checkout|conferma ordine|procedi all.acquisto|"
    r"acquisto|abbonati|abbonamento|dona|donazione|invia|buy|pay|purchase|place order|order now|submit|"
    r"subscribe now|donate|send)\b",
    re.I,
)
# Segni di captcha o blocco antibot
CAPTCHA_FRAMES = ("recaptcha", "hcaptcha", "challenges.cloudflare.com", "arkoselabs", "funcaptcha")
CAPTCHA_TEXT_RE = re.compile(
    r"non sono un robot|i'?m not a robot|verifica di essere (un )?uman|verify you are human|"
    r"traffico insolito|unusual traffic|are you a robot|controllo di sicurezza|checking your browser",
    re.I,
)
CONSENT_HOSTS = ("consent.youtube.com", "consent.google.com", "consent.google.it")
# Solo pulsanti con questo testo esatto: "Rifiuta tutto" si, un generico "Rifiuta" in una chat no
CONSENT_REJECT_RE = re.compile(
    r"^\s*(rifiuta tutto|rifiuta tutti|rifiuta i cookie|rifiuta cookie non necessari|reject all|"
    r"reject all cookies|solo necessari|solo cookie necessari|only necessary|necessary only|decline all)\s*$",
    re.I,
)

# Risultati per i siti piu comuni (gli altri usano la ricerca generica dei link)
DEFAULT_RESULT_SELECTORS = {
    "youtube.com": "ytd-video-renderer a#video-title, ytd-rich-item-renderer a#video-title-link, "
                   "ytd-compact-video-renderer a#thumbnail",
    "google.": "#search a:has(h3)",
    "amazon.": "div[data-component-type='s-search-result'] h2 a, div[data-component-type='s-search-result'] a:has(h2)",
    "wikipedia.org": ".mw-search-result-heading a",
    "github.com": "[data-testid='results-list'] a.prc-Link-Link-85e08, .search-title a",
    "twitch.tv": "a[data-a-target='search-result-live-channel'], a[href^='/videos/'], a.tw-link",
}


class BrowserError(Exception):
    """Errore con un messaggio da dire a voce (es. 'Non trovo il pulsante Iscriviti')."""


class BrowserSession:
    def __init__(self, config: dict):
        self.config = config
        cfg = config.get("browser", {})
        profile = Path(cfg.get("profile_dir", "data/chrome-profile"))
        self.profile_dir = profile if profile.is_absolute() else PROJECT_DIR / profile
        self.captcha_wait = float(cfg.get("captcha_wait_seconds", 180))
        self.headless = bool(cfg.get("headless", False))  # solo per i test
        # Oggetti di Playwright (pacchetto facoltativo): Any per non doverlo importare
        self._pw: Any = None
        self.context: Any = None
        self.page: Any = None

    # ------------------------------------------------------------------ #
    # Avvio e schede
    # ------------------------------------------------------------------ #
    def _alive(self) -> bool:
        if self.context is None:
            return False
        try:
            self.context.pages  # noqa: B018 - solleva un errore se il browser e stato chiuso
            return True
        except Exception as e:  # noqa: BLE001
            log.debug("Browser non piu raggiungibile: %s", e)
            return False

    def ensure(self):
        """Apre Chrome col profilo di Jarvis se non e gia aperto (o se l'hai chiuso)."""
        if self._alive() and self.context.pages:
            if self.page is None or self.page.is_closed():
                self.page = self.context.pages[-1]
            return
        self.close()
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise BrowserError(
                "Per la modalità playwright serve un pacchetto in più: "
                "pip install -r requirements-playwright.txt. Oppure usa l'estensione di Chrome."
            ) from e

        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()
        try:
            self.context = self._pw.chromium.launch_persistent_context(
                user_data_dir=str(self.profile_dir),
                channel="chrome",  # il Chrome installato, non un browser scaricato a parte
                headless=self.headless,
                no_viewport=True,
                args=["--start-maximized"],
            )
        except Exception as e:
            self.close()
            raise BrowserError(
                "Non riesco ad aprire Chrome. Controlla che sia installato e che non ci sia un'altra finestra "
                "di Jarvis aperta."
            ) from e
        self.context.set_default_timeout(FIND_TIMEOUT_MS)
        self.context.set_default_navigation_timeout(NAV_TIMEOUT_MS)
        self.context.on("page", self._on_new_page)
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()
        log.info("Chrome di Jarvis aperto (profilo %s)", self.profile_dir)

    def _on_new_page(self, page) -> None:
        # Un link che apre una nuova scheda: diventa la scheda attiva
        self.page = page

    def close(self) -> None:
        for closer in (lambda: self.context and self.context.close(), lambda: self._pw and self._pw.stop()):
            try:
                closer()
            except Exception as e:  # noqa: BLE001
                log.debug("Chiusura del browser: %s", e)
        self.context = self.page = self._pw = None

    def _current(self):
        self.ensure()
        if self.page.is_closed():
            self.page = self.context.pages[-1] if self.context.pages else self.context.new_page()
        return self.page

    def _is_blank(self, page) -> bool:
        return page.url in ("about:blank", "chrome://newtab/", "chrome://new-tab-page/", "")

    # ------------------------------------------------------------------ #
    # Esecuzione dei passi
    # ------------------------------------------------------------------ #
    def run(self, step: dict, ctx) -> str:
        """Esegue un passo e restituisce cosa dire. Solleva BrowserError se non si puo."""
        op = step["op"]
        handler = getattr(self, f"_op_{op}", None)
        if handler is None:
            raise BrowserError("Questo comando del browser non lo so ancora fare.")
        message = handler(step, ctx)
        if op in ("goto", "search", "open_result", "click", "press", "back", "forward", "reload"):
            self._after_navigation(ctx)
        return message

    def _goto(self, url: str, new_tab: bool) -> None:
        page = self._current()
        if new_tab and not self._is_blank(page):
            page = self.context.new_page()
            self.page = page
        page.goto(url, wait_until="domcontentloaded")
        page.bring_to_front()

    def _op_goto(self, step, ctx) -> str:
        self._goto(step["url"], new_tab=True)
        return "Aperto."

    def _site_entry(self, key: Optional[str]) -> tuple[Optional[str], dict]:
        websites = self.config.get("websites", {})
        if key and key in websites:
            return key, websites[key]
        # "cerca qui ...": il sito della scheda attuale, se sa cercare; altrimenti Google
        if key == "_here" and self.page is not None and not self.page.is_closed():
            host = urlparse(self.page.url).netloc
            for k, entry in websites.items():
                if entry.get("search_url") and urlparse(entry.get("url", "")).netloc.replace("www.", "") in host:
                    return k, entry
        return "google", websites.get("google", {"search_url": "https://www.google.com/search?q={q}", "say": "Google"})

    def _op_search(self, step, ctx) -> str:
        key, entry = self._site_entry(step.get("site"))
        query = step.get("query", "").strip()
        if not query:
            raise BrowserError("Cosa devo cercare?")
        template = entry.get("search_url")
        say = entry.get("say", key)
        if not template:
            raise BrowserError(f"Non so cercare su {say}. Aggiungi search_url in config.json.")
        page = self._current()
        same_site = urlparse(entry.get("url", "")).netloc.replace("www.", "") in urlparse(page.url).netloc
        self._goto(template.replace("{q}", quote_plus(query)), new_tab=not same_site)
        return "Ecco."

    # --- risultati -------------------------------------------------------- #
    def _result_candidates(self, page):
        host = urlparse(page.url).netloc
        selector = None
        for entry in self.config.get("websites", {}).values():
            if entry.get("result_selector") and urlparse(entry.get("url", "")).netloc.replace("www.", "") in host:
                selector = entry["result_selector"]
        if selector is None:
            selector = next((s for k, s in DEFAULT_RESULT_SELECTORS.items() if k in host), None)
        if selector:
            try:
                page.locator(selector).first.wait_for(state="visible", timeout=6000)
            except Exception as e:  # noqa: BLE001
                log.debug("Risultati non visibili in tempo: %s", e)
            items = [el for el in page.locator(selector).all()[:40] if el.is_visible()]
            if items:
                return items
        # Ricerca generica: link visibili con un testo vero, nella parte principale della pagina
        links = page.locator("main a[href], [role=main] a[href], #content a[href], article a[href]").all()[:120]
        if not links:
            links = page.locator("a[href]").all()[:200]
        return [el for el in links if el.is_visible() and len((el.inner_text() or "").strip()) >= 12][:40]

    def _op_open_result(self, step, ctx) -> str:
        page = self._current()
        items = self._result_candidates(page)
        index = step.get("index", 1)
        if not items:
            raise BrowserError("Non trovo risultati in questa pagina.")
        if index == -1:
            index = len(items)
        if index > len(items):
            raise BrowserError(f"Vedo solo {len(items)} risultati.")
        el = items[index - 1]
        # Niente conferma qui: un risultato e un contenuto da aprire, non un pulsante "Acquista"
        href = el.get_attribute("href")
        old_url, old_title = page.url, page.title()
        el.scroll_into_view_if_needed()
        try:
            el.click()
            # Siti come YouTube cambiano pagina senza ricaricarla: si aspetta che cambi l'indirizzo
            page.wait_for_function("u => location.href !== u", arg=old_url, timeout=8000)
        except Exception as e:  # noqa: BLE001 - Playwright: timeout, elemento coperto, pagina cambiata...
            if not href:
                raise BrowserError("Ho trovato il risultato ma il clic non ha funzionato.") from e
            # Il clic non ha portato da nessuna parte (sovrapposizioni, anteprime): si apre il link
            page.goto(urljoin(old_url, href), wait_until="domcontentloaded")
        _settle(page)
        # La nuova pagina "a pezzi": si aspetta anche il titolo nuovo, cosi i passi dopo lavorano su di lei
        try:
            page.wait_for_function("t => document.title !== t", arg=old_title, timeout=4000)
        except Exception as e:  # noqa: BLE001
            log.debug("Titolo della pagina non cambiato in tempo: %s", e)
        return "L'ho aperto."

    # --- clic e scrittura ------------------------------------------------- #
    def _find_clickable(self, page, text: str):
        pattern = re.compile(re.escape(text), re.I)
        finders = [
            lambda: page.get_by_role("button", name=pattern),
            lambda: page.get_by_role("link", name=pattern),
            lambda: page.get_by_role("tab", name=pattern),
            lambda: page.get_by_role("menuitem", name=pattern),
            lambda: page.get_by_role("checkbox", name=pattern),
            lambda: page.get_by_label(pattern),
            lambda: page.get_by_text(pattern),
        ]
        for find in finders:
            try:
                loc = find()
                for el in loc.all()[:10]:
                    if el.is_visible():
                        return el
            except Exception as e:  # noqa: BLE001
                log.debug("Selettore non utilizzabile: %s", e)
                continue
        # Nessuna corrispondenza esatta: il testo piu simile tra pulsanti e link visibili
        best, best_score = None, 0.0
        wanted = normalize(text)
        for el in page.locator("button, a, [role=button], [role=link], [role=tab], input[type=submit]").all()[:300]:
            try:
                if not el.is_visible():
                    continue
                label = normalize(el.inner_text() or el.get_attribute("aria-label") or el.get_attribute("value") or "")
            except Exception as e:  # noqa: BLE001
                log.debug("Elemento non leggibile: %s", e)
                continue
            if label and len(label) < 80:
                score = similarity(label, wanted)
                if score > best_score:
                    best, best_score = el, score
        return best if best_score >= 0.75 else None

    def _op_click(self, step, ctx) -> str:
        page = self._current()
        text = step["text"]
        el = self._find_clickable(page, text)
        if el is None:
            raise BrowserError(f"Non trovo {text} nella pagina.")
        label = _short(el.inner_text() or el.get_attribute("aria-label") or text)
        self._confirm_if_sensitive(f"{text} {label}", ctx)
        el.scroll_into_view_if_needed()
        el.click()
        _settle(page)
        return "Fatto."

    def _find_input(self, page):
        focused = page.evaluate(
            "() => { const e = document.activeElement; if (!e) return null;"
            " const t = (e.type || '').toLowerCase();"
            " if (e.isContentEditable || e.tagName === 'TEXTAREA' || (e.tagName === 'INPUT' &&"
            " !['button','submit','checkbox','radio','hidden','file'].includes(t))) return t || 'text';"
            " return null; }"
        )
        if focused == "password":
            raise BrowserError("Le password non le scrivo io: inseriscila tu.")
        if focused:
            return None  # c'e gia un campo attivo: si scrive li
        for selector in ("input[type=search]", "[role=searchbox]", "[role=combobox] input", "input[name=q]",
                         "input[name=search_query]", "textarea", "[contenteditable=true]",
                         "input[type=text]", "input:not([type])"):
            for el in page.locator(selector).all()[:5]:
                if el.is_visible() and el.is_editable():
                    return el
        raise BrowserError("Non trovo un campo dove scrivere.")

    def _op_type(self, step, ctx) -> str:
        page = self._current()
        el = self._find_input(page)
        text = step["text"]
        if el is None:
            page.keyboard.type(text, delay=15)
        else:
            if (el.get_attribute("type") or "").lower() == "password":
                raise BrowserError("Le password non le scrivo io: inseriscila tu.")
            el.click()
            el.fill(text)
        return "Scritto."

    def _op_press(self, step, ctx) -> str:
        page = self._current()
        # Invio dentro un modulo di pagamento o di acquisto: conferma prima
        url_and_title = f"{page.url} {page.title()}"
        if re.search(r"checkout|pagamento|payment|carrello|cart|ordine|order|billing", url_and_title, re.I):
            self._confirm_if_sensitive("acquisto", ctx)
        page.keyboard.press(step.get("key", "Enter"))
        _settle(page)
        return "Fatto."

    # --- movimento e schede ----------------------------------------------- #
    def _op_scroll(self, step, ctx) -> str:
        page = self._current()
        page.mouse.wheel(0, 800 if step.get("dir") == "down" else -800)
        return "Fatto."

    def _op_back(self, step, ctx) -> str:
        self._current().go_back(wait_until="domcontentloaded")
        return "Torno indietro."

    def _op_forward(self, step, ctx) -> str:
        self._current().go_forward(wait_until="domcontentloaded")
        return "Vado avanti."

    def _op_reload(self, step, ctx) -> str:
        self._current().reload(wait_until="domcontentloaded")
        return "Ricaricata."

    def _op_new_tab(self, step, ctx) -> str:
        self.ensure()
        self.page = self.context.new_page()
        self.page.bring_to_front()
        return "Nuova scheda aperta."

    def _op_close_tab(self, step, ctx) -> str:
        site = step.get("site")
        if not self._alive():
            raise BrowserError("Il browser di Jarvis non è aperto.")
        if site:
            entry = self.config.get("websites", {}).get(site, {})
            domain = urlparse(entry.get("url", "")).netloc.replace("www.", "") or site
            pages = [p for p in self.context.pages if domain in urlparse(p.url).netloc]
            if not pages:
                raise BrowserError(f"Non vedo schede di {entry.get('say', site)} aperte.")
            for p in pages:
                p.close()
            say = entry.get("say", site)
            message = f"Fatto, ho chiuso {say}." if len(pages) == 1 else f"Fatto, ho chiuso {len(pages)} schede di {say}."
        else:
            self._current().close()
            message = "Scheda chiusa."
        # Chiusa l'ultima scheda il browser resta senza pagine: la prossima volta si riapre
        if self._alive() and self.context.pages:
            self.page = self.context.pages[-1]
            self.page.bring_to_front()
        else:
            self.close()
        return message

    # --- lettura e video -------------------------------------------------- #
    def _op_read(self, step, ctx) -> str:
        page = self._current()
        if step.get("what") == "title":
            return f"Sei su: {page.title() or urlparse(page.url).netloc}."
        # Prima i paragrafi veri del contenuto, cosi non legge menu e pulsanti
        text = page.evaluate(
            "() => { const m = document.querySelector('main, [role=main], article, #content') || document.body;"
            " const ps = [...m.querySelectorAll('p')].map(p => p.innerText.replace(/\\s+/g, ' ').trim())"
            "   .filter(t => t.length > 60);"
            " const t = ps.length ? ps.slice(0, 3).join(' ') : (m.innerText || '');"
            " return t.replace(/\\s+/g, ' ').replace(/\\[\\d+\\]/g, '').trim().slice(0, 600); }"
        )
        if not text:
            raise BrowserError("Non trovo testo da leggere in questa pagina.")
        # Le prime due frasi: leggere una pagina intera a voce non serve a nessuno
        sentences = re.split(r"(?<=[.!?])\s+", text)
        return " ".join(sentences[:2])[:350]

    def _op_media_toggle(self, step, ctx) -> str:
        page = self._current()
        try:  # il lettore puo comparire un attimo dopo l'apertura del video
            page.wait_for_function(
                "() => [...document.querySelectorAll('video')].some(v => v.offsetWidth > 0)", timeout=4000
            )
        except Exception as e:  # noqa: BLE001
            log.debug("Nessun video visibile: %s", e)
        state = page.evaluate(
            "mode => { const v = [...document.querySelectorAll('video')].find(v => v.offsetWidth > 0);"
            " if (!v) return null; const play = mode === 'play' || (mode === 'toggle' && v.paused);"
            " if (play) { v.play(); return 'play'; } v.pause(); return 'pause'; }",
            step.get("mode", "toggle"),
        )
        if state is None:
            raise BrowserError("Non vedo nessun video in questa pagina.")
        return "Riprendo." if state == "play" else "In pausa."

    # ------------------------------------------------------------------ #
    # Sicurezza: conferme, consenso cookie, captcha
    # ------------------------------------------------------------------ #
    def _confirm_if_sensitive(self, label: str, ctx) -> None:
        if SENSITIVE_RE.search(label or ""):
            from jarvis import confirmations

            if not confirmations.ask(ctx, "browser_purchase",
                                     f"Attenzione, sembra un acquisto o un invio: {_short(label)}. Procedo? Rispondi sì o no."):
                raise BrowserError("Va bene, mi fermo qui.")

    def _after_navigation(self, ctx) -> None:
        page = self._current()
        _settle(page)
        self._handle_consent(page)
        if self._blocked(page):
            ctx.say("C'è un captcha o un controllo antibot. Risolvilo tu, io aspetto.")
            end = time.monotonic() + self.captcha_wait
            while time.monotonic() < end:
                time.sleep(2)
                try:
                    if not self._blocked(self._current()):
                        ctx.say("Grazie, continuo.")
                        return
                except Exception as e:  # noqa: BLE001
                    log.debug("Controllo antibot ancora in corso: %s", e)
                    continue
            raise BrowserError("Il controllo è ancora lì, mi fermo.")

    def _handle_consent(self, page) -> None:
        """Avvisi dei cookie (pagina o finestra dentro la pagina): sceglie 'Rifiuta tutto',
        la scelta piu riservata. Se non c'e un pulsante chiaro, lascia decidere a te."""
        on_consent_page = any(h in urlparse(page.url).netloc for h in CONSENT_HOSTS)
        try:
            # Per nome accessibile e per testo visibile (YouTube ha un aria-label lungo e il testo "Rifiuta tutto")
            buttons = page.get_by_role("button", name=CONSENT_REJECT_RE).all()[:5]
            buttons += page.locator("button, [role=button], tp-yt-paper-button").filter(
                has_text=CONSENT_REJECT_RE).all()[:5]
        except Exception as e:  # noqa: BLE001
            log.debug("Ricerca del pulsante dei cookie: %s", e)
            return
        for button in buttons:
            try:
                if button.is_visible():
                    button.click(timeout=3000)
                    _settle(page)
                    log.info("Avviso cookie: rifiutati i cookie non necessari")
                    return
            except Exception as e:  # noqa: BLE001
                log.debug("Clic sul pulsante dei cookie: %s", e)
                continue
        if on_consent_page:
            log.info("Pagina dei cookie senza pulsante 'Rifiuta tutto': la lascio all'utente")

    def _blocked(self, page) -> bool:
        try:
            for frame in page.frames:
                if any(c in (frame.url or "") for c in CAPTCHA_FRAMES):
                    # reCAPTCHA "invisibile" di molti siti e normale: conta solo se si vede
                    el = frame.frame_element()
                    if el.is_visible() and (el.bounding_box() or {}).get("height", 0) > 30:
                        return True
            if "/sorry/" in page.url:  # pagina di blocco di Google
                return True
            head = page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 3000)")
            return bool(CAPTCHA_TEXT_RE.search(head or ""))
        except Exception as e:  # noqa: BLE001
            log.debug("Controllo antibot non riuscito: %s", e)
            return False


def _settle(page) -> None:
    """Aspetta che la pagina abbia finito di caricare (senza bloccarsi sui siti che non finiscono mai)."""
    try:
        page.wait_for_load_state("domcontentloaded", timeout=NAV_TIMEOUT_MS)
        page.wait_for_load_state("networkidle", timeout=2500)
    except Exception as e:  # noqa: BLE001
        log.debug("Attesa del caricamento: %s", e)


def _short(text: str, n: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"
