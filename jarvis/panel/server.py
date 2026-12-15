"""Pannello di controllo di Jarvis: una pagina web servita solo su 127.0.0.1.

Sicurezza (un sito aperto nel browser non deve poter cambiare le impostazioni):
- si accettano solo richieste con Host 127.0.0.1/localhost (niente DNS rebinding);
- ogni modifica richiede un token casuale generato all'avvio e scritto solo dentro
  la pagina del pannello; gli altri siti non possono leggerla (nessun header CORS).
"""

import json
import logging
import secrets
import shutil
import subprocess
import threading
import webbrowser
from typing import Any
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from jarvis.control import JarvisControl, to_json

log = logging.getLogger(__name__)

PANEL_HTML = Path(__file__).with_name("panel.html")
HUD_DIR = Path(__file__).resolve().parent.parent / "hud" / "static"
STATIC_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
                ".png": "image/png", ".txt": "text/plain"}


def static_file(base: Path, rel: str) -> Path | None:
    """File dentro base (mai fuori: niente '../'), None se non esiste o non e un tipo permesso."""
    target = (base / (rel or "hud.html")).resolve()
    try:
        target.relative_to(base.resolve())
    except ValueError:
        return None
    if not target.is_file() or target.suffix not in STATIC_TYPES:
        return None
    return target


class PanelServer:
    def __init__(self, control: JarvisControl, port: int, hub=None):
        self.control = control
        self.port = port
        self.hub = hub  # jarvis.hud.hub.HudHub: eventi in tempo reale per HUD e pannello
        self.token = secrets.token_urlsafe(24)
        self._server: Any = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    @property
    def hud_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/hud/?token={self.token}"

    def start(self) -> bool:
        panel = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # niente righe del server web nel registro
                pass

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").split(":")[0]
                return host in ("127.0.0.1", "localhost")

            def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403, b"{}")
                path, _, query = self.path.partition("?")
                if path == "/api/events":
                    return self._events(query)
                if path.startswith("/hud/"):
                    target = static_file(HUD_DIR, path[len("/hud/"):])
                    if target is None:
                        return self._send(404, b"{}")
                    return self._send(200, target.read_bytes(), STATIC_TYPES[target.suffix])
                if self.path in ("/", "/index.html"):
                    html = PANEL_HTML.read_text(encoding="utf-8").replace("__TOKEN__", panel.token)
                    return self._send(200, html.encode("utf-8"), "text/html")
                if self.path == "/api/state":
                    return self._send(200, to_json(panel.control.state()))
                self._send(404, b"{}")

            def _events(self, query: str):
                """Eventi in tempo reale (Server-Sent Events), solo col token del pannello."""
                from urllib.parse import parse_qs

                token = (parse_qs(query).get("token") or [""])[0]
                if not secrets.compare_digest(token, panel.token) or panel.hub is None:
                    return self._send(403, b'{"error": "forbidden"}')
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()

                def write(data: bytes) -> None:
                    self.wfile.write(data)
                    self.wfile.flush()

                try:
                    panel.hub.stream(write)
                except (ConnectionError, OSError):
                    pass  # pagina chiusa

            def do_POST(self):
                if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Jarvis-Token") or "", panel.token):
                    return self._send(403, b'{"error": "forbidden"}')
                try:
                    length = min(int(self.headers.get("Content-Length") or 0), 10_000)
                    data = json.loads(self.rfile.read(length) or b"{}")
                except (ValueError, TypeError):
                    return self._send(400, b'{"error": "bad json"}')
                control = panel.control
                try:
                    if self.path == "/api/settings":
                        result = control.update(data)
                    elif self.path == "/api/pause":
                        result = control.set_paused(bool(data.get("paused")))
                    elif self.path == "/api/test_voice":
                        control.test_voice(data.get("text"))
                        result = {"ok": True}
                    elif self.path == "/api/recalibrate":
                        result = control.recalibrate()
                    elif self.path == "/api/autostart":
                        result = control.set_autostart(bool(data.get("enabled")))
                    else:
                        return self._send(404, b"{}")
                except Exception as e:  # noqa: BLE001 - il pannello riceve l'errore, Jarvis continua
                    log.exception("Pannello: errore su %s", self.path)
                    return self._send(500, to_json({"error": str(e)}))
                self._send(200, to_json(result))

        class QuietServer(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address):
                # La pagina ha chiuso la richiesta (ricaricata, finestra chiusa): non e un errore
                import sys

                if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
                    return
                super().handle_error(request, client_address)

        try:
            self._server = QuietServer(("127.0.0.1", self.port), Handler)
        except OSError as e:
            log.warning("Pannello non avviato (porta %d occupata): %s", self.port, e)
            return False
        threading.Thread(target=self._server.serve_forever, name="jarvis-panel", daemon=True).start()
        log.info("Pannello su %s", self.url)
        return True

    def open(self) -> None:
        """Apre il pannello in una finestra tipo app (Chrome --app), altrimenti nel browser."""
        chrome = _find_chrome()
        if chrome:
            subprocess.Popen([chrome, f"--app={self.url}", "--window-size=560,900"])
        else:
            webbrowser.open(self.url)


def _find_chrome() -> str | None:
    import os

    for path in (
        shutil.which("chrome"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
    ):
        if path and Path(path).exists():
            return path
    return None
