"""Test delle abilita: quale frase va a quale abilita, e i calcoli/le durate (niente internet, niente tasti)."""

import unittest
from datetime import datetime

from jarvis import skills
from jarvis.config import load_config
from jarvis.nlu.rules import RuleInterpreter
from jarvis.skills.mathx import _eval, _to_expression
from jarvis.utils.numbers import parse_clock, parse_duration, word_to_number

import ast

CONFIG = load_config(personal=False)

EXPECTED = {
    "volume_set": ["metti il volume al 30", "volume al 50 per cento", "imposta il volume a venti", "volume 40"],
    "volume_up": ["alza il volume", "alza il volume di 20", "aumenta il volume", "più forte", "alza"],
    "volume_down": ["abbassa il volume", "abbassa il volume di 10 per cento", "più piano", "abbassalo"],
    "volume_mute": ["muta il pc", "togli l'audio", "smuta il computer"],
    "media_next": ["prossima canzone", "canzone successiva", "salta canzone", "skip", "metti la prossima"],
    "media_prev": ["canzone precedente", "torna alla canzone di prima"],
    "media_toggle": ["metti in pausa la musica", "ferma la musica", "riprendi la musica", "pausa spotify"],
    "lock": ["blocca il pc", "blocca lo schermo", "blocca il computer"],
    "sleep": ["metti il pc in sospensione", "vai in standby"],
    "screenshot": ["fai uno screenshot", "cattura lo schermo", "screenshot"],
    "show_desktop": ["mostra il desktop", "riduci tutto"],
    "switch_window": ["cambia finestra", "finestra successiva"],
    "close_window": ["chiudi questa finestra", "chiudi la finestra"],
    "open_folder": ["apri la cartella download", "apri i download", "apri la cartella dei documenti", "apri le immagini"],
    "open_settings": ["apri le impostazioni del bluetooth", "apri le impostazioni audio", "apri le impostazioni dello schermo"],
    "empty_bin": ["svuota il cestino"],
    "battery": ["quanta batteria ho", "batteria"],
    "ram": ["quanta ram sto usando", "uso della ram"],
    "cpu": ["uso della cpu", "come va il processore"],
    "disk": ["quanto spazio libero ho", "spazio libero"],
    "uptime": ["da quanto è acceso il pc"],
    "ip": ["che ip ho", "qual è il mio indirizzo ip"],
    "gpu": ["temperatura della scheda video", "come sta la gpu"],
    "timer": ["timer di 5 minuti", "imposta un timer di dieci minuti", "metti un timer da un'ora e mezza", "fai partire un timer di 30 secondi"],
    "reminder": ["ricordami tra 20 minuti di chiamare Marco", "ricordami alle 18 di comprare il pane", "avvisami tra un'ora che devo uscire"],
    "alarm": ["metti una sveglia alle 7", "svegliami alle 7 e mezza", "sveglia tra 10 minuti"],
    "list_timers": ["che timer ho", "quanto manca", "quali promemoria ho"],
    "cancel_timers": ["cancella il timer", "annulla tutti i promemoria", "ferma la sveglia"],
    "stopwatch_start": ["avvia il cronometro", "fai partire il cronometro"],
    "stopwatch_stop": ["ferma il cronometro", "quanto segna il cronometro"],
    "calc": ["quanto fa 25 per 4", "quanto fa cinque per tre", "calcola 144 diviso 12", "quanto fa il 20 per cento di 150", "quanto fa radice quadrata di 81"],
    "convert": ["quanti chilometri sono 10 miglia", "converti 100 dollari in euro", "converti 30 gradi in fahrenheit", "5 chili in libbre"],
    "weather": ["che tempo fa", "che tempo fa a Milano", "meteo di Roma", "che tempo fa domani a Napoli", "piove domani", "quanti gradi ci sono"],
    "wikipedia": ["chi è Leonardo da Vinci", "cos'è un buco nero", "parlami di Napoleone", "dimmi qualcosa su Roma"],
    "news": ["ultime notizie", "dimmi le notizie di oggi", "notizie di sport", "cosa succede nel mondo"],
    "translate": ["come si dice buongiorno in inglese", "traduci ti voglio bene in spagnolo", "traduci in francese ho fame"],
    "translate_clipboard": ["traduci gli appunti", "traduci il messaggio copiato in inglese"],
    "date_today": ["che giorno è oggi", "quanti ne abbiamo"],
    "note_add": ["prendi nota che devo comprare il latte", "segna di chiamare la banca"],
    "note_read": ["leggimi le note"],
    "note_clear": ["cancella le note"],
    "clipboard_read": ["leggimi gli appunti", "cosa ho copiato"],
    "dictate": ["scrivi qui ciao come stai", "detta ci vediamo dopo"],
    "copy_paste": ["copia", "incolla", "seleziona tutto"],
    "coin": ["lancia una moneta", "testa o croce"],
    "dice": ["lancia un dado", "tira due dadi"],
    "random_number": ["dammi un numero a caso tra 1 e 10", "dimmi un numero"],
    "choose": ["scegli tra pizza e sushi"],
    "spell": ["come si scrive ciao", "sillaba Jarvis"],
    "days_until": ["quanti giorni mancano a natale", "quanti giorni mancano a pasqua"],
}

