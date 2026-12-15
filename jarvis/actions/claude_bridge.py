"""Jarvis fa lavorare Claude Code per te: "chiedi a Claude ...", "di' a Claude di ...", "fai fare a Claude ...".

- Usa Claude Code installato sul PC in modalita non interattiva (claude -p), col tuo abbonamento:
  niente API a pagamento.
- "... nel progetto <nome>": lavora nella cartella scritta in config.json -> claude.projects.
- Gira in background: quando ha finito Jarvis ti avvisa e riassume a voce. "Leggimi tutto" per la risposta completa.
- Sul codice: alla fine dice i file modificati. Commit e push (azioni irreversibili) solo col tuo "si".
- "Claude ha finito?", "ferma Claude".
- Le cose semplici (mail, meteo, PC, volume, speed test...) le fa Jarvis da solo, senza Claude,
  per non consumare i tuoi limiti.
"""

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from jarvis import events
from jarvis.actions.base import ActionResult
from jarvis.skills import skill
from jarvis.utils.text import normalize, similarity

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Strumenti di Claude Code: legge e modifica i file, guarda git, ma NON fa push ne comandi a caso.
CODE_TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(git status:*)", "Bash(git diff:*)", "Bash(git log:*)"]
READ_TOOLS = ["Read", "Glob", "Grep"]
NEVER = ["Bash(git push:*)", "Bash(rm:*)", "Bash(del:*)", "Bash(git reset:*)"]
PUSH_TOOLS = ["Bash(git add:*)", "Bash(git commit:*)", "Bash(git push:*)", "Bash(git status:*)"]


def settings(config: dict) -> dict:
    cfg = {"command": "claude", "projects": {}, "timeout_minutes": 30, "default_dir": "", "model": ""}
    cfg.update({k: v for k, v in config.get("claude", {}).items() if not k.startswith("_")})
    return cfg


def find_command(cfg: dict) -> Optional[str]:
    cmd = str(cfg.get("command") or "claude")
    cmd = os.path.expandvars(os.path.expanduser(cmd))
    if os.path.isabs(cmd):
        return cmd if os.path.exists(cmd) else None
    found = shutil.which(cmd) or shutil.which(cmd + ".cmd")
    if found:
        return found
    # L'installer ufficiale (irm https://claude.ai/install.ps1 | iex) mette claude.exe qui
    # e non sempre lo aggiunge al PATH
    native = os.path.join(os.path.expanduser("~"), ".local", "bin", cmd + ".exe")
    return native if os.path.exists(native) else None


def find_project(name: str, cfg: dict) -> Optional[tuple[str, str]]:
    """(nome, cartella) del progetto detto a voce."""
    wanted = normalize(name)
    best, score = None, 0.0
    for key, path in cfg.get("projects", {}).items():
        if key.startswith("_"):
            continue
        s = 1.0 if normalize(key) == wanted else similarity(wanted, normalize(key))
        if s > score:
            best, score = (key, str(path)), s
    return best if score >= 0.8 else None


def build_command(exe: str, prompt: str, tools: list[str], model: str = "", resume: str = "") -> list[str]:
    cmd = [exe, "-p", prompt, "--output-format", "json", "--permission-mode", "acceptEdits",
           "--allowedTools", *tools, "--disallowedTools", *NEVER]
    if model:
        cmd += ["--model", model]
    if resume:
        cmd += ["--resume", resume]
    return cmd


def parse_output(text: str) -> dict:
    """Risultato di claude -p --output-format json -> {"result", "session_id", "is_error"}."""
    text = text.strip()
    for candidate in (text, text.splitlines()[-1] if text else ""):
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return {"result": str(data.get("result", "")).strip(), "session_id": data.get("session_id", ""),
                        "is_error": bool(data.get("is_error")) or data.get("subtype", "success") != "success"}
        except ValueError:
            continue
    return {"result": text, "session_id": "", "is_error": not text}


