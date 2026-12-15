"""Risposte vocali di Jarvis.

Due motori, scelti con tts.engine in config.json:
- "edge": voci neurali Microsoft (es. it-IT-DiegoNeural) tramite edge-tts.
  Qualita molto alta, gratis e senza chiave, ma serve internet: viene inviato
  solo il testo della risposta, mai l'audio del microfono.
- "sapi": voci di Windows tramite pyttsx3 (es. Elsa), tutto in locale.

Con "edge", se internet manca o il servizio non risponde, Jarvis ripiega da
solo su "sapi": non resta mai muto. Le frasi pronunciate vengono salvate in
cache su disco, cosi le risposte ricorrenti ("Dimmi.", "Fatto, ho aperto
YouTube.") partono subito e funzionano anche offline.
"""

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
import io
import logging
import os
import threading
from pathlib import Path

import numpy as np

from jarvis.config import PROJECT_DIR

log = logging.getLogger(__name__)
dialog = logging.getLogger("jarvis.dialog")  # le frasi sentite e dette

CACHE_DIR = PROJECT_DIR / ".cache" / "tts"
CACHE_MAX_MB = 50  # oltre questa dimensione si cancellano le frasi usate meno di recente
EDGE_SAMPLE_RATE = 24000


class PartlySpoken(Exception):
    """La voce online si e fermata a meta: resta da dire `remaining` (lo dice la voce di riserva)."""

    def __init__(self, remaining: str, cause: Exception):
        super().__init__(str(cause) or type(cause).__name__)
        self.remaining = remaining
        self.cause = cause


def split_speech(text: str, limit: int = 160) -> list[str]:
    """Divide una risposta lunga in pezzi da dire uno dopo l'altro (a fine frase, al massimo ~limit caratteri).

    La voce online scarica un pezzo alla volta: il primo parte subito e i seguenti si preparano mentre
    Jarvis parla, invece di aspettare (e a volte scadere) su tutto il testo.
    """
    import re

    sentences = [s for s in re.split(r"(?<=[.!?…;:])\s+", text.strip()) if s]
    parts: list[str] = []
    for sentence in sentences:
        while len(sentence) > limit:  # frase lunghissima senza punti: si taglia a una virgola o a uno spazio
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind(" ", 0, limit))
            cut = cut if cut > limit // 3 else limit
            parts.append(sentence[:cut + 1].strip())
            sentence = sentence[cut + 1:].strip()
        if parts and len(parts[-1]) + 1 + len(sentence) <= limit:
            parts[-1] = f"{parts[-1]} {sentence}"
        elif sentence:
            parts.append(sentence)
    return parts or ([text] if text else [])


def prune_cache(cache_dir: Path = CACHE_DIR, max_bytes: int = CACHE_MAX_MB * 1024 * 1024) -> int:
    """Tiene la cache delle voci sotto max_bytes, togliendo prima le frasi non usate da piu tempo.

    Ogni volta che una frase viene riletta dalla cache il suo file viene "toccato",
    quindi la data di modifica dice quando e stata usata l'ultima volta.
    Restituisce quanti file ha cancellato.
    """
    try:
        files = [(f.stat().st_mtime, f.stat().st_size, f) for f in cache_dir.glob("*.mp3")]
    except OSError:
        return 0
    total = sum(size for _, size, _ in files)
    removed = 0
    for _, size, f in sorted(files, key=lambda x: x[0]):  # i piu vecchi per primi
        if total <= max_bytes:
            break
        try:
            f.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    if removed:
        log.info("Cache delle voci: tolte %d frasi vecchie", removed)
    return removed


