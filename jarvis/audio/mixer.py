"""Volume di Windows con le API del mixer (Core Audio, tramite pycaw).

- volume generale: lettura e impostazione esatte (non piu "premi il tasto volume N volte");
- volume per app, come nel mixer di Windows: ogni programma che suona ha una sua "sessione".

Fuori da Windows (o senza pycaw) ogni funzione solleva MixerUnavailable: chi la usa
ripiega sui tasti del volume.
"""

import logging
from typing import Iterable, Optional

log = logging.getLogger(__name__)


class MixerUnavailable(Exception):
    pass


def _com() -> None:
    try:
        import comtypes

        comtypes.CoInitialize()  # ogni thread che usa COM deve inizializzarlo (va bene anche due volte)
    except ImportError as e:
        raise MixerUnavailable("comtypes non installato") from e
    except OSError:
        pass


def _pycaw():
    try:
        from pycaw import pycaw
    except ImportError as e:  # Linux nei test, o pacchetto mancante
        raise MixerUnavailable("pycaw non installato") from e
    _com()
    return pycaw


def _endpoint():
    """Il controllo del volume degli altoparlanti predefiniti."""
    pycaw = _pycaw()
    speakers = pycaw.AudioUtilities.GetSpeakers()
    endpoint = getattr(speakers, "EndpointVolume", None)  # pycaw recenti
    if endpoint is not None:
        return endpoint
    from ctypes import POINTER, cast

    from comtypes import CLSCTX_ALL

    interface = speakers.Activate(pycaw.IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(pycaw.IAudioEndpointVolume))


def master_volume() -> float:
    """Volume generale da 0 a 1."""
    return float(_endpoint().GetMasterVolumeLevelScalar())


def set_master_volume(value: float) -> float:
    value = max(0.0, min(1.0, value))
    endpoint = _endpoint()
    if value > 0:
        endpoint.SetMute(0, None)
    endpoint.SetMasterVolumeLevelScalar(value, None)
    return value


def master_muted() -> bool:
    return bool(_endpoint().GetMute())


# ---------------------------------------------------------------------- #
# Volume per app
# ---------------------------------------------------------------------- #
def _sessions(process_names: Iterable[str]):
    wanted = {n.lower() for n in process_names}
    found = []
    for session in _pycaw().AudioUtilities.GetAllSessions():
        proc = getattr(session, "Process", None)
        try:
            name = proc.name().lower() if proc else ""
        except Exception:  # noqa: BLE001 - processo appena chiuso
            continue
        if name in wanted:
            found.append(session.SimpleAudioVolume)
    return found


def app_volume(process_names: Iterable[str]) -> Optional[float]:
    """Volume (0-1) dell'app nel mixer; None se in questo momento non usa l'audio."""
    sessions = _sessions(process_names)
    if not sessions:
        return None
    return max(float(s.GetMasterVolume()) for s in sessions)


def set_app_volume(process_names: Iterable[str], value: float) -> Optional[float]:
    sessions = _sessions(process_names)
    if not sessions:
        return None
    value = max(0.0, min(1.0, value))
    for s in sessions:
        if value > 0:
            s.SetMute(0, None)
        s.SetMasterVolume(value, None)
    return value


def change_app_volume(process_names: Iterable[str], delta: float) -> Optional[float]:
    names = list(process_names)
    current = app_volume(names)
    if current is None:
        return None
    return set_app_volume(names, current + delta)


def set_app_mute(process_names: Iterable[str], mute: Optional[bool] = None) -> Optional[bool]:
    """mute=None: inverte. Restituisce lo stato nuovo, None se l'app non usa l'audio."""
    sessions = _sessions(process_names)
    if not sessions:
        return None
    if mute is None:
        mute = not all(bool(s.GetMute()) for s in sessions)
    for s in sessions:
        s.SetMute(1 if mute else 0, None)
    return mute
