"""Onglet « Quoi de neuf ? » : les notes de version publiées sur GitHub.

Sans internet, on affiche celles fournies avec le programme (assets/nouveautes.md), dont la CI
publie la partie correspondante avec chaque version :

    python -m trifichiers.news 1.4.0     -> affiche la note de cette version
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import ttk

from . import __version__
from .updater import REPO_ID, _get, is_newer, parse_version
from .widgets import FONT_FAMILY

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


class NewsTab(ttk.Frame):
    def __init__(self, master, on_close) -> None:
        super().__init__(master, padding=(24, 16, 14, 14))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.title = ttk.Label(self, text="Quoi de neuf ?", style="Big.TLabel")
        self.title.grid(row=0, column=0, sticky="w", pady=(0, 10))
        self.text = tk.Text(self, wrap="word", bd=0, highlightthickness=0, padx=0, pady=0, cursor="arrow",
                            font=(FONT_FAMILY, 11), state="disabled", takefocus=False)
        self.text.grid(row=1, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        scrollbar.grid(row=1, column=1, sticky="ns", padx=(8, 0))
        self.text.configure(yscrollcommand=scrollbar.set)
        bottom = ttk.Frame(self)
        bottom.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        bottom.columnconfigure(0, weight=1)
        self.source = ttk.Label(bottom, text="", style="Small.TLabel")
        self.source.grid(row=0, column=0, sticky="w")
        ttk.Button(bottom, text="Aller au tri", style="Accent.TButton", command=on_close,
                   takefocus=False).grid(row=0, column=1, sticky="e")
        self.notes = bundled_notes()
        self.ready_version = ""  # version téléchargée, installée à la fermeture
        self._state = ""  # "" (à demander), "loading", "done"
        self._result: list[Note] | Exception | None = None
        self.render()

    # ------------------------------------------------------- récupération --
    def load(self) -> None:
        """Demande les notes à GitHub, sans bloquer la fenêtre."""
        if self._state:
            return
        self._state, self._result = "loading", None
        self.source.configure(text="Récupération des notes sur GitHub…")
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
            self.source.configure(text="GitHub est injoignable : notes fournies avec le programme.")
        else:
            self._state = "done"
            self.notes = merge(self._result, bundled_notes())
            self.source.configure(text="Notes de version récupérées sur GitHub.")
            self.render()

    def set_ready(self, version: str) -> None:
        self.ready_version = version
        if self._state == "done":
            self._state = ""  # la note de cette version est peut-être plus récente que notre copie
        self.render()

    # ---------------------------------------------------------- affichage --
    def _status(self, note: Note) -> str:
        if note.version == self.ready_version:
            return "prête, elle s'installera à la fermeture du programme"
        if note.version == __version__:
            return "la version que tu utilises"
        return "disponible" if is_newer(note.version) else ""

    def render(self) -> None:
        text = self.text
        text.configure(state="normal")
        text.delete("1.0", "end")
        for note in self.notes:
            text.insert("end", f"Version {note.version}", "version")
            details = " · ".join(filter(None, (self._status(note), note.date)))
            text.insert("end", f"    {details}\n", "details")
            for line in note.text.splitlines():
                self._insert_line(line.strip())
        if not self.notes:
            text.insert("end", "Aucune note de version pour l'instant.\n")
        text.configure(state="disabled")

    def _insert_line(self, line: str) -> None:
        if not line:
            return
        style = "paragraph"
        if line.startswith("#"):
            line, style = line.lstrip("# "), "subtitle"
        elif line[:2] in ("- ", "* "):
            line, style = "•  " + line[2:], "item"
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line).replace("`", "")
        for i, part in enumerate(line.split("**")):
            self.text.insert("end", part, (style, "bold") if i % 2 else style)
        self.text.insert("end", "\n", style)

    def set_palette(self, p: dict) -> None:
        text = self.text
        text.configure(bg=p["bg"], fg=p["text"], selectbackground="#3d6fb4", selectforeground="white")
        text.tag_configure("version", font=(FONT_FAMILY, 13, "bold"), spacing1=14, spacing3=6)
        text.tag_configure("details", font=(FONT_FAMILY, 10), foreground=p["muted"])
        text.tag_configure("subtitle", font=(FONT_FAMILY, 11, "bold"), spacing1=8, spacing3=4)
        text.tag_configure("item", lmargin1=6, lmargin2=24, spacing1=3, spacing3=3)
        text.tag_configure("paragraph", spacing1=3, spacing3=3)
        text.tag_configure("bold", font=(FONT_FAMILY, 11, "bold"))


if __name__ == "__main__":
    wanted = next((n.text for n in bundled_notes() if n.version == sys.argv[1]), "")
    if not wanted:
        sys.exit(f"Pas de note pour la version {sys.argv[1]} dans assets/nouveautes.md")
    sys.stdout.reconfigure(encoding="utf-8")
    print(wanted)
