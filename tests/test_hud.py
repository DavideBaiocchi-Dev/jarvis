"""Test dell'HUD: impostazioni, posizione della finestra, eventi in tempo reale, file statici, schede."""

import http.client
import json
import socket
import time
import unittest
from unittest import mock

from jarvis import events, hud
from jarvis.config import load_config

CONFIG = load_config(personal=False)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SettingsTest(unittest.TestCase):
    def test_defaults_and_clamp(self):
        s = hud.settings({"hud": {"size": 5000, "opacity": 0, "position": "boh", "fps": 500}})
        self.assertEqual(s["size"], 700)
        self.assertEqual(s["opacity"], 0.2)
        self.assertEqual(s["position"], hud.DEFAULTS["position"])
        self.assertEqual(s["fps"], 60)
        self.assertTrue(hud.settings({})["boot_animation"])

    def test_config_has_every_key(self):
        keys = {k for k in CONFIG["hud"] if not k.startswith("_")}
        self.assertEqual(keys, set(hud.DEFAULTS))

    def test_geometry(self):
        screen = (0, 0, 1920, 1080)
        x, y, w, h = hud.window_geometry("bottom-right", 300, screen)
        self.assertEqual((w, h), (780, 750))
        self.assertEqual(x + w, 1920 - 24)
        x, y, w, h = hud.window_geometry("top-left", 300, screen)
        self.assertEqual((x, y), (24, 24))
        x, y, w, h = hud.window_geometry("center", 300, screen)
        self.assertEqual(x, (1920 - 780) // 2)
        self.assertEqual(y, (1080 - 750) // 2)
        x, y, w, h = hud.window_geometry("top", 300, screen)
        self.assertEqual(x, (1920 - 780) // 2)
        self.assertEqual(y, 24)
        # Sfera enorme su schermo piccolo: la finestra non esce dallo schermo
        _, _, w, h = hud.window_geometry("center", 700, (0, 0, 1280, 720))
        self.assertLessEqual(w, 1280)
        self.assertLessEqual(h, 720)

    def test_content_box_is_relative_to_monitor(self):
        # La finestra copre il monitor: il riquadro della sfera e relativo al suo angolo
        screen = (1920, 0, 1920, 1080)  # secondo monitor a destra
        self.assertEqual(hud.content_box("top-left", 300, screen), (24, 24, 780, 750, 300))
        x, y, w, h, _ = hud.content_box("bottom-right", 300, screen)
        self.assertEqual(x + w, 1920 - 24)

    def test_fullscreen_box(self):
        # A schermo intero: riquadro = tutto il monitor, sfera la piu grande che ci sta
        self.assertEqual(hud.content_box("fullscreen", 300, (1920, 0, 1920, 1080)), (0, 0, 1920, 1080, 432))
        self.assertEqual(hud.content_box("fullscreen", 300, (0, 0, 3840, 2160))[4], 700)
        self.assertEqual(hud.settings({"hud": {"position": "fullscreen"}})["position"], "fullscreen")

    def test_fullscreen_by_voice(self):
        from jarvis.skills.prefs import position_from

        self.assertEqual(position_from("a schermo intero"), "fullscreen")
        self.assertEqual(position_from("a tutto schermo"), "fullscreen")
        self.assertEqual(position_from("in alto a destra"), "top-right")


class FakeControl:
    def state(self):
        return {}


class LiveEventsTest(unittest.TestCase):
    """Il pannello manda gli eventi alla pagina dell'HUD (Server-Sent Events), solo col token."""

    @classmethod
    def setUpClass(cls):
        from jarvis.hud.hub import HudHub
        from jarvis.panel.server import PanelServer

        cls.hub = HudHub(CONFIG)
        cls.panel = PanelServer(FakeControl(), free_port(), hub=cls.hub)
        assert cls.panel.start()

    @classmethod
    def tearDownClass(cls):
        cls.hub.close()
        cls.panel._server.shutdown()
        cls.panel._server.server_close()

    def get(self, path, host="127.0.0.1"):
        conn = http.client.HTTPConnection("127.0.0.1", self.panel.port, timeout=5)
        conn.request("GET", path, headers={"Host": host})
        resp = conn.getresponse()
        return conn, resp

    def test_events_need_token(self):
        conn, resp = self.get("/api/events?token=sbagliato")
        self.assertEqual(resp.status, 403)
        conn.close()
        conn, resp = self.get(f"/api/events?token={self.panel.token}", host="evil.example")
        self.assertEqual(resp.status, 403)
        conn.close()

    def test_events_stream(self):
        conn, resp = self.get(f"/api/events?token={self.panel.token}")
        self.assertEqual(resp.status, 200)
        self.assertIn("text/event-stream", resp.getheader("Content-Type"))

        def read_event():
            line = b""
            while not line.startswith(b"data:"):
                line = resp.fp.readline()
            return json.loads(line[5:])

        first = read_event()
        self.assertEqual(first["event"], "hud_config")
        self.assertEqual(first["data"]["position"], CONFIG["hud"]["position"])
        for _ in range(50):
            if self.hub.clients:
                break
            time.sleep(0.02)
        events.emit("heard", text="che ore sono")
        events.emit("ignored_internal_event", x=1)  # non inoltrato
        events.card("weather", city="Roma", temp=20)
        got = [read_event(), read_event()]
        self.assertEqual(got[0], {"event": "heard", "data": {"text": "che ore sono"}})
        self.assertEqual(got[1]["event"], "card")
        self.assertEqual(got[1]["data"]["kind"], "weather")
        conn.close()

    def test_static_files(self):
        for path, kind in (("/hud/", "text/html"), ("/hud/hud.js", "text/javascript"),
                           ("/hud/vendor/three.module.min.js", "text/javascript"), ("/hud/hud.css", "text/css")):
            conn, resp = self.get(path)
            self.assertEqual(resp.status, 200, path)
            self.assertIn(kind, resp.getheader("Content-Type"), path)
            resp.read()
            conn.close()

    def test_no_path_traversal(self):
        for path in ("/hud/../server.py", "/hud/..%2Fserver.py", "/hud/../../config.json", "/hud/nope.js"):
            conn, resp = self.get(path)
            self.assertEqual(resp.status, 404, path)
            resp.read()
            conn.close()


class HubTest(unittest.TestCase):
    def test_slow_page_does_not_grow_memory(self):
        from jarvis.hud.hub import HudHub

        hub = HudHub(CONFIG)
        try:
            import queue

            q: queue.Queue = queue.Queue(maxsize=3)
            hub._clients.append(q)
            for i in range(10):
                hub.broadcast("said", {"text": str(i)})
            self.assertEqual(q.qsize(), 3)
            self.assertEqual(json.loads(q.queue[-1])["data"]["text"], "9", "si tengono i piu recenti")
        finally:
            hub.close()

    def test_stats_only_when_active(self):
        from jarvis.hud.hub import HudHub

        hub = HudHub(CONFIG)
        try:
            self.assertLess(hub._active_until, time.monotonic() + 1)
            events.emit("state", state="wake")
            self.assertGreater(hub._active_until, time.monotonic() + 30)
        finally:
            hub.close()

    def test_disabled_hud_does_not_start(self):
        from jarvis.hud.hub import HudHub

        hub = HudHub(dict(CONFIG, hud={"enabled": False}))
        try:
            with mock.patch("subprocess.Popen") as popen:
                self.assertFalse(hub.start_window("http://127.0.0.1:1/hud/"))
            popen.assert_not_called()
        finally:
            hub.close()


try:
    import numpy as np

    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False


@unittest.skipUnless(HAVE_NUMPY, "serve numpy")
class SpeechEnvelopeTest(unittest.TestCase):
    def test_envelope(self):
        from jarvis.tts.speaker import envelope

        sr = 24000
        loud = np.ones(sr // 2, dtype=np.float32) * 0.5
        quiet = np.ones(sr // 2, dtype=np.float32) * 0.05
        env = envelope(np.concatenate([quiet, loud]), sr, fps=30)
        self.assertEqual(len(env), 30)
        self.assertAlmostEqual(max(env), 1.0)
        self.assertLess(env[0], 0.2)
        self.assertEqual(envelope(np.zeros(0, dtype=np.float32), sr), [])

    def test_windows_voice_announces_start(self):
        # L'HUD mostra la scritta di Jarvis solo quando parte l'audio ("speech"): anche la voce di Windows lo dice
        from jarvis.tts.speaker import SapiVoice

        order = []

        class Engine:
            def setProperty(self, *a): pass
            def say(self, text): order.append("say")
            def runAndWait(self): pass
            def stop(self): pass

        voice = object.__new__(SapiVoice)
        voice._pyttsx3 = mock.Mock(init=lambda: Engine())
        voice.voice_id, voice.rate, voice.volume = None, 185, 1.0
        fn = events.subscribe(lambda e, d: order.append(e) if e == "speech" else None)
        try:
            voice.say("ciao")
        finally:
            events.unsubscribe(fn)
        self.assertEqual(order, ["speech", "say"])


@unittest.skipUnless(HAVE_NUMPY, "serve numpy")
class SpeechPiecesTest(unittest.TestCase):
    """La voce online dice le risposte lunghe un pezzo alla volta (prima partiva tardi e a volte scadeva)."""

    def test_split(self):
        from jarvis.tts.speaker import split_speech

        self.assertEqual(split_speech("Sono le 23 e 37."), ["Sono le 23 e 37."])
        text = ("Un'API REST è un modo con cui due programmi parlano tra loro attraverso il web. "
                "Immagina un ristorante: tu ordini al cameriere, lui porta l'ordine in cucina. "
                "La cucina prepara il piatto e il cameriere te lo porta. Per la risposta completa dimmi: leggimi tutto.")
        parts = split_speech(text)
        self.assertGreater(len(parts), 1)
        self.assertTrue(all(len(p) <= 160 for p in parts), parts)
        self.assertEqual(" ".join(parts), text)
        long = "parola " * 80  # niente punti: si taglia agli spazi
        self.assertTrue(all(len(p) <= 160 for p in split_speech(long)))
        self.assertEqual(" ".join(split_speech(long)).split(), long.split())

    def test_fallback_says_only_the_rest(self):
        from jarvis.tts import speaker as sp

        played, fallback_said = [], []
        voice = object.__new__(sp.EdgeVoice)
        calls = {"n": 0}

        def prepare(text):
            calls["n"] += 1
            if calls["n"] == 2:
                raise TimeoutError()
            return np.ones(10, dtype=np.float32)

        voice._prepare = prepare
        s = object.__new__(sp.Speaker)
        s.enabled, s.muted, s.primary = True, False, voice
        s.fallback = mock.Mock(say=fallback_said.append)
        s._lock = __import__("threading").Lock()
        text = "Prima frase abbastanza lunga da stare da sola. " * 3 + "Seconda parte che manca. " * 4
        with mock.patch.object(sp, "_play", lambda a, r: played.append(a)):
            s.say(text)
        parts = sp.split_speech(text)
        self.assertEqual(len(played), 1)
        self.assertEqual(fallback_said, [" ".join(parts[1:])])


class CardsTest(unittest.TestCase):
    def test_weather_card(self):
        from jarvis.skills import info

        geo = {"results": [{"name": "Roma", "latitude": 41.9, "longitude": 12.5}]}
        forecast = {"current": {"temperature_2m": 18.4, "apparent_temperature": 17, "weather_code": 1, "wind_speed_10m": 9},
                    "daily": {"temperature_2m_max": [21, 22, 19], "temperature_2m_min": [12, 13, 11],
                              "precipitation_probability_max": [5, 40, 80], "weather_code": [1, 3, 63]}}
        seen = []
        fn = events.subscribe(lambda e, d: seen.append((e, d)))
        try:
            with mock.patch.object(info, "_get_json", side_effect=[geo, forecast]):
                text = info._weather("Roma", "oggi")
        finally:
            events.unsubscribe(fn)
        self.assertIn("18 gradi", text)
        cards = [d for e, d in seen if e == "card"]
        self.assertEqual(cards[0]["kind"], "weather")
        self.assertEqual(cards[0]["data"]["city"], "Roma")
        self.assertEqual(len(cards[0]["data"]["days"]), 3)

    def test_timer_card(self):
        from jarvis.skills import timers

        seen = []
        fn = events.subscribe(lambda e, d: seen.append((e, d)))
        try:
            with mock.patch.object(timers, "_save"):
                item = timers._add(time.time() + 300, "pasta", "timer")
            timers._items.pop(item["id"], None)
        finally:
            events.unsubscribe(fn)
        card = [d for e, d in seen if e == "card"][0]
        self.assertEqual(card["kind"], "timer")
        self.assertAlmostEqual(card["data"]["seconds"], 300, delta=2)


class BootTest(unittest.TestCase):
    def test_boot_greeting(self):
        from jarvis.assistant import Assistant

        said = []
        a = Assistant(dict(CONFIG, chat=dict(CONFIG["chat"], address="signore")), lambda t: None, None)
        a.say = said.append
        seen = []
        fn = events.subscribe(lambda e, d: seen.append(e))
        try:
            a.greet()
        finally:
            events.unsubscribe(fn)
        self.assertIn("boot", seen)
        self.assertTrue(said[0].startswith("Sistemi online."), said)
        self.assertIn("signore", said[0])

    def test_boot_disabled(self):
        from jarvis.assistant import Assistant

        said = []
        a = Assistant(dict(CONFIG, hud=dict(CONFIG["hud"], boot_animation=False)), lambda t: None, None)
        a.say = said.append
        a.greet()
        self.assertEqual(said, ["Jarvis pronto."])


class WindowTest(unittest.TestCase):
    def test_page_background_is_transparent(self):
        # Uno sfondo nero nella pagina non sparisce col colore chiave (WebView2 disegna con la GPU)
        import re
        from pathlib import Path

        css = (Path(hud.__file__).parent / "static" / "hud.css").read_text(encoding="utf-8")
        rule = re.search(r"html,\s*body\s*\{([^}]*)\}", css).group(1)
        self.assertRegex(rule, r"background:\s*transparent")

    def test_api_hides_window_from_page(self):
        # pywebview espone in JavaScript gli attributi pubblici: la finestra deve restare privata
        from jarvis.hud.__main__ import Api

        public = [n for n in vars(Api()) if not n.startswith("_")]
        self.assertNotIn("window", public)

    def test_overlay_style(self):
        from jarvis.hud import __main__ as w

        style = w.overlay_style(w.WS_EX_APPWINDOW | 0x100)
        for flag in (w.WS_EX_LAYERED, w.WS_EX_TRANSPARENT, w.WS_EX_TOOLWINDOW, w.WS_EX_NOACTIVATE, w.WS_EX_TOPMOST):
            self.assertTrue(style & flag, hex(flag))
        self.assertFalse(style & w.WS_EX_APPWINDOW)  # niente pulsante nella barra delle applicazioni
        self.assertTrue(style & 0x100)               # gli altri bit restano

    def test_hide_from_capture_default(self):
        self.assertTrue(hud.settings({})["hide_from_capture"])
        self.assertFalse(hud.settings({"hud": {"hide_from_capture": False}})["hide_from_capture"])


if __name__ == "__main__":
    unittest.main()
