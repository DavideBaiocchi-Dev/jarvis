"""Caricamento e controllo di config.json.

Ordine (l'ultimo vince):
1. config.json        - impostazioni di base, nella repo, uguali per tutti;
2. config.local.json  - le TUE aggiunte (nome, programmi, siti...), fuori dalla repo (.gitignore);
3. data/settings.json - le scelte fatte dal pannello.
"""

import json
from pathlib import Path

# Cartella principale del progetto (quella che contiene config.json)
PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_DIR / "config.json"
LOCAL_CONFIG_PATH = PROJECT_DIR / "config.local.json"

# Sezioni senza le quali Jarvis non puo partire
REQUIRED_SECTIONS = ("wake_words", "verbs", "programs", "websites", "stt", "audio", "tts")


class ConfigError(Exception):
    """Errore leggibile da mostrare all'utente quando config.json non va bene."""


def _read_json(path: Path) -> dict:
    try:
        # utf-8-sig: accetta anche il BOM che Blocco note e PowerShell 5 mettono all'inizio del file
        with path.open(encoding="utf-8-sig") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        # Errore tipico: virgola mancante o di troppo dopo aver aggiunto un comando
        raise ConfigError(
            f"{path.name} non e un JSON valido (riga {e.lineno}, colonna {e.colno}): {e.msg}"
        ) from e
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} deve contenere un oggetto JSON {{...}}")
    return data


def deep_merge(base: dict, extra: dict) -> dict:
    """Unisce extra sopra base: le sezioni si fondono chiave per chiave, liste e valori si sostituiscono."""
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_config(path: Path | str | None = None, personal: bool = True) -> dict:
    """personal=False: solo config.json, senza config.local.json e pannello (per i test, uguali su ogni PC).

    config.local.json e il pannello valgono solo per il config principale, non per un --config a parte.
    """
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    if not path.exists():
        raise ConfigError(f"File di configurazione non trovato: {path}")
    config = _read_json(path)

    is_main = personal and path == DEFAULT_CONFIG_PATH
    if is_main and LOCAL_CONFIG_PATH.exists():
        config = deep_merge(config, _read_json(LOCAL_CONFIG_PATH))

    missing = [s for s in REQUIRED_SECTIONS if s not in config]
    if missing:
        raise ConfigError(f"Nella configurazione mancano le sezioni: {', '.join(missing)}")

    _check_entries(config, "programs", ("path", "command", "uri"))
    _check_entries(config, "websites", ("url",))

    # Le scelte fatte dal pannello (data/settings.json) vincono su tutto.
    if is_main:
        from jarvis import settings

        config = settings.apply(config, settings.load_overrides())
    return config


def _check_entries(config: dict, section: str, keys: tuple[str, ...]) -> None:
    """Ogni programma/sito deve dire come aprirlo."""
    for name, entry in config[section].items():
        if name.startswith("_"):
            continue
        if not isinstance(entry, dict) or not any(k in entry for k in keys):
            raise ConfigError(
                f"In config.json, {section} -> \"{name}\" deve avere almeno uno tra: {', '.join(keys)}"
            )
