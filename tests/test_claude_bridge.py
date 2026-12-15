"""Test del collegamento con Claude Code: comando giusto, lavoro in background, file modificati, push solo col si."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis import skills
from jarvis.actions import claude_bridge as cb
from jarvis.config import load_config

CONFIG = load_config(personal=False)


class Ctx:
    def __init__(self, projects=None, answer=True):
        self.config = dict(CONFIG, claude=dict(CONFIG["claude"], projects=projects or {}))
        self.said = []
        self.asked = []
        self.answer = answer
        self.done = threading.Event()
        self.interpreter = None

    def say(self, text):
        self.said.append(text)
        self.done.set()

    def confirm(self, q):
        self.asked.append(q)
        return self.answer


class FakeProcess:
    def __init__(self, out: dict, delay=0.0):
        self.out = json.dumps(out).encode()
        self.delay = delay
        self.killed = False

    def communicate(self, timeout=None):
        time.sleep(self.delay)
        return self.out, b""

    def poll(self):
        return None

    def terminate(self):
        self.killed = True

    def kill(self):
        self.killed = True


def reset():
    cb._job = None
    cb._last = None


class PhrasesTest(unittest.TestCase):
    def test_phrases(self):
        for text, name in (("chiedi a Claude come funziona un'API REST", "claude_ask"),
                           ("di' a Claude di aggiungere i test", "claude_ask"),
                           ("fai fare a Claude la pulizia del codice nel progetto jarvis", "claude_ask"),
                           ("Claude ha finito?", "claude_status"), ("ferma Claude", "claude_stop")):
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, name, text)
        self.assertEqual(skills.match("chiedi a Claude cosa c'è sullo schermo").target, "screen_describe")

    def test_split_request(self):
        cfg = {"projects": {"jarvis": "C:/x"}}
        self.assertEqual(cb.split_request("Chiedi a Claude nel progetto jarvis di aggiungere i test", cfg),
                         ("aggiungere i test", "jarvis"))
        self.assertEqual(cb.split_request("di' a Claude di sistemare il README nel progetto jarvis", cfg),
                         ("sistemare il README", "jarvis"))
        self.assertEqual(cb.split_request("chiedi a Claude cos'è Rust", cfg), ("cos'è Rust", None))

    def test_command_is_safe(self):
        cmd = cb.build_command("claude", "ciao", cb.CODE_TOOLS)
        self.assertEqual(cmd[:3], ["claude", "-p", "ciao"])
        self.assertIn("json", cmd)
        self.assertIn("Bash(git push:*)", cmd[cmd.index("--disallowedTools"):])
        self.assertNotIn("Bash(git push:*)", cmd[cmd.index("--allowedTools"):cmd.index("--disallowedTools")])

    def test_parse_output(self):
        out = cb.parse_output(json.dumps({"type": "result", "subtype": "success", "result": "Fatto.", "session_id": "s1"}))
        self.assertEqual(out, {"result": "Fatto.", "session_id": "s1", "is_error": False})
        self.assertTrue(cb.parse_output(json.dumps({"subtype": "error_max_turns", "result": ""}))["is_error"])

    def test_find_command_outside_path(self):
        # L'installer ufficiale mette claude.exe in ~/.local/bin anche se non e nel PATH
        with tempfile.TemporaryDirectory() as home:
            exe = Path(home) / ".local" / "bin" / "claude.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            with mock.patch.object(cb.shutil, "which", return_value=None), \
                 mock.patch.object(cb.os.path, "expanduser", side_effect=lambda p: p.replace("~", home, 1)):
                self.assertEqual(Path(cb.find_command({"command": "claude"})), exe)
            with mock.patch.object(cb.shutil, "which", return_value=None), \
                 mock.patch.object(cb.os.path, "expanduser", side_effect=lambda p: p.replace("~", home + "x", 1)):
                self.assertIsNone(cb.find_command({"command": "claude"}))


class JobTest(unittest.TestCase):
    def setUp(self):
        reset()
        self.addCleanup(reset)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_simple_things_stay_local(self):
        ctx = Ctx()
        with mock.patch.object(cb, "start") as start, \
                mock.patch("jarvis.skills.info._get_json", side_effect=OSError("offline")):
            result = skills.run(skills.match("chiedi a Claude che tempo fa a Roma"), ctx)
        start.assert_not_called()
        self.assertIn("senza disturbare Claude", result.message)

    def test_background_job_announces_and_cleans_up(self):
        ctx = Ctx(projects={"jarvis": self.tmp.name})
        shot = Path(self.tmp.name) / "screen.png"
        shot.write_bytes(b"png")
        proc = FakeProcess({"subtype": "success", "result": "Ho aggiunto tre test. Tutto passa.", "session_id": "s1"}, delay=0.2)
        changes = iter([{"README.md"}, {"README.md", "tests/test_x.py", "jarvis/x.py"}])
        with mock.patch.object(cb, "find_command", return_value="claude"), \
                mock.patch.object(cb.subprocess, "Popen", return_value=proc) as popen, \
                mock.patch.object(cb, "git_changes", side_effect=lambda f: next(changes)):
            first = cb.start(ctx, "aggiungi i test", project="jarvis", cleanup=[shot])
            self.assertIn("Ti avviso", first.message)
            busy = cb.start(ctx, "altro", project="jarvis")
            self.assertFalse(busy.success, "un lavoro alla volta")
            self.assertTrue(ctx.done.wait(3))
        self.assertEqual(popen.call_args.kwargs["cwd"], self.tmp.name)
        self.assertFalse(shot.exists(), "lo screenshot si cancella a fine lavoro")
        said = ctx.said[0]
        self.assertIn("Ho aggiunto tre test", said)
        self.assertIn("Ha modificato 2 file", said)
        self.assertEqual(cb.last().files, ["jarvis/x.py", "tests/test_x.py"])
        status = skills.run(skills.match("Claude ha finito?"), ctx)
        self.assertIn("ha finito", status.message)

    def test_push_only_after_yes(self):
        cb._last = cb.Job(prompt="x", label="x", folder=self.tmp.name, project="jarvis", done=True,
                          result="ok", session_id="s1", files=["a.py"])
        ctx = Ctx(projects={"jarvis": self.tmp.name}, answer=False)
        with mock.patch.object(cb, "start") as start:
            result = skills.run(skills.match("fai il push"), ctx)
        start.assert_not_called()
        self.assertEqual(len(ctx.asked), 1)
        self.assertIn("niente push", result.message)
        ctx.answer = True
        with mock.patch.object(cb, "start", return_value=cb.ActionResult(True, "ok")) as start:
            skills.run(skills.match("fai il push"), ctx)
        self.assertEqual(start.call_args.kwargs["tools"], cb.PUSH_TOOLS)
        self.assertEqual(start.call_args.kwargs["resume"], "s1")

    def test_stop(self):
        proc = FakeProcess({"result": "x"}, delay=1.0)
        ctx = Ctx()
        with mock.patch.object(cb, "find_command", return_value="claude"), \
                mock.patch.object(cb.subprocess, "Popen", return_value=proc), \
                mock.patch.object(cb, "git_changes", return_value=None):
            cb.start(ctx, "lavoro lungo", read_only=True)
            time.sleep(0.1)
            self.assertIn("fermato", skills.run(skills.match("ferma Claude"), ctx).message)
            time.sleep(1.2)
        self.assertTrue(proc.killed)
        self.assertEqual(ctx.said, [], "fermato: nessun annuncio")

    def test_claude_missing(self):
        with mock.patch.object(cb, "find_command", return_value=None):
            result = cb.start(Ctx(), "ciao")
        self.assertIn("Non trovo Claude Code", result.message)

    def test_unknown_project(self):
        with mock.patch.object(cb, "find_command", return_value="claude"):
            result = cb.start(Ctx(), "x", project="pippo")
        self.assertIn("Non conosco il progetto", result.message)


if __name__ == "__main__":
    unittest.main()
