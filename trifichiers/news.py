"""Onglet « Quoi de neuf ? » : les notes de version publiées sur GitHub.

Sans internet, on affiche celles fournies avec le programme (assets/nouveautes.md), dont la CI
publie la partie correspondante avec chaque version (tools/note_de_version.py).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

from . import __version__
from .pages import Card, SidePages
from .updater import REPO_ID, _get, is_newer, parse_version
from .widgets import capitalized

log = logging.getLogger("trifichiers")

NOTES_URL = os.environ.get("TRIFICHIERS_NOTES_URL",
                           f"https://api.github.com/repositories/{REPO_ID}/releases?per_page=20")
PAGE_ONLY = "<!-- page GitHub -->"  # la suite ne concerne que la page de téléchargement
MONTHS = ("janvier février mars avril mai juin juillet août septembre octobre novembre décembre").split()


@dataclass
class Note:
    version: str
    text: str
    date: str = ""  # « 28 décembre 2026 »


def bundled_notes() -> list[Note]:
    base = getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent
    try:
        content = (Path(base) / "assets" / "nouveautes.md").read_text(encoding="utf-8")
    except OSError:
        return []
    parts = re.split(r"^## +v?(\d[\d.]*).*$", content, flags=re.M)
    return [Note(version, text.strip()) for version, text in zip(parts[1::2], parts[2::2])]


def clean(body: str) -> str:
    """Retire ce que GitHub ajoute tout seul et ce qui ne concerne que sa page."""
    return re.split(re.escape(PAGE_ONLY) + r"|^## What's Changed|^\*\*Full Changelog\*\*", body or "",
                    maxsplit=1, flags=re.M)[0].strip()


def french_date(iso: str) -> str:
    match = re.match(r"(\d{4})-(\d\d)-(\d\d)", iso or "")
    if not match or not 1 <= int(match[2]) <= 12:
        return ""
    day = int(match[3])
    return f"{'1er' if day == 1 else day} {MONTHS[int(match[2]) - 1]} {match[1]}"


def fetch_notes(url: str | None = None, timeout: float = 15.0) -> list[Note]:
    with _get(url or NOTES_URL, timeout) as resp:
        data = json.load(resp)
    return [Note(str(r.get("tag_name") or "").lstrip("vV"), clean(str(r.get("body") or "")),
                 french_date(str(r.get("published_at") or "")))
            for r in data if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")]


def merge(online: list[Note], bundled: list[Note]) -> list[Note]:
    """Le texte de GitHub est prioritaire ; à défaut, celui fourni avec le programme."""
    notes = {n.version: Note(n.version, n.text) for n in bundled}
    for note in online:
        text = note.text or (notes[note.version].text if note.version in notes else "")
        if note.version and text:
            notes[note.version] = Note(note.version, text, note.date)
    return sorted(notes.values(), key=lambda n: parse_version(n.version), reverse=True)


GROUP_STYLES = {"nouveau": "New.TLabel", "amélioré": "Better.TLabel", "corrigé": "Fixed.TLabel"}


def plain(text: str) -> str:
    """Retire la mise en forme de GitHub : gras, liens, code."""
    return re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text).replace("**", "").replace("`", "").strip()


def parse(text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Une note en groupes : [(« Nouveau », [(titre, explication), …]), …]"""
    groups: list[tuple[str, list[tuple[str, str]]]] = [("", [])]
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#"):
            groups.append((plain(line.lstrip("#")), []))
        elif line:
            line = re.sub(r"^[-*] ", "", line)
            match = re.match(r"\*\*(.+?)\*\*\s*[:,]\s*(.+)", line)  # « **Titre** : explication »
            title, detail = (match[1], capitalized(match[2])) if match else (line, "")
            groups[-1][1].append((plain(title), plain(detail)))
    return [group for group in groups if group[1]]


class NewsTab(SidePages):
    """Une version à la fois, la plus récente d'abord."""

    def __init__(self, master, on_close) -> None:
        super().__init__(master, on_show=self._show)
        self.on_close = on_close
        self.source = self.footer
        self.notes = bundled_notes()
        self.ready_version = ""  # version téléchargée, installée à la fermeture
        self._state = ""  # "" (à demander), "loading", "done"
        self._result: list[Note] | Exception | None = None
        self.render(__version__)

    # ------------------------------------------------------- récupération --
    def load(self) -> None:
        """Demande les notes à GitHub, sans bloquer la fenêtre."""
        if self._state:
            return
        self._state, self._result = "loading", None
        self.source.configure(text="Lecture sur GitHub…")
        threading.Thread(target=self._worker, daemon=True, name="nouveautes").start()
        self.after(100, self._poll)

    def _worker(self) -> None:
        try:
            self._result = fetch_notes()
        except Exception as exc:
            self._result = exc

    def _poll(self) -> None:
        if self._result is None:
            self.after(100, self._poll)
        elif isinstance(self._result, Exception):
            log.info("notes de version non récupérées : %s", self._result)
            self._state = ""  # nouvel essai la prochaine fois que l'onglet est ouvert
            self.source.configure(text="GitHub est injoignable : voici les notes fournies avec le programme.")
        else:
            self._state = "done"
            self.notes = merge(self._result, bundled_notes())
            arrived = self.ready_version if self.ready_version not in self.items else ""
            self.source.configure(text="Notes lues sur GitHub.")
            self.render(arrived)

    def set_ready(self, version: str) -> None:
        self.ready_version = version
        if self._state == "done":
            self._state = ""  # la note de cette version est peut-être plus récente que notre copie
        self.render(version)

    # ---------------------------------------------------------- affichage --
    def _status(self, note: Note) -> tuple[str, str]:
        """(en bref pour la liste, phrase pour la page)"""
        if note.version == self.ready_version:
            return "prête", "Prête : elle s'installera à la fermeture du programme."
        if note.version == __version__:
            return "installée", "C'est la version que tu utilises."
        return ("disponible", "Disponible.") if is_newer(note.version) else ("", "")

    def render(self, version: str = "") -> None:
        """Refait la liste ; garde la version affichée, sauf si `version` en désigne une autre."""
        self.set_items([(n.version, f"Version {n.version}", self._status(n)[0] or n.date) for n in self.notes])
        wanted = version or self.current
        if wanted not in self.items:
            wanted = next((v for v in (self.current, __version__, *self.items) if v in self.items), "")
        self.select(wanted)

    def _show(self, version: str) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        page = ttk.Frame(self.inner)
        page.grid(row=0, column=0, sticky="ew")
        page.columnconfigure(0, weight=1)
        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        header.columnconfigure(0, weight=1)
        note = next((n for n in self.notes if n.version == version), None)
        ttk.Label(header, text=f"Version {version}" if note else "Aucune note pour l'instant",
                  style="PageTitle.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(header, text="Aller au tri", style="Accent.TButton", command=self.on_close,
                   takefocus=False).grid(row=0, column=1, sticky="ne")
        if note is None:
            return
        details = "   ·   ".join(filter(None, (note.date, self._status(note)[1])))
        if details:
            ttk.Label(header, text=details, style="Muted.TLabel").grid(row=1, column=0, sticky="w", pady=(4, 0))
        for name, items in parse(note.text):
            card = Card(page, name, title_style=GROUP_STYLES.get(name.lower(), "Strong.TLabel"))
            for title, detail in items:
                card.text(title, detail, strong=bool(detail))
