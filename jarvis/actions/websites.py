"""Apertura dei siti nel browser predefinito dell'utente (il suo Chrome, col suo profilo)."""

import logging
import os

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent

log = logging.getLogger(__name__)


def open_website(intent: Intent, ctx: ActionContext) -> ActionResult:
    if intent.target:
        url = ctx.config["websites"][intent.target]["url"]
    else:
        url = intent.params["url"]
    say = intent.params.get("say", url)

    try:
        # Equivale a 'start "" <url>' da terminale: Windows apre il link col browser
        # predefinito, senza i problemi di cmd con i caratteri come & negli URL.
        os.startfile(url)
        return ActionResult(True, "Aperto.")
    except OSError as e:
        log.warning("Apertura di %s fallita: %s", url, e)
        return ActionResult(False, f"Non sono riuscito ad aprire {say}.")
