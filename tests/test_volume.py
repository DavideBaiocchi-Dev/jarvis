"""Test del volume intelligente: frasi, app riconosciute, passaggio al video quando il PC e al limite."""

import unittest
from unittest import mock

from jarvis import skills
from jarvis.audio import mixer
from jarvis.config import load_config
from jarvis.nlu.rules import RuleInterpreter
from jarvis.skills import volume

CONFIG = load_config(personal=False)
RULES = RuleInterpreter(CONFIG)  # imposta anche il config usato per riconoscere le app


class Ctx:
    config = CONFIG

    def confirm(self, q):
        return False


def skill_of(text):
    intent = skills.match(text)
    return intent.target if intent else None


class PhrasesTest(unittest.TestCase):
    def test_app_phrases(self):
        cases = {
            "alza il volume di youtube": "app_volume_up",
            "alza il volume di chrome di 20": "app_volume_up",
            "abbassa discord": "app_volume_down",
            "abbassa il volume di spotify": "app_volume_down",
            "metti spotify al 30": "app_volume_set",
            "metti il volume di discord al 50 per cento": "app_volume_set",
            "muta discord": "app_volume_mute",
            "smuta discord": "app_volume_mute",
        }
        for text, name in cases.items():
            self.assertEqual(skill_of(text), name, text)

    def test_general_phrases_stay_general(self):
        cases = {
            "alza il volume": "volume_up",
            "alza il volume di 20": "volume_up",
            "alza il volume di venti": "volume_up",
            "abbassa il volume di 10 per cento": "volume_down",
            "metti il volume al 30": "volume_set",
            "abbassa": "volume_down",
            "muta il pc": "volume_mute",
        }
        for text, name in cases.items():
            self.assertEqual(skill_of(text), name, text)

    def test_resolve_app(self):
        self.assertEqual(volume.resolve_app("discord", CONFIG), ("Discord", ["Discord.exe"]))
        self.assertEqual(volume.resolve_app("youtube", CONFIG)[1], ["chrome.exe"])
        self.assertEqual(volume.resolve_app("lo spotify", CONFIG)[1], ["Spotify.exe"])
        self.assertIsNone(volume.resolve_app("pc", CONFIG))
        self.assertIsNone(volume.resolve_app("20", CONFIG))
        self.assertIsNone(volume.resolve_app("pizza", CONFIG))


class SmartVolumeTest(unittest.TestCase):
    def test_raises_system_volume_when_not_at_max(self):
        with mock.patch.object(mixer, "master_volume", return_value=0.5), \
                mock.patch.object(mixer, "set_master_volume") as set_master, \
                mock.patch.object(volume, "_video_volume") as video:
            result = volume.change_volume(Ctx(), 10)
        set_master.assert_called_once()
        self.assertAlmostEqual(set_master.call_args.args[0], 0.6)
        video.assert_not_called()
        self.assertEqual(result.message, "Alzato.")

    def test_at_max_raises_video_instead(self):
        with mock.patch.object(mixer, "master_volume", return_value=1.0), \
                mock.patch.object(mixer, "set_master_volume") as set_master, \
                mock.patch.object(volume, "_video_volume", return_value={"before": 40, "volume": 50}) as video:
            result = volume.change_volume(Ctx(), 10)
        set_master.assert_not_called()
        video.assert_called_once()
        self.assertEqual(video.call_args.kwargs["delta"], 10)
        self.assertIn("video al 50", result.message)

    def test_at_min_lowers_video(self):
        with mock.patch.object(mixer, "master_volume", return_value=0.0), \
                mock.patch.object(mixer, "set_master_volume"), \
                mock.patch.object(volume, "_video_volume", return_value={"before": 40, "volume": 30}) as video:
            result = volume.change_volume(Ctx(), -10)
        self.assertEqual(video.call_args.kwargs["delta"], -10)
        self.assertIn("video al 30", result.message)

    def test_at_max_without_video(self):
        with mock.patch.object(mixer, "master_volume", return_value=1.0), \
                mock.patch.object(volume, "_video_volume", return_value=None):
            result = volume.change_volume(Ctx(), 10)
        self.assertIn("già al massimo", result.message)

    def test_no_mixer_uses_keys(self):
        with mock.patch.object(mixer, "master_volume", side_effect=mixer.MixerUnavailable("x")), \
                mock.patch.object(volume, "_tap") as tap:
            volume.change_volume(Ctx(), 20)
        tap.assert_called_once_with(volume.VK_VOLUME_UP, 10)


class AppVolumeTest(unittest.TestCase):
    def run_skill(self, text):
        intent = skills.match(text)
        return skills.run(intent, Ctx())

    def test_set_app_volume(self):
        with mock.patch.object(mixer, "set_app_volume", return_value=0.3) as set_app:
            result = self.run_skill("metti spotify al 30")
        set_app.assert_called_once_with(["Spotify.exe"], 0.3)
        self.assertEqual(result.message, "Spotify al 30 per cento.")

    def test_change_app_volume(self):
        with mock.patch.object(mixer, "change_app_volume", return_value=0.7) as change:
            self.run_skill("abbassa il volume di discord di 20")
        change.assert_called_once_with(["Discord.exe"], -0.2)

    def test_mute_and_unmute(self):
        with mock.patch.object(mixer, "set_app_mute", return_value=True) as mute:
            result = self.run_skill("muta discord")
        mute.assert_called_once_with(["Discord.exe"], True)
        self.assertEqual(result.message, "Discord mutato.")
        with mock.patch.object(mixer, "set_app_mute", return_value=False) as mute:
            self.run_skill("smuta discord")
        mute.assert_called_once_with(["Discord.exe"], False)

    def test_app_not_playing(self):
        with mock.patch.object(mixer, "change_app_volume", return_value=None):
            result = self.run_skill("alza il volume di youtube")
        self.assertIn("non sta usando l'audio", result.message)

    def test_mixer_missing(self):
        with mock.patch.object(mixer, "set_app_volume", side_effect=mixer.MixerUnavailable("x")):
            result = self.run_skill("metti discord al 40")
        self.assertFalse(result.success)


class MixerOffWindowsTest(unittest.TestCase):
    def test_unavailable_without_pycaw(self):
        try:
            import pycaw  # noqa: F401
        except ImportError:
            with self.assertRaises(mixer.MixerUnavailable):
                mixer.master_volume()


if __name__ == "__main__":
    unittest.main()
