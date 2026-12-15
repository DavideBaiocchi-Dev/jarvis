"""Test della diagnosi di rete e dello speed test, con output veri di Windows (italiano e inglese)."""

import json
import unittest
from unittest import mock

from jarvis import skills
from jarvis.skills import diagnostics as d

PING_IT = """
Esecuzione di Ping 192.168.1.1 con 32 byte di dati:
Risposta da 192.168.1.1: byte=32 durata=2ms TTL=64
Statistiche Ping per 192.168.1.1:
    Pacchetti: Trasmessi = 3, Ricevuti = 3,
    Persi = 0 (0% persi),
Tempo approssimativo percorsi andata/ritorno in millisecondi:
    Minimo = 1ms, Massimo = 3ms, Medio = 2ms
"""
PING_EN_LOSS = """
Ping statistics for 1.1.1.1:
    Packets: Sent = 3, Received = 2, Lost = 1 (33% loss),
Approximate round trip times in milli-seconds:
    Minimum = 14ms, Maximum = 20ms, Average = 17ms
"""
PING_DOWN = """
Richiesta scaduta.
Statistiche Ping per 8.8.8.8:
    Pacchetti: Trasmessi = 3, Ricevuti = 0,
    Persi = 3 (100% persi),
"""
IPCONFIG_IT = """
Scheda Ethernet Ethernet:

   Suffisso DNS specifico per connessione:
   Indirizzo IPv6 locale rispetto al collegamento . : fe80::1c2d%12
   Indirizzo IPv4. . . . . . . . . . . . : 192.168.1.42
   Subnet mask . . . . . . . . . . . . . : 255.255.255.0
   Gateway predefinito . . . . . . . . . : fe80::1%12
                                           192.168.1.1
"""
IPCONFIG_EN = """
Wireless LAN adapter Wi-Fi:
   IPv4 Address. . . . . . . . . . . : 10.0.0.7(Preferred)
   Default Gateway . . . . . . . . . : 10.0.0.1
"""
SPEEDTEST_JSON = json.dumps({
    "type": "result", "ping": {"jitter": 1.24, "latency": 11.8},
    "download": {"bandwidth": 12_500_000}, "upload": {"bandwidth": 2_500_000},
    "packetLoss": 0, "isp": "Fastweb", "server": {"name": "Wind Tre", "location": "Milano"},
})


class ParseTest(unittest.TestCase):
    def test_ping(self):
        self.assertEqual(d.parse_ping(PING_IT), (0, 2))
        self.assertEqual(d.parse_ping(PING_EN_LOSS), (33, 17))
        self.assertEqual(d.parse_ping(PING_DOWN), (100, None))
        self.assertEqual(d.parse_ping(""), (100, None))

    def test_ipconfig(self):
        self.assertEqual(d.parse_ipconfig(IPCONFIG_IT), ("192.168.1.42", "192.168.1.1"))
        self.assertEqual(d.parse_ipconfig(IPCONFIG_EN), ("10.0.0.7", "10.0.0.1"))

    def test_speedtest(self):
        r = d.parse_speedtest('{"type":"log","message":"x"}\n' + SPEEDTEST_JSON)
        self.assertEqual(r["download"], 100.0)
        self.assertEqual(r["upload"], 20.0)
        self.assertEqual(r["ping"], 12)
        self.assertEqual(r["server"], "Wind Tre, Milano")
        self.assertIn("Download 100 megabit", d.say_speed(r))
        with self.assertRaises(ValueError):
            d.parse_speedtest("errore")


def report(*checks, wifi=False, speed=None, adapter="Ethernet", gateway="192.168.1.1"):
    r = d.Report(adapter=adapter, wifi=wifi, gateway=gateway, speed=speed)
    r.checks = [d.Check(k, k, ok, detail) for k, ok, detail in checks]
    return r


ALL_OK = [("adapter", True, ""), ("ip", True, ""), ("gateway", True, ""), ("ping_router", True, "0% persi, 2 ms"),
          ("ping_1.1.1.1", True, "0% persi, 12 ms"), ("ping_8.8.8.8", True, "0% persi, 13 ms"), ("dns", True, "")]


