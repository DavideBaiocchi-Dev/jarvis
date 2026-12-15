"""Spegnimento e riavvio del PC, sempre con conferma vocale."""

import logging
import subprocess

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent

log = logging.getLogger(__name__)


def _power(ctx: ActionContext, flag: str, verb: str, noun: str) -> ActionResult:
    power_cfg = ctx.config.get("power", {})
    delay = int(power_cfg.get("delay_seconds", 5))

    # Conferma (confirmations.shutdown_restart): senza un "si" chiaro non si fa niente
    from jarvis import confirmations

    if not confirmations.ask(ctx, "shutdown_restart", f"Vuoi davvero {verb} il PC? Rispondi sì o no."):
        return ActionResult(True, f"Va bene, niente {noun}.")

    if power_cfg.get("dry_run"):
        return ActionResult(True, f"Modalità prova: avrei eseguito {noun} tra {delay} secondi.")

    try:
        subprocess.run(["shutdown", flag, "/t", str(delay)], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as e:
        log.warning("shutdown %s fallito: %s", flag, e)
        return ActionResult(False, f"Non sono riuscito a programmare {noun}.")
    return ActionResult(
        True, f"Ok, {noun} tra {delay} secondi. Di' Jarvis annulla spegnimento per fermarlo."
    )


def shutdown(intent: Intent, ctx: ActionContext) -> ActionResult:
    return _power(ctx, "/s", "spegnere", "lo spegnimento")


def restart(intent: Intent, ctx: ActionContext) -> ActionResult:
    return _power(ctx, "/r", "riavviare", "il riavvio")


def cancel(intent: Intent, ctx: ActionContext) -> ActionResult:
    result = subprocess.run(["shutdown", "/a"], capture_output=True)
    if result.returncode == 0:
        return ActionResult(True, "Fatto, ho annullato lo spegnimento.")
    return ActionResult(True, "Non c'era nessuno spegnimento in programma.")