class SapiVoice:
    """Voce di Windows (SAPI5) via pyttsx3: locale, sempre disponibile."""

    def __init__(self, tts_cfg: dict):
        import pyttsx3

        self._pyttsx3 = pyttsx3
        self.rate = int(tts_cfg.get("rate", 185))
        self.volume = float(tts_cfg.get("volume", 1.0))
        self.voice_hint = (tts_cfg.get("voice_hint") or "").lower()
        self.voice_id = self._pick_italian_voice()

    def _pick_italian_voice(self):
        """Cerca una voce italiana; preferisce quella che contiene voice_hint (es. 'Elsa')."""
        engine = self._pyttsx3.init()
        voices = engine.getProperty("voices")
        engine.stop()

        def is_italian(v) -> bool:
            text = f"{v.name} {v.id} {getattr(v, 'languages', '')}".lower()
            return "ital" in text or "it-it" in text or "it_it" in text

        italian = [v for v in voices if is_italian(v)]
        preferred = [v for v in italian if self.voice_hint and self.voice_hint in v.name.lower()]
        chosen = (preferred or italian or [None])[0]
        if chosen is None:
            log.warning(
                "Nessuna voce italiana di Windows: installa 'Italiano' in Impostazioni > Ora e lingua > Voce."
            )
            return None
        log.info("Voce di riserva: %s", chosen.name)
        return chosen.id

    def say(self, text: str) -> None:
        # Un motore nuovo a ogni frase: evita il blocco noto di pyttsx3 alla seconda runAndWait()
        engine = self._pyttsx3.init()
        if self.voice_id:
            engine.setProperty("voice", self.voice_id)
        engine.setProperty("rate", self.rate)
        engine.setProperty("volume", self.volume)
        from jarvis import events

        events.emit("speech", levels=[], fps=30, seconds=0)  # inizia a parlare: l'HUD mostra la scritta ora
        engine.say(text)
        engine.runAndWait()
        engine.stop()


class EdgeVoice:
    """Voce neurale Microsoft via edge-tts, con cache su disco delle frasi gia dette."""

    def __init__(self, tts_cfg: dict):
        import edge_tts  # noqa: F401 - controlla subito che il pacchetto ci sia

        self.voice = tts_cfg.get("edge_voice", "it-IT-DiegoNeural")
        self.rate = tts_cfg.get("edge_rate", "+0%")
        self.pitch = tts_cfg.get("edge_pitch", "+0Hz")
        self.volume = float(tts_cfg.get("volume", 1.0))
        self.timeout = float(tts_cfg.get("edge_timeout_seconds", 12))
        self.use_cache = bool(tts_cfg.get("cache", True))
        if self.use_cache:
            prune_cache(max_bytes=int(float(tts_cfg.get("cache_max_mb", CACHE_MAX_MB)) * 1024 * 1024))
        self.effect = tts_cfg.get("effect", "none")  # "none" | "assistant"
        log.info("Voce: %s", self.voice)

    def _cache_path(self, text: str) -> Path:
        key = hashlib.sha1(f"{self.voice}|{self.rate}|{self.pitch}|{text}".encode("utf-8")).hexdigest()
        return CACHE_DIR / f"{key}.mp3"

    async def _download(self, text: str) -> bytes:
        import edge_tts

        communicate = edge_tts.Communicate(text, self.voice, rate=self.rate, pitch=self.pitch)
        data = bytearray()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                data.extend(chunk["data"])
        return bytes(data)

    def synthesize(self, text: str) -> bytes:
        """Restituisce l'mp3 della frase (dalla cache se c'e). Solleva un'eccezione se fallisce."""
        path = self._cache_path(text)
        if self.use_cache and path.exists():
            try:
                os.utime(path)  # "usata adesso": prune_cache la terra per ultima
            except OSError:
                pass
            return path.read_bytes()
        # In un thread a parte con il suo event loop: se nel thread di Jarvis ce n'e gia uno
        # (Playwright, altre librerie) asyncio.run() fallirebbe e si ripiegherebbe su Elsa
        with ThreadPoolExecutor(max_workers=1) as pool:
            mp3 = pool.submit(
                lambda: asyncio.run(asyncio.wait_for(self._download(text), timeout=self.timeout))
            ).result()
        if not mp3:
            raise RuntimeError("edge-tts non ha restituito audio")
        if self.use_cache:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(mp3)
        return mp3

    def _prepare(self, text: str) -> np.ndarray:
        audio = _trim_silence(_decode_mp3(self.synthesize(text)))
        if self.effect == "assistant":
            audio = _assistant_effect(audio, EDGE_SAMPLE_RATE)
        return audio * self.volume

    def say(self, text: str) -> None:
        """Un pezzo alla volta: mentre suona il pezzo corrente si prepara il seguente."""
        parts = split_speech(text)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self._prepare, parts[0])
            for i in range(len(parts)):
                try:
                    audio = future.result()
                except Exception as e:  # noqa: BLE001
                    if i == 0:
                        raise  # non ha detto niente: la riserva dice tutto
                    raise PartlySpoken(" ".join(parts[i:]), e) from e
                if i + 1 < len(parts):
                    future = pool.submit(self._prepare, parts[i + 1])
                _play(audio, EDGE_SAMPLE_RATE)


