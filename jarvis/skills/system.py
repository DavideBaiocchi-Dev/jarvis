"""Abilita del PC: volume, musica, schermo, finestre, cartelle, impostazioni, informazioni di sistema."""

import ctypes
import os
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

from jarvis.actions.base import ActionResult
from jarvis.input import keyboard as kb
from jarvis.skills import skill
from jarvis.utils.numbers import words_to_digits

VK_VOLUME_MUTE, VK_VOLUME_DOWN, VK_VOLUME_UP = 0xAD, 0xAE, 0xAF
VK_MEDIA_NEXT, VK_MEDIA_PREV, VK_MEDIA_PLAY_PAUSE = 0xB0, 0xB1, 0xB3
PC = r"(il )?(pc|computer|sistema)"


def _tap(vk: int, times: int = 1) -> None:
    for _ in range(times):
        kb._send([kb._key(vk=vk), kb._key(vk=vk, flags=kb.KEYEVENTF_KEYUP)])
        time.sleep(0.01)


def _system_card(**extra) -> None:
    """Scheda "info sistema" nell'HUD, con i valori del momento e quello appena chiesto."""
    from jarvis import events

    try:
        import psutil

        data = {"cpu": round(psutil.cpu_percent(interval=None)), "ram": round(psutil.virtual_memory().percent)}
    except Exception:  # noqa: BLE001
        data = {}
    data.update(extra)
    events.card("system", **data)


def _num(text: str, default: int) -> int:
    for token in words_to_digits(text).split():
        if token.isdigit():
            return int(token)
    return default


# ---------------------------------------------------------------------- #
# Musica (tasti multimediali: valgono per Spotify, YouTube, qualsiasi lettore)
# ---------------------------------------------------------------------- #
MUSIC = r"(la )?(musica|canzone|brano|spotify|traccia|playlist)"


@skill("media_next",
       r"(prossima|successiva|altra|cambia|salta|skippa|skip|passa alla prossima) (la )?(canzone|brano|traccia)?( successiva)?",
       r"(canzone|brano|traccia) (successiva|dopo|seguente)",
       r"(metti|vai alla) (la )?(prossima|canzone successiva)",
       r"skip|skippa|next")
def media_next(m, raw, ctx):
    _tap(VK_MEDIA_NEXT)
    return ActionResult(True, "Prossima.")


@skill("media_prev",
       r"(canzone|brano|traccia) (precedente|prima|di prima)",
       r"(torna|vai) (alla|al) (canzone|brano|traccia) (precedente|prima|di prima)",
       r"(rimetti|ripeti) (la )?(canzone|brano) (di prima|precedente)")
def media_prev(m, raw, ctx):
    _tap(VK_MEDIA_PREV)
    time.sleep(0.05)
    _tap(VK_MEDIA_PREV)  # il primo tasto riporta all'inizio del brano, il secondo al precedente
    return ActionResult(True, "Precedente.")


@skill("media_toggle",
       rf"(metti in pausa|pausa|ferma|stoppa|blocca|riprendi|fai ripartire|rimetti|play|fai partire|continua) {MUSIC}",
       rf"{MUSIC} (in pausa|stop|play)")
def media_toggle(m, raw, ctx):
    _tap(VK_MEDIA_PLAY_PAUSE)
    return ActionResult(True, "Fatto.")


# ---------------------------------------------------------------------- #
# Schermo e finestre
# ---------------------------------------------------------------------- #
@skill("lock",
       rf"(blocca|bloccami) {PC}",
       r"(blocca|bloccami) (lo )?schermo",
       r"blocca tutto")
def lock(m, raw, ctx):
    ctypes.windll.user32.LockWorkStation()
    return ActionResult(True, "Bloccato.")


@skill("sleep",
       rf"(metti|manda) {PC} in (sospensione|standby|stand by|sleep)",
       rf"(sospendi|addormenta) {PC}",
       r"(vai|mettiti) in (sospensione|standby|stand by)")
def sleep(m, raw, ctx):
    from jarvis import confirmations

    if not confirmations.ask(ctx, "sleep", "Metto il PC in sospensione? Rispondi sì o no."):
        return ActionResult(True, "Va bene, resto acceso.")
    ctx.say("Buonanotte.")
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    return ActionResult(True, "")


