"""Tipi comuni alle azioni."""

from dataclasses import dataclass
from typing import Callable, Optional, Protocol

from jarvis.nlu.base import Intent


@dataclass
class ActionResult:
    """Esito di un'azione: 'message' e quello che Jarvis dira a voce."""

    success: bool
    message: str
    stop: bool = False  # True = Jarvis deve terminare (comando "esci")
    follow_up: bool = False  # True = Jarvis ha fatto una domanda e ascolta la risposta senza "Jarvis"
    on_yes: Optional[Callable[[], str]] = None  # se alla domanda rispondi "si": cosa fare (restituisce cosa dire)


class ActionContext(Protocol):
    """Quello che un'azione puo usare dall'assistente."""

    config: dict

    def confirm(self, question: str) -> bool:
        """Fa una domanda a voce e restituisce True solo con un 'si' esplicito."""
        ...


# Firma di ogni azione: riceve l'intent e il contesto, restituisce l'esito
Action = Callable[[Intent, ActionContext], ActionResult]