def _assistant_effect(x: np.ndarray, sr: int) -> np.ndarray:
    """Effetto originale "assistente IA": leggero timbro metallico, bassi puliti, un filo d'eco.

    Non imita nessuna voce reale: e un trattamento del suono, come una voce che esce da un casco.
    """
    if x.size == 0:
        return x
    # 1) Timbro metallico: la voce sommata a una sua copia ritardata di pochi millisecondi (filtro a pettine)
    d = int(0.0065 * sr)
    y = x.copy()
    y[d:] += 0.38 * x[:-d]
    # 2) Bassi alleggeriti: si toglie la media mobile (~150 Hz), suono piu "da altoparlante"
    w = max(1, int(sr / 150))
    c = np.cumsum(np.concatenate([np.zeros(w, dtype=np.float32), y]))
    low = (c[w:] - c[:-w]) / w
    hp = (y - 0.85 * low).astype(np.float32)
    # 3) Piccola stanza: eco cortissima che sfuma (riverbero leggero)
    rng = np.random.default_rng(7)
    n = int(0.16 * sr)
    ir = rng.standard_normal(n).astype(np.float32) * np.exp(-np.linspace(0, 7, n)).astype(np.float32)
    ir /= np.abs(ir).sum()
    wet = np.convolve(hp, ir)[: hp.size]
    out = 0.86 * hp + 0.55 * wet
    tail = np.convolve(hp, ir)[hp.size:]  # la coda dell'eco dopo l'ultima parola
    out = np.concatenate([out, 0.55 * tail])
    peak = np.abs(out).max()
    return (out / peak * 0.92).astype(np.float32) if peak > 0 else out


def _trim_silence(audio: np.ndarray, threshold: float = 0.004, margin_s: float = 0.05) -> np.ndarray:
    """Toglie il silenzio che edge-tts mette all'inizio e alla fine: Jarvis risponde prima."""
    loud = np.flatnonzero(np.abs(audio) > threshold)
    if loud.size == 0:
        return audio
    margin = int(margin_s * EDGE_SAMPLE_RATE)
    return audio[max(0, loud[0] - margin): loud[-1] + margin * 2]


def _decode_mp3(mp3: bytes) -> np.ndarray:
    """mp3 -> array float32 mono a 24 kHz (usa PyAV, gia installato con faster-whisper)."""
    import av

    resampler = av.AudioResampler(format="flt", layout="mono", rate=EDGE_SAMPLE_RATE)
    parts = []
    with av.open(io.BytesIO(mp3)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):  # svuota il resampler
            parts.append(out.to_ndarray().reshape(-1))
    return np.concatenate(parts).astype(np.float32) if parts else np.zeros(0, dtype=np.float32)


