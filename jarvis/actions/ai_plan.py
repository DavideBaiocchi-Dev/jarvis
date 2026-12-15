"""Esegue il piano dell'AI: ogni comando passa dalle regole e dalle azioni di sempre (con le loro conferme)."""

import logging

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent

log = logging.getLogger(__name__)
_rules_cache: dict[int, object] = {}


def _rules_for(ctx):
    interpreter = getattr(ctx, "interpreter", None)
    rules = getattr(interpreter, "rules", None)
    if rules is not None:
        return rules
    from jarvis.nlu.rules import RuleInterpreter

    key = id(ctx.config)
    if key not in _rules_cache:
        _rules_cache[key] = RuleInterpreter(ctx.config)
    return _rules_cache[key]


def ai_plan(intent: Intent, ctx: ActionContext) -> ActionResult:
    from jarvis.actions import ACTIONS

    commands = intent.params.get("commands", [])
    reply = intent.params.get("reply", "")
    if not commands:
        return ActionResult(True, reply or "Non saprei.")

    rules = _rules_for(ctx)
    last = None
    for i, command in enumerate(commands):
        step = rules.interpret(command)
        if step is None or step.name == "ai_plan":
            log.info("AI: comando non riconosciuto dalle regole: %r", command)
            if i == 0:
                return ActionResult(False, reply or "Ho capito cosa vuoi ma non so ancora farlo.")
            break
        log.info("AI passo %d/%d: %s -> %s", i + 1, len(commands), command, step.name)
        try:
            result = ACTIONS[step.name](step, ctx)
        except Exception:  # noqa: BLE001
            log.exception("Errore nel passo %r", command)
            return ActionResult(False, "Qualcosa è andato storto a metà.")
        last = result
        if not result.success or result.stop:
            return result
    # Si dice l'esito dell'ultimo passo; la frase dell'AI solo se aggiunge qualcosa
    message = last.message if last else ""
    if reply and (not message or message in ("Fatto.", "")):
        message = reply
    return ActionResult(True, message, follow_up=bool(last and last.follow_up))