@skill("screenshot",
       r"(fai|fammi|scatta|prendi) (uno |lo )?(screenshot|screen|foto dello schermo|cattura( dello schermo)?)",
       r"(screenshot|screen|cattura lo schermo|cattura schermo)")
def screenshot(m, raw, ctx):
    from PIL import ImageGrab

    folder = Path(_known_folder("pictures")) / "Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"Jarvis_{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
    ImageGrab.grab(all_screens=True).save(path)
    return ActionResult(True, "Screenshot salvato nella cartella Immagini, Screenshots.")


@skill("show_desktop",
       r"(mostra|fammi vedere) (il )?desktop",
       r"(riduci|minimizza|nascondi) (tutto|tutte le finestre|le finestre)",
       r"vai (al|sul) desktop")
def show_desktop(m, raw, ctx):
    kb.hotkey("win", "d")
    return ActionResult(True, "Fatto.")


@skill("switch_window",
       r"(cambia|passa alla|vai alla|altra) finestra( successiva| precedente)?",
       r"finestra (successiva|precedente)",
       r"alt tab")
def switch_window(m, raw, ctx):
    kb.hotkey("alt", "tab")
    return ActionResult(True, "Fatto.")


@skill("close_window",
       r"(chiudi|chiudimi) (questa |la )?finestra( attuale| aperta| corrente)?")
def close_window(m, raw, ctx):
    hwnd = kb.foreground()
    title = kb.window_title(hwnd)
    if not hwnd or "jarvis" in title.lower():
        return ActionResult(False, "Non vedo una finestra da chiudere.")
    ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # come la X: il programma puo chiedere di salvare
    return ActionResult(True, "Chiusa.")


@skill("maximize_window",
       r"(ingrandisci|massimizza|allarga) (questa |la )?finestra",
       r"(metti|porta) (la finestra )?a schermo intero")
def maximize_window(m, raw, ctx):
    ctypes.windll.user32.ShowWindow(kb.foreground(), 3)
    return ActionResult(True, "Fatto.")


@skill("minimize_window",
       r"(riduci|minimizza|abbassa|nascondi) (questa |la )?finestra( a icona)?")
def minimize_window(m, raw, ctx):
    ctypes.windll.user32.ShowWindow(kb.foreground(), 6)
    return ActionResult(True, "Fatto.")


# ---------------------------------------------------------------------- #
# Cartelle e impostazioni
# ---------------------------------------------------------------------- #
_FOLDERS = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
    "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}",
    "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}",
}
_FOLDER_WORDS = {
    "download": "downloads", "downloads": "downloads", "scaricati": "downloads", "scaricamenti": "downloads",
    "documenti": "documents", "immagini": "pictures", "foto": "pictures", "screenshot": "pictures",
    "desktop": "desktop", "scrivania": "desktop", "musica": "music", "video": "videos", "filmati": "videos",
}


def _known_folder(key: str) -> str:
    """Percorso vero della cartella (anche se spostata su OneDrive)."""
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

    guid = GUID()
    ctypes.oledll.ole32.CLSIDFromString(_FOLDERS[key], ctypes.byref(guid))
    out = ctypes.c_wchar_p()
    ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out))
    path = out.value
    ctypes.windll.ole32.CoTaskMemFree(out)
    if not path:
        raise OSError(f"Cartella {key} non trovata")
    return path


@skill("open_folder",
       r"(apri|aprimi|mostrami|vai (nella|in)) (la )?cartella (dei |delle |degli |del |della )?(?P<f>\w+)",
       r"(apri|aprimi|mostrami) (i |le |gli |il )?(?P<f>download|downloads|scaricati|documenti|immagini|desktop|screenshot)")
def open_folder(m, raw, ctx):
    key = _FOLDER_WORDS.get(m.group("f"))
    if key is None:
        return ActionResult(False, "Quale cartella? Download, documenti, immagini, desktop, musica o video.")
    os.startfile(_known_folder(key))
    return ActionResult(True, "Aperta.")


_URL_RE = None
_FILE_EXTENSIONS = {"exe", "bat", "cmd", "ps1", "msi", "dll", "lnk", "vbs", "js", "jar", "scr",
                    "txt", "pdf", "doc", "docx", "xls", "xlsx", "jpg", "jpeg", "png", "gif", "zip", "rar", "mp3", "mp4"}


