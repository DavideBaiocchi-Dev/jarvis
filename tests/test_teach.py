"""Test di "Jarvis, impara": registrazione (senza password), archivio, ripetizione che si ferma se manca un elemento."""

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import skills
from jarvis.input.recorder import DesktopRecorder
from jarvis.skills import teach

ROOT = Path(__file__).resolve().parent.parent


class TempRoutines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "routines.json"
        p = mock.patch.object(teach, "ROUTINES_PATH", self.path)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        # load/save_all hanno il percorso come valore predefinito: si rilegge quello nuovo
        for fn in ("load", "save_all"):
            orig = getattr(teach, fn)
            patched = mock.patch.object(teach, fn, side_effect=(lambda o: lambda *a, **k: o(*a, **{**k, "path": self.path}))(orig))
            patched.start()
            self.addCleanup(patched.stop)


class StoreTest(TempRoutines):
    def test_save_find_delete(self):
        teach.save_routine("Apri la posta", {"steps": [{"type": "click"}], "start_url": "https://mail.google.com"})
        self.assertEqual(teach.find("apri la posta"), "apri la posta")
        self.assertEqual(teach.find("apri la posto"), "apri la posta", "errore di trascrizione tollerato")
        self.assertEqual(teach.find("la procedura apri la posta"), "apri la posta")
        self.assertIsNone(teach.find("ordina una pizza"))
        self.assertEqual(teach.names(), ["Apri la posta"])
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIn("apri la posta", data["routines"])

    def test_phrases_depend_on_state(self):
        self.assertIsNone(skills.match("fai apri la posta"), "procedura inesistente: niente")
        teach.save_routine("apri la posta", {"steps": [{"type": "click"}]})
        self.assertEqual(skills.match("fai apri la posta").target, "routine_run")
        self.assertEqual(skills.match("fai uno speed test").target, "speedtest")
        self.assertEqual(skills.match("che procedure conosci").target, "routine_list")
        self.assertEqual(skills.match("cancella la procedura apri la posta").target, "routine_delete")
        self.assertEqual(skills.match("impara").target, "teach_start")
        self.assertIsNone(skills.match("fatto, chiamala prova"), "'fatto' vale solo mentre registra")
        with mock.patch.object(teach, "_recording", {"started": 0, "desktop": None, "browser": False}):
            self.assertEqual(skills.match("fatto, chiamala prova").target, "teach_save")

    def test_delete(self):
        teach.save_routine("prova", {"steps": [{"type": "click"}]})
        result = skills.run(skills.match("cancella la procedura prova"), mock.Mock(config={}))
        self.assertTrue(result.success)
        self.assertEqual(teach.load(), {})


class RecorderTest(unittest.TestCase):
    def info(self, **kw):
        base = {"name": "Invia", "control": "button", "automation_id": "", "is_password": False,
                "window": "#generale | Server - Discord", "process": "Discord.exe", "hwnd": 123}
        base.update(kw)
        return base

    def test_click_saves_name_not_coordinates(self):
        r = DesktopRecorder()
        r.on_click(self.info())
        step = r.steps[0]
        self.assertEqual(step["type"], "desktop_click")
        self.assertEqual(step["target"]["name"], "Invia")
        self.assertEqual(step["target"]["control"], "button")
        self.assertNotIn("hwnd", step["target"])
        self.assertFalse(re.search(r"\b(x|y|left|top)\b", json.dumps(step)), "niente coordinate")

    def test_never_passwords(self):
        r = DesktopRecorder()
        r.on_click(self.info(name="Password", control="edit", is_password=True))
        self.assertEqual(r.steps, [])

    def test_skips_browser_and_nameless(self):
        r = DesktopRecorder(skip_browser=True)
        r.on_click(self.info(process="chrome.exe"))
        r.on_click(self.info(name="", automation_id=""))
        r.on_click(self.info(window="Jarvis HUD"))
        self.assertEqual(r.steps, [])
        r2 = DesktopRecorder(skip_browser=False)
        r2.on_click(self.info(process="chrome.exe"))
        self.assertEqual(len(r2.steps), 1)

    def test_hotkeys_deduplicated(self):
        r = DesktopRecorder()
        r.on_hotkey(["ctrl", "k"], "Discord", "Discord.exe")
        r.on_hotkey(["ctrl", "k"], "Discord", "Discord.exe")
        self.assertEqual(len(r.steps), 1)
        self.assertEqual(r.steps[0]["keys"], ["ctrl", "k"])

    def test_merge(self):
        steps = teach.merge_steps(
            [{"type": "click", "t": 3}, {"type": "type", "t": 5, "text": "  "}, {"type": "type", "t": 6, "text": "ciao"}],
            [{"type": "desktop_click", "t": 1}, {"type": "hotkey", "t": 4}])
        self.assertEqual([s["t"] for s in steps], [1, 3, 4, 6])
        self.assertEqual(steps[1]["source"], "browser")


