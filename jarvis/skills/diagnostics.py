"""Diagnosi di internet e speed test.

- "fai uno speed test", "quanto va internet": Speedtest CLI ufficiale di Ookla (speedtest.exe, uscita JSON,
  licenza accettata in automatico). Se manca, la prima volta si scarica in data/tools/.
- "ho problemi con internet", "analizza la rete": scheda di rete e cavo/Wi-Fi, IP e gateway, ping al router,
  poi a 1.1.1.1 e 8.8.8.8, DNS, e infine lo speed test. Jarvis spiega in 2-3 frasi dove sta il problema.
  Le azioni che cambiano qualcosa (svuotare la cache DNS, riavviare la scheda) solo dopo il tuo "si".
"""

import json
import logging
import re
import shutil
import subprocess
import urllib.request
import zipfile
from dataclasses import dataclass, field
from typing import Optional

from jarvis import events
from jarvis.actions.base import ActionResult
from jarvis.config import PROJECT_DIR
from jarvis.skills import skill

log = logging.getLogger(__name__)

TOOLS_DIR = PROJECT_DIR / "data" / "tools"
SPEEDTEST_URL = "https://install.speedtest.net/app/cli/ookla-speedtest-1.2.0-win64.zip"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
INTERNET_HOSTS = ("1.1.1.1", "8.8.8.8")


def run(cmd: list[str], timeout: float = 8) -> tuple[int, str]:
    """Esegue un comando di sola lettura; (codice, testo). Mai una shell: niente iniezioni."""
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)
    out = p.stdout or b""
    for enc in ("utf-8", "cp850", "cp1252"):  # la console di Windows non e sempre in UTF-8
        try:
            return p.returncode, out.decode(enc)
        except UnicodeDecodeError:
            continue
    return p.returncode, out.decode("utf-8", "replace")


def powershell(script: str, timeout: float = 10) -> tuple[int, str]:
    return run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout)


# ---------------------------------------------------------------------- #
# Speed test
# ---------------------------------------------------------------------- #
def speedtest_exe(download: bool = True) -> Optional[str]:
    local = TOOLS_DIR / "speedtest.exe"
    if local.exists():
        return str(local)
    found = shutil.which("speedtest")
    if found:
        return found
    if not download:
        return None
    TOOLS_DIR.mkdir(parents=True, exist_ok=True)
    archive = TOOLS_DIR / "speedtest.zip"
    log.info("Scarico Speedtest CLI di Ookla in %s", TOOLS_DIR)
    req = urllib.request.Request(SPEEDTEST_URL, headers={"User-Agent": "Jarvis"})
    with urllib.request.urlopen(req, timeout=60) as r:
        archive.write_bytes(r.read())
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if name.lower().endswith("speedtest.exe"):
                local.write_bytes(z.read(name))
    archive.unlink(missing_ok=True)
    return str(local) if local.exists() else None


def parse_speedtest(text: str) -> dict:
    """JSON di Ookla -> {"download": Mbps, "upload": Mbps, "ping": ms, "jitter": ms, "server": ..., "isp": ...}."""
    data = None
    for line in text.splitlines()[::-1]:  # l'ultima riga JSON e il risultato
        line = line.strip()
        if line.startswith("{"):
            try:
                data = json.loads(line)
                if data.get("type") == "result" or "download" in data:
                    break
            except ValueError:
                continue
    if not data or "download" not in data:
        raise ValueError("risultato dello speed test non leggibile")
    server = data.get("server", {})
    return {
        "download": round(data["download"]["bandwidth"] * 8 / 1e6, 1),
        "upload": round(data["upload"]["bandwidth"] * 8 / 1e6, 1),
        "ping": round(float(data.get("ping", {}).get("latency", 0))),
        "jitter": round(float(data.get("ping", {}).get("jitter", 0)), 1),
        "loss": data.get("packetLoss"),
        "server": ", ".join(x for x in (server.get("name"), server.get("location")) if x),
        "isp": data.get("isp", ""),
    }


