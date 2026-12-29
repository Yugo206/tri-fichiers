"""Thème clair ou sombre de l'ordinateur, et ses changements pendant que le programme est ouvert."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading

from .system import IS_MAC, IS_WINDOWS, clean_env

log = logging.getLogger("trifichiers")
CHECK_MS = 2000  # entre deux vérifications
ANSWER_MS = 250  # temps laissé au système pour répondre


def _output(*command: str) -> str | None:
    """Réponse d'une commande du système ; None si elle n'existe pas, échoue ou tarde."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=1.5, env=clean_env())
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _windows() -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"  # valeur absente : Windows est en clair


def _mac() -> str | None:
    # Ce réglage n'existe qu'en mode sombre ; il suit aussi le mode « Automatique ».
    return "dark" if (_output("defaults", "read", "-g", "AppleInterfaceStyle") or "").lower() == "dark" else "light"


def _linux() -> str | None:
    known = False
    bus = os.environ.get("DBUS_SESSION_BUS_ADDRESS") or os.path.exists(
        os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/inexistant", "bus"))
    if bus:  # réglage commun à GNOME, KDE, Cinnamon…
        answer = _output("gdbus", "call", "--session", "--timeout", "1", "--dest", "org.freedesktop.portal.Desktop",
                         "--object-path", "/org/freedesktop/portal/desktop",
                         "--method", "org.freedesktop.portal.Settings.Read",
                         "org.freedesktop.appearance", "color-scheme")
        match = re.search(r"uint32 (\d)", answer or "")
        if match:
            if match[1] in "12":
                return "dark" if match[1] == "1" else "light"
            known = True  # 0 : pas de préférence, le nom du thème peut encore trancher
    if "XFCE" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper():
        questions = [("xfconf-query", "-c", "xsettings", "-p", "/Net/ThemeName")]
    else:
        questions = [("gsettings", "get", "org.gnome.desktop.interface", name) for name in ("color-scheme", "gtk-theme")]
    for question in questions:
        answer = _output(*question)
        if answer is not None:
            known = True
            if "dark" in answer.lower():
                return "dark"
            if "prefer-light" in answer:
                return "light"
    return "light" if known else None


def system_theme() -> str | None:
    """« dark », « light », ou None si l'ordinateur ne le dit pas."""
    try:
        return _windows() if IS_WINDOWS else _mac() if IS_MAC else _linux()
    except Exception:
        log.exception("thème de l'ordinateur illisible")
        return None


class ThemeWatcher:
    """Appelle `on_change(thème)` quand celui de l'ordinateur change. La lecture se fait à part, sans rien figer."""

    def __init__(self, root, on_change) -> None:
        self.root, self.on_change = root, on_change
        self.theme = "dark"
        self._job = None
        self._reading = False
        self._found: str | None = None
        root.bind("<FocusIn>", self._on_focus, add="+")

    def start(self) -> str:
        """Lit le thème tout de suite, puis le surveille."""
        self.theme = system_theme() or "dark"
        self._found = None
        self._plan(CHECK_MS, self._ask)
        return self.theme

    def stop(self) -> None:
        if self._job is not None:
            self.root.after_cancel(self._job)
            self._job = None

    def _plan(self, delay: int, step) -> None:
        self.stop()
        self._job = self.root.after(delay, step)

    def _on_focus(self, event) -> None:
        if event.widget is self.root and self._job is not None:
            self._ask()

    def _ask(self) -> None:
        if not self._reading and self.root.state() != "iconic":
            self._reading = True
            threading.Thread(target=self._read, name="theme", daemon=True).start()
        self._plan(ANSWER_MS, self._check)

    def _read(self) -> None:
        self._found = system_theme()
        self._reading = False

    def _check(self) -> None:
        self._plan(CHECK_MS, self._ask)
        found, self._found = self._found, None
        if found and found != self.theme:
            self.theme = found
            self.on_change(found)
