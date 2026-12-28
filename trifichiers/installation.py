"""Version installée (menu Démarrer) ou version portable (un seul .exe) ?

La version installée a cette forme, dans %LOCALAPPDATA%\\Programs\\Tri Fichiers :

    TriFichiers.exe        petit programme de lancement
    bin-1.4.0\\             tout le reste, déjà décompressé (d'où le démarrage rapide)

Chaque version a son propre dossier « bin-… » : une mise à jour se prépare donc à côté de
celle qui tourne, sans jamais toucher à ses fichiers.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from . import __version__

log = logging.getLogger("trifichiers")

BIN_PREFIX = "bin-"
MUTEX_NAME = "TriFichiersInstalle"  # connu de l'installateur (installer/TriFichiers.iss)
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\TriFichiers_is1"
_mutex = None


def bin_dir() -> Path | None:
    """Dossier « bin-… » de la version installée ; None pour la version portable."""
    if not getattr(sys, "frozen", False):
        return None
    folder = Path(getattr(sys, "_MEIPASS", "")).resolve()
    if folder.name.startswith(BIN_PREFIX) and folder.parent == Path(sys.executable).resolve().parent:
        return folder
    return None


def is_installed() -> bool:
    return bin_dir() is not None


def register_running() -> None:
    """Signale à l'installateur que le programme est ouvert, et à Windows sa version actuelle."""
    global _mutex
    if sys.platform != "win32" or not is_installed():
        return
    try:
        import ctypes
        import winreg

        kernel32 = ctypes.WinDLL("kernel32")
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        _mutex = _mutex or kernel32.CreateMutexW(None, False, MUTEX_NAME)
        # Les mises à jour ne repassent pas par l'installateur : sans cela, la liste des
        # applications de Windows afficherait toujours la version installée au départ.
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as key:
            if winreg.QueryValueEx(key, "DisplayVersion")[0] != __version__:
                winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, __version__)
                winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"Tri Fichiers {__version__}")
    except OSError as exc:
        log.info("version non signalée à Windows : %s", exc)