def speed_test() -> dict:
    exe = speedtest_exe()
    if not exe:
        raise FileNotFoundError("speedtest.exe")
    code, out = run([exe, "--accept-license", "--accept-gdpr", "--format=json", "--progress=no"], timeout=120)
    if code != 0:
        raise RuntimeError(out.strip()[:200] or f"codice {code}")
    return parse_speedtest(out)


def say_speed(r: dict) -> str:
    def n(v) -> str:
        return f"{v:.0f}" if v >= 10 else f"{v:.1f}".replace(".", ",")

    return f"Download {n(r['download'])} megabit, upload {n(r['upload'])}, ping {r['ping']} millisecondi."


@skill("speedtest",
       r"(fai|fammi|lancia|avvia|esegui) (uno |lo |un )?(speed ?test|test (della|di) velocita|test della connessione)",
       r"speed ?test",
       r"(quanto|come) va (internet|la connessione|la rete)( adesso| ora)?",
       r"(quanto e|che) velocita (ha|ho|di) (internet|la connessione|la rete)")
def speedtest_skill(m, raw, ctx):
    if hasattr(ctx, "say"):
        ctx.say("Faccio lo speed test, ci vuole una ventina di secondi.")
    try:
        result = speed_test()
    except FileNotFoundError:
        return ActionResult(False, "Non riesco a scaricare lo speed test di Ookla.")
    except Exception as e:  # noqa: BLE001 - niente internet, server occupato
        log.warning("Speed test: %s", e)
        return ActionResult(False, "Lo speed test non è riuscito: forse internet non va. Vuoi che analizzi la rete? "
                                   "Dimmi: analizza la rete.")
    events.card("speedtest", **result)
    return ActionResult(True, say_speed(result))


# ---------------------------------------------------------------------- #
# Diagnosi
# ---------------------------------------------------------------------- #
@dataclass
class Check:
    key: str
    label: str
    ok: bool
    detail: str = ""


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)
    adapter: str = ""
    wifi: bool = False
    gateway: str = ""
    ip: str = ""
    speed: Optional[dict] = None

    def get(self, key: str) -> Optional[Check]:
        return next((c for c in self.checks if c.key == key), None)

    def ok(self, key: str) -> bool:
        c = self.get(key)
        return bool(c and c.ok)


def parse_ping(text: str) -> tuple[int, Optional[int]]:
    """(percentuale persa, media in ms) dall'output di ping di Windows, in italiano o in inglese."""
    loss = re.search(r"\((\d+)%", text)
    avg = re.search(r"(?:Medio|Media|Average)\s*=\s*(\d+)\s*ms", text, re.I)
    lost = int(loss.group(1)) if loss else 100
    return lost, int(avg.group(1)) if avg else None


def parse_ipconfig(text: str) -> tuple[str, str]:
    """(IPv4, gateway) della scheda attiva dall'output di ipconfig (italiano o inglese)."""
    ip = gw = ""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        low = line.lower()
        if not ip and ("ipv4" in low) and ":" in line:
            ip = line.split(":")[-1].strip().replace("(Preferenziale)", "").replace("(Preferred)", "").strip()
        if ("gateway predefinito" in low or "default gateway" in low) and ":" in line:
            value = line.split(":", 1)[1].strip()
            # Il gateway IPv4 puo stare sulla riga dopo (la prima e IPv6)
            candidates = [value] + [lines[j].strip() for j in range(i + 1, min(i + 3, len(lines)))]
            for c in candidates:
                if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", c):
                    gw = gw or c
                    break
    return ip, gw


