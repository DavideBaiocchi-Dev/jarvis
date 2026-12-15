"""Test dell'interprete a regole e della parola di attivazione (niente microfono).

Avvio:  python -m unittest discover -s tests -v
"""

import unittest

from jarvis.assistant import Assistant
from jarvis.config import load_config
from jarvis.nlu import base
from jarvis.nlu.rules import RuleInterpreter

CONFIG = load_config(personal=False)
# Test senza AI: solo regole (veloci e prevedibili)
CONFIG = dict(CONFIG, interpreter=dict(CONFIG["interpreter"], mode="rules"))


class FakeSpeaker:
    def say(self, text):
        pass


class SaidSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


class RuleTests(unittest.TestCase):
    def setUp(self):
        # Niente ricerca nel menu Start: i test non devono dipendere dal PC
        # Comandi della Fase 1: navigazione spenta (ha i suoi test in test_browser_commands.py)
        cfg = dict(CONFIG, matching=dict(CONFIG["matching"], search_start_menu=False),
                   modules=dict(CONFIG["modules"], browser_control=False),
                   interpreter=dict(CONFIG["interpreter"], mode="rules"))
        self.nlu = RuleInterpreter(cfg)

    def check(self, phrase, name, target=None):
        intent = self.nlu.interpret(phrase)
        self.assertIsNotNone(intent, phrase)
        self.assertEqual(intent.name, name, phrase)
        if target is not None:
            self.assertEqual(intent.target, target, phrase)
        return intent

    def test_sinonimi_apri(self):
        for verb in ("apri", "avvia", "parti", "fai partire", "lancia"):
            self.check(f"{verb} Discord", base.OPEN_PROGRAM, "discord")

    def test_programmi(self):
        self.check("avvia Rainbow Six Siege", base.OPEN_PROGRAM, "rainbow six siege")
        self.check("apri rainbow 6", base.OPEN_PROGRAM, "rainbow six siege")
        self.check("per favore apri il blocco note", base.OPEN_PROGRAM, "blocco note")

    def test_link_copiato(self):
        # "apri link" apriva una ricerca Google della parola "link": ora apre il link copiato negli appunti
        from jarvis.skills.system import url_from_clipboard

        for phrase in ("apri link", "Jarvis, apri il link", "apri il link copiato", "apri quello che ho copiato",
                       "vai sul link che ho copiato"):
            intent = self.nlu.interpret(phrase.replace("Jarvis, ", ""))
            self.assertEqual((intent.name, intent.target), ("skill", "open_copied_link"), phrase)
        self.assertNotEqual(self.nlu.interpret("apri YouTube").target, "open_copied_link")
        self.assertEqual(url_from_clipboard("guarda https://example.com/a?b=1, bello"), "https://example.com/a?b=1")
        self.assertEqual(url_from_clipboard("www.youtube.com/watch?v=x"), "https://www.youtube.com/watch?v=x")
        self.assertEqual(url_from_clipboard("github.com/Dxveblud"), "https://github.com/Dxveblud")
        self.assertEqual(url_from_clipboard("https://www.amazon.com/dp/1"), "https://www.amazon.com/dp/1")
        for bad in ("", "ciao come stai", "C:\\Windows\\System32\\cmd.exe", "file:///C:/x.exe", "javascript:alert(1)",
                    "setup.exe", "documenti/foto.jpg", "mario@example.com"):
            self.assertIsNone(url_from_clipboard(bad), bad)

    def test_terminali(self):
        # Prima "apri PowerShell" finiva all'AI, che apriva il Blocco note e ci scriveva "PowerShell"
        self.check("apri PowerShell", base.OPEN_PROGRAM, "powershell")
        self.check("apri il terminale", base.OPEN_PROGRAM, "terminale")
        self.check("apri cmd", base.OPEN_PROGRAM, "prompt dei comandi")
        self.check("apri il prompt dei comandi", base.OPEN_PROGRAM, "prompt dei comandi")

    def test_siti(self):
        self.check("apri YouTube", base.OPEN_WEBSITE, "youtube")
        self.check("apri you tube.", base.OPEN_WEBSITE, "youtube")
        self.check("apri il sito di Twitch", base.OPEN_WEBSITE, "twitch")
        intent = self.check("apri repubblica.it", base.OPEN_WEBSITE)
        self.assertEqual(intent.params["url"], "https://repubblica.it")

    def test_errori_di_trascrizione(self):
        self.check("apri Discordd", base.OPEN_PROGRAM, "discord")
        self.check("apri Youtub", base.OPEN_WEBSITE, "youtube")

    def test_spegnimento(self):
        self.check("spegni il PC", base.SHUTDOWN)
        self.check("spegni il computer", base.SHUTDOWN)
        self.check("riavvia il pc", base.RESTART)
        self.check("annulla spegnimento", base.CANCEL_POWER)
        # "riavvia" non deve essere letto come "avvia"
        self.assertNotEqual(self.nlu.interpret("riavvia il computer").name, base.OPEN_PROGRAM)
        # "spegni" seguito da altro non e uno spegnimento
        intent = self.nlu.interpret("spegni la luce")
        self.assertTrue(intent is None or intent.name != base.SHUTDOWN)

    def test_uscita(self):
        self.check("esci", base.EXIT)
        self.check("termina", base.EXIT)
        self.check("spegni Jarvis", base.EXIT)

    def test_chiusura(self):
        self.check("chiudi Discord", base.CLOSE_PROGRAM, "discord")
        self.check("termina Spotify", base.CLOSE_PROGRAM, "spotify")  # non e "esci"
        self.check("esci da Steam", base.CLOSE_PROGRAM, "steam")
        self.check("spegni Spotify", base.CLOSE_PROGRAM, "spotify")
        self.check("spegni il PC", base.SHUTDOWN)  # "spegni" + pc resta spegnimento
        intent = self.check("chiudi Google", base.CLOSE_PROGRAM)
        self.assertEqual(intent.params.get("website"), "google")
        # "chiudi" sentito male da Whisper: non deve mai aprire, ma chiedere
        intent = self.check("che YouTube", base.CLARIFY)
        self.assertEqual(intent.params["say"], "YouTube")
        self.check("YouTube", base.OPEN_WEBSITE, "youtube")  # il nome da solo apre ancora
        self.check("chiude YouTube", base.CLOSE_PROGRAM)
        intent = self.check("chiudi pippo", base.CLOSE_PROGRAM)
        self.assertIsNone(intent.target)
        # "spegni la luce" non chiude niente e non spegne il PC
        intent = self.nlu.interpret("spegni la luce")
        self.assertTrue(intent is None or intent.name not in (base.SHUTDOWN, base.CLOSE_PROGRAM))

    def test_chiacchiere(self):
        topics = CONFIG["chat"]["topics"]

        def topic_of(phrase):
            intent = self.check(phrase, base.CHAT)
            return topics[intent.params["topic"]]["patterns"][0]

        self.assertEqual(topic_of("ciao"), "ciao")
        self.assertEqual(topic_of("come stai?"), "come stai")
        self.assertEqual(topic_of("che ore sono"), "che ore sono")
        self.assertEqual(topic_of("che ora è solo?"), "che ore sono")  # Whisper storto
        self.assertEqual(topic_of("grazie mille"), "grazie")
        self.assertEqual(topic_of("non bene"), "male")  # il pattern piu lungo vince su "bene"
        # Un comando resta un comando anche se contiene parole da chiacchiera
        self.check("apri youtube grazie", base.OPEN_WEBSITE, "youtube")

    def test_non_capito(self):
        self.assertIsNone(self.nlu.interpret("qual e il senso della vita"))


