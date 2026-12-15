"""Test della modalita conversazione: finestra, uscita, rumori, e il ciclo vero con frasi finte."""

import unittest
from unittest import mock

from jarvis.actions.base import ActionResult
from jarvis.config import load_config
from jarvis.conversation import Conversation, is_unclear_ai_reply
from jarvis.nlu.base import Intent

CONFIG = load_config(personal=False)


class ConversationLogicTest(unittest.TestCase):
    def setUp(self):
        self.conv = Conversation(CONFIG)

    def test_window(self):
        conv = Conversation({"conversation": {"window_seconds": 30, "game_window_seconds": 8}})
        self.assertEqual(conv.window_seconds, 30)
        conv.game_mode = True
        self.assertEqual(conv.window_seconds, 8)

    def test_exit_phrases(self):
        for text in ("basta", "Basta così.", "a posto così", "grazie è tutto", "ok basta", "è tutto, grazie",
                     "Jarvis basta", "basta così grazie"):
            self.assertTrue(self.conv.is_exit(text), text)

    def test_not_exit(self):
        for text in ("basta aprire youtube e cercare musica lofi", "apri spotify", "che ore sono",
                     "tutto bene", "abbassa il volume"):
            self.assertFalse(self.conv.is_exit(text), text)

    def test_noise(self):
        for text in ("", "eh", "ehm boh", "Sottotitoli a cura di QTSS", "Musica", "la la la la la la", "...", "a"):
            self.assertTrue(self.conv.is_noise(text), text)

    def test_not_noise(self):
        for text in ("apri spotify", "metti musica rilassante", "che tempo fa", "grazie", "alza il volume"):
            self.assertFalse(self.conv.is_noise(text), text)

    def test_background_voice(self):
        self.assertTrue(self.conv.is_noise("apri spotify", level=0.01, wake_level=0.08))
        self.assertFalse(self.conv.is_noise("apri spotify", level=0.06, wake_level=0.08))
        self.assertFalse(self.conv.is_noise("apri spotify", level=0.01, wake_level=None))

    def test_unclear_ai(self):
        self.assertTrue(is_unclear_ai_reply(Intent("ai_plan", params={"commands": [], "reply": "Non ho capito, signore."})))
        self.assertFalse(is_unclear_ai_reply(Intent("ai_plan", params={"commands": [], "reply": "Circa 4.805 metri."})))
        self.assertFalse(is_unclear_ai_reply(Intent("ai_plan", params={"commands": ["apri youtube"], "reply": ""})))
        self.assertFalse(is_unclear_ai_reply(None))


class FakeSpeaker:
    def __init__(self):
        self.said: list[str] = []
        self.muted = False

    def say(self, text):
        self.said.append(text)


class ConversationLoopTest(unittest.TestCase):
    """Il ciclo vero dell'assistente, con un "microfono" che restituisce frasi preparate."""

    def make(self, phrases, levels=None):
        from jarvis.assistant import Assistant

        queue = list(phrases)
        lv = list(levels) if levels else None
        state = {"level": None}

        def hear(timeout):
            if lv:
                state["level"] = lv.pop(0)
            return queue.pop(0) if queue else None  # finite le frasi = silenzio fino a fine finestra

        cfg = dict(CONFIG, interpreter={"mode": "rules"})
        speaker = FakeSpeaker()
        a = Assistant(cfg, hear, speaker, level=lambda: state["level"])
        a.say = lambda text: speaker.said.append(text)  # niente "Jarvis pronto", niente eventi audio
        return a, speaker

    def run_until_idle(self, a, phrases_count):
        # run() aspetta per sempre la parola di attivazione: si ferma quando le frasi finiscono
        orig = a._hear

        def hear(timeout):
            text = orig(timeout)
            if text is None and timeout is None:
                a.stop_requested = True
            return text

        a._hear = hear
        a.run()

    def test_commands_without_wake_word(self):
        a, speaker = self.make(["Jarvis", "che ore sono", "quanto fa 2 per 3", "basta"])
        with mock.patch("jarvis.assistant.Assistant.execute", side_effect=lambda i: ActionResult(True, f"ok {i.name}")) as ex:
            self.run_until_idle(a, 4)
        self.assertEqual(ex.call_count, 2, "due comandi senza ridire Jarvis")
        self.assertIn("Dimmi.", speaker.said)
        self.assertTrue(any(s.startswith("Va bene") for s in speaker.said), speaker.said)

    def test_noise_and_unclear_are_ignored(self):
        a, speaker = self.make(["Jarvis apri youtube", "ehm", "frase incomprensibile xyz qwerty", "basta"])
        with mock.patch("jarvis.assistant.Assistant.execute", side_effect=lambda i: ActionResult(True, "Aperto.")) as ex:
            self.run_until_idle(a, 4)
        self.assertEqual(ex.call_count, 1, "solo 'apri youtube'")
        self.assertNotIn("Scusa, non ho capito il comando.", speaker.said)

    def test_background_voice_ignored(self):
        a, speaker = self.make(["Jarvis", "apri youtube", "basta"], levels=[0.1, 0.01, 0.1])
        with mock.patch("jarvis.assistant.Assistant.execute", side_effect=lambda i: ActionResult(True, "Aperto.")) as ex:
            self.run_until_idle(a, 3)
        ex.assert_not_called()

    def test_silence_ends_conversation(self):
        events = []
        from jarvis import events as bus

        fn = bus.subscribe(lambda e, d: events.append((e, d)))
        try:
            a, _ = self.make(["Jarvis"])
            self.run_until_idle(a, 1)
        finally:
            bus.unsubscribe(fn)
        self.assertIn(("conversation", {"active": True}), events)
        self.assertIn(("conversation", {"active": False}), events)
        self.assertFalse(a.in_conversation)

    def test_disabled_uses_old_behaviour(self):
        a, speaker = self.make(["Jarvis apri youtube", "che ore sono"])
        a.conversation.enabled = False
        with mock.patch("jarvis.assistant.Assistant.execute", side_effect=lambda i: ActionResult(True, "Aperto.")) as ex:
            self.run_until_idle(a, 2)
        self.assertEqual(ex.call_count, 1, "senza conversazione 'che ore sono' senza Jarvis e ignorato")


if __name__ == "__main__":
    unittest.main()