class FakeBridge:
    connected = True

    def __init__(self, url="https://mail.google.com/mail/u/0/", found=True):
        self.url = url
        self.found = found
        self.calls = []

    def request(self, op, timeout=20, **data):
        self.calls.append((op, data))
        if op == "state":
            return {"url": self.url}
        if op in ("replay_click", "replay_type"):
            return {"ok": self.found}
        return True


class ReplayTest(unittest.TestCase):
    ROUTINE = {"name": "scrivi a mamma", "steps": [
        {"source": "browser", "type": "click", "url": "https://web.whatsapp.com/", "target": {"text": "Mamma", "aria": ""}},
        {"source": "browser", "type": "type", "url": "https://web.whatsapp.com/", "target": {"aria": "Scrivi un messaggio"}, "text": "arrivo"},
        {"source": "browser", "type": "key", "key": "enter"},
    ]}

    def run_replay(self, bridge):
        with mock.patch.object(teach, "_bridge", return_value=bridge), mock.patch.object(teach, "STEP_PAUSE", 0), \
                mock.patch.object(teach.time, "sleep"):
            return teach.replay(mock.Mock(config={}), self.ROUTINE)

    def test_navigates_to_start_site_then_finds_by_name(self):
        bridge = FakeBridge()
        result = self.run_replay(bridge)
        self.assertTrue(result.success)
        ops = [op for op, _ in bridge.calls]
        self.assertEqual(ops, ["state", "navigate", "replay_click", "replay_type", "press_enter"])
        self.assertEqual(bridge.calls[1][1]["url"], "https://web.whatsapp.com/")
        self.assertEqual(bridge.calls[3][1]["text"], "arrivo")

    def test_stops_and_says_what_is_missing(self):
        bridge = FakeBridge(url="https://web.whatsapp.com/", found=False)
        result = self.run_replay(bridge)
        self.assertFalse(result.success)
        self.assertIn("Mamma", result.message)
        self.assertIn("Passo 1 di 3", result.message)
        self.assertNotIn("replay_type", [op for op, _ in bridge.calls])

    def test_desktop_step_missing_element(self):
        routine = {"steps": [{"type": "desktop_click", "target": {"name": "Impostazioni utente", "control": "button",
                                                                  "window": "Discord", "process": "Discord.exe"}}]}
        with mock.patch("jarvis.actions.programs._visible_windows", return_value=[42]), \
                mock.patch("jarvis.input.keyboard.focus"), mock.patch("jarvis.input.keyboard.window_title", return_value="Discord"), \
                mock.patch("jarvis.input.uia.find_element", return_value=None) as finder, \
                mock.patch.object(teach.time, "sleep"):
            result = teach.replay(mock.Mock(config={}), routine)
        finder.assert_called_once_with(42, "Impostazioni utente", "button", "")
        self.assertFalse(result.success)
        self.assertIn("Impostazioni utente", result.message)

    def test_desktop_step_clicks_center(self):
        routine = {"steps": [{"type": "desktop_click", "target": {"name": "Invia", "control": "button", "process": "Discord.exe"}}]}
        with mock.patch("jarvis.actions.programs._visible_windows", return_value=[42]), \
                mock.patch("jarvis.input.keyboard.focus"), mock.patch("jarvis.input.keyboard.window_title", return_value="x"), \
                mock.patch("jarvis.input.uia.find_element", return_value=(100, 200, 140, 220)), \
                mock.patch("jarvis.input.uia.click") as click, mock.patch.object(teach.time, "sleep"):
            result = teach.replay(mock.Mock(config={}), routine)
        self.assertTrue(result.success)
        click.assert_called_once_with(120, 210)


