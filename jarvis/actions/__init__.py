"""Registro delle azioni: collega ogni nome di intent alla funzione che lo esegue.

Per aggiungere un'azione nuova: scrivi la funzione in un modulo di questa
cartella e registrala qui con il nome del suo intent.
"""

from jarvis.actions import browser, chat, discord, input_control, power, programs, websites
from jarvis.nlu import discord_rules
from jarvis.actions.base import Action, ActionContext, ActionResult
from jarvis.nlu import base as intents


def _exit(intent, ctx) -> ActionResult:
    return ActionResult(True, "A presto.", stop=True)


def _run_ai_plan(intent, ctx) -> ActionResult:
    from jarvis.actions.ai_plan import ai_plan

    return ai_plan(intent, ctx)


def _run_skill(intent, ctx) -> ActionResult:
    from jarvis import skills  # import ritardato: le abilita importano a loro volta le azioni

    return skills.run(intent, ctx)


def _clarify(intent, ctx) -> ActionResult:
    say = intent.params.get("say", "")
    return ActionResult(False, f"Non ho capito cosa fare con {say}: vuoi aprirlo o chiuderlo? Ripeti il comando.")


ACTIONS: dict[str, Action] = {
    intents.OPEN_PROGRAM: programs.open_program,
    intents.OPEN_WEBSITE: websites.open_website,
    intents.CLOSE_PROGRAM: programs.close_program,
    intents.TYPE_IN_APP: programs.type_in_app,
    intents.SHUTDOWN: power.shutdown,
    intents.RESTART: power.restart,
    intents.CANCEL_POWER: power.cancel,
    intents.EXIT: _exit,
    intents.CHAT: chat.chat,
    intents.CLARIFY: _clarify,
    discord_rules.DISCORD: discord.discord,
    "ai_plan": lambda intent, ctx: _run_ai_plan(intent, ctx),
    "skill": lambda intent, ctx: _run_skill(intent, ctx),
    intents.BROWSER_TASK: browser.browser_task,
    intents.INPUT_TASK: input_control.input_task,
}

__all__ = ["ACTIONS", "Action", "ActionContext", "ActionResult"]
