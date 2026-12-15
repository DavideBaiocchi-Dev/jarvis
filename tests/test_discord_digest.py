"""Test del resoconto dei canali Discord: finestra di tempo, bot (API finte), lettura dall'app, riassunto."""

import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from jarvis import skills
from jarvis.config import load_config
from jarvis.skills import discord_digest as dd

CONFIG = load_config(personal=False)
NOW = datetime(2026, 12, 1, 18, 0, tzinfo=timezone.utc)


class WindowTest(unittest.TestCase):
    def test_windows(self):
        w = dd.parse_window("generale di oggi", NOW)
        self.assertEqual(w.since, NOW.replace(hour=0))
        w = dd.parse_window("generale delle ultime 2 ore", NOW)
        self.assertEqual(w.since, NOW - timedelta(hours=2))
        w = dd.parse_window("generale delle ultime due ore", NOW)
        self.assertEqual(w.since, NOW - timedelta(hours=2))
        w = dd.parse_window("generale degli ultimi 50", NOW)
        self.assertEqual((w.since, w.limit), (None, 50))
        w = dd.parse_window("generale", NOW)
        self.assertEqual(w.limit, dd.DEFAULT_LIMIT)


class PhrasesTest(unittest.TestCase):
    def test_phrases(self):
        for text, rest in (("fammi il resoconto del canale generale", "generale"),
                           ("fammi il resoconto del canale generale di oggi", "generale di oggi"),
                           ("riassumimi il canale annunci delle ultime 2 ore", "annunci delle ultime 2 ore"),
                           ("fammi il riassunto di clip su discord", "clip")):
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, "discord_digest", text)
            self.assertEqual(intent.params["groups"]["rest"], rest)

    def test_does_not_steal_news(self):
        self.assertEqual(skills.match("cosa è successo nel mondo").target, "news")


def api_message(i, minutes_ago, author="Marco", text=None):
    at = NOW - timedelta(minutes=minutes_ago)
    return {"id": str(1000 - i), "timestamp": at.isoformat().replace("+00:00", "Z"),
            "content": text or f"messaggio {i}", "author": {"username": author.lower(), "global_name": author}}


class BotTest(unittest.TestCase):
    def test_pagination_and_since(self):
        pages = [[api_message(i, i * 10) for i in range(100)], [api_message(i, i * 10) for i in range(100, 150)]]
        client = dd.BotClient("token")
        with mock.patch.object(client, "get", side_effect=pages) as get:
            msgs = client.messages("42", dd.Window(since=NOW - timedelta(hours=3), limit=400))
        self.assertEqual(len(msgs), 19, "solo le ultime 3 ore")
        self.assertEqual(msgs[-1].text, "messaggio 0", "dal piu vecchio al piu recente")
        self.assertEqual(get.call_count, 1)

    def test_limit(self):
        page = [api_message(i, i) for i in range(100)]
        client = dd.BotClient("token")
        with mock.patch.object(client, "get", return_value=page[:50]) as get:
            msgs = client.messages("42", dd.Window(limit=50))
        self.assertEqual(len(msgs), 50)
        self.assertEqual(get.call_args.args[1]["limit"], 50)

    def test_find_channel(self):
        cfg = {"channels": {"generale": 111}, "guilds": ["9"]}
        client = dd.BotClient("t")
        with mock.patch.object(client, "channels", return_value=[{"id": 222, "name": "clip-divertenti"}]):
            self.assertEqual(dd.find_channel("generale", cfg, client), ("111", "generale"))
            self.assertEqual(dd.find_channel("clip divertenti", cfg, client), ("222", "clip-divertenti"))
            self.assertIsNone(dd.find_channel("pizza", cfg, client))

    def test_token_only_from_environment(self):
        self.assertNotIn("token", {k.lower() for k in CONFIG["discord"]["bot"]})


class Ctx:
    def __init__(self, ai=None):
        self.config = dict(CONFIG, discord=dict(CONFIG["discord"], my_names=["Dave"]))
        self.interpreter = type("I", (), {"ai": ai})()

    def say(self, t):
        pass


class FakeAI:
    def __init__(self):
        self.prompt = ""

    def ask_json(self, system, user, schema, max_tokens=400):
        self.prompt = user
        return {"topics": ["torneo di sabato"], "important": ["Marco: si gioca alle 21"],
                "questions": ["Luca: Dave vieni?"], "reply": "Si parla del torneo di sabato. Luca ti chiede se vieni."}


class DigestTest(unittest.TestCase):
    def test_bot_path_with_ai(self):
        msgs = [dd.Message("Marco", "si gioca alle 21", NOW), dd.Message("Luca", "Dave vieni?", NOW)]
        ai = FakeAI()
        with mock.patch.dict(os.environ, {dd.TOKEN_ENV: "abc"}), \
                mock.patch.object(dd, "find_channel", return_value=("1", "generale")), \
                mock.patch.object(dd.BotClient, "messages", return_value=msgs), \
                mock.patch.object(dd, "read_with_uia") as uia:
            result = dd.digest(Ctx(ai), "generale", dd.Window())
        uia.assert_not_called()
        self.assertIn("Luca ti chiede", result.message)
        self.assertIn("Dave vieni?", ai.prompt)

    def test_without_token_reads_the_app(self):
        env = {k: v for k, v in os.environ.items() if k != dd.TOKEN_ENV}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(dd, "read_with_uia", return_value=[dd.Message("Marco", "Dave domani ci sei?")]) as uia:
            result = dd.digest(Ctx(None), "generale", dd.Window(limit=30))
        uia.assert_called_once()
        self.assertIn("1 messaggi", result.message)
        self.assertIn("nominato", result.message)

    def test_uia_names(self):
        msgs = dd.parse_uia_names(["Marco, ci vediamo alle 9, 21:04", "Marco, ci vediamo alle 9, 21:04", "Luca, ok!"])
        self.assertEqual([(m.author, m.text) for m in msgs], [("Marco", "ci vediamo alle 9"), ("Luca", "ok!")])


if __name__ == "__main__":
    unittest.main()
