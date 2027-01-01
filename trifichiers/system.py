"""Différences entre Windows, macOS et Linux utiles à toute l'application."""

from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

MOD = "Cmd" if IS_MAC else "Ctrl"  # nom affiché de la touche des raccourcis
MOD_EVENT = "Command" if IS_MAC else "Control"  # son nom pour Tk
TRASH_NAME = "la Corbeille Windows" if IS_WINDOWS else "la Corbeille"


def clean_env() -> dict:
    """Environnement pour lancer un autre programme.

    PyInstaller fait passer ses propres bibliothèques avant celles du système : sans remise en
    état, la visionneuse ou le navigateur de l'utilisateur peut refuser de démarrer (Linux).
    """
    env = dict(os.environ)
    if IS_LINUX and getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env
