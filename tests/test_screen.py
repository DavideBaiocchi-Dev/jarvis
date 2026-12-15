"""Test della vista dello schermo: frasi, prompt giusto, risposta breve, niente file con Ollama."""

import json
import unittest
from unittest import mock

from jarvis import skills
from jarvis.config import load_config
from jarvis.skills import screen

CONFIG = load_config(personal=False)


class Ctx:
    config = CONFIG

    def confirm(self, q):
        return False

    def say(self, t):
        pass


class PhrasesTest(unittest.TestCase):
    def test_phrases(self):
        cases = {
            "cosa c'è sullo schermo?": "screen_describe",
            "leggimi questo errore": "screen_error",
            "che errore è questo?": "screen_error",
            "spiegami questa finestra": "screen_window",
            "cosa dice qui?": "screen_read",
            "chiedi a Claude cosa c'è sullo schermo": "screen_describe",
            "chiedi a Claude di risolvere questo errore": "screen_error",
        }
        for text, name in cases.items():
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, name, text)

    def test_wikipedia_still_works(self):
        self.assertEqual(skills.match("cos'è un buco nero").target, "wikipedia")


class FakeImage:
    def __init__(self):
        self.size = (100, 100)


class LookTest(unittest.TestCase):
    def run_look(self, kind, answer, use_claude=False):
        with mock.patch.object(screen, "grab", return_value=FakeImage()) as grab, \
                mock.patch.object(screen, "to_png", return_value=b"PNG"), \
                mock.patch.object(screen, "ask_ollama", return_value=answer) as ask:
            result = screen.look(Ctx(), kind, window_only=(kind == "window"), use_claude=use_claude)
        return result, grab, ask

    def test_error_prompt_asks_for_solution(self):
        result, grab, ask = self.run_look("error", "**Errore 0x80070005**: accesso negato. Avvia come amministratore.")
        prompt = ask.call_args.args[1]
        self.assertIn("soluzione", prompt)
        self.assertNotIn("*", result.message, "niente formattazione nella risposta parlata")
        self.assertTrue(result.success)

    def test_window_uses_active_window(self):
        _, grab, _ = self.run_look("window", "È il Blocco note.")
        self.assertTrue(grab.call_args.args[0])

    def test_short_answer(self):
        long = " ".join(f"Frase numero {i}." for i in range(10))
        result, _, _ = self.run_look("describe", long)
        self.assertEqual(result.message.count("."), 3)

    def test_no_local_model_offers_claude(self):
        with mock.patch.object(screen, "grab", return_value=FakeImage()), \
                mock.patch.object(screen, "to_png", return_value=b"PNG"), \
                mock.patch.object(screen, "ask_ollama", side_effect=OSError("connection refused")):
            result = screen.look(Ctx(), "describe", window_only=False)
        self.assertIn("Claude", result.message)
        self.assertIsNotNone(result.on_yes)

    def test_ollama_request_has_image_in_memory(self):
        sent = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                pass

            def read(self):
                return json.dumps({"message": {"content": "Vedo il desktop."}}).encode()

        def fake_urlopen(req, timeout):
            sent["body"] = json.loads(req.data)
            return Resp()

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            text = screen.ask_ollama(b"PNGDATA", "cosa vedi", screen.vision_settings(CONFIG))
        self.assertEqual(text, "Vedo il desktop.")
        msg = sent["body"]["messages"][0]
        self.assertEqual(sent["body"]["model"], CONFIG["vision"]["model"])
        self.assertEqual(msg["images"], ["UE5HREFUQQ=="])


if __name__ == "__main__":
    unittest.main()