def check_adapters(report: Report) -> None:
    code, out = powershell(
        "Get-NetAdapter | Where-Object Status -eq 'Up' | "
        "Select-Object Name,InterfaceDescription,MediaType,LinkSpeed | ConvertTo-Json -Compress", timeout=10)
    adapters = []
    if code == 0 and out.strip():
        try:
            data = json.loads(out)
            adapters = data if isinstance(data, list) else [data]
        except ValueError:
            pass
    # Le schede virtuali (VPN, Hyper-V, VirtualBox) non contano
    real = [a for a in adapters if not re.search(r"virtual|hyper-v|vpn|tap|loopback|vmware|wintun",
                                                 str(a.get("InterfaceDescription", "")), re.I)]
    if not real:
        report.checks.append(Check("adapter", "Scheda di rete", False, "nessuna scheda connessa"))
        return
    a = real[0]
    desc = f"{a.get('InterfaceDescription', '')} {a.get('MediaType', '')}"
    report.wifi = bool(re.search(r"wi-?fi|wireless|802\.11|wlan", desc, re.I))
    report.adapter = str(a.get("Name", ""))
    kind = "Wi-Fi" if report.wifi else "cavo"
    report.checks.append(Check("adapter", f"Scheda di rete ({kind})", True, str(a.get("LinkSpeed", ""))))


def check_ip(report: Report) -> None:
    code, out = run(["ipconfig"], timeout=6)
    report.ip, report.gateway = parse_ipconfig(out) if code == 0 else ("", "")
    if not report.ip or report.ip.startswith("169.254."):
        report.checks.append(Check("ip", "Indirizzo IP", False, report.ip or "nessuno"))
    else:
        report.checks.append(Check("ip", "Indirizzo IP", True, report.ip))
    report.checks.append(Check("gateway", "Router (gateway)", bool(report.gateway), report.gateway or "non trovato"))


def ping(host: str) -> tuple[int, Optional[int]]:
    code, out = run(["ping", "-n", "3", "-w", "1000", host], timeout=8)
    return parse_ping(out) if code in (0, 1) else (100, None)


def check_pings(report: Report) -> None:
    if report.gateway:
        lost, avg = ping(report.gateway)
        report.checks.append(Check("ping_router", "Ping al router", lost < 100, f"{lost}% persi" + (f", {avg} ms" if avg is not None else "")))
    for host in INTERNET_HOSTS:
        lost, avg = ping(host)
        report.checks.append(Check(f"ping_{host}", f"Ping a {host}", lost < 100,
                                   f"{lost}% persi" + (f", {avg} ms" if avg is not None else "")))


def check_dns(report: Report) -> None:
    code, out = run(["nslookup", "www.google.com"], timeout=6)
    ok = code == 0 and len(re.findall(r"(?:Address|Indirizzo|Addresses|Indirizzi)", out)) >= 2
    report.checks.append(Check("dns", "DNS", ok, "risolve i nomi" if ok else "non risolve i nomi"))


def internet_ok(report: Report) -> bool:
    return any(report.ok(f"ping_{h}") for h in INTERNET_HOSTS)


def diagnose(with_speed: bool = True) -> Report:
    report = Report()
    check_adapters(report)
    if report.ok("adapter"):
        check_ip(report)
        check_pings(report)
        if internet_ok(report):
            check_dns(report)
    if with_speed and internet_ok(report) and report.ok("dns"):
        try:
            report.speed = speed_test()
            report.checks.append(Check("speed", "Speed test", True, say_speed(report.speed)))
        except Exception as e:  # noqa: BLE001
            report.checks.append(Check("speed", "Speed test", False, str(e)[:80]))
    return report


