"""Avvio automatico di Jarvis all'accesso a Windows, come amministratore e senza prompt UAC.

Si usa un'attivita pianificata "Jarvis" con "privilegi piu elevati": il prompt UAC
compare una volta sola, quando la crei, e poi Jarvis parte da solo a ogni accesso.
Rispetto alla cartella Esecuzione automatica, l'attivita pianificata e l'unico modo
di partire da amministratore senza chiedere conferma ogni volta.
"""

import base64
import ctypes
import logging
import subprocess
import sys
import time
from pathlib import Path

from jarvis.config import PROJECT_DIR

log = logging.getLogger(__name__)

TASK_NAME = "Jarvis"
TRAY_SCRIPT = PROJECT_DIR / "jarvis_tray.pyw"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:  # noqa: BLE001 - qualunque errore = non disponibile
        return False


def is_enabled() -> bool:
    result = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], capture_output=True, creationflags=NO_WINDOW)
    return result.returncode == 0


def _pythonw() -> Path:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.exists() else exe


def _register_script() -> str:
    """Script PowerShell che crea l'attivita (senza limite di durata e anche a batteria)."""
    def q(value) -> str:  # stringa PowerShell tra apici singoli
        return "'" + str(value).replace("'", "''") + "'"

    return "; ".join([
        f"$a = New-ScheduledTaskAction -Execute {q(_pythonw())} -Argument {q(chr(34) + str(TRAY_SCRIPT) + chr(34))}"
        f" -WorkingDirectory {q(PROJECT_DIR)}",
        "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME",
        "$t.Delay = 'PT15S'",  # qualche secondo per lasciare partire audio e rete
        "$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan) -AllowStartIfOnBatteries"
        " -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew",
        "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest",
        f"Register-ScheduledTask -TaskName {q(TASK_NAME)} -Action $a -Trigger $t -Settings $s -Principal $p -Force",
    ])


def _run_powershell(script: str, elevated: bool) -> None:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    args = f"-NoProfile -NonInteractive -WindowStyle Hidden -EncodedCommand {encoded}"
    if elevated:
        subprocess.run(["powershell", *args.split()], capture_output=True, creationflags=NO_WINDOW)
    else:
        # Chiede il permesso da amministratore (prompt UAC) solo per questa operazione
        ctypes.windll.shell32.ShellExecuteW(None, "runas", "powershell.exe", args, None, 0)


def _wait_for(expected: bool, seconds: float = 40) -> bool:
    """Aspetta che l'attivita compaia/sparisca (l'utente deve prima rispondere al prompt UAC)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if is_enabled() == expected:
            return True
        time.sleep(1)
    return is_enabled() == expected


def enable() -> bool:
    _run_powershell(_register_script(), elevated=is_admin())
    ok = _wait_for(True)
    log.info("Avvio automatico %s", "attivato" if ok else "NON attivato")
    return ok


def disable() -> bool:
    script = f"Unregister-ScheduledTask -TaskName '{TASK_NAME}' -Confirm:$false"
    _run_powershell(script, elevated=is_admin())
    ok = _wait_for(False)
    log.info("Avvio automatico %s", "disattivato" if ok else "NON disattivato")
    return ok
