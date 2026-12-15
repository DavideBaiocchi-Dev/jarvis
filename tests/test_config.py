"""Test di config.local.json, della cache delle voci e dei conti sulle date."""

import json
import os
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from jarvis import config as config_mod
from jarvis.config import ConfigError, deep_merge, load_config


class DeepMergeTest(unittest.TestCase):
    def test_sections_merge_lists_replace(self):
        base = {"chat": {"user_name": [], "address": "signore"}, "programs": {"a": {"say": "A"}}, "x": 1}
        extra = {"chat": {"user_name": ["Mario"]}, "programs": {"b": {"say": "B"}}, "x": 2}
        merged = deep_merge(base, extra)
        self.assertEqual(merged["chat"], {"user_name": ["Mario"], "address": "signore"})
        self.assertEqual(set(merged["programs"]), {"a", "b"})
        self.assertEqual(merged["x"], 2)
        self.assertEqual(base["chat"]["user_name"], [], "base non va modificato")


class LocalConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.local = Path(self.tmp.name) / "config.local.json"
        patcher = mock.patch.object(config_mod, "LOCAL_CONFIG_PATH", self.local)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        settings = mock.patch("jarvis.settings.load_overrides", return_value={})
        settings.start()
        self.addCleanup(settings.stop)

    def test_local_overrides_base(self):
        self.local.write_text(json.dumps({
            "chat": {"user_name": ["Mario"]},
            "programs": {"obs": {"aliases": ["obs"], "say": "OBS", "command": "obs64"}},
        }), encoding="utf-8")
        cfg = load_config()
        self.assertEqual(cfg["chat"]["user_name"], ["Mario"])
        self.assertIn("obs", cfg["programs"])
        self.assertIn("discord", cfg["programs"], "i programmi di config.json restano")
        self.assertIn("topics", cfg["chat"], "le altre chiavi della sezione restano")

    def test_personal_false_ignores_local(self):
        self.local.write_text(json.dumps({"chat": {"user_name": ["Mario"]}}), encoding="utf-8")
        self.assertNotEqual(load_config(personal=False)["chat"]["user_name"], ["Mario"])

    def test_local_with_bom_is_accepted(self):
        # Blocco note e PowerShell 5 (Set-Content -Encoding utf8) salvano col BOM
        self.local.write_text(json.dumps({"chat": {"user_name": ["Mario"]}}), encoding="utf-8-sig")
        self.assertEqual(load_config()["chat"]["user_name"], ["Mario"])

    def test_broken_local_is_reported(self):
        self.local.write_text("{ non json", encoding="utf-8")
        with self.assertRaises(ConfigError) as ctx:
            load_config()
        self.assertIn("config.local.json", str(ctx.exception))

    def test_local_entry_is_checked(self):
        self.local.write_text(json.dumps({"programs": {"rotto": {"say": "Rotto"}}}), encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config()


try:
    import numpy  # noqa: F401

    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False


@unittest.skipUnless(HAVE_NUMPY, "serve numpy (lo importa il modulo della voce)")
class TTSCacheTest(unittest.TestCase):
    def test_prune_removes_least_recently_used(self):
        from jarvis.tts.speaker import prune_cache

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            now = time.time()
            for i in range(5):  # 5 file da 1000 byte, il 0 e il piu vecchio
                f = d / f"{i}.mp3"
                f.write_bytes(b"x" * 1000)
                os.utime(f, (now - 100 + i, now - 100 + i))
            removed = prune_cache(d, max_bytes=3000)
            self.assertEqual(removed, 2)
            self.assertEqual(sorted(p.name for p in d.glob("*.mp3")), ["2.mp3", "3.mp3", "4.mp3"])

    def test_prune_under_limit_keeps_everything(self):
        from jarvis.tts.speaker import prune_cache

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "a.mp3").write_bytes(b"x" * 10)
            self.assertEqual(prune_cache(Path(tmp), max_bytes=1000), 0)

    def test_prune_missing_dir(self):
        from jarvis.tts.speaker import prune_cache

        self.assertEqual(prune_cache(Path("/non/esiste/davvero"), max_bytes=0), 0)


class DatesTest(unittest.TestCase):
    def test_easter(self):
        from jarvis.skills.fun import easter

        self.assertEqual(easter(2024), date(2024, 3, 31))
        self.assertEqual(easter(2025), date(2025, 4, 20))
        self.assertEqual(easter(2026), date(2026, 4, 5))
        self.assertEqual(easter(2027), date(2027, 3, 28))

    def test_days_to_after_easter_counts_next_year(self):
        from jarvis.skills.fun import days_to

        # Prima della correzione qui usciva un numero negativo ("Mancano -240 giorni")
        self.assertEqual(days_to("pasqua", date(2026, 12, 1)), (date(2027, 3, 28) - date(2026, 12, 1)).days)
        self.assertEqual(days_to("pasqua", date(2026, 4, 5)), 0)
        self.assertEqual(days_to("natale", date(2026, 12, 26)), 364)
        self.assertEqual(days_to("capodanno", date(2026, 12, 31)), 1)


if __name__ == "__main__":
    unittest.main()
