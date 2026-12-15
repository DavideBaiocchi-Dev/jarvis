"""Jarvis vede lo schermo: "cosa c'è sullo schermo?", "leggimi questo errore", "spiegami questa finestra".

Fa uno screenshot (di tutto lo schermo o della finestra attiva) e lo passa a un modello con la vista:
- di default in locale con Ollama (es. qwen2.5vl): l'immagine resta in memoria, niente file;
- con "chiedi a Claude ..." (o se il modello locale non c'e) tramite Claude Code: lo screenshot
  si salva in data/tmp e si cancella appena Claude ha finito.
Risponde a voce in poche frasi; per gli errori propone anche la soluzione.
"""

import base64
import io
import json
import logging
import urllib.request
import uuid
from typing import Optional

from jarvis import events
from jarvis.actions.base import ActionResult
from jarvis.config import PROJECT_DIR
from jarvis.skills import skill

log = logging.getLogger(__name__)
TMP_DIR = PROJECT_DIR / "data" / "tmp"

PROMPTS = {
    "describe": "Descrivi in italiano, in 2 o 3 frasi brevi da dire a voce, cosa c'è su questo schermo: "
                "quali programmi o siti sono aperti e cosa si sta facendo. Niente elenchi.",
    "error": "Sullo schermo c'è un messaggio di errore. In italiano, in massimo 3 frasi da dire a voce: "
             "di' cosa dice l'errore, la causa più probabile e la soluzione concreta da provare. Niente elenchi.",
    "window": "Spiega in italiano, in 2 o 3 frasi da dire a voce, a cosa serve questa finestra e cosa si può fare qui. "
              "Niente elenchi.",
    "read": "Leggi il testo principale visibile in questa immagine e riassumilo in italiano in massimo 3 frasi "
            "da dire a voce. Se è un errore, proponi anche la soluzione.",
}


def vision_settings(config: dict) -> dict:
    ai = config.get("interpreter", {}).get("ai", {})
    cfg = {"provider": "ollama", "model": "qwen2.5vl:7b", "url": ai.get("url", "http://127.0.0.1:11434"),
           "timeout_seconds": 90, "max_side": 1600, "keep_alive": ai.get("keep_alive", "5m")}
    cfg.update({k: v for k, v in config.get("vision", {}).items() if not k.startswith("_")})
    return cfg


# ---------------------------------------------------------------------- #
# Screenshot
# ---------------------------------------------------------------------- #
def _active_window_box() -> Optional[tuple[int, int, int, int]]:
    try:
        import ctypes
        from ctypes import wintypes

        from jarvis.input import keyboard as kb

        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(kb.foreground(), ctypes.byref(rect)):
            if rect.right - rect.left > 50 and rect.bottom - rect.top > 50:
                return max(0, rect.left), max(0, rect.top), rect.right, rect.bottom
    except Exception as e:  # noqa: BLE001
        log.debug("Finestra attiva non trovata: %s", e)
    return None


def grab(window_only: bool = False, max_side: int = 1600):
    """Screenshot come immagine Pillow, ridotto a max_side pixel sul lato lungo (piu veloce da analizzare)."""
    from PIL import ImageGrab

    box = _active_window_box() if window_only else None
    image = ImageGrab.grab(bbox=box, all_screens=not window_only)
    image = image.convert("RGB")
    image.thumbnail((max_side, max_side))
    return image


def to_png(image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


# ---------------------------------------------------------------------- #
# Modello con la vista (Ollama, in locale)
# ---------------------------------------------------------------------- #
def ask_ollama(png: bytes, prompt: str, cfg: dict) -> str:
    body = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(png).decode()]}],
        "stream": False,
        "keep_alive": cfg.get("keep_alive", "5m"),
        "options": {"temperature": 0.2, "num_predict": 260},
    }
    req = urllib.request.Request(cfg["url"].rstrip("/") + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=float(cfg["timeout_seconds"])) as r:
        return str(json.load(r).get("message", {}).get("content", "")).strip()


def _speakable(text: str, max_sentences: int = 3) -> str:
    """Toglie la formattazione (asterischi, elenchi) e tiene le prime frasi."""
    import re

    text = re.sub(r"[*#`_>]+", "", text)
    text = re.sub(r"^\s*[-•\d.)]+\s*", "", text, flags=re.M)
    text = " ".join(text.split())
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(sentences[:max_sentences])[:600]


