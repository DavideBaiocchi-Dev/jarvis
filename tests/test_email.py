"""Test di Gmail con un finto servizio di Google: lettura, riassunto, risposta e scrittura solo col si."""

import base64
import copy
import email
import unittest
from unittest import mock

from jarvis import skills
from jarvis.actions import email as mail
from jarvis.config import load_config

CONFIG = load_config(personal=False)


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


MESSAGES = {
    "m1": {"id": "m1", "threadId": "t1", "labelIds": ["INBOX", "UNREAD", "IMPORTANT"], "snippet": "Domani alle 9",
           "payload": {"headers": [{"name": "From", "value": "Marco Rossi <marco@example.com>"},
                                   {"name": "Subject", "value": "Riunione"},
                                   {"name": "Message-ID", "value": "<abc@mail>"}],
                       "mimeType": "multipart/alternative",
                       "parts": [{"mimeType": "text/plain", "body": {"data": b64("Ciao, domani riunione alle 9. Ci sei?\n\n> vecchio testo citato")}}]}},
    "m2": {"id": "m2", "threadId": "t2", "labelIds": ["INBOX", "UNREAD"], "snippet": "Il tuo ordine",
           "payload": {"headers": [{"name": "From", "value": "Amazon <ship@amazon.it>"}, {"name": "Subject", "value": "Ordine spedito"}],
                       "mimeType": "text/html", "body": {"data": b64("<p>Il tuo <b>ordine</b> è partito.</p><style>x{}</style>")}}},
}


class Call:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class FakeGmail:
    def __init__(self):
        self.queries = []
        self.sent = []

    def users(self):
        return self

    def messages(self):
        return self

    def list(self, userId, q, maxResults):
        self.queries.append(q)
        ids = ["m1", "m2"] if "unread" in q or "newer_than:1d" in q else (["m1"] if "marco" in q.lower() else [])
        return Call({"messages": [{"id": i} for i in ids][:maxResults]})

    def get(self, userId, id, format, metadataHeaders=None):
        return Call(copy.deepcopy(MESSAGES[id]))

    def send(self, userId, body):
        self.sent.append(body)
        return Call({"id": "sent"})


class Ctx:
    def __init__(self, answer=True, confirm_on=True):
        self.config = dict(CONFIG, confirmations=dict(CONFIG["confirmations"], email_send=confirm_on),
                           email={"contacts": {"mamma": "mamma@example.com"}})
        self.answer = answer
        self.asked = []
        self.interpreter = type("I", (), {"ai": None})()

    def confirm(self, q):
        self.asked.append(q)
        return self.answer

    def say(self, t):
        pass