def git_changes(folder: str) -> Optional[set[str]]:
    """File modificati o nuovi secondo git (None se la cartella non e un repository)."""
    try:
        p = subprocess.run(["git", "status", "--porcelain"], cwd=folder, capture_output=True, text=True,
                           timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    return {line[3:].strip().strip('"') for line in p.stdout.splitlines() if len(line) > 3}


def first_sentences(text: str, n: int = 2, limit: int = 350) -> str:
    clean = re.sub(r"```.*?```", " ", text, flags=re.S)
    clean = re.sub(r"[*#`_>|]+", "", clean)
    clean = " ".join(clean.split())
    return " ".join(re.split(r"(?<=[.!?])\s+", clean)[:n])[:limit]


# ---------------------------------------------------------------------- #
# Lavori in background
# ---------------------------------------------------------------------- #
@dataclass
class Job:
    prompt: str
    label: str
    folder: str
    project: Optional[str] = None
    read_only: bool = False
    cleanup: list[Path] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    process: Optional[subprocess.Popen] = None
    done: bool = False
    stopped: bool = False
    result: str = ""
    session_id: str = ""
    error: str = ""
    files: list[str] = field(default_factory=list)

    @property
    def elapsed(self) -> int:
        return int(time.time() - self.started)


_lock = threading.Lock()
_job: Optional[Job] = None
_last: Optional[Job] = None


def current() -> Optional[Job]:
    return _job


def last() -> Optional[Job]:
    return _last


def _has_last(test) -> bool:
    job = _last
    return job is not None and test(job)


def _announce(ctx, job: Job) -> None:
    """Fine lavoro: riassunto a voce e scheda nell'HUD; con file modificati offre commit e push."""
    if job.stopped:
        return
    if job.error:
        text = f"Claude non è riuscito a finire: {job.error}"
    else:
        text = f"Claude ha finito {job.label}. {first_sentences(job.result)}"
        if job.files:
            shown = ", ".join(Path(f).name for f in job.files[:4])
            more = f" e altri {len(job.files) - 4}" if len(job.files) > 4 else ""
            text += f" Ha modificato {len(job.files)} file: {shown}{more}. Se vuoi che faccia commit e push dimmi: Jarvis, fai il push."
        elif len(job.result) > 350:
            text += " Per la risposta completa dimmi: leggimi tutto."
    events.card("claude", project=job.project or "", summary=first_sentences(job.result, 3, 500) or job.error, files=job.files)
    try:
        ctx.say(text)
    except Exception as e:  # noqa: BLE001 - Jarvis sta parlando d'altro o e in chiusura
        log.warning("Avviso di fine lavoro di Claude non detto: %s", e)


def _run(ctx, job: Job, cmd: list[str], timeout: float) -> None:
    global _job, _last
    before = git_changes(job.folder) if not job.read_only else None
    try:
        job.process = subprocess.Popen(cmd, cwd=job.folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=NO_WINDOW)
        try:
            out, err = job.process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            job.process.kill()
            out, err = job.process.communicate()
            job.error = f"tempo scaduto dopo {int(timeout // 60)} minuti"
        if not job.stopped and not job.error:
            data = parse_output(out.decode("utf-8", "replace"))
            job.result, job.session_id = data["result"], data["session_id"]
            if data["is_error"]:
                job.error = first_sentences(data["result"] or err.decode("utf-8", "replace"), 1) or "errore sconosciuto"
        if before is not None:
            after = git_changes(job.folder) or set()
            job.files = sorted(after - before) or sorted(after)
    except OSError as e:
        job.error = str(e)
    finally:
        job.done = True
        for path in job.cleanup:  # es. lo screenshot: si cancella appena Claude l'ha letto
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
        with _lock:
            if _job is job:
                _job = None
            _last = job
    _announce(ctx, job)


def start(ctx, prompt: str, project: Optional[str] = None, label: str = "", cleanup: Optional[list] = None,
          read_only: bool = False, resume: str = "", tools: Optional[list[str]] = None) -> ActionResult:
    """Avvia Claude Code in background e risponde subito."""
    global _job
    cfg = settings(ctx.config)
    exe = find_command(cfg)
    if not exe:
        for path in cleanup or []:
            Path(path).unlink(missing_ok=True)
        return ActionResult(False, "Non trovo Claude Code sul PC. Installalo e accedi una volta con il comando claude.")
    folder = cfg.get("default_dir") or str(Path.home())
    project_name = None
    if project:
        found = find_project(project, cfg)
        if not found:
            return ActionResult(False, f"Non conosco il progetto {project}. Aggiungilo in config.local.json, sezione claude.projects.")
        project_name, folder = found
    if not os.path.isdir(folder):
        return ActionResult(False, f"La cartella del progetto non esiste: {folder}.")
    with _lock:
        if _job is not None and not _job.done:
            return ActionResult(False, "Claude sta già lavorando a un'altra cosa. Chiedimi se ha finito, o dimmi ferma Claude.")
        job = Job(prompt=prompt, label=label or (f"nel progetto {project_name}" if project_name else "il lavoro"),
                  folder=folder, project=project_name, read_only=read_only, cleanup=list(cleanup or []))
        _job = job
    cmd = build_command(exe, prompt, tools or (READ_TOOLS if read_only else CODE_TOOLS), str(cfg.get("model") or ""), resume)
    timeout = float(cfg.get("timeout_minutes", 30)) * 60
    threading.Thread(target=_run, args=(ctx, job, cmd, timeout), name="jarvis-claude", daemon=True).start()
    where = f" nel progetto {project_name}" if project_name else ""
    return ActionResult(True, f"Ho passato il lavoro a Claude{where}. Ti avviso quando ha finito.")


def stop() -> bool:
    job = _job
    if job is None or job.done:
        return False
    job.stopped = True
    if job.process and job.process.poll() is None:
        job.process.terminate()
    return True


# ---------------------------------------------------------------------- #
# Frasi
# ---------------------------------------------------------------------- #
PROJECT_RE = re.compile(r"\s*,?\s*\b(nel|sul|per il) progetto\s+(?P<p>[\w.-]+(?: [\w.-]+)?)\s*,?", re.I)
PREFIX_RE = re.compile(r"^\s*(chiedi a claude|domanda a claude|di[' ]? a claude|dì a claude|dici a claude|fai fare a claude|"
                       r"fa fare a claude|fai lavorare claude|claude)\b[\s,:]*", re.I)


def split_request(raw: str, cfg: dict) -> tuple[str, Optional[str]]:
    """'chiedi a Claude nel progetto jarvis di aggiungere i test' -> ('aggiungere i test', 'jarvis')."""
    text = PREFIX_RE.sub("", raw.strip(), count=1)
    project = None
    m = PROJECT_RE.search(text)
    if m:
        words = m.group("p").split()
        keys = {normalize(k) for k in cfg.get("projects", {}) if not k.startswith("_")}
        # Nome di due parole solo se esiste proprio cosi in config; altrimenti la seconda parola e del testo
        if len(words) > 1 and normalize(" ".join(words)) in keys:
            project, rest = " ".join(words), ""
        else:
            project, rest = words[0], " ".join(words[1:])
        text = text[:m.start()] + " " + rest + " " + text[m.end():]
    # "di' a Claude DI fare...": il "di" e solo grammatica; "che"/"se" restano (fanno parte della domanda)
    text = re.sub(r"^\s*di\s+", "", " ".join(text.split()), flags=re.I)
    return text.strip(" ,:"), project


def handled_locally(ctx, request: str) -> Optional[ActionResult]:
    """Le cose semplici (meteo, mail, volume, PC, speed test) le fa Jarvis: si risparmiano i limiti di Claude."""
    from jarvis import skills

    intent = skills.match(request)
    if intent is None or intent.target in {"claude_ask", "claude_status", "claude_stop", "claude_read_all", "claude_push"}:
        return None
    if (intent.target or "").startswith(("screen_", "analyze", "wikipedia", "translate")):
        return None  # qui Claude e una scelta sensata se lo chiedi esplicitamente
    result = skills.run(intent, ctx)
    result.message = ("Questo lo faccio io, senza disturbare Claude. " + result.message).strip()
    return result


@skill("claude_status",
       r"(claude )?(ha finito|hai finito claude|e pronto|a che punto e)( claude)?",
       r"(come va|a che punto e|cosa sta facendo) claude",
       check=lambda m: "claude" in m.string)
def claude_status(m, raw, ctx):
    job = current()
    if job is not None and not job.done:
        minutes, seconds = divmod(job.elapsed, 60)
        took = f"{minutes} minuti" if minutes else f"{seconds} secondi"
        return ActionResult(True, f"Non ancora: ci lavora da {took}.")
    done = last()
    if done is None:
        return ActionResult(True, "Claude non sta lavorando a niente.")
    if done.error:
        return ActionResult(True, f"Ha finito con un problema: {done.error}")
    return ActionResult(True, f"Sì, ha finito. {first_sentences(done.result)}")


@skill("claude_stop",
       r"(ferma|blocca|interrompi|stoppa|annulla) (claude|il lavoro di claude)")
def claude_stop(m, raw, ctx):
    return ActionResult(True, "Ho fermato Claude." if stop() else "Claude non stava lavorando.")


@skill("claude_read_all",
       r"(leggimi|leggi|dimmi) (tutto|tutta la risposta|la risposta completa|la risposta di claude)",
       check=lambda m: _has_last(lambda j: bool(j.result)))
def claude_read_all(m, raw, ctx):
    job = last()
    assert job is not None
    return ActionResult(True, first_sentences(job.result, n=40, limit=4000))


@skill("claude_push",
       r"(fai|fa|esegui) (il )?(commit e )?(il )?push",
       r"(committa|carica|pubblica) (le modifiche|il codice)( di claude)?",
       check=lambda m: _has_last(lambda j: bool(j.files and j.session_id)))
def claude_push(m, raw, ctx):
    job = last()
    assert job is not None
    # Azione irreversibile: si chiede SEMPRE, anche con le altre conferme spente
    if not ctx.confirm(f"Faccio commit e push di {len(job.files)} file modificati da Claude? Rispondi sì o no."):
        return ActionResult(True, "Va bene, niente push.")
    return start(ctx, "Fai git add dei file che hai modificato, un commit con un messaggio chiaro e poi git push. "
                      "Rispondi in una frase con il risultato.",
                 project=job.project, label="il push", resume=job.session_id, tools=PUSH_TOOLS)


@skill("claude_ask",
       r"(chiedi|domanda) a claude (?P<rest>.+)",
       r"(di|dì|dici|di ) a claude (di |che )?(?P<rest>.+)",
       r"(fai|fa) fare a claude (?P<rest>.+)",
       r"fai lavorare claude (su |a )?(?P<rest>.+)")
def claude_ask(m, raw, ctx):
    cfg = settings(ctx.config)
    request, project = split_request(raw, cfg)
    if not request:
        return ActionResult(False, "Cosa chiedo a Claude?")
    local = handled_locally(ctx, request) if not project else None
    if local is not None:
        return local
    prompt = request
    if not project:
        prompt += "\n\nRispondi in italiano, in modo che si possa leggere ad alta voce: frasi brevi, niente tabelle."
    else:
        prompt += ("\n\nAlla fine scrivi in italiano, in 2-3 frasi, cosa hai fatto. Non fare commit né push: "
                   "li farà l'utente se vuole.")
    return start(ctx, prompt, project=project, label=f"nel progetto {project}" if project else "la richiesta")
