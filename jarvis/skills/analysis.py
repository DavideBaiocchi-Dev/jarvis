"""Modalita analisi: "perché il PC è lento?", "analizza il PC", "perché mi crasha il gioco?".

Il cervello AI sceglie e combina dei controlli da una LISTA FISSA di comandi di sola lettura
(systeminfo, processi, rete, disco, RAM, temperature, errori recenti, speed test...), Jarvis li esegue,
l'AI legge l'output e risponde a voce con la causa probabile e cosa fare.

Sicurezza:
- l'AI sceglie solo un nome dalla lista (WHITELIST); il comando vero lo scrive Jarvis, non l'AI;
- nessun comando fuori lista viene eseguito: se l'AI ne chiede uno, Jarvis lo ignora e lo dice;
- l'unico parametro (host per ping/nslookup) e controllato con un'espressione regolare;
- niente shell (subprocess con lista di argomenti), timeout brevi, output troncato.
Senza AI si usano dei controlli predefiniti e un riassunto a regole.
"""

import logging
import re
from dataclasses import dataclass
from typing import Callable, Optional

from jarvis import events
from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.skills.diagnostics import powershell, run

log = logging.getLogger(__name__)
HOST_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$")
MAX_OUTPUT = 1800
MAX_CHECKS = 6


@dataclass(frozen=True)
class Probe:
    description: str
    runner: Callable[[Optional[str]], tuple[int, str]]
    needs_host: bool = False


def _ps(script: str, timeout: float = 15) -> Callable[[Optional[str]], tuple[int, str]]:
    return lambda _arg: powershell(script, timeout)


def _cmd(args: list[str], timeout: float = 15) -> Callable[[Optional[str]], tuple[int, str]]:
    return lambda _arg: run(args, timeout)


def _host_cmd(prefix: list[str], timeout: float = 10) -> Callable[[Optional[str]], tuple[int, str]]:
    def runner(host: Optional[str]) -> tuple[int, str]:
        host = host or "1.1.1.1"
        if not HOST_RE.match(host):
            return -1, "host non valido"
        return run([*prefix, host], timeout)

    return runner


def _speedtest(_arg: Optional[str]) -> tuple[int, str]:
    from jarvis.skills import diagnostics

    try:
        r = diagnostics.speed_test()
        return 0, diagnostics.say_speed(r)
    except Exception as e:  # noqa: BLE001
        return -1, f"speed test non riuscito: {e}"