def url_from_clipboard(text: str) -> str | None:
    """Il primo indirizzo web nel testo copiato (http/https, www.… o dominio.tld/…), altrimenti None.

    Solo indirizzi web: mai file, comandi o altri schemi (os.startfile li eseguirebbe).
    """
    import re
    from urllib.parse import urlparse

    global _URL_RE
    if _URL_RE is None:
        # www.… e dominio.tld solo se non sono dentro un percorso (C:\…\cmd.exe, cartella/file.txt)
        _URL_RE = re.compile(
            r"(https?://[^\s<>\"']+|(?<![\\/:\w.@-])(?:www\.[^\s<>\"']+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"']*)?))",
            re.IGNORECASE)
    m = _URL_RE.search(text or "")
    if not m:
        return None
    url = m.group(1).rstrip(".,;:!?)]}»")
    host = re.sub(r"^https?://", "", url, flags=re.IGNORECASE).split("/")[0].lower()
    if host.rsplit(".", 1)[-1] in _FILE_EXTENSIONS:
        return None  # "programma.exe", "foto.jpg": un file, non un sito
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or "." not in parsed.netloc:
        return None
    return url


@skill("open_copied_link",
       r"(apri|aprimi|aprire|vai su|vai al|vai sul|portami al|portami sul) (il |quel |questo |l )?"
       r"(link|indirizzo|url|sito)( (copiato|che ho copiato|negli appunti|degli appunti|che ti ho copiato))?",
       r"(apri|aprimi) (quello|cio|quel che|quello che) (ho copiato|e negli appunti)")
def open_copied_link(m, raw, ctx):
    from jarvis.input import clipboard

    url = url_from_clipboard(clipboard.read_text())
    if url is None:
        return ActionResult(False, "Negli appunti non c'è un link. Copialo e riprova.")
    from jarvis.actions import browser

    session = browser.get_session(ctx.config) if browser.enabled(ctx.config) else None
    bridge = getattr(session, "bridge", None)
    if bridge is not None and bridge.connected:
        bridge.request("navigate", timeout=20, url=url, new_tab=True)
    else:
        os.startfile(url)  # solo http/https (controllato sopra): si apre nel browser predefinito
    from urllib.parse import urlparse

    return ActionResult(True, f"Apro il link di {urlparse(url).netloc.removeprefix('www.')}.")


_SETTINGS = {
    "audio": "sound", "suono": "sound", "suoni": "sound", "volume": "sound", "microfono": "sound",
    "schermo": "display", "display": "display", "monitor": "display", "risoluzione": "display",
    "bluetooth": "bluetooth", "wifi": "network-wifi", "wi fi": "network-wifi", "rete": "network", "internet": "network",
    "aggiornamenti": "windowsupdate", "windows update": "windowsupdate", "update": "windowsupdate",
    "app": "appsfeatures", "applicazioni": "appsfeatures", "programmi": "appsfeatures",
    "sfondo": "personalization-background", "personalizzazione": "personalization", "tema": "themes",
    "privacy": "privacy", "batteria": "batterysaver", "alimentazione": "powersleep", "energia": "powersleep",
    "mouse": "mousetouchpad", "tastiera": "typing", "stampanti": "printers", "stampante": "printers",
    "notifiche": "notifications", "account": "yourinfo", "lingua": "regionlanguage", "data e ora": "dateandtime",
    "gioco": "gaming-gamebar", "giochi": "gaming-gamebar", "archiviazione": "storagesense", "spazio": "storagesense",
}


@skill("open_settings",
       r"(apri|aprimi|vai (nelle|sulle|alle)) (le )?impostazioni (di |del |della |dello |dei |delle |per |per il |per la )?(?P<s>.+)")
def open_settings(m, raw, ctx):
    page = _SETTINGS.get(m.group("s").strip())
    if page is None:
        return ActionResult(False, "Non conosco quella pagina delle impostazioni.")
    os.startfile(f"ms-settings:{page}")
    return ActionResult(True, "Aperte.")


@skill("empty_bin",
       r"(svuota|pulisci) (il )?cestino")
def empty_bin(m, raw, ctx):
    from jarvis import confirmations

    if not confirmations.ask(ctx, "empty_bin", "Svuoto il cestino? I file spariscono per sempre. Rispondi sì o no."):
        return ActionResult(True, "Va bene, lo lascio com'è.")
    # 7 = niente finestra di conferma di Windows, niente barra, niente suono (la conferma l'hai data a voce)
    result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 7)
    return ActionResult(True, "Cestino svuotato." if result in (0, -2147418113) else "Il cestino era già vuoto.")


