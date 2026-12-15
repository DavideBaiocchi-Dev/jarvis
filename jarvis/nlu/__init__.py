"""Interpretazione dei comandi: sceglie l'interprete in base a config.json."""

import logging
from typing import Optional

from jarvis.nlu import base
from jarvis.nlu.base import Intent, Interpreter
from jarvis.nlu.rules import RuleInterpreter

log = logging.getLogger(__name__)


class ChainInterpreter(Interpreter):
    """Prova gli interpreti in ordine e restituisce il primo risultato utile."""

    def __init__(self, interpreters: list[Interpreter]):
        self.interpreters = interpreters

    def interpret(self, text: str) -> Optional[Intent]:
        for interpreter in self.interpreters:
            try:
                intent = interpreter.interpret(text)
            except NotImplementedError:
                # Interprete predisposto ma non ancora implementato: si passa oltre
                continue
            if intent is not None:
                return intent
        return None


class RulesThenAI(Interpreter):
    """Prima le regole (istantanee); l'AI solo quando le regole non capiscono o tirano a indovinare."""

    def __init__(self, rules: RuleInterpreter, ai):
        self.rules = rules
        self.ai = ai

    @staticmethod
    def _weak(intent: Optional[Intent]) -> bool:
        if intent is None or intent.name == base.CLARIFY:
            return True
        # "apri <qualcosa che non e un programma ne un sito noto>": meglio chiedere all'AI
        return intent.name == base.OPEN_PROGRAM and not intent.target

    def interpret(self, text: str) -> Optional[Intent]:
        intent = self.rules.interpret(text)
        if not self._weak(intent):
            return intent
        planned = self.ai.interpret(text)
        return planned or intent


def build_interpreter(config: dict) -> Interpreter:
    """Crea l'interprete richiesto da interpreter.mode (rules | rules_then_ai | ai)."""
    mode = config.get("interpreter", {}).get("mode", "rules")
    if mode == "rules":
        return RuleInterpreter(config)

    # Import ritardato: il modulo AI non serve finche non viene attivato
    from jarvis.nlu.ai import AIInterpreter

    if mode == "ai":
        return AIInterpreter(config)
    if mode == "rules_then_ai":
        return RulesThenAI(RuleInterpreter(config), AIInterpreter(config))
    raise ValueError(f"interpreter.mode non valido: {mode!r}")


__all__ = ["Intent", "Interpreter", "build_interpreter"]
