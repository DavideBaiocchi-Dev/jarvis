"""Accesso alle DLL di Windows che funziona anche fuori da Windows.

Su Windows `dll("user32")` e il vero `ctypes.WinDLL`. Altrove (test automatici su Linux)
restituisce un segnaposto: si possono importare i moduli e impostare argtypes/restype,
ma chiamare una funzione solleva OSError. Cosi i test non richiedono Windows.
"""

import ctypes
import sys

IS_WINDOWS = sys.platform == "win32"


class Unavailable:
    """Segnaposto di una DLL o di una sua funzione quando Windows non c'e."""

    def __init__(self, name: str):
        object.__setattr__(self, "_name", name)

    def __getattr__(self, attr: str) -> "Unavailable":
        return Unavailable(f"{self._name}.{attr}")

    def __setattr__(self, attr: str, value) -> None:  # argtypes/restype: ignorati
        pass

    def __call__(self, *args, **kwargs):
        raise OSError(f"{self._name}: disponibile solo su Windows")


def dll(name: str):
    if IS_WINDOWS:
        return ctypes.WinDLL(name, use_last_error=True)
    return Unavailable(name)