def _chromium():
    path = "/opt/pw-browsers/chromium"
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return None
    return path if os.path.exists(path) else None


@unittest.skipUnless(_chromium(), "serve Playwright con Chromium")
class ExtensionPageFunctionsTest(unittest.TestCase):
    """Le funzioni che l'estensione inietta nelle pagine, provate in un Chromium vero."""

    @staticmethod
    def js_function(name: str) -> str:
        src = (ROOT / "chrome-extension" / "background.js").read_text(encoding="utf-8")
        start = src.index(f"function {name}(")
        start = src.rfind("\n", 0, start) + 1
        depth, i = 0, src.index("{", start)
        while True:
            if src[i] == "{":
                depth += 1
            elif src[i] == "}":
                depth -= 1
                if depth == 0:
                    return src[start:i + 1]
            i += 1

    def test_record_and_replay(self):
        from playwright.sync_api import sync_playwright

        html = """<html><body><button aria-label="Nuova chat">+</button><button>Invia ora</button>
          <input id="cerca" placeholder="Cerca"><input type="password" id="pw"><div id="out"></div></body></html>"""
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=_chromium())
            page = browser.new_page()
            page.set_content(html)
            page.evaluate("""() => { window.__steps = []; window.chrome = { runtime: { sendMessage: (m) => window.__steps.push(m.jarvisStep) } }; }""")
            page.evaluate(f"() => {{ {self.js_function('pageRecorder')}; pageRecorder(); }}")
            page.click("button[aria-label='Nuova chat']")
            page.click("text=Invia ora")
            page.fill("#cerca", "mario rossi")
            page.dispatch_event("#cerca", "change")
            page.fill("#pw", "segreto123")
            page.dispatch_event("#pw", "change")
            page.click("#pw")
            steps = page.evaluate("window.__steps")
            self.assertEqual([s["type"] for s in steps], ["click", "click", "type"])
            self.assertEqual(steps[0]["target"]["aria"], "Nuova chat")
            self.assertEqual(steps[1]["target"]["text"], "Invia ora")
            self.assertEqual(steps[2]["text"], "mario rossi")
            self.assertNotIn("segreto123", json.dumps(steps), "mai il contenuto delle password")
            self.assertFalse(any(s["target"].get("selector") == "#pw" for s in steps), "mai i clic sulle password")

            # Ripetizione su una pagina diversa (bottoni spostati): si trovano per nome, non per posizione
            page.set_content("""<html><body><div><span>x</span><button id="b1" onclick="out.textContent='ok1'">Invia ora</button></div>
              <button aria-label="Nuova chat" onclick="out.textContent+='|ok2'">+</button><input placeholder="Cerca"><div id="out"></div></body></html>""")
            click_fn = self.js_function("pageReplayClick")
            type_fn = self.js_function("pageReplayType")
            res = page.evaluate(f"async () => {{ {click_fn}; return await pageReplayClick({{text: 'Invia ora'}}, 1000); }}")
            self.assertTrue(res["ok"])
            res = page.evaluate(f"async () => {{ {click_fn}; return await pageReplayClick({{aria: 'Nuova chat', text: '+'}}, 1000); }}")
            self.assertTrue(res["ok"])
            self.assertEqual(page.inner_text("#out"), "ok1|ok2")
            res = page.evaluate(f"async () => {{ {type_fn}; return await pageReplayType({{placeholder: 'Cerca'}}, 'luigi', 1000); }}")
            self.assertTrue(res["ok"])
            self.assertEqual(page.input_value("input[placeholder=Cerca]"), "luigi")
            res = page.evaluate(f"async () => {{ {click_fn}; return await pageReplayClick({{text: 'Non esiste'}}, 500); }}")
            self.assertFalse(res["ok"])
            browser.close()


if __name__ == "__main__":
    unittest.main()