def look(ctx, kind: str, window_only: bool, use_claude: bool = False) -> ActionResult:
    cfg = vision_settings(ctx.config)
    try:
        image = grab(window_only, int(cfg["max_side"]))
    except Exception as e:  # noqa: BLE001 - fuori da Windows, o schermo bloccato
        log.warning("Screenshot non riuscito: %s", e)
        return ActionResult(False, "Non riesco a fare lo screenshot.")
    png = to_png(image)
    del image

    if use_claude:
        return ask_claude_about(ctx, png, PROMPTS[kind])

    if hasattr(ctx, "say"):
        events.emit("state", state="thinking")
    try:
        answer = _speakable(ask_ollama(png, PROMPTS[kind], cfg))
    except Exception as e:  # noqa: BLE001 - Ollama spento o modello mancante
        log.warning("Vista locale non disponibile: %s", e)
        answer = ""
    if not answer:
        # Niente modello locale: si offre Claude (consuma i tuoi limiti, quindi si chiede)
        def with_claude() -> str:
            return ask_claude_about(ctx, png, PROMPTS[kind]).message

        model = cfg["model"]
        return ActionResult(True, f"Il modello locale per la vista non risponde (ollama pull {model.split(':')[0]}). "
                                  "Vuoi che lo chieda a Claude?", follow_up=True, on_yes=with_claude)
    events.card("screen", text=answer)
    return ActionResult(True, answer)


def ask_claude_about(ctx, png: bytes, prompt: str) -> ActionResult:
    """Passa lo screenshot a Claude Code (in background); il file si cancella quando ha finito."""
    import importlib

    try:
        claude_bridge = importlib.import_module("jarvis.actions.claude_bridge")
    except ImportError:
        return ActionResult(False, "Il collegamento con Claude non è disponibile.")
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    path = TMP_DIR / f"screen-{uuid.uuid4().hex[:10]}.png"
    path.write_bytes(png)
    question = (f"{prompt}\n\nLo screenshot è il file {path}. Leggilo (è un'immagine) e rispondi solo con il testo "
                "da dire a voce, senza formattazione.")
    return claude_bridge.start(ctx, question, project=None, label="lo schermo", cleanup=[path], read_only=True)


# ---------------------------------------------------------------------- #
# Frasi
# ---------------------------------------------------------------------- #
CLAUDE = r"(chiedi a claude|claude|fai vedere a claude|fai guardare a claude)"


@skill("screen_error",
       r"(leggimi|leggi|spiegami|guarda|analizza|cos e|che cos e|cosa significa|risolvi|aiutami con) (questo |quest |l )?(errore|messaggio di errore|avviso|problema)( sullo schermo| qui)?",
       rf"{CLAUDE} (cosa e |cos e |di |di leggere |di risolvere )?(questo |quest |l )?(errore|problema)( sullo schermo)?",
       r"(che|quale) errore (e|c e|mi da)( questo| qui)?")
def screen_error(m, raw, ctx):
    return look(ctx, "error", window_only=False, use_claude="claude" in m.string)


@skill("screen_window",
       r"(spiegami|cos e|che cos e|a cosa serve|descrivimi) (questa|sta) (finestra|app|applicazione|pagina|schermata)",
       rf"{CLAUDE} (cos e |a cosa serve |di spiegarmi )?(questa|sta) (finestra|app|pagina|schermata)")
def screen_window(m, raw, ctx):
    return look(ctx, "window", window_only=True, use_claude="claude" in m.string)


@skill("screen_read",
       r"(cosa|che cosa) (dice|c e scritto) (qui|qua|questo|questa|sullo schermo|nella finestra)",
       r"(leggimi|leggi) (cosa c e scritto|questo testo|la finestra|lo schermo|quello che c e (qui|sullo schermo))")
def screen_read(m, raw, ctx):
    return look(ctx, "read", window_only=True, use_claude="claude" in m.string)


@skill("screen_describe",
       r"(cosa|che cosa|che) (c e|vedi|si vede|ho) sullo schermo",
       r"(guarda|descrivi|descrivimi) (lo |il mio )?schermo",
       r"(cosa|che cosa) (vedi|sto facendo)",
       rf"{CLAUDE} (cosa c e |di guardare |di descrivere )?(sullo |lo )?schermo")
def screen_describe(m, raw, ctx):
    return look(ctx, "describe", window_only=False, use_claude="claude" in m.string)