class WakeWordTests(unittest.TestCase):
    def setUp(self):
        self.assistant = Assistant(CONFIG, hear=lambda t: None, speaker=FakeSpeaker())

    def test_attivazione(self):
        self.assertEqual(self.assistant.split_wake_word("Jarvis, apri Discord."), (True, "apri discord"))
        self.assertEqual(self.assistant.split_wake_word("Ehi Jarvis apri YouTube"), (True, "apri youtube"))
        self.assertEqual(self.assistant.split_wake_word("Giarvis apri YouTube"), (True, "apri youtube"))
        self.assertEqual(self.assistant.split_wake_word("Jarvis."), (True, ""))
        self.assertEqual(self.assistant.split_wake_word("Ok Jarvis."), (True, ""))
        # Il saluto da solo diventa il comando: risponde "Ciao", non "Dimmi"
        self.assertEqual(self.assistant.split_wake_word("Ciao Jarvis."), (True, "ciao"))
        self.assertEqual(self.assistant.split_wake_word("Buongiorno Jarvis"), (True, "buongiorno"))

    def test_frasi_ignorate(self):
        self.assertEqual(self.assistant.split_wake_word("apri Discord"), (False, None))
        self.assertEqual(self.assistant.split_wake_word("Sottotitoli a cura di..."), (False, None))

    def test_conversazione(self):
        # "Ciao Jarvis" -> saluto con domanda -> risposta senza ridire "Jarvis" -> "esci"
        heard = iter(["Ciao Jarvis", "bene grazie", "Jarvis, esci"])
        speaker = SaidSpeaker()
        # Saluto fisso con domanda: le risposte vere sono scelte a caso
        topics = [dict(CONFIG["chat"]["topics"][0], replies=["Ciao {nome}! Come stai?"])] + CONFIG["chat"]["topics"][1:]
        cfg = dict(CONFIG, chat=dict(CONFIG["chat"], topics=topics))
        a = Assistant(cfg, hear=lambda t: next(heard, None), speaker=speaker)
        a.run()
        greeting, answer = speaker.said[1], speaker.said[2]
        self.assertTrue(greeting.endswith("?"), greeting)
        self.assertNotEqual(greeting, "Dimmi.")
        self.assertIn(answer, [r for t in CONFIG["chat"]["topics"] if "bene grazie" in t["patterns"]
                               for r in t["replies"]])
        self.assertTrue(speaker.said[-1].startswith("A presto"))  # a volte "A presto, signore."

    def test_ora(self):
        from datetime import datetime
        from jarvis.actions.chat import fill_placeholders
        cfg = {"user_name": ""}
        self.assertEqual(fill_placeholders("{ora}.", cfg, datetime(2026, 1, 1, 14, 5)), "Sono le 14 e 5.")
        self.assertEqual(fill_placeholders("{ora}.", cfg, datetime(2026, 1, 1, 1, 0)), "È l'una.")
        self.assertEqual(fill_placeholders("Ciao {nome}, eccomi.", cfg), "Ciao, eccomi.")
        self.assertEqual(fill_placeholders("Oggi è {data}.", cfg, datetime(2026, 11, 30, 9)),
                         "Oggi è lunedì 30 novembre.")

    def test_conferma(self):
        answers = iter(["Sì, procedi"])
        a = Assistant(CONFIG, hear=lambda t: next(answers), speaker=FakeSpeaker())
        self.assertTrue(a.confirm("Sicuro?"))
        answers = iter(["no aspetta"])
        a = Assistant(CONFIG, hear=lambda t: next(answers), speaker=FakeSpeaker())
        self.assertFalse(a.confirm("Sicuro?"))
        a = Assistant(CONFIG, hear=lambda t: None, speaker=FakeSpeaker())
        self.assertFalse(a.confirm("Sicuro?"))


