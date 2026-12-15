"""Navigazione web: esegue i passi dell'intent BROWSER_TASK nel Chrome di Jarvis.

Attiva solo con config.json -> modules.browser_control = true. Se e spenta, o se
Chrome non parte, i comandi della Fase 1 funzionano come prima ("apri YouTube"
apre il browser predefinito).

Passi possibili: vedi jarvis/browser/commands.py. Il passo speciale
{"op": "intent", "intent": Intent} esegue un comando normale dentro una catena
("apri Spotify e poi cerca lofi su YouTube").
"""

import logging
from typing import Any

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent

log = logging.getLogger(__name__)

_session: Any = None  # BrowserSession o ExtensionSession; una sola finestra di Chrome per tutto Jarvis


def enabled(config: dict) -> bool:
    return bool(config.get("modules", {}).get("browser_control"))


def get_session(config: dict):
    """browser.mode: "extension" (il tuo Chrome, consigliato) oppure "playwright" (Chrome con profilo di Jarvis)."""
    global _session
    if _session is None:
        if config.get("browser", {}).get("mode", "extension") == "playwright":
            from jarvis.browser.session import BrowserSession

            _session = BrowserSession(config)
        else:
            from jarvis.browser.extension_session import ExtensionSession

            _session = ExtensionSession(config)  # avvia subito il ponte: l'estensione si collega da sola
    return _session


def browser_task(intent: Intent, ctx: ActionContext) -> ActionResult:
    if not enabled(ctx.config):
        return ActionResult(False, "La navigazione nelle pagine è spenta. Attivala in config.json, alla voce browser_control.")

    from jarvis.actions import ACTIONS
    from jarvis.browser.session import BrowserError

    session = get_session(ctx.config)
    steps = intent.params.get("steps", [])
    messages: list[str] = []
    for i, step in enumerate(steps):
        try:
            if step["op"] == "intent":  # comando normale dentro la catena
                inner = step["intent"]
                result = ACTIONS[inner.name](inner, ctx)
                if not result.success:
                    return ActionResult(False, result.message)
                messages.append(result.message)
                continue
            log.info("Browser, passo %d/%d: %s", i + 1, len(steps), step)
            messages.append(session.run(step, ctx))
        except BrowserError as e:
            # Errore spiegato a voce: si dice cosa e andato storto e ci si ferma
            done = f" Ho fatto {i} passi su {len(steps)}." if i and len(steps) > 1 else ""
            return ActionResult(False, f"{e}{done}")
        except Exception as e:  # noqa: BLE001 - Playwright puo sollevare di tutto (timeout, pagina chiusa...)
            log.exception("Errore del browser al passo %s", step)
            name = type(e).__name__
            hint = "la pagina ci ha messo troppo" if "Timeout" in name else "qualcosa è andato storto"
            return ActionResult(False, f"Non sono riuscito a completare il comando: {hint}.")

    # In una catena si dice solo l'ultimo messaggio ("Apro: titolo del video"), non tutti
    return ActionResult(True, messages[-1] if messages else "Fatto.")
