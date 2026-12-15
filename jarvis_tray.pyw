"""Avvio di Jarvis in background con l'icona vicino all'orologio (nessuna console).

Si lancia con il pythonw del venv; il collegamento "Jarvis.lnk" fa esattamente questo.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis.tray import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
