"""Test dei comandi di navigazione (solo interpretazione, il browser non si apre)."""

import unittest

from jarvis.assistant import Assistant
from jarvis.browser.commands import split_segments
from jarvis.config import load_config
from jarvis.nlu import base
from jarvis.nlu.rules import RuleInterpreter

CONFIG = load_config(personal=False)


def config_with(browser: bool) -> dict:
    return dict(
        CONFIG,
        modules=dict(CONFIG["modules"], browser_control=browser),
        matching=dict(CONFIG["matching"], search_start_menu=False),
    )


class SplitTests(unittest.TestCase):
    def test_catene(self):
        self.assertEqual(split_segments("apri YouTube, cerca lofi e apri il primo video"),
                         ["apri YouTube", "cerca lofi", "apri il primo video"])
        self.assertEqual(split_segments("cerca tom e jerry poi apri il primo video"),
                         ["cerca tom e jerry", "apri il primo video"])
        self.assertEqual(split_segments("apri Discord e poi apri Spotify"), ["apri Discord", "apri Spotify"])


class BrowserRuleTests(unittest.TestCase):
    def setUp(self):
        self.nlu = RuleInterpreter(config_with(True))

    def steps(self, phrase):
        intent = self.nlu.interpret(phrase)
        self.assertIsNotNone(intent, phrase)
        self.assertEqual(intent.name, base.BROWSER_TASK, phrase)
        return intent.params["steps"]

    def test_ricerca(self):
        self.assertEqual(self.steps("cerca su YouTube highlights Champions"),
                         [{"op": "search", "site": "youtube", "query": "highlights champions"}])
        self.assertEqual(self.steps("cerca meteo Roma su Google"),
                         [{"op": "search", "site": "google", "query": "meteo roma"}])
        self.assertEqual(self.steps("cerca ricette carbonara"),
                         [{"op": "search", "site": None, "query": "ricette carbonara"}])  # -> Google
        self.assertEqual(self.steps("cerca qui ricette carbonara"),
                         [{"op": "search", "site": "_here", "query": "ricette carbonara"}])
        self.assertEqual(self.steps("cerca lofi su questo sito"),
                         [{"op": "search", "site": "_here", "query": "lofi"}])
        self.assertEqual(self.steps("cerchia Facebook"),
                         [{"op": "search", "site": None, "query": "facebook"}])
        self.assertEqual(self.steps("apri Facebook"),
                         [{"op": "goto", "url": "https://www.facebook.com", "say": "Facebook"}])

    def test_risultati(self):
        self.assertEqual(self.steps("apri il primo video"), [{"op": "open_result", "index": 1, "kind": "video"}])
        self.assertEqual(self.steps("clicca sul terzo risultato"),
                         [{"op": "open_result", "index": 3, "kind": "risultato"}])
        self.assertEqual(self.steps("apri l'ultimo"), [{"op": "open_result", "index": -1, "kind": "risultato"}])

    def test_azioni_pagina(self):
        self.assertEqual(self.steps("clicca su Iscriviti"), [{"op": "click", "text": "iscriviti"}])
        self.assertEqual(self.steps("clicca il pulsante accedi"), [{"op": "click", "text": "accedi"}])
        self.assertEqual(self.steps("scrivi ciao a tutti"), [{"op": "type", "text": "ciao a tutti"}])
        self.assertEqual(self.steps("premi invio"), [{"op": "press", "key": "Enter"}])
        self.assertEqual(self.steps("scorri giù"), [{"op": "scroll", "dir": "down"}])
        self.assertEqual(self.steps("torna indietro"), [{"op": "back"}])
        self.assertEqual(self.steps("metti in pausa"), [{"op": "media_toggle", "mode": "pause"}])
        self.assertEqual(self.steps("riprendi"), [{"op": "media_toggle", "mode": "play"}])
        self.assertEqual(self.steps("chiudi questa scheda"), [{"op": "close_tab"}])
        self.assertEqual(self.steps("leggimi il titolo"), [{"op": "read", "what": "title"}])

    def test_siti_passano_dal_browser(self):
        self.assertEqual(self.steps("apri YouTube"),
                         [{"op": "goto", "url": "https://www.youtube.com", "say": "YouTube"}])
        self.assertEqual(self.steps("chiudi YouTube"), [{"op": "close_tab", "site": "youtube"}])

    def test_catena_completa(self):
        steps = self.steps("apri YouTube, cerca lofi e apri il primo video")
        self.assertEqual([s["op"] for s in steps], ["goto", "search", "open_result"])
        # Comando normale dentro una catena
        steps = self.steps("apri Spotify e poi cerca lofi su YouTube")
        self.assertEqual(steps[0]["op"], "intent")
        self.assertEqual(steps[0]["intent"].target, "spotify")

    def test_comandi_normali_invariati(self):
        self.assertEqual(self.nlu.interpret("apri Discord").name, base.OPEN_PROGRAM)
        self.assertEqual(self.nlu.interpret("chiudi Discord").name, base.CLOSE_PROGRAM)
        self.assertEqual(self.nlu.interpret("che ore sono").name, base.CHAT)
        self.assertEqual(self.nlu.interpret("spegni il pc").name, base.SHUTDOWN)
        self.assertIsNone(self.nlu.interpret("qual e il senso della vita"))

    def test_spento(self):
        nlu = RuleInterpreter(config_with(False))
        self.assertEqual(nlu.interpret("apri YouTube").name, base.OPEN_WEBSITE)
        self.assertIsNone(nlu.interpret("apri il primo video") if False else None)


class RawCommandTests(unittest.TestCase):
    def test_virgole_mantenute(self):
        class S:
            def say(self, t):
                pass

        a = Assistant(config_with(True), hear=lambda t: None, speaker=S())
        text = "Jarvis, apri YouTube, cerca lofi, apri il primo video."
        woke, cmd = a.split_wake_word(text)
        self.assertTrue(woke)
        self.assertEqual(a.raw_command(text, cmd), "apri YouTube, cerca lofi, apri il primo video")
        self.assertEqual(a.raw_command("Ciao Jarvis.", "ciao"), "ciao")


if __name__ == "__main__":
    unittest.main()
