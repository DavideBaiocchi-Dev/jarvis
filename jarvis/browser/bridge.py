"""Ponte tra Jarvis e l'estensione "Jarvis" installata nel tuo Chrome.

Jarvis apre un piccolo server WebSocket solo su 127.0.0.1 (non raggiungibile da
altri PC). L'estensione si collega e riceve i comandi; ogni comando ha un id e
l'estensione risponde con lo stesso id.

Sicurezza: si accettano solo connessioni con Origin "chrome-extension://<id>" dove
<id> e l'ID dell'estensione di Jarvis (fisso, grazie alla "key" nel manifest.json).
Le pagine web non possono falsificare l'Origin, e cosi nemmeno le ALTRE estensioni
installate in Chrome possono collegarsi, leggere i comandi o rispondere al posto suo.
"""

import itertools
import json
import logging
import queue
import threading
from typing import Any, Optional

log = logging.getLogger(__name__)

# ID dell'estensione in chrome-extension/: deriva dalla "key" del manifest.json.
# Se la cambi (o usi un'altra estensione), aggiungi il nuovo ID in config.json -> browser.extension_ids.
JARVIS_EXTENSION_ID = "agbddgbpamobknlpmehiihcdcmbnkicp"


class BridgeError(Exception):
    pass


class ExtensionBridge:
    def __init__(self, port: int, extension_ids: Optional[list[str]] = None):
        self.port = port
        self.allowed_origins = {f"chrome-extension://{i}" for i in (extension_ids or [JARVIS_EXTENSION_ID])}
        self._conn = None
        self._pending: dict[int, "queue.Queue[dict]"] = {}
        self._ids = itertools.count(1)
        self._send_lock = threading.Lock()
        self._server: Any = None
        self.version: Optional[str] = None

    # ------------------------------------------------------------------ #
    def start(self) -> bool:
        """Avvia il server in un thread. False se la porta e occupata (es. un altro Jarvis)."""
        from websockets.sync.server import serve

        try:
            self._server = serve(self._handler, "127.0.0.1", self.port, max_size=4 * 1024 * 1024)
        except OSError as e:
            log.warning("Porta %d occupata, l'estensione non potra collegarsi: %s", self.port, e)
            return False
        threading.Thread(target=self._server.serve_forever, name="jarvis-bridge", daemon=True).start()
        log.info("In attesa dell'estensione di Chrome su 127.0.0.1:%d", self.port)
        return True

    def origin_allowed(self, origin: str) -> bool:
        return origin.rstrip("/") in self.allowed_origins

    @property
    def connected(self) -> bool:
        return self._conn is not None

    def _handler(self, conn) -> None:
        origin = conn.request.headers.get("Origin", "") if conn.request else ""
        if not self.origin_allowed(origin):
            log.warning("Connessione rifiutata (origine non autorizzata: %r)", origin)
            conn.close(code=1008, reason="solo l'estensione di Jarvis")
            return
        self._conn = conn
        log.info("Estensione di Chrome collegata")
        try:
            for raw in conn:
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                kind = msg.get("type")
                if kind == "reply" and msg.get("id") in self._pending:
                    self._pending[msg["id"]].put(msg)
                elif kind == "hello":
                    self.version = msg.get("version")
                    log.info("Estensione versione %s", self.version)
        except Exception as e:  # noqa: BLE001 - connessione caduta (Chrome chiuso, estensione ricaricata)
            log.info("Estensione scollegata: %s", e)
        finally:
            if self._conn is conn:
                self._conn = None

    # ------------------------------------------------------------------ #
    def request(self, op: str, timeout: float = 20.0, **data: Any) -> Any:
        """Manda un comando all'estensione e aspetta la risposta."""
        conn = self._conn
        if conn is None:
            raise BridgeError("not_connected")
        req_id = next(self._ids)
        box: "queue.Queue[dict]" = queue.Queue(maxsize=1)
        self._pending[req_id] = box
        try:
            with self._send_lock:
                conn.send(json.dumps({"type": "request", "id": req_id, "op": op, **data}))
            try:
                reply = box.get(timeout=timeout)
            except queue.Empty:
                raise BridgeError("timeout") from None
        finally:
            self._pending.pop(req_id, None)
        if not reply.get("ok"):
            raise BridgeError(reply.get("error") or "errore sconosciuto")
        return reply.get("data")
