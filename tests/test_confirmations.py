"""Test delle conferme configurabili: se spente si esegue subito, se accese si chiede, e l'AI non le salta."""

import unittest
from unittest import mock

from jarvis import confirmations
from jarvis.config import load_config
from jarvis.nlu.base import Intent

CONFIG = load_config(personal=False)


class Ctx:
    def __init__(self, config, answer=False):
        self.config = config
        self.answer = answer
        self.questions: list[str] = []

    def confirm(self, question):
        self.questions.append(question)
        return self.answer

    def say(self, text):
        pass


def with_conf(**values):
    return dict(CONFIG, confirmations=dict(CONFIG.get("confirmations", {}), **values))


class ConfirmationsTest(unittest.TestCase):
    def test_defaults_in_config(self):
        conf = CONFIG["confirmations"]
        for key in ("email_send", "shutdown_restart", "sleep", "empty_bin", "browser_purchase"):
            self.assertTrue(conf[key], key)
        self.assertFalse(conf["discord_send"])
        self.assertFalse(conf["type_in_app_send"])
        self.assertEqual(set(confirmations.DEFAULTS), {k for k in conf if not k.startswith("_")})

    def test_ask_respects_setting(self):
        ctx = Ctx(with_conf(sleep=False))
        self.assertTrue(confirmations.ask(ctx, "sleep", "?"))
        self.assertEqual(ctx.questions, [])
        ctx = Ctx(with_conf(sleep=True), answer=False)
        self.assertFalse(confirmations.ask(ctx, "sleep", "Metto in sospensione?"))
        self.assertEqual(len(ctx.questions), 1)

    def test_missing_key_uses_default(self):
        cfg = {"confirmations": {}}
        self.assertTrue(confirmations.required(cfg, "email_send"))
        self.assertFalse(confirmations.required(cfg, "discord_send"))
        self.assertTrue(confirmations.required(cfg, "chiave_sconosciuta"), "nel dubbio si chiede")

    def test_spoken_names(self):
        self.assertEqual(confirmations.key_from_speech("togli la conferma per discord"), "discord_send")
        self.assertEqual(confirmations.key_from_speech("metti la conferma per le mail"), "email_send")
        self.assertEqual(confirmations.key_from_speech("conferma per lo spegnimento"), "shutdown_restart")
        self.assertEqual(confirmations.key_from_speech("conferma del cestino"), "empty_bin")
        self.assertIsNone(confirmations.key_from_speech("conferma per la pizza"))


class PowerTest(unittest.TestCase):
    def run_power(self, config, answer):
        from jarvis.actions import power

        ctx = Ctx(config, answer)
        with mock.patch("jarvis.actions.power.subprocess.run") as run:
            result = power.shutdown(Intent("shutdown"), ctx)
        return result, ctx, run

    def test_shutdown_without_confirmation_runs_now(self):
        cfg = dict(with_conf(shutdown_restart=False), power={"delay_seconds": 5})
        result, ctx, run = self.run_power(cfg, answer=False)
        self.assertEqual(ctx.questions, [])
        run.assert_called_once()
        self.assertIn("5 secondi", result.message)

    def test_shutdown_with_confirmation_asks(self):
        cfg = dict(with_conf(shutdown_restart=True), power={"delay_seconds": 5})
        _, ctx, run = self.run_power(cfg, answer=False)
        self.assertEqual(len(ctx.questions), 1)
        run.assert_not_called()

    def test_ai_never_skips_active_confirmation(self):
        from jarvis.actions.ai_plan import ai_plan

        cfg = dict(with_conf(shutdown_restart=True), power={"delay_seconds": 5})
        ctx = Ctx(cfg, answer=False)
        # Anche se l'AI aggiunge "sì" o "confermo" come comandi, la conferma la da solo la tua voce
        plan = Intent("ai_plan", params={"commands": ["spegni il pc", "sì", "confermo"], "reply": ""})
        with mock.patch("jarvis.actions.power.subprocess.run") as run:
            ai_plan(plan, ctx)
        self.assertEqual(len(ctx.questions), 1)
        run.assert_not_called()


class SkillsTest(unittest.TestCase):
    def test_empty_bin_and_sleep(self):
        from jarvis.skills import system

        for name in ("empty_bin", "sleep"):
            fn = getattr(system, name)
            # spenta: niente domanda, si esegue (le chiamate a Windows sono finte)
            ctx = Ctx(with_conf(**{name: False}))
            with mock.patch.object(system, "ctypes") as fake_ctypes, mock.patch.object(system, "subprocess") as sp:
                fake_ctypes.windll.shell32.SHEmptyRecycleBinW.return_value = 0
                fn(None, "", ctx)
            self.assertEqual(ctx.questions, [], name)
            ran = fake_ctypes.windll.shell32.SHEmptyRecycleBinW.called or sp.Popen.called
            self.assertTrue(ran, name)
            # accesa e risposta no: si chiede e non si esegue
            ctx = Ctx(with_conf(**{name: True}), answer=False)
            with mock.patch.object(system, "ctypes") as fake_ctypes, mock.patch.object(system, "subprocess") as sp:
                fn(None, "", ctx)
            self.assertEqual(len(ctx.questions), 1, name)
            fake_ctypes.windll.shell32.SHEmptyRecycleBinW.assert_not_called()
            sp.Popen.assert_not_called()


class DiscordGuardTest(unittest.TestCase):
    """Senza conferma il messaggio parte subito, ma solo se il titolo della finestra e la chat giusta."""

    def run_send(self, title, answer=False, confirm_on=False):
        from jarvis.actions import discord

        ctx = Ctx(with_conf(discord_send=confirm_on), answer)
        intent = Intent("discord", raw="scrivi a Marco: ciao", params={"op": "send", "name": "Marco", "kind": "user", "text": "ciao"})
        with mock.patch.object(discord, "_switch_to", return_value=title), \
                mock.patch.object(discord, "kb") as kb, \
                mock.patch.object(discord, "_window", return_value=1), \
                mock.patch("jarvis.input.uia.click_text_box", return_value=True), \
                mock.patch.object(discord.contacts, "learn"), \
                mock.patch.object(discord.time, "sleep"):
            result = discord.discord(intent, ctx)
        return result, ctx, kb

    def test_right_chat_sends_without_asking(self):
        result, ctx, kb = self.run_send("@Marco - Discord")
        self.assertEqual(ctx.questions, [])
        kb.type_text.assert_called_once_with("ciao")
        self.assertEqual(result.message, "Inviato.")

    def test_wrong_chat_asks_even_without_confirmation(self):
        result, ctx, kb = self.run_send("@Giulia - Discord", answer=False)
        self.assertEqual(len(ctx.questions), 1)
        self.assertIn("Giulia", ctx.questions[0])
        kb.type_text.assert_not_called()

    def test_confirmation_on_asks_first(self):
        _, ctx, kb = self.run_send("@Marco - Discord", answer=False, confirm_on=True)
        self.assertEqual(len(ctx.questions), 1)
        kb.type_text.assert_not_called()


if __name__ == "__main__":
    unittest.main()
