"""Dati per i widget dell'HUD: CPU, GPU (uso e temperatura), RAM e meteo, con cache per non pesare."""

import logging
import subprocess
import threading
import time
from typing import Optional

log = logging.getLogger(__name__)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_gpu_cache: tuple[float, Optional[dict]] = (0.0, None)
_weather_cache: tuple[float, Optional[dict]] = (0.0, None)
_weather_lock = threading.Lock()


def gpu() -> Optional[dict]:
    """{"util": %, "temp": °C} dalla scheda NVIDIA (nvidia-smi), None se non c'e."""
    global _gpu_cache
    at, value = _gpu_cache
    if time.monotonic() - at < 3:
        return value
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW,
        ).stdout.strip().splitlines()[0].split(",")
        value = {"util": round(float(out[0])), "temp": round(float(out[1]))}
    except Exception:  # noqa: BLE001 - niente NVIDIA o driver: il widget mostra "--"
        value = None
    _gpu_cache = (time.monotonic(), value)
    return value


def weather(city: str) -> Optional[dict]:
    """Meteo attuale della tua citta (aggiornato ogni 30 minuti, in background)."""
    at, value = _weather_cache
    if city and time.monotonic() - at > 1800 and _weather_lock.acquire(blocking=False):
        threading.Thread(target=_refresh_weather, args=(city,), daemon=True).start()
    return value


def _refresh_weather(city: str) -> None:
    global _weather_cache
    try:
        from jarvis.skills.info import weather_data

        data = weather_data(city)
        _weather_cache = (time.monotonic(), {"city": data["city"], "temp": data["temp"], "desc": data["desc"]})
    except Exception as e:  # noqa: BLE001 - internet assente
        log.debug("Meteo per l'HUD non disponibile: %s", e)
        _weather_cache = (time.monotonic() - 1500, _weather_cache[1])  # si riprova tra 5 minuti
    finally:
        _weather_lock.release()


def collect(config: dict) -> dict:
    import psutil

    vm = psutil.virtual_memory()
    return {
        "cpu": round(psutil.cpu_percent(interval=None)),
        "ram": round(vm.percent),
        "ram_used": round(vm.used / 2**30, 1),
        "ram_total": round(vm.total / 2**30),
        "gpu": gpu(),
        "weather": weather(str(config.get("chat", {}).get("city") or "")),
    }
