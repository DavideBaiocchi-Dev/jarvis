"""Test della modalita analisi: l'AI sceglie solo dalla lista, mai comandi fuori lista o distruttivi."""

import re
import unittest
from unittest import mock

from jarvis import skills
from jarvis.skills import analysis


class FakeAI:
    def __init__(self, plan, reply="Il PC è lento perché Chrome usa il 90 per cento della RAM. Chiudi qualche scheda."):
        self.plan = plan
        self.reply = reply
        self.calls = []

    def ask_json(self, system, user, schema, max_tokens=400):
        self.calls.append((system, user))
        if "checks" in schema["properties"]:
            return {"checks": self.plan}
        return {"reply": self.reply}


class Ctx:
    def __init__(self, ai=None):
        self.interpreter = type("I", (), {"ai": ai})()
        self.config = {}
        self.said = []

    def say(self, t):
        self.said.append(t)

    def confirm(self, q):
        return False


def fake_runners():
    """Sostituisce ogni comando con uno finto che registra cosa sarebbe stato eseguito."""
    ran = []
    patched = {}
    for key, probe in analysis.WHITELIST.items():
        patched[key] = analysis.Probe(probe.description, (lambda k: lambda arg: (ran.append((k, arg)) or (0, f"output {k}")))(key),
                                      probe.needs_host)
    return ran, mock.patch.dict(analysis.WHITELIST, patched)


class AnalysisTest(unittest.TestCase):
    def test_phrases(self):
        for text in ("perché il PC è lento?", "come mai il computer si blocca", "analizza il pc",
                     "cosa non va nel computer", "perché mi crasha il gioco"):
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, "analyze_pc", text)
        self.assertEqual(skills.match("perché internet è lento").target, "network_diagnose")

    def test_only_whitelisted_commands_run(self):
        ai = FakeAI([{"id": "ram"}, {"id": "processes_ram"}, {"id": "format c:"}, {"id": "Remove-Item"},
                     {"id": "ping", "host": "8.8.8.8; shutdown /s"}])
        ran, patch = fake_runners()
        with patch:
            result = analysis.analyze(Ctx(ai), "perché il pc è lento")
        self.assertEqual([k for k, _ in ran], ["ram", "processes_ram", "ping"])
        self.assertIn("Chrome", result.message)
        # L'AI ha visto l'output vero dei controlli
        self.assertIn("output ram", ai.calls[1][1])

    def test_host_validated(self):
        code, out = analysis.WHITELIST["ping"].runner("8.8.8.8 & del C:\\")
        self.assertEqual(code, -1)
        with mock.patch.object(analysis, "run", return_value=(0, "ok")) as run:
            analysis.WHITELIST["nslookup"].runner("www.google.com")
        run.assert_called_once_with(["nslookup", "www.google.com"], 10)

    def test_whitelist_is_read_only(self):
        forbidden = re.compile(r"Remove-|Stop-|Set-|New-|Restart-|Clear-|Format-Volume|del |rmdir|shutdown|reg add|Invoke-", re.I)
        for key, probe in analysis.WHITELIST.items():
            consts = repr(probe.runner.__closure__ and [c.cell_contents for c in probe.runner.__closure__])
            self.assertIsNone(forbidden.search(consts), key)

    def test_without_ai_uses_default_plan_and_rules(self):
        ran, patch = fake_runners()
        with patch:
            result = analysis.analyze(Ctx(None), "perché il pc è lento")
        self.assertEqual([k for k, _ in ran], analysis.DEFAULT_PLANS["lento"])
        self.assertTrue(result.message)

    def test_default_plans(self):
        self.assertEqual(analysis.default_plan("mi crasha il gioco")[0]["id"], "errors")
        self.assertEqual(analysis.default_plan("la scheda video è calda")[0]["id"], "temperatures")
        self.assertEqual(analysis.default_plan("boh")[0]["id"], "cpu")

    def test_rules_summary(self):
        text = analysis.summarize_with_rules([("cpu", "LoadPercentage : 97"), ("ram", "TotaleGB : 16\nLiberaGB : 1,6")])
        self.assertIn("97 per cento", text)
        self.assertIn("RAM usata al 90", text)

    def test_output_truncated(self):
        ai = FakeAI([{"id": "systeminfo"}])
        with mock.patch.dict(analysis.WHITELIST, {"systeminfo": analysis.Probe("x", lambda a: (0, "A" * 10000))}):
            analysis.analyze(Ctx(ai), "info")
        self.assertLess(len(ai.calls[1][1]), 3000)


if __name__ == "__main__":
    unittest.main()
