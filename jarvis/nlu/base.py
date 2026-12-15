"""Tipi comuni a tutti gli interpreti di comandi.

Un interprete riceve il testo detto dall'utente (gia senza la parola "Jarvis")
e restituisce un Intent: cosa fare e su cosa. In questo modo l'interprete a
regole di oggi e un interprete AI di domani sono intercambiabili.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Optional


# Nomi degli intent riconosciuti. Le azioni sono registrate con questi nomi.
OPEN_PROGRAM = "open_program"
OPEN_WEBSITE = "open_website"
CLOSE_PROGRAM = "close_program"
TYPE_IN_APP = "type_in_app"  # "scrivi su Claude: ...": porta l'app davanti e ci scrive
SHUTDOWN = "shutdown"
RESTART = "restart"
CANCEL_POWER = "cancel_power"
EXIT = "exit"
CHAT = "chat"  # chiacchiere: saluti, "come stai", ora e data
CLARIFY = "clarify"  # c'e un nome conosciuto ma manca il verbo: Jarvis chiede cosa fare
# Riservati alle fasi successive (vedi jarvis/actions/browser.py e input_control.py)
BROWSER_TASK = "browser_task"
INPUT_TASK = "input_task"


@dataclass
class Intent:
    """Il comando capito.

    name:    tipo di azione (una delle costanti qui sopra)
    target:  chiave della voce nel config (es. "discord") o valore libero (es. un URL)
    params:  dati aggiuntivi per l'azione
    raw:     testo originale, utile per i log e per un eventuale interprete AI
    source:  quale interprete l'ha prodotto
    """

    name: str
    target: Optional[str] = None
    params: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    source: str = ""  # chi l'ha capito: "rules", "ai", ... (finisce nel registro)


class Interpreter(ABC):
    """Interfaccia per chi trasforma una frase in un Intent."""

    @abstractmethod
    def interpret(self, text: str) -> Optional[Intent]:
        """Restituisce l'Intent oppure None se la frase non e stata capita."""
