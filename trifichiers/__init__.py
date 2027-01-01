"""Tri Fichiers : trier ses fichiers un par un (garder / supprimer)."""

import os
import sys

APP_NAME = "Tri Fichiers"
__version__ = "1.4.0"

if hasattr(sys, "_MEIPASS"):  # fausse version suivante, construite seulement pour essayer la mise à jour
    _essai = os.path.join(sys._MEIPASS, "assets", "version_essai.txt")
    if os.path.exists(_essai):
        with open(_essai, encoding="ascii") as _fh:
            __version__ = _fh.read().strip()
