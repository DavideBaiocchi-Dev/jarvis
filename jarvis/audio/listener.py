"""Ascolto del microfono con rilevamento automatico di inizio e fine frase.

Il microfono resta sempre aperto (flusso continuo in un thread di sounddevice)
e i blocchi audio finiscono in una coda. listen() legge la coda, aspetta che il
volume superi la soglia (inizio frase) e si ferma dopo un breve silenzio.
Cosi non si perde l'inizio della frase, come succederebbe aprendo il microfono
ogni volta.
"""

import logging
import queue
import time
from typing import Optional

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

BLOCK_SECONDS = 0.03  # 30 ms per blocco
PRE_ROLL_SECONDS = 0.3  # audio tenuto prima dell'inizio frase, per non tagliare la prima sillaba


class Listener:
    def __init__(self, audio_cfg: dict):
        self.sample_rate = int(audio_cfg.get("sample_rate", 16000))
        self.device = audio_cfg.get("device")
        self.silence_seconds = float(audio_cfg.get("silence_seconds", 0.8))
        self.max_phrase_seconds = float(audio_cfg.get("max_phrase_seconds", 12))
        self.min_phrase_seconds = float(audio_cfg.get("min_phrase_seconds", 0.4))
        self.threshold: Optional[float] = audio_cfg.get("energy_threshold")

        # In pausa (dal menu dell'icona) il microfono resta aperto ma tutto viene ignorato
        self.paused = False
        # Volume medio della voce nell'ultima frase: serve a riconoscere le voci di sottofondo
        self.last_level: Optional[float] = None
        self.block_size = int(self.sample_rate * BLOCK_SECONDS)
        self._queue: "queue.Queue[np.ndarray]" = queue.Queue()
        self._stream: Optional[sd.InputStream] = None

    # ------------------------------------------------------------------ #
    def start(self) -> None:
        """Apre il microfono e, se serve, calibra la soglia sul rumore di fondo."""
        self._open()
        if self.threshold is None:
            self.calibrate()

    def _open(self) -> None:
        self._stream = sd.InputStream(
            samplerate=self.sample_rate,
            channels=1,
            dtype="float32",
            blocksize=self.block_size,
            device=self.device,
            callback=self._on_audio,
        )
        self._stream.start()
        self._last_sound = time.monotonic()
        self._last_block = time.monotonic()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:  # noqa: BLE001 - dispositivo gia sparito
                pass
            self._stream = None

    def _reopen(self, why: str) -> None:
        """Riapre il microfono: serve quando le cuffie wireless si ricollegano e il vecchio
        collegamento continua a dare solo silenzio (o niente del tutto)."""
        log.info("Microfono: lo riapro (%s)", why)
        self.stop()
        try:
            self._open()
        except Exception as e:  # noqa: BLE001 - microfono scollegato: si riprova piu tardi
            log.warning("Microfono non disponibile: %s", e)
            self._last_sound = self._last_block = time.monotonic()

    def _on_audio(self, indata, frames, time_info, status) -> None:
        # Chiamata da sounddevice in un thread separato: solo copia in coda
        block = indata[:, 0].copy()
        self._last_block = time.monotonic()
        if np.abs(block).max() > 1e-5:  # anche il fruscio di una stanza silenziosa supera questo valore
            self._last_sound = self._last_block
        self._queue.put(block)

    def _check_alive(self) -> None:
        """Silenzio digitale perfetto per 20 s, o nessun audio per 5 s: il collegamento e morto."""
        now = time.monotonic()
        if self._stream is None or now - self._last_block > 5:
            self._reopen("nessun audio dal microfono")
        elif now - self._last_sound > 20:
            self._reopen("solo silenzio assoluto, forse le cuffie si sono ricollegate")

    def flush(self) -> None:
        """Svuota l'audio accumulato (es. mentre Jarvis parlava, per non sentirsi da solo)."""
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    # ------------------------------------------------------------------ #
    def calibrate(self, seconds: float = 1.0) -> float:
        """Misura il rumore di fondo e imposta la soglia un po' sopra."""
        self.flush()
        levels = []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                levels.append(_rms(self._queue.get(timeout=0.5)))
            except queue.Empty:
                break
        noise = float(np.percentile(levels, 90)) if levels else 0.005
        # Soglia: almeno 3 volte il rumore, con un minimo per stanze molto silenziose
        self.threshold = max(noise * 3.0, 0.008)
        return self.threshold

    def listen(self, timeout: Optional[float] = None) -> Optional[np.ndarray]:
        """Aspetta una frase e la restituisce come array float32 a 16 kHz.

        timeout: secondi massimi di attesa per l'INIZIO della frase
                 (None = aspetta per sempre). Restituisce None se scade.
        """
        started_at = time.monotonic()
        while True:
            remaining = None if timeout is None else timeout - (time.monotonic() - started_at)
            if remaining is not None and remaining <= 0:
                return None
            audio, voiced = self._record_phrase(remaining)
            if audio is None:
                return None
            # Scarta rumori brevi (colpo di tosse, click della tastiera) e riascolta
            if voiced >= self.min_phrase_seconds:
                return audio

    def _record_phrase(self, timeout: Optional[float]) -> tuple[Optional[np.ndarray], float]:
        """Registra una singola frase. Restituisce (audio, secondi di voce)."""
        threshold = self.threshold or 0.01
        pre_roll: list[np.ndarray] = []
        pre_roll_blocks = max(1, int(PRE_ROLL_SECONDS / BLOCK_SECONDS))
        started_at = time.monotonic()

        # 1) Attesa dell'inizio della voce
        while True:
            if timeout is not None and time.monotonic() - started_at > timeout:
                return None, 0.0
            if self.paused:
                self.flush()
                return None, 0.0
            try:
                block = self._queue.get(timeout=0.2)
            except queue.Empty:
                self._check_alive()
                continue
            if self._queue.qsize() == 0:
                self._check_alive()
            pre_roll.append(block)
            if len(pre_roll) > pre_roll_blocks:
                pre_roll.pop(0)
            if _rms(block) > threshold:
                break

        # 2) Registrazione fino a un silenzio abbastanza lungo
        frames = list(pre_roll)
        silent_for = 0.0
        voiced = BLOCK_SECONDS
        voice_levels = [_rms(block)]
        while True:
            try:
                block = self._queue.get(timeout=1.0)
            except queue.Empty:
                break
            frames.append(block)
            level = _rms(block)
            if level > threshold * 0.7:  # isteresi: soglia piu bassa per "ancora voce"
                silent_for = 0.0
                voiced += BLOCK_SECONDS
                voice_levels.append(level)
            else:
                silent_for += BLOCK_SECONDS
            if silent_for >= self.silence_seconds:
                break
            if len(frames) * BLOCK_SECONDS >= self.max_phrase_seconds:
                break

        self.last_level = float(np.median(voice_levels))
        return np.concatenate(frames), voiced


def _rms(block: np.ndarray) -> float:
    """Volume medio di un blocco audio."""
    return float(np.sqrt(np.mean(np.square(block)))) if block.size else 0.0