# Frasi che NON devono finire nelle abilita (sono di altri moduli)
NOT_SKILLS = ["apri YouTube", "metti in pausa", "blocca", "stop", "ferma", "chiudi Discord", "spegni il pc",
              "che ore sono", "ciao", "cerca lofi su YouTube", "scrivi ciao a tutti", "apri il primo video",
              "muta il microfono", "come stai", "chi sei", "cosa sai fare", "apri le impostazioni",
              "scorri giù", "avanti", "riprendi", "cosa dice", "quanto è lontano Roma"]


class SkillRoutingTests(unittest.TestCase):
    def test_frasi(self):
        for name, phrases in EXPECTED.items():
            for phrase in phrases:
                intent = skills.match(phrase)
                self.assertIsNotNone(intent, f"{phrase!r} -> niente (atteso {name})")
                self.assertEqual(intent.target, name, phrase)

    def test_non_rubano_altri_comandi(self):
        for phrase in NOT_SKILLS:
            intent = skills.match(phrase)
            self.assertIsNone(intent, f"{phrase!r} -> {intent and intent.target}")

    def test_comandi_vecchi_intatti(self):
        nlu = RuleInterpreter(CONFIG)
        self.assertEqual(nlu.interpret("apri Discord").name, "open_program")
        self.assertEqual(nlu.interpret("che ore sono").name, "chat")
        self.assertEqual(nlu.interpret("metti in pausa").name, "browser_task")
        self.assertEqual(nlu.interpret("spegni il pc").name, "shutdown")
        self.assertEqual(nlu.interpret("alza il volume").name, "skill")

    def test_conteggio(self):
        n_skills, n_patterns = skills.count()
        self.assertGreaterEqual(n_skills, 45)


class NumberTests(unittest.TestCase):
    def test_parole(self):
        for word, n in [("ventitre", 23), ("ventotto", 28), ("trentuno", 31), ("cento", 100), ("duecentocinquanta", 250),
                        ("mille", 1000), ("duemila", 2000), ("diciassette", 17), ("quarantadue", 42)]:
            self.assertEqual(word_to_number(word), n, word)

    def test_durate(self):
        for text, s in [("5 minuti", 300), ("cinque minuti", 300), ("un'ora e mezza", 5400), ("mezz'ora", 1800),
                        ("un quarto d'ora", 900), ("1 ora e 20 minuti", 4800), ("30 secondi", 30), ("due ore", 7200)]:
            self.assertEqual(parse_duration(text), s, text)

    def test_orari(self):
        now = datetime(2026, 12, 1, 10, 0)
        self.assertEqual(parse_clock("alle 18", now), datetime(2026, 12, 1, 18, 0))
        self.assertEqual(parse_clock("alle 7 e mezza", now), datetime(2026, 12, 2, 7, 30))
        self.assertEqual(parse_clock("alle 18:45", now), datetime(2026, 12, 1, 18, 45))
        self.assertEqual(parse_clock("alle sette e un quarto di sera", now), datetime(2026, 12, 1, 19, 15))
        self.assertEqual(parse_clock("domani alle 9", now), datetime(2026, 12, 2, 9, 0))

    def test_calcoli(self):
        for text, value in [("25 per 4", 100), ("cinque per tre", 15), ("144 diviso 12", 12),
                            ("il 20 per cento di 150", 30), ("radice quadrata di 81", 9), ("2 elevato a 10", 1024),
                            ("10 più 5 meno 3", 12)]:
            self.assertAlmostEqual(_eval(ast.parse(_to_expression(text), mode="eval")), value, msg=text)


if __name__ == "__main__":
    unittest.main()
