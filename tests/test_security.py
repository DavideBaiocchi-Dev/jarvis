"""Test delle protezioni: pannello (token e Host), ponte con l'estensione (solo l'ID di Jarvis),
e piano dell'AI (i comandi pericolosi chiedono sempre conferma).

Girano su qualunque sistema: server veri ma solo su 127.0.0.1, niente Chrome e niente spegnimenti.
"""

import http.client
import json
import socket
import unittest
from unittest import mock

from jarvis.config import load_config

CONFIG = load_config(personal=False)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- #
# Pannello
# --------------------------------------------------------------------------- #
class FakeControl:
    def __init__(self):
        self.paused = None

    def state(self):
        return {"ok": True}

    def set_paused(self, paused):
        self.paused = paused
        return {"paused": paused}


class PanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from jarvis.panel.server import PanelServer

        cls.control = FakeControl()
        cls.panel = PanelServer(cls.control, free_port())
        assert cls.panel.start()

    @classmethod
    def tearDownClass(cls):
        cls.panel._server.shutdown()
        cls.panel._server.server_close()

    def request(self, method, path, host="127.0.0.1", token=None, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.panel.port, timeout=5)
        headers = {"Host": host}
        if token:
            headers["X-Jarvis-Token"] = token
        if body is not None:
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp.status, data

    def test_page_contains_token(self):
        status, data = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(self.panel.token.encode(), data)

    def test_foreign_host_rejected(self):
        # DNS rebinding: un sito che punta il suo dominio a 127.0.0.1 manda il SUO Host
        for path in ("/", "/api/state"):
            status, data = self.request("GET", path, host="evil.example")
            self.assertEqual(status, 403, path)
            self.assertNotIn(self.panel.token.encode(), data)

    def test_post_without_token_rejected(self):
        status, _ = self.request("POST", "/api/pause", body={"paused": True})
        self.assertEqual(status, 403)
        status, _ = self.request("POST", "/api/pause", token="sbagliato", body={"paused": True})
        self.assertEqual(status, 403)
        self.assertIsNone(self.control.paused)

    def test_post_with_token_but_foreign_host_rejected(self):
        status, _ = self.request("POST", "/api/pause", host="evil.example", token=self.panel.token, body={"paused": True})
        self.assertEqual(status, 403)
        self.assertIsNone(self.control.paused)

    def test_post_with_token_accepted(self):
        status, data = self.request("POST", "/api/pause", token=self.panel.token, body={"paused": True})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data), {"paused": True})
        self.assertTrue(self.control.paused)
        self.control.paused = None


# --------------------------------------------------------------------------- #
# Ponte con l'estensione di Chrome
# --------------------------------------------------------------------------- #
try:
    import websockets  # noqa: F401

    HAVE_WEBSOCKETS = True
except ImportError:
    HAVE_WEBSOCKETS = False


