"""Test dei comandi Discord (solo interpretazione: Discord non viene toccato)."""

import unittest

from jarvis.browser.commands import split_segments
from jarvis.config import load_config
from jarvis.nlu import discord_rules
from jarvis.nlu.rules import RuleInterpreter

CONFIG = load_config(personal=False)


def p(phrase):
    intent = discord_rules.parse(phrase)
    return intent.params if intent else None


class DiscordTests(unittest.TestCase):
    def test_muto(self):
        for phrase in ("muta il microfono", "smuta il microfono", "mutami", "spegni il mio microfono su Discord",
                       "riattiva il microfono"):
            self.assertEqual(p(phrase), {"op": "toggle_mute"}, phrase)

    def test_assordati(self):
        for phrase in ("assordati", "silenzia discord", "togli l'audio di Discord", "riattiva l'audio"):
            self.assertEqual(p(phrase), {"op": "toggle_deafen"}, phrase)

    def test_vai(self):
        self.assertEqual(p("entra nel vocale Squad"), {"op": "goto", "kind": "voice", "name": "squad"})
        self.assertEqual(p("vai nel canale generale"), {"op": "goto", "kind": "channel", "name": "generale"})
        self.assertEqual(p("apri la chat con Marco"), {"op": "goto", "kind": "user", "name": "marco"})
        self.assertEqual(p("vai su memes su Discord"), {"op": "goto", "kind": "any", "name": "memes"})

    def test_scrivi(self):
        self.assertEqual(p("Scrivi a Marco: arrivo tra 10 minuti."),
                         {"op": "send", "kind": "user", "name": "Marco", "text": "Arrivo tra 10 minuti"})
        self.assertEqual(p("scrivi a Marco, arrivo"), {"op": "send", "kind": "user", "name": "Marco", "text": "Arrivo"})
        self.assertEqual(p("di a Luca che sto arrivando"),
                         {"op": "send", "kind": "user", "name": "Luca", "text": "Sto arrivando"})
        self.assertEqual(p("scrivi su generale ciao a tutti"),
                         {"op": "send", "kind": "channel", "name": "generale", "text": "Ciao a tutti"})

    def test_scrivi_senza_testo(self):
        self.assertEqual(p("mando un messaggio a PVRQ."), {"op": "send", "kind": "user", "name": "PVRQ", "text": ""})
        self.assertEqual(p("manda un messaggio a Pvvrq su Discord"), {"op": "send", "kind": "user", "name": "Pvvrq", "text": ""})
        self.assertEqual(p("manda un messaggio a Pvvrq con scritto ciao come va"),
                         {"op": "send", "kind": "user", "name": "Pvvrq", "text": "Ciao come va"})
        self.assertEqual(p("scrivi a Pvvrq su Discord: ciao"), {"op": "send", "kind": "user", "name": "Pvvrq", "text": "Ciao"})

    def test_non_discord(self):
        for phrase in ("scrivi ciao a tutti", "apri YouTube", "spegni il pc", "vai su YouTube", "chiudi Discord"):
            self.assertIsNone(p(phrase), phrase)

    def test_dentro_interprete(self):
        nlu = RuleInterpreter(CONFIG)
        self.assertEqual(nlu.interpret("Scrivi a Marco, arrivo tra poco").name, discord_rules.DISCORD)
        self.assertEqual(nlu.interpret("muta il microfono").name, discord_rules.DISCORD)
        self.assertNotEqual(nlu.interpret("spegni il pc").name, discord_rules.DISCORD)

    def test_scrivi_su_app(self):
        nlu = RuleInterpreter(CONFIG)
        intent = nlu.interpret("scrivi su Claude: ciao come va")
        self.assertEqual((intent.name, intent.target, intent.params["text"]), ("type_in_app", "claude app", "Ciao come va"))
        intent = nlu.interpret("Jarvis scrivi su Cloud")  # come lo sente Whisper
        self.assertEqual(nlu.interpret("scrivi su Cloud").name, "type_in_app")
        self.assertEqual(nlu.interpret("scrivi a Pvvrq: ciao").name, discord_rules.DISCORD)
        self.assertEqual(nlu.interpret("apri Claude").target, "claude app")

    def test_verbo_con_virgola(self):
        self.assertEqual(split_segments("apri, proviamo tutti i prodotti natalizi"),
                         ["apri proviamo tutti i prodotti natalizi"])


if __name__ == "__main__":
    unittest.main()