class GmailTest(unittest.TestCase):
    def setUp(self):
        self.gmail = FakeGmail()
        p = mock.patch.object(mail, "service", return_value=self.gmail)
        p.start()
        self.addCleanup(p.stop)
        mail._last.clear()

    def run_phrase(self, text, ctx=None):
        intent = skills.match(text)
        self.assertIsNotNone(intent, text)
        return intent.target, skills.run(intent, ctx or Ctx())

    def test_phrases(self):
        cases = {"guardami le mail": "mail_check", "ho nuove mail?": "mail_check", "controlla la posta": "mail_check",
                 "mi è arrivato qualcosa da Marco?": "mail_from", "leggimi l'ultima mail di Marco": "mail_read_last",
                 "riassumimi le mail di oggi": "mail_today", "ci sono mail importanti?": "mail_important",
                 "scrivi una mail a mamma: arrivo alle 8": "mail_write"}
        for text, name in cases.items():
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, name, text)

    def test_check_unread(self):
        name, result = self.run_phrase("guardami le mail")
        self.assertIn("Hai 2 mail nuove", result.message)
        self.assertIn("Marco Rossi: Riunione", result.message)
        self.assertIn("is:unread", self.gmail.queries[0])

    def test_read_last_strips_quotes_and_html(self):
        _, result = self.run_phrase("leggimi l'ultima mail di Marco")
        self.assertIn("riunione alle 9", result.message)
        self.assertNotIn("vecchio testo", result.message)
        self.assertEqual(mail.body_text(MESSAGES["m2"]["payload"]), "Il tuo ordine è partito.")

    def test_reply_needs_yes_and_uses_only_my_words(self):
        self.assertIsNone(skills.match("rispondi dicendo che ci sono"), "senza una mail letta non si risponde")
        self.run_phrase("leggimi l'ultima mail di Marco")
        ctx = Ctx(answer=False)
        _, result = self.run_phrase("rispondi dicendo che ci sono, a domani", ctx)
        self.assertEqual(self.gmail.sent, [])
        self.assertIn("Ci sono, a domani.", ctx.asked[0], "Jarvis legge il testo prima di inviare")
        ctx = Ctx(answer=True)
        _, result = self.run_phrase("rispondi dicendo che ci sono, a domani", ctx)
        self.assertEqual(len(self.gmail.sent), 1)
        sent = email.message_from_bytes(base64.urlsafe_b64decode(self.gmail.sent[0]["raw"]))
        self.assertEqual(sent["To"], "marco@example.com")
        self.assertEqual(sent["Subject"], "Re: Riunione")
        self.assertEqual(sent["In-Reply-To"], "<abc@mail>")
        self.assertEqual(sent.get_payload().strip(), "Ci sono, a domani.")
        self.assertEqual(self.gmail.sent[0]["threadId"], "t1")

    def test_write_to_contact(self):
        ctx = Ctx(answer=True)
        _, result = self.run_phrase("scrivi una mail a mamma: arrivo alle 8 per cena", ctx)
        sent = email.message_from_bytes(base64.urlsafe_b64decode(self.gmail.sent[0]["raw"]))
        self.assertEqual(sent["To"], "mamma@example.com")
        self.assertEqual(sent.get_payload().strip(), "Arrivo alle 8 per cena.")
        self.assertEqual(sent["Subject"], "Arrivo alle 8 per cena")
        self.assertIn("inviata", result.message)

    def test_confirmation_off_sends_directly(self):
        ctx = Ctx(answer=False, confirm_on=False)
        self.run_phrase("scrivi una mail a mamma: ciao", ctx)
        self.assertEqual(ctx.asked, [])
        self.assertEqual(len(self.gmail.sent), 1)

    def test_unknown_contact(self):
        _, result = self.run_phrase("scrivi una mail a Gandalf: ciao", Ctx())
        self.assertFalse(result.success)
        self.assertEqual(self.gmail.sent, [])

    def test_not_configured(self):
        with mock.patch.object(mail, "service", side_effect=mail.GmailNotConfigured("manca google_credentials.json")):
            _, result = self.run_phrase("guardami le mail")
        self.assertIn("non è collegato", result.message)


class TextTest(unittest.TestCase):
    def test_dictated(self):
        self.assertEqual(mail.dictated("che arrivo alle 9"), "Arrivo alle 9.")
        self.assertEqual(mail.dictated("va bene!"), "Va bene!")
        self.assertEqual(mail.dictated(""), "")

    def test_text_after_does_not_cut_names(self):
        self.assertEqual(mail._text_after("scrivi una mail a Michele: ci vediamo", "ci vediamo").strip(), "ci vediamo")
        self.assertEqual(mail._text_after("rispondi dicendo che arrivo", "che arrivo"), "che arrivo")

    def test_address_spelled(self):
        self.assertEqual(mail.resolve_address("luca chiocciola example punto com", {}), "luca@example.com")

    def test_secrets_not_in_repo_paths(self):
        self.assertEqual(mail.CREDENTIALS_PATH.parent.name, "data")
        self.assertEqual(mail.TOKEN_PATH.parent.name, "data")


if __name__ == "__main__":
    unittest.main()