@unittest.skipUnless(HAVE_WEBSOCKETS, "serve il pacchetto websockets")
class BridgeTest(unittest.TestCase):
    def setUp(self):
        from jarvis.browser.bridge import ExtensionBridge

        self.bridge = ExtensionBridge(free_port())
        self.assertTrue(self.bridge.start())

    def tearDown(self):
        self.bridge._server.shutdown()

    def connect(self, origin):
        from websockets.sync.client import connect

        return connect(f"ws://127.0.0.1:{self.bridge.port}", origin=origin, open_timeout=5)

    def assert_rejected(self, origin):
        from websockets.exceptions import ConnectionClosed

        with self.connect(origin) as ws:
            with self.assertRaises(ConnectionClosed) as ctx:
                ws.recv(timeout=5)
            self.assertEqual(ctx.exception.rcvd.code, 1008)
        self.assertFalse(self.bridge.connected)

    def test_origin_check(self):
        from jarvis.browser.bridge import JARVIS_EXTENSION_ID

        self.assertTrue(self.bridge.origin_allowed(f"chrome-extension://{JARVIS_EXTENSION_ID}"))
        self.assertFalse(self.bridge.origin_allowed("chrome-extension://abcdefghijklmnopabcdefghijklmnop"))
        self.assertFalse(self.bridge.origin_allowed("https://evil.example"))
        self.assertFalse(self.bridge.origin_allowed(""))

    def test_web_page_rejected(self):
        self.assert_rejected("https://evil.example")

    def test_other_extension_rejected(self):
        self.assert_rejected("chrome-extension://abcdefghijklmnopabcdefghijklmnop")

    def test_jarvis_extension_round_trip(self):
        import threading
        import time

        from jarvis.browser.bridge import JARVIS_EXTENSION_ID

        with self.connect(f"chrome-extension://{JARVIS_EXTENSION_ID}") as ws:
            ws.send(json.dumps({"type": "hello", "version": "9.9"}))
            for _ in range(50):
                if self.bridge.connected and self.bridge.version:
                    break
                time.sleep(0.05)
            self.assertTrue(self.bridge.connected)
            self.assertEqual(self.bridge.version, "9.9")

            def extension():  # risponde come farebbe background.js
                msg = json.loads(ws.recv(timeout=5))
                ws.send(json.dumps({"type": "reply", "id": msg["id"], "ok": True, "data": {"op": msg["op"]}}))

            t = threading.Thread(target=extension)
            t.start()
            self.assertEqual(self.bridge.request("state", timeout=5), {"op": "state"})
            t.join()

    def test_extra_extension_id_from_config(self):
        from jarvis.browser.bridge import ExtensionBridge

        bridge = ExtensionBridge(0, ["abcdefghijklmnopabcdefghijklmnop"])
        self.assertTrue(bridge.origin_allowed("chrome-extension://abcdefghijklmnopabcdefghijklmnop"))


# --------------------------------------------------------------------------- #
# Piano dell'AI
# --------------------------------------------------------------------------- #
class FakeCtx:
    def __init__(self, answer: bool):
        self.config = CONFIG
        self.answer = answer
        self.questions: list[str] = []

    def confirm(self, question: str) -> bool:
        self.questions.append(question)
        return self.answer

    def say(self, text: str) -> None:
        pass


class AIPlanTest(unittest.TestCase):
    def run_plan(self, commands, answer=False):
        from jarvis.actions.ai_plan import ai_plan
        from jarvis.nlu.base import Intent

        ctx = FakeCtx(answer)
        with mock.patch("jarvis.actions.power.subprocess.run") as run:
            result = ai_plan(Intent("ai_plan", params={"commands": commands, "reply": ""}, raw="x"), ctx)
        return result, ctx, run

    def test_shutdown_from_ai_needs_confirmation(self):
        result, ctx, run = self.run_plan(["spegni il pc"], answer=False)
        self.assertEqual(len(ctx.questions), 1)
        self.assertIn("spegnere", ctx.questions[0])
        run.assert_not_called()

    def test_restart_from_ai_needs_confirmation(self):
        _, ctx, run = self.run_plan(["riavvia il pc"], answer=False)
        self.assertEqual(len(ctx.questions), 1)
        run.assert_not_called()

    def test_shutdown_after_yes(self):
        cfg = dict(CONFIG, power={"delay_seconds": 5, "dry_run": False})
        from jarvis.actions.ai_plan import ai_plan
        from jarvis.nlu.base import Intent

        ctx = FakeCtx(True)
        ctx.config = cfg
        with mock.patch("jarvis.actions.power.subprocess.run") as run:
            ai_plan(Intent("ai_plan", params={"commands": ["spegni il pc"], "reply": ""}, raw="x"), ctx)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0][:2], ["shutdown", "/s"])

    def test_unknown_command_does_nothing(self):
        result, ctx, run = self.run_plan(["formatta il disco C"])
        self.assertFalse(result.success)
        self.assertEqual(ctx.questions, [])
        run.assert_not_called()

    def test_reply_only(self):
        from jarvis.actions.ai_plan import ai_plan
        from jarvis.nlu.base import Intent

        result = ai_plan(Intent("ai_plan", params={"commands": [], "reply": "Circa 4.805 metri."}, raw="x"), FakeCtx(False))
        self.assertTrue(result.success)
        self.assertEqual(result.message, "Circa 4.805 metri.")


if __name__ == "__main__":
    unittest.main()