def verdict(report: Report) -> tuple[str, Optional[str]]:
    """(spiegazione a voce in 2-3 frasi, azione proposta: "flushdns" | "restart_adapter" | None)."""
    if not report.ok("adapter"):
        return ("Nessuna scheda di rete è connessa. Controlla che il cavo sia inserito o che il Wi-Fi sia acceso "
                "e collegato alla tua rete.", None)
    if not report.ok("ip"):
        return ("La scheda è connessa ma il PC non riceve un indirizzo dal router. "
                "Di solito si risolve riavviando la scheda di rete, o il router.", "restart_adapter")
    if report.gateway and not report.ok("ping_router"):
        where = "Il Wi-Fi potrebbe essere debole o disconnesso" if report.wifi else "Controlla il cavo di rete"
        return (f"Il PC non riesce a parlare con il router. {where}. "
                "Posso provare a riavviare la scheda di rete.", "restart_adapter")
    if not internet_ok(report):
        return ("Il router risponde, ma internet no: il problema è nel router o nel tuo operatore. "
                "Prova a spegnere e riaccendere il router; se non basta, è un guasto della linea.", None)
    if not report.ok("dns"):
        return ("Internet funziona ma i nomi dei siti non vengono risolti: è un problema di DNS. "
                "Posso svuotare la cache DNS; se non basta, imposta come DNS 1.1.1.1.", "flushdns")
    pings = [c for c in report.checks if c.key.startswith("ping_") and c.key != "ping_router"]
    lossy = [c for c in pings if re.match(r"([1-9]\d*)% persi", c.detail)]
    if lossy:
        return ("La connessione funziona ma perde dei pacchetti, per questo può sembrare lenta. "
                + ("Avvicinati al router o prova col cavo." if report.wifi else "Riavvia il router."), None)
    if report.speed:
        s = report.speed
        base = f"La connessione è a posto. {say_speed(s)}"
        if s["download"] < 10:
            tip = " È piuttosto lenta: " + ("col Wi-Fi prova ad avvicinarti al router o usa il cavo." if report.wifi
                                             else "controlla se qualcosa sta scaricando, o riavvia il router.")
            return base + tip, None
        return base, None
    return "La connessione sembra a posto: router, internet e DNS rispondono.", None


def flush_dns() -> str:
    code, _ = run(["ipconfig", "/flushdns"], timeout=10)
    return "Cache DNS svuotata. Riprova adesso." if code == 0 else "Non sono riuscito a svuotare la cache DNS."


def restart_adapter(name: str) -> str:
    if not name or not re.fullmatch(r"[\w .\-()]+", name):
        return "Non so quale scheda riavviare."
    code, out = powershell(f"Restart-NetAdapter -Name '{name}' -Confirm:$false", timeout=30)
    if code == 0:
        return f"Ho riavviato la scheda {name}. Dammi qualche secondo per riconnettermi."
    if "access" in out.lower() or "accesso" in out.lower():
        return "Per riavviare la scheda servono i permessi di amministratore: avvia Jarvis come amministratore."
    return "Non sono riuscito a riavviare la scheda di rete."


@skill("network_diagnose",
       r"(ho |c e un |ci sono )?(problemi|problema) (con|di|a|alla|col) (internet|la rete|la connessione|il wifi|il wi fi)",
       r"(analizza|controlla|verifica|diagnostica) (la )?(rete|connessione|internet|wifi|wi fi)",
       r"internet (va lento|e lento|non va|non funziona|e lenta|va piano|non mi va)",
       r"(non mi va|non va|non funziona) (internet|la rete|la connessione|il wifi)",
       r"(perche|come mai) internet (e lento|va lento|non va)")
def network_diagnose(m, raw, ctx):
    if hasattr(ctx, "say"):
        ctx.say("Controllo la rete, un attimo.")
    report = diagnose(with_speed=True)
    text, action = verdict(report)
    events.card("network", checks=[{"label": c.label, "ok": c.ok, "detail": c.detail} for c in report.checks],
                verdict=text)
    if report.speed:
        events.card("speedtest", **report.speed)
    if action == "flushdns":
        return ActionResult(True, text + " Vuoi che lo faccia?", follow_up=True, on_yes=flush_dns)
    if action == "restart_adapter" and report.adapter:
        adapter = report.adapter
        return ActionResult(True, text + " Lo faccio?", follow_up=True, on_yes=lambda: restart_adapter(adapter))
    return ActionResult(True, text)


@skill("flush_dns",
       r"(svuota|pulisci|resetta|azzera) (la )?(cache )?(dei )?dns( cache)?")
def flush_dns_skill(m, raw, ctx):
    # Cambia qualcosa: sempre col tuo si
    if not ctx.confirm("Svuoto la cache DNS? Rispondi sì o no."):
        return ActionResult(True, "Va bene, lascio stare.")
    return ActionResult(True, flush_dns())