def envelope(audio: np.ndarray, sample_rate: int, fps: int = 30) -> list[float]:
    """Volume della voce fotogramma per fotogramma (0-1): l'HUD fa vibrare la sfera a tempo."""
    step = max(1, sample_rate // fps)
    n = audio.size // step
    if n == 0:
        return []
    frames = audio[: n * step].reshape(n, step)
    rms = np.sqrt(np.mean(np.square(frames), axis=1))
    peak = float(rms.max()) or 1.0
    return [round(float(v) / peak, 3) for v in rms]


def _play(audio: np.ndarray, sample_rate: int) -> None:
    """Riproduce l'audio e aspetta che finisca (cosi Jarvis non si ascolta da solo)."""
    import sounddevice as sd

    if audio.size:
        from jarvis import events

        events.emit("speech", levels=envelope(audio, sample_rate), fps=30, seconds=round(audio.size / sample_rate, 2))
        sd.play(audio, sample_rate)
        sd.wait()


class Speaker:
    def __init__(self, tts_cfg: dict, enabled: bool = True):
        self.enabled = enabled
        self.muted = False  # dal pannello: Jarvis esegue i comandi ma non parla
        self.primary: EdgeVoice | SapiVoice | None = None
        self.fallback: SapiVoice | None = None
        self._lock = threading.Lock()  # una frase alla volta (assistente e "Prova voce" del pannello)
        if enabled:
            self.configure(tts_cfg)

    def configure(self, tts_cfg: dict) -> None:
        """(Ri)crea le voci con le impostazioni nuove: usato anche dal pannello, a Jarvis acceso."""
        self.muted = bool(tts_cfg.get("muted", False))
        primary: EdgeVoice | SapiVoice | None = None
        fallback: SapiVoice | None = None
        if tts_cfg.get("engine", "edge") == "edge":
            try:
                primary = EdgeVoice(tts_cfg)
            except ImportError:
                log.warning("edge-tts non installato: uso la voce di Windows. (pip install edge-tts)")
        # La voce di Windows c'e sempre: e il motore principale con "sapi", la riserva con "edge"
        sapi = self.fallback if isinstance(self.fallback, SapiVoice) else None
        if sapi is None or sapi.rate != int(tts_cfg.get("rate", 185)):
            sapi = SapiVoice(tts_cfg)
        sapi.volume = float(tts_cfg.get("volume", 1.0))
        if primary is None:
            primary = sapi
        else:
            fallback = sapi
        # Niente attesa del lock: se Jarvis sta parlando, la voce nuova vale dalla frase dopo
        # (prima il cambio voce dal pannello restava bloccato finche la frase non finiva)
        self.primary, self.fallback = primary, fallback

    @staticmethod
    def stop_playback() -> None:
        """Interrompe la frase in corso (usato da "Prova voce" per non mettere le prove in coda)."""
        import sounddevice as sd

        try:
            sd.stop()
        except Exception:  # noqa: BLE001
            pass

    def say(self, text: str, force: bool = False) -> None:
        """force=True: parla anche se muto (es. "Prova voce" nel pannello)."""
        dialog.info("Jarvis: %s", text)
        if not self.enabled or self.primary is None or (self.muted and not force):
            return
        with self._lock:
            try:
                self.primary.say(text)
            except PartlySpoken as e:  # la voce online si e fermata a meta: la riserva dice solo il resto
                log.warning("Voce online interrotta (%s), finisco con quella di Windows.", e)
                if self.fallback is not None:
                    self.fallback.say(e.remaining)
            except Exception as e:  # noqa: BLE001 - qualunque problema di rete: si passa alla riserva
                if self.fallback is None:
                    log.warning("Sintesi vocale fallita: %s", e)
                    return
                reason = str(e) or ("tempo scaduto" if isinstance(e, TimeoutError) else type(e).__name__)
                log.warning("Voce online non disponibile (%s), uso quella di Windows.", reason)
                self.fallback.say(text)

    def precache(self, phrases: list[str]) -> None:
        """Scarica in anticipo le frasi ricorrenti: poi Jarvis le dice senza attendere internet.

        Gira in un thread a parte; se cambi voce dal pannello riparte con quella nuova.
        """
        voice = self.primary
        if not isinstance(voice, EdgeVoice) or not voice.use_cache:
            return
        done = 0
        # La voce dice un pezzo alla volta (split_speech): la cache e per pezzo
        pieces = [p for phrase in phrases for p in split_speech(phrase)]
        for text in dict.fromkeys(pieces):  # senza doppioni, nell'ordine
            if self.primary is not voice:
                return  # voce cambiata nel frattempo
            if voice._cache_path(text).exists():
                continue
            try:
                voice.synthesize(text)
                done += 1
            except Exception:  # noqa: BLE001 - internet assente: si riprovera la prossima volta
                return
        if done:
            log.info("Voce: %d frasi preparate in anticipo", done)
