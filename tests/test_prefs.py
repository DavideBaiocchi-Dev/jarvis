"""Test delle impostazioni a voce: ogni frase cambia la chiave giusta, Jarvis dice cosa ha cambiato."""

import copy
import unittest
from unittest import mock

from jarvis import skills
from jarvis.config import load_config
from jarvis.control import build_changes
from jarvis.nlu.rules import RuleInterpreter

CONFIG = load_config(personal=False)
RuleInterpreter(CONFIG)


class Ctx:
    def __init__(self):
        self.config = copy.deepcopy(CONFIG)

    def confirm(self, q):
        return False


def run(text, ctx=None):
    ctx = ctx or Ctx()
    intent = skills.match(text)
    assert intent is not None, f"nessuna abilita per {text!r}"
    with mock.patch("jarvis.settings.save_overrides") as save:
        result = skills.run(intent, ctx)
    changes = save.call_args.args[0] if save.called else {}
    return intent.target, result, changes, ctx


class VoicePrefsTest(unittest.TestCase):
    def test_phrases(self):
        cases = [
            ("metti la voce William", {"tts": {"engine": "edge", "edge_voice": "en-AU-WilliamMultilingualNeural"}}),
            ("usa la voce di Isabella", {"tts": {"engine": "edge", "edge_voice": "it-IT-IsabellaNeural"}}),
            ("spegni il cervello AI", {"interpreter": {"mode": "rules"}}),
            ("accendi il cervello", {"interpreter": {"mode": "rules_then_ai"}}),
            ("togli la conferma per Discord", {"confirmations": {"discord_send": False}}),
            ("metti la conferma per le mail", {"confirmations": {"email_send": True}}),
            ("non chiedermi conferma per lo spegnimento", {"confirmations": {"shutdown_restart": False}}),
            ("sposta la sfera in alto a destra", {"hud": {"position": "top-right"}}),
            ("metti la sfera al centro", {"hud": {"position": "center"}}),
            ("nascondi i widget", {"hud": {"widgets": False}}),
            ("mostra le schede", {"hud": {"cards": True}}),
            ("togli le scritte", {"hud": {"captions": False}}),
            ("disattiva l'avvio animato", {"hud": {"boot_animation": False}}),
            ("spegni la sfera", {"hud": {"enabled": False}}),
            ("modalità gioco", {"conversation": {"game_mode": True}}),
            ("togli la modalità gioco", {"conversation": {"game_mode": False}}),
            ("ascoltami per 60 secondi", {"conversation": {"window_seconds": 60}}),
            ("disattiva la modalità conversazione", {"conversation": {"enabled": False}}),
            ("spegni la navigazione", {"modules": {"browser_control": False}}),
        ]
        for text, expected in cases:
            name, result, changes, _ = run(text)
            self.assertTrue(name.startswith("pref_"), (text, name))
            self.assertTrue(result.success, (text, result.message))
            self.assertEqual(changes, expected, text)
            self.assertTrue(result.message, "Jarvis dice cosa ha cambiato")

    def test_rate_is_relative(self):
        ctx = Ctx()
        ctx.config["tts"]["edge_rate"] = "-10%"
        _, result, changes, _ = run("parla più lento", ctx)
        self.assertEqual(changes, {"tts": {"edge_rate": "-20%"}})
        self.assertIn("lento", result.message)
        ctx.config["tts"]["edge_rate"] = "-20%"
        _, _, changes, _ = run("parla più veloce", ctx)
        self.assertEqual(changes, {"tts": {"edge_rate": "-10%"}})

    def test_size_and_unknown_voice(self):
        _, _, changes, _ = run("ingrandisci la sfera")
        self.assertEqual(changes, {"hud": {"size": CONFIG["hud"]["size"] + 60}})
        _, result, changes, _ = run("metti la voce Gandalf")
        self.assertFalse(result.success)
        self.assertEqual(changes, {})

    def test_change_applies_to_running_config(self):
        _, _, _, ctx = run("togli la conferma per il cestino")
        self.assertFalse(ctx.config["confirmations"]["empty_bin"])

    def test_not_stealing_other_commands(self):
        for text, name in (("alza il volume", "volume_up"), ("metti il volume al 30", "volume_set"),
                           ("abbassa discord", "app_volume_down"), ("che ore sono", None)):
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, name, text)

    def test_goes_through_panel_control(self):
        from jarvis import control

        fake = mock.Mock()
        with mock.patch.object(control, "current", fake):
            run("nascondi i widget")
        fake.update.assert_called_once_with({"hud": {"widgets": False}})


class BuildChangesTest(unittest.TestCase):
    def test_hud_clamped(self):
        self.assertEqual(build_changes({"hud": {"size": 9999, "opacity": 3, "position": "boh"}}),
                         {"hud": {"size": 700, "opacity": 1.0}})
        self.assertEqual(build_changes({"hud": {}}), {})

    def test_ignores_unknown(self):
        self.assertEqual(build_changes({"confirmations": {"formatta_disco": False}, "pippo": 1}), {})


if __name__ == "__main__":
    unittest.main()
