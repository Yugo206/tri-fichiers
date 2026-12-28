"""Sous quelle forme tourne le programme ?

- Windows : version portable (un seul .exe) ou version installée (menu Démarrer) ;
- macOS   : « Tri Fichiers.app », normalement dans le dossier Applications ;
- Linux   : un seul fichier AppImage.

La version installée sous Windows a cette forme, dans %LOCALAPPDATA%\\Programs\\Tri Fichiers :

    TriFichiers.exe        petit programme de lancement
    bin-1.4.0\\             tout le reste, déjà décompressé (d'où le démarrage rapide)

Chaque version a son propre dossier « bin-… » : une mise à jour se prépare donc à côté de
celle qui tourne, sans jamais toucher à ses fichiers.
"""

from __future__ import annotations

import logging
import os
import re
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
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return None
    folder = Path(getattr(sys, "_MEIPASS", "")).resolve()
    if folder.name.startswith(BIN_PREFIX) and folder.parent == Path(sys.executable).resolve().parent:
        return folder
    return None


def is_installed() -> bool:
    return bin_dir() is not None


def appimage() -> Path | None:
    """Fichier AppImage en cours d'exécution (Linux)."""
    path = os.environ.get("APPIMAGE")
    return Path(path) if path and getattr(sys, "frozen", False) and sys.platform.startswith("linux") else None


def mac_app() -> Path | None:
    """Dossier « Tri Fichiers.app » en cours d'exécution (macOS)."""
    if not getattr(sys, "frozen", False) or sys.platform != "darwin":
        return None
    return next((p for p in Path(sys.executable).resolve().parents if p.suffix == ".app"), None)


def mac_app_misplaced() -> bool:
    """App ouverte sans être passée par Applications : macOS la fait alors tourner depuis une
    copie temporaire en lecture seule, qui ne peut pas être mise à jour."""
    app = mac_app()
    return app is not None and ("/AppTranslocation/" in str(app) or str(app).startswith("/Volumes/"))


def uses_user_folder() -> bool:
    """Réglages dans le dossier de l'utilisateur, et non à côté du programme (version portable)."""
    return is_installed() or appimage() is not None or mac_app() is not None


def add_to_linux_menu(icon: str) -> Path:
    """Ajoute l'AppImage au menu des applications."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    target_icon = data / "icons" / "hicolor" / "256x256" / "apps" / "trifichiers.png"
    entry = data / "applications" / "trifichiers.desktop"
    for path in (target_icon, entry):
        path.parent.mkdir(parents=True, exist_ok=True)
    target_icon.write_bytes(Path(icon).read_bytes())
    # double échappement voulu par le format .desktop : celui des guillemets, puis celui du texte
    program = re.sub(r'["`$\\]', lambda m: "\\\\" + ("\\\\" if m[0] == "\\" else m[0]), str(appimage()))
    program = program.replace("%", "%%")
    entry.write_text("[Desktop Entry]\nType=Application\nName=Tri Fichiers\n"
                     "Comment=Trier ses fichiers un par un\n"
                     f'Exec="{program}" %f\nIcon=trifichiers\nCategories=Utility;\nMimeType=inode/directory;\n'
                     "StartupWMClass=TriFichiers\nTerminal=false\n", encoding="utf-8")
    return entry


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
