"""PREDISPOSTO — controllo di mouse e tastiera per le app senza altri comandi.

Non attivo nel prototipo (config.json -> modules.input_control = false).

Idea per una fase successiva: usare pyautogui/pywinauto per premere tasti,
scrivere testo o cliccare elementi di una finestra (preferendo, dove si puo,
l'albero di accessibilita di Windows rispetto alle coordinate a schermo).
Le azioni delicate chiederanno conferma vocale come lo spegnimento.

L'intent INPUT_TASK avra in params i passi, es.
[{"op": "hotkey", "keys": ["ctrl", "t"]}, {"op": "type", "text": "..."}].
"""

from jarvis.actions.base import ActionContext, ActionResult
from jarvis.nlu.base import Intent


def input_task(intent: Intent, ctx: ActionContext) -> ActionResult:
    if not ctx.config.get("modules", {}).get("input_control"):
        return ActionResult(False, "Il controllo di mouse e tastiera non è ancora attivo.")
    return ActionResult(False, "Il controllo di mouse e tastiera arriverà in una prossima fase.")