if __name__ == "__main__":
    unittest.main()


class CatalogTest(unittest.TestCase):
    """Ogni comando del catalogo dell'AI deve essere capito dalle regole (l'AI parla con le regole)."""

    def test_new_catalog_commands_are_understood(self):
        from jarvis.nlu.ai import AIInterpreter

        prompt = AIInterpreter(CONFIG)._system_prompt()
        for part in ("Volume delle app", "Schermo:", "speed test", "analizza:", "Procedure imparate", "resoconto del canale",
                     "Mail:", "chiedi a Claude", "metti la voce", "modalità gioco"):
            self.assertIn(part, prompt)
        rules = RuleInterpreter(CONFIG)
        for command in ("alza il volume di discord", "metti spotify al 30", "cosa c'è sullo schermo", "leggimi questo errore",
                        "fai uno speed test", "analizza la rete", "analizza: il pc è lento", "che procedure conosci",
                        "fammi il resoconto del canale generale di oggi", "guardami le mail", "riassumimi le mail di oggi",
                        "chiedi a Claude come si scrive un test", "metti la voce William", "parla più lento",
                        "togli la conferma per Discord", "sposta la sfera in alto a destra", "nascondi i widget",
                        "disattiva l'avvio animato", "modalità gioco", "ascoltami per 60 secondi", "impara",
                        "apri il link"):
            intent = rules.interpret(command)
            self.assertIsNotNone(intent, command)
            self.assertEqual(intent.name, "skill", command)