TOP = "Select-Object -First 12 Name,Id,@{n='CPU_s';e={[math]::Round($_.CPU,1)}},@{n='RAM_MB';e={[math]::Round($_.WorkingSet64/1MB)}}"
WHITELIST: dict[str, Probe] = {
    "systeminfo": Probe("informazioni generali su Windows e hardware (systeminfo)", _cmd(["systeminfo"], 30)),
    "processes_cpu": Probe("i processi che usano piu CPU (tasklist)",
                           _ps(f"Get-Process | Sort-Object CPU -Descending | {TOP} | Format-Table -AutoSize | Out-String -Width 160")),
    "processes_ram": Probe("i processi che usano piu RAM (tasklist)",
                           _ps(f"Get-Process | Sort-Object WorkingSet64 -Descending | {TOP} | Format-Table -AutoSize | Out-String -Width 160")),
    "cpu": Probe("carico attuale e modello del processore",
                 _ps("Get-CimInstance Win32_Processor | Select-Object Name,LoadPercentage,NumberOfCores,MaxClockSpeed | Format-List | Out-String")),
    "ram": Probe("RAM totale e libera",
                 _ps("Get-CimInstance Win32_OperatingSystem | Select-Object @{n='TotaleGB';e={[math]::Round($_.TotalVisibleMemorySize/1MB,1)}},"
                     "@{n='LiberaGB';e={[math]::Round($_.FreePhysicalMemory/1MB,1)}} | Format-List | Out-String")),
    "disk": Probe("spazio sui dischi",
                  _ps("Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | Select-Object DeviceID,"
                      "@{n='TotaleGB';e={[math]::Round($_.Size/1GB)}},@{n='LiberoGB';e={[math]::Round($_.FreeSpace/1GB)}} | Format-Table | Out-String")),
    "disk_health": Probe("stato di salute dei dischi fisici",
                         _ps("Get-PhysicalDisk | Select-Object FriendlyName,MediaType,HealthStatus,OperationalStatus | Format-Table | Out-String")),
    "temperatures": Probe("temperature (scheda madre se disponibile, e scheda video NVIDIA)",
                          lambda _a: _temperatures()),
    "gpu": Probe("uso, memoria e temperatura della scheda video (nvidia-smi)",
                 _cmd(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu", "--format=csv"], 8)),
    "errors": Probe("errori e avvisi critici di Windows nelle ultime 24 ore (registro eventi)",
                    _ps("Get-WinEvent -FilterHashtable @{LogName='System','Application'; Level=1,2; StartTime=(Get-Date).AddHours(-24)} "
                        "-MaxEvents 15 -ErrorAction SilentlyContinue | Select-Object TimeCreated,ProviderName,Id,"
                        "@{n='Msg';e={($_.Message -split \"`n\")[0]}} | Format-Table -Wrap | Out-String -Width 200", 25)),
    "startup": Probe("programmi che partono all'avvio di Windows",
                     _ps("Get-CimInstance Win32_StartupCommand | Select-Object Name,Location | Format-Table | Out-String")),
    "uptime": Probe("da quanto e acceso il PC",
                    _ps("(Get-Date) - (Get-CimInstance Win32_OperatingSystem).LastBootUpTime | Select-Object Days,Hours,Minutes | Format-List | Out-String")),
    "ipconfig": Probe("indirizzi di rete, gateway e DNS (ipconfig /all)", _cmd(["ipconfig", "/all"], 8)),
    "netadapter": Probe("schede di rete e velocita del collegamento (Get-NetAdapter)",
                        _ps("Get-NetAdapter | Select-Object Name,InterfaceDescription,Status,LinkSpeed | Format-Table | Out-String")),
    "ping": Probe("ping verso un indirizzo (parametro: host)", _host_cmd(["ping", "-n", "4", "-w", "1000"]), needs_host=True),
    "nslookup": Probe("risoluzione DNS di un nome (parametro: host)", _host_cmd(["nslookup"]), needs_host=True),
    "speedtest": Probe("velocita di internet (speed test Ookla, ~20 secondi)", _speedtest),
}


def _temperatures() -> tuple[int, str]:
    parts = []
    code, out = powershell("Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction SilentlyContinue | "
                           "ForEach-Object { [math]::Round($_.CurrentTemperature/10 - 273.15) }", 10)
    if code == 0 and out.strip():
        parts.append("Zone termiche (°C): " + " ".join(out.split()))
    code, out = run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader"], 8)
    if code == 0 and out.strip():
        parts.append("Scheda video: " + out.strip() + " °C")
    return (0, "\n".join(parts)) if parts else (-1, "temperature non disponibili (servono i permessi di amministratore)")


# Senza AI: controlli predefiniti per tipo di problema
DEFAULT_PLANS = {
    "lento": ["cpu", "ram", "processes_cpu", "processes_ram", "disk"],
    "internet": ["netadapter", "ipconfig", "ping", "speedtest"],
    "crash": ["errors", "temperatures", "ram", "disk_health"],
    "caldo": ["temperatures", "gpu", "processes_cpu"],
    "disco": ["disk", "disk_health"],
    "generale": ["cpu", "ram", "disk", "errors", "uptime"],
}


def default_plan(question: str) -> list[dict]:
    q = question.lower()
    if re.search(r"internet|rete|wifi|connessione|ping|lag", q):
        kind = "internet"
    elif re.search(r"crash|bloc|chiude da solo|schermata blu|riavvia da solo|errore", q):
        kind = "crash"
    elif re.search(r"cald|temperatura|ventol|surriscald", q):
        kind = "caldo"
    elif re.search(r"disco|spazio|ssd|hard disk", q):
        kind = "disco"
    elif re.search(r"lent|scatta|lag|rallent|impalla|pesante", q):
        kind = "lento"
    else:
        kind = "generale"
    return [{"id": i} for i in DEFAULT_PLANS[kind]]


# ---------------------------------------------------------------------- #
# Piano e riassunto con l'AI
# ---------------------------------------------------------------------- #
PLAN_SCHEMA = {
    "type": "object",
    "properties": {"checks": {"type": "array", "maxItems": MAX_CHECKS, "items": {
        "type": "object", "properties": {"id": {"type": "string"}, "host": {"type": "string"}}, "required": ["id"]}}},
    "required": ["checks"],
}
REPLY_SCHEMA = {"type": "object", "properties": {"reply": {"type": "string"}}, "required": ["reply"]}


def _catalog() -> str:
    return "\n".join(f"- {key}: {p.description}" for key, p in WHITELIST.items())


def plan_with_ai(ai, question: str) -> Optional[list[dict]]:
    system = ("Sei il modulo di diagnosi di Jarvis su un PC Windows. Scegli quali controlli eseguire per capire il problema. "
              "Puoi usare SOLO questi controlli (id: descrizione):\n" + _catalog() +
              f"\nRispondi solo JSON: {{\"checks\": [{{\"id\": \"...\"}}, ...]}}, al massimo {MAX_CHECKS}, i piu utili per primi. "
              "Per ping e nslookup aggiungi \"host\".")
    data = ai.ask_json(system, question, PLAN_SCHEMA, max_tokens=200) if ai else None
    if not data:
        return None
    checks = data.get("checks")
    return checks if isinstance(checks, list) else None


def summarize_with_ai(ai, question: str, results: list[tuple[str, str]]) -> Optional[str]:
    if not ai:
        return None
    outputs = "\n\n".join(f"### {key}\n{text}" for key, text in results)
    system = ("Sei Jarvis, assistente vocale. Hai eseguito dei controlli di sola lettura sul PC di chi ti parla. "
              "Rispondi in italiano parlato, 2-4 frasi, niente elenchi ne simboli: la causa piu probabile del problema "
              "con i numeri che la provano, e cosa fare concretamente. Se dall'output non si capisce, dillo. "
              'Rispondi solo JSON: {"reply": "..."}')
    data = ai.ask_json(system, f"Problema: {question}\n\nRisultati dei controlli:\n{outputs}", REPLY_SCHEMA, max_tokens=320)
    reply = str((data or {}).get("reply", "")).strip()
    return reply or None


def summarize_with_rules(results: list[tuple[str, str]]) -> str:
    """Riassunto minimo senza AI: i numeri che contano."""
    notes = []
    text = {k: v for k, v in results}
    m = re.search(r"LoadPercentage\s*:\s*(\d+)", text.get("cpu", ""))
    if m:
        notes.append(f"processore al {m.group(1)} per cento")
    tot = re.search(r"TotaleGB\s*:\s*([\d,.]+)", text.get("ram", ""))
    free = re.search(r"LiberaGB\s*:\s*([\d,.]+)", text.get("ram", ""))
    if tot and free:
        t, f = float(tot.group(1).replace(",", ".")), float(free.group(1).replace(",", "."))
        if t:
            notes.append(f"RAM usata al {round((1 - f / t) * 100)} per cento")
    procs = text.get("processes_cpu") or text.get("processes_ram") or ""
    names = [line.split()[0] for line in procs.splitlines()[3:6] if line.split()]
    if names:
        notes.append("i processi più pesanti sono " + ", ".join(names))
    errors = text.get("errors", "")
    if errors.strip():
        n = len([line for line in errors.splitlines() if re.match(r"\s*\d{1,2}/\d{1,2}/\d{4}|\s*\d{4}-\d{2}-\d{2}", line)])
        if n:
            notes.append(f"{n} errori di Windows nelle ultime 24 ore")
    if not notes:
        return "Ho fatto i controlli ma senza il cervello AI non riesco a interpretarli bene. Accendilo per un'analisi completa."
    return "Ecco cosa vedo: " + ", ".join(notes) + "."


def analyze(ctx, question: str) -> ActionResult:
    interp = getattr(ctx, "interpreter", None)  # RulesThenAI (.ai), AIInterpreter, o solo regole (nessuna AI)
    ai = getattr(interp, "ai", None) or (interp if hasattr(interp, "ask_json") else None)
    plan = plan_with_ai(ai, question) or default_plan(question)

    ignored = []
    results: list[tuple[str, str]] = []
    for step in plan[:MAX_CHECKS]:
        key = str(step.get("id", "")).strip()
        probe = WHITELIST.get(key)
        if probe is None:
            ignored.append(key)  # mai eseguito: non e nella lista dei comandi permessi
            continue
        host = str(step.get("host") or "") if probe.needs_host else None
        code, out = probe.runner(host)
        out = (out or "").strip()
        results.append((key, (out[:MAX_OUTPUT] + " [...]") if len(out) > MAX_OUTPUT else (out or f"(nessun output, codice {code})")))
        log.info("Analisi: %s -> codice %s, %d caratteri", key, code, len(out))
    if ignored:
        log.warning("Analisi: l'AI ha chiesto comandi fuori lista, ignorati: %s", ignored)
    if not results:
        return ActionResult(False, "Non ho trovato controlli adatti da fare.")

    reply = summarize_with_ai(ai, question, results) or summarize_with_rules(results)
    events.card("text", title="Analisi del PC", lines=[reply, "Controlli: " + ", ".join(k for k, _ in results)])
    return ActionResult(True, reply)


@skill("analyze_pc",
       r"(?P<q>(perche|come mai) (il (mio )?(pc|computer)|windows|il gioco|internet|la rete|tutto|questo|mi) .+)",
       r"(analizza|controlla|diagnostica|esamina) (il (mio )?(pc|computer|sistema)|windows)(?P<q>.*)",
       r"(?P<q>(cosa|che cosa) (non va|c e che non va) (nel|col|con il) (pc|computer).*)",
       r"(capisci|scopri|trova) (perche|cosa) (?P<q>.+)",
       r"analizza: (?P<q>.+)")
def analyze_pc(m, raw, ctx):
    question = (m.groupdict().get("q") or "").strip(" :") or raw
    if hasattr(ctx, "say"):
        ctx.say("Analizzo il PC, dammi qualche secondo.")
    return analyze(ctx, question)
