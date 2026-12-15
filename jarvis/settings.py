"""Impostazioni cambiate dal pannello, salvate in data/settings.json.

config.json resta com'e (commenti e ordine intatti); qui finiscono solo i valori
toccati dal pannello, che all'avvio vengono applicati sopra config.json.
"""

import json
import logging
from copy import deepcopy

from jarvis.config import PROJECT_DIR

log = logging.getLogger(__name__)

SETTINGS_PATH = PROJECT_DIR / "data" / "settings.json"

# Le sole chiavi che il pannello puo cambiare: sezione -> {chiave: tipo}
ALLOWED: dict[str, dict[str, type]] = {
    "tts": {"engine": str, "edge_voice": str, "edge_rate": str, "edge_pitch": str, "volume": float, "muted": bool, "effect": str},
    "chat": {"user_name": list, "city": str, "address": str},
    "modules": {"browser_control": bool},
    "interpreter": {"mode": str},
    "audio": {"energy_threshold": float, "silence_seconds": float},
    "confirmations": {k: bool for k in ("discord_send", "type_in_app_send", "email_send", "shutdown_restart",
                                         "sleep", "empty_bin", "browser_purchase")},
    "hud": {"enabled": bool, "position": str, "size": int, "opacity": float, "widgets": bool, "cards": bool,
            "captions": bool, "boot_animation": bool, "fps": int, "hide_fullscreen": bool, "idle_visible": bool,
            "card_seconds": float, "caption_seconds": float},
    "conversation": {"enabled": bool, "window_seconds": float, "game_mode": bool, "game_window_seconds": float},
}


def load_overrides() -> dict:
    if not SETTINGS_PATH.exists():
        return {}
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as e:
        log.warning("settings.json non leggibile, lo ignoro: %s", e)
        return {}


def clean(changes: dict) -> dict:
    """Tiene solo chiavi permesse e valori del tipo giusto."""
    out: dict = {}
    for section, keys in ALLOWED.items():
        for key, kind in keys.items():
            value = (changes.get(section) or {}).get(key, None) if isinstance(changes.get(section), dict) else None
            if value is None:
                continue
            try:
                if kind is list:
                    value = [str(v).strip() for v in value if str(v).strip()] if isinstance(value, list) else None
                elif kind is bool:
                    value = bool(value)
                else:
                    value = kind(value)
            except (TypeError, ValueError):
                continue
            if value is not None:
                out.setdefault(section, {})[key] = value
    return out


def save_overrides(changes: dict) -> dict:
    """Unisce le modifiche a quelle gia salvate e scrive il file. Restituisce tutto il salvato."""
    current = load_overrides()
    for section, values in clean(changes).items():
        current.setdefault(section, {}).update(values)
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(SETTINGS_PATH)  # scrittura sicura: mai un file a meta
    return current


def apply(config: dict, overrides: dict) -> dict:
    merged = deepcopy(config)
    for section, values in clean(overrides).items():
        merged.setdefault(section, {}).update(values)
    return merged