class VerdictTest(unittest.TestCase):
    def with_changes(self, **changes):
        checks = [(k, changes.get(k, (ok, det))[0], changes.get(k, (ok, det))[1]) for k, ok, det in ALL_OK]
        return checks

    def test_no_adapter(self):
        text, action = d.verdict(report(("adapter", False, "")))
        self.assertIn("cavo", text)
        self.assertIsNone(action)

    def test_router_unreachable_wifi(self):
        text, action = d.verdict(report(*self.with_changes(ping_router=(False, "100% persi")), wifi=True))
        self.assertIn("Wi-Fi", text)
        self.assertEqual(action, "restart_adapter")

    def test_isp_down(self):
        text, action = d.verdict(report(*self.with_changes(**{"ping_1.1.1.1": (False, "100% persi"),
                                                             "ping_8.8.8.8": (False, "100% persi")})))
        self.assertIn("operatore", text)
        self.assertIsNone(action)

    def test_dns(self):
        text, action = d.verdict(report(*self.with_changes(dns=(False, ""))))
        self.assertIn("DNS", text)
        self.assertEqual(action, "flushdns")

    def test_no_dhcp(self):
        text, action = d.verdict(report(("adapter", True, ""), ("ip", False, "169.254.3.4")))
        self.assertEqual(action, "restart_adapter")

    def test_all_ok_slow(self):
        speed = {"download": 4.2, "upload": 1.0, "ping": 30}
        text, _ = d.verdict(report(*ALL_OK, wifi=True, speed=speed))
        self.assertIn("a posto", text)
        self.assertIn("lenta", text)

    def test_packet_loss(self):
        text, _ = d.verdict(report(*self.with_changes(**{"ping_1.1.1.1": (True, "33% persi, 17 ms")})))
        self.assertIn("pacchetti", text)


class Ctx:
    def __init__(self, answer=False):
        self.answer = answer
        self.asked = []
        self.config = {}

    def confirm(self, q):
        self.asked.append(q)
        return self.answer

    def say(self, t):
        pass


class SkillTest(unittest.TestCase):
    def test_phrases(self):
        cases = {"fai uno speed test": "speedtest", "speed test": "speedtest", "quanto va internet": "speedtest",
                 "ho problemi con internet": "network_diagnose", "analizza la rete": "network_diagnose",
                 "internet va lento": "network_diagnose", "controlla la connessione": "network_diagnose",
                 "svuota la cache dns": "flush_dns"}
        for text, name in cases.items():
            intent = skills.match(text)
            self.assertEqual(intent.target if intent else None, name, text)

    def test_flush_needs_yes(self):
        ctx = Ctx(answer=False)
        with mock.patch.object(d, "run") as run:
            skills.run(skills.match("svuota la cache dns"), ctx)
        run.assert_not_called()
        self.assertEqual(len(ctx.asked), 1)

    def test_diagnose_dns_problem_offers_flush_but_does_not_run_it(self):
        outputs = {
            "powershell": (0, json.dumps({"Name": "Ethernet", "InterfaceDescription": "Intel Ethernet", "MediaType": "802.3", "LinkSpeed": "1 Gbps"})),
            "ipconfig": (0, IPCONFIG_IT),
            "ping": (0, PING_IT),
            "nslookup": (1, "*** Timeout"),
        }
        calls = []

        def fake_run(cmd, timeout=8):
            calls.append(cmd)
            return outputs[cmd[0]]

        with mock.patch.object(d, "run", side_effect=fake_run):
            result = skills.run(skills.match("ho problemi con internet"), Ctx())
        self.assertIn("DNS", result.message)
        self.assertIsNotNone(result.on_yes)
        self.assertNotIn(["ipconfig", "/flushdns"], calls, "niente modifiche senza il tuo si")
        with mock.patch.object(d, "run", return_value=(0, "")) as run:
            self.assertIn("svuotata", result.on_yes())
        run.assert_called_once_with(["ipconfig", "/flushdns"], timeout=10)

    def test_speedtest_skill(self):
        with mock.patch.object(d, "speed_test", return_value=d.parse_speedtest(SPEEDTEST_JSON)):
            result = skills.run(skills.match("fai uno speed test"), Ctx())
        self.assertIn("Download 100", result.message)

    def test_restart_adapter_rejects_weird_names(self):
        with mock.patch.object(d, "powershell") as ps:
            self.assertIn("Non so", d.restart_adapter("Eth'; Remove-Item C:\\ -Recurse; '"))
        ps.assert_not_called()


if __name__ == "__main__":
    unittest.main()