# ---------------------------------------------------------------------- #
# Informazioni di sistema
# ---------------------------------------------------------------------- #
@skill("battery",
       r"(quanta|che) batteria (ho|c e|rimane|resta|e rimasta)?",
       r"(livello|stato) (della )?batteria",
       r"batteria")
def battery(m, raw, ctx):
    import psutil

    b = psutil.sensors_battery()
    if b is None:
        return ActionResult(True, "Questo PC non ha una batteria: è attaccato alla corrente.")
    state = "in carica" if b.power_plugged else "a batteria"
    return ActionResult(True, f"Batteria al {round(b.percent)} per cento, {state}.")


@skill("ram",
       r"(quanta )?(ram|memoria)( sto usando| stai usando| e usata| libera| occupata| uso)?",
       r"(uso|utilizzo|consumo) (della )?(ram|memoria)",
       r"quanta (ram|memoria) (sto usando|e in uso|ho libera|uso)")
def ram(m, raw, ctx):
    import psutil

    v = psutil.virtual_memory()
    used = f"{v.used / 2**30:.1f}".replace(".", ",")
    _system_card(ram=round(v.percent))
    return ActionResult(True, f"RAM usata al {round(v.percent)} per cento: {used} giga su {v.total / 2**30:.0f}.")


@skill("cpu",
       r"(uso|utilizzo|carico|consumo) (della )?(cpu|processore)",
       r"(quanto|come) (e carica|e carico|lavora|va|sta) (la |il )?(cpu|processore)",
       r"(cpu|processore)")
def cpu(m, raw, ctx):
    import psutil

    value = round(psutil.cpu_percent(interval=0.6))
    _system_card(cpu=value)
    return ActionResult(True, f"Processore al {value} per cento.")


@skill("disk",
       r"(quanto )?spazio (libero )?(ho|c e|rimane|resta)?( sul disco| sul pc| sul computer| su c)?",
       r"(spazio|disco) (libero|pieno|rimasto)",
       r"quanto (e pieno|spazio ha) (il )?(disco|pc|computer)")
def disk(m, raw, ctx):
    import psutil

    d = psutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    _system_card(disk_free=round(d.free / 2**30), disk_total=round(d.total / 2**30))
    return ActionResult(True, f"Sul disco C hai {d.free / 2**30:.0f} giga liberi su {d.total / 2**30:.0f}.")


@skill("uptime",
       rf"da quanto (tempo )?(e acceso|sei acceso|e avviato|stai andando) {PC}?",
       r"da quanto (tempo )?(e acceso|sei acceso)")
def uptime(m, raw, ctx):
    import psutil

    from jarvis.utils.numbers import say_duration

    return ActionResult(True, f"Il PC è acceso da {say_duration(time.time() - psutil.boot_time())}.")


@skill("ip",
       r"(qual e |che )?(il mio )?(indirizzo )?ip( locale)?( ho)?",
       r"che ip ho")
def ip(m, raw, ctx):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 1))  # nessun pacchetto inviato: serve solo a scegliere la scheda di rete
            local = s.getsockname()[0]
    except OSError:
        local = socket.gethostbyname(socket.gethostname())
    return ActionResult(True, f"Il tuo IP locale è {local.replace('.', ' punto ')}.")


@skill("gpu",
       r"(temperatura|uso|utilizzo|stato) (della )?(scheda video|gpu|scheda grafica)",
       r"(come sta|quanto e calda) (la )?(scheda video|gpu)")
def gpu(m, raw, ctx):
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout.strip().split(",")
        temp, util, used, total = (x.strip() for x in out)
        mem = f"{float(used) / 1024:.1f}".replace(".", ",")
        _system_card(gpu={"util": round(float(util)), "temp": round(float(temp))},
                     vram=f"{float(used) / 1024:.1f}/{float(total) / 1024:.0f} GB")
        return ActionResult(True, f"Scheda video a {round(float(temp))} gradi, usata al {util} per cento, "
                                  f"memoria {mem} giga su {float(total) / 1024:.0f}.")
    except Exception:  # noqa: BLE001
        return ActionResult(False, "Non riesco a leggere la scheda video.")
