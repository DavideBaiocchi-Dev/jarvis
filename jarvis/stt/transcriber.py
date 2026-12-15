"""Trascrizione vocale in locale con faster-whisper.

Prova a usare la GPU NVIDIA (CUDA) e, se qualcosa manca (driver, librerie
cuBLAS/cuDNN), ripiega da solo sulla CPU: Jarvis funziona comunque, solo un po'
piu lento.
"""

import logging
import os
import sys
from pathlib import Path
from typing import Optional

import numpy as np

log = logging.getLogger(__name__)


def _add_nvidia_dlls_to_path() -> None:
    """Rende visibili le DLL CUDA installate da pip (nvidia-cublas-cu12, nvidia-cudnn-cu12).

    Su Windows quei pacchetti mettono le DLL in site-packages/nvidia/<lib>/bin,
    una cartella che CTranslate2 (il motore di faster-whisper) non guarda da
    solo. Le aggiungiamo al PATH prima di caricare il modello.
    """
    if sys.platform != "win32":
        return
    for site_dir in map(Path, sys.path):
        nvidia_dir = site_dir / "nvidia"
        if not nvidia_dir.is_dir():
            continue
        for bin_dir in nvidia_dir.glob("*/bin"):
            path = str(bin_dir)
            if path not in os.environ.get("PATH", ""):
                os.environ["PATH"] = path + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(path)
            except (OSError, AttributeError):
                pass


def _cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - qualunque errore = non disponibile
        return False


class Transcriber:
    def __init__(self, stt_cfg: dict, wake_words: list[str]):
        _add_nvidia_dlls_to_path()
        from faster_whisper import WhisperModel  # import dopo aver sistemato il PATH

        self.language = stt_cfg.get("language", "it")
        self.beam_size = int(stt_cfg.get("beam_size", 5))
        # Il prompt iniziale "abitua" Whisper a scrivere "Jarvis" e i nomi dei comandi
        self.initial_prompt = stt_cfg.get("initial_prompt") or ", ".join(wake_words[:1])

        model_name = stt_cfg.get("model", "small")
        device = stt_cfg.get("device", "auto")
        compute_type = stt_cfg.get("compute_type", "auto")

        attempts = []
        if device in ("auto", "cuda") and _cuda_available():
            attempts.append(("cuda", "float16" if compute_type == "auto" else compute_type))
        if device in ("auto", "cpu") or not attempts:
            attempts.append(("cpu", "int8" if compute_type in ("auto", "float16") else compute_type))

        last_error: Optional[Exception] = None
        for dev, ctype in attempts:
            try:
                log.info("Carico Whisper '%s' su %s (%s)...", model_name, dev, ctype)
                self.model = WhisperModel(model_name, device=dev, compute_type=ctype)
                self.device = dev
                # Prova a vuoto: se mancano le DLL CUDA l'errore esce qui e non al primo comando
                # (rumore leggero e VAD spento, altrimenti il VAD lo scarta e la GPU non lavora)
                noise = (np.random.default_rng(0).standard_normal(16000) * 0.01).astype(np.float32)
                self._run(noise, vad=False)
                log.info("Whisper pronto su %s.", dev.upper())
                return
            except Exception as e:  # noqa: BLE001 - vogliamo ripiegare su qualunque errore
                last_error = e
                log.warning("Whisper su %s non disponibile: %s", dev, e)
        raise RuntimeError(f"Impossibile caricare Whisper: {last_error}")

    def _run(self, audio: np.ndarray, vad: bool = True) -> str:
        segments, _info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=self.beam_size,
            initial_prompt=self.initial_prompt,
            vad_filter=vad,  # ignora i pezzi senza voce
            condition_on_previous_text=False,
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def transcribe(self, audio: np.ndarray) -> str:
        """Restituisce il testo riconosciuto ("" se non c'era voce)."""
        return self._run(audio.astype(np.float32, copy=False))
