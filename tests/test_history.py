"""Test del registro comandi e delle correzioni a voce (niente programmi aperti davvero)."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import assistant as assistant_module
from jarvis.actions import ActionResult
from jarvis.assistant import Assistant
from jarvis.config import load_config
from jarvis.memory.history import History, summarize

CONFIG = load_config(personal=False)


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def fake_action(intent, ctx):
    return ActionResult(True, f"ok {intent.target}")


# Tutte le azioni sostituite: i test non aprono niente sul PC
FAKE_ACTIONS = {name: fake_action for name in assistant_module.ACTIONS}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "history.jsonl"
        self.history = History({"path": str(self.path)}, mode="test")
        cfg = dict(CONFIG, matching=dict(CONFIG["matching"], search_start_menu=False),
                   modules=dict(CONFIG["modules"], browser_control=False),
                   interpreter=dict(CONFIG["interpreter"], mode="rules"))
        self.answers = []
        self.assistant = Assistant(
            cfg, hear=lambda t: self.answers.pop(0) if self.answers else None,
            speaker=FakeSpeaker(), history=self.history,
        )
        patcher = mock.patch.dict(assistant_module.ACTIONS, FAKE_ACTIONS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def events(self):
        return History({"path": str(self.path)}).load()

    def test_comandi_registrati(self):
        self.assistant.process("Jarvis, apri Discord.", "apri discord")
        self.assistant.process("Jarvis, qual e il senso della vita?", "qual e il senso della vita")
        events = self.events()
        self.assertEqual(len(events), 2)
        self.assertEqual(events[0]["intent"]["target"], "discord")
        self.assertEqual(events[0]["intent"]["source"], "rules")
        self.assertTrue(events[0]["success"])
        self.assertIsNone(events[1]["intent"])
        self.assertFalse(events[1]["success"])

    def test_correzione_con_nome(self):
        self.assistant.process("Jarvis apri disco", "apri note")
        result = self.assistant.process("Jarvis no intendevo spotify", "no intendevo spotify")
        self.assertEqual(result.message, "ok spotify")
        wrong, fixed, feedback = self.events()
        self.assertEqual(fixed["corrects"], wrong["id"])
        self.assertEqual(fixed["intent"]["target"], "spotify")
        self.assertEqual(feedback, {**feedback, "type": "feedback", "ref": wrong["id"],
                                    "correction": "spotify", "fixed_by": fixed["id"]})

    def test_no_e_poi_risposta(self):
        self.assistant.process("Jarvis apri youtube", "apri youtube")
        self.answers = ["Twitch"]
        result = self.assistant.process("Jarvis no", "no")
        self.assertEqual(result.message, "ok twitch")
        self.assertIn("Ok, cosa intendevi?", self.assistant.speaker.said)

    def test_no_senza_risposta(self):
        self.assistant.process("Jarvis apri youtube", "apri youtube")
        result = self.assistant.process("Jarvis sbagliato", "sbagliato")
        self.assertIn("segnato come errore", result.message)
        self.assertEqual(self.events()[-1]["type"], "feedback")

    def test_correzione_senza_comando_precedente(self):
        # Niente da correggere: "intendevo youtube" viene eseguito come comando normale
        result = self.assistant.process("Jarvis intendevo youtube", "intendevo youtube")
        self.assertEqual(result.message, "ok youtube")
        self.assertEqual([e["type"] for e in self.events()], ["command"])

    def test_riepilogo(self):
        for _ in range(3):
            self.assistant.process("Jarvis apri youtube", "apri youtube")
        self.assistant.process("Jarvis boh", "boh")
        text = summarize(self.events())
        self.assertIn("Comandi registrati: 4", text)
        self.assertIn("open_website -> youtube", text)
        self.assertIn("- boh", text)

    def test_riga_rovinata_saltata(self):
        self.assistant.process("Jarvis apri youtube", "apri youtube")
        with self.path.open("a", encoding="utf-8") as f:
            f.write('{"type": "command", "id": "rott')  # come dopo un PC spento a meta scrittura
        self.assertEqual(len(self.events()), 1)


if __name__ == "__main__":
    unittest.main()
