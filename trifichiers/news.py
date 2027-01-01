"""Onglet « Quoi de neuf ? » : les notes de version publiées sur GitHub, et les versions en préparation.

Une version en préparation est une « pull request » ouverte (pas un brouillon) du dépôt lui-même. Celles
venues d'une copie du dépôt sont ignorées : n'importe qui peut en créer, leur texte s'afficherait partout.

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
from .pages import Card, SidePages, wrapping_label
from .updater import REPO_ID, _get, is_newer, parse_version
from .widgets import capitalized, short_end

log = logging.getLogger("trifichiers")

NOTES_URL = os.environ.get("TRIFICHIERS_NOTES_URL",
                           f"https://api.github.com/repositories/{REPO_ID}/releases?per_page=20")
PULLS_URL = os.environ.get("TRIFICHIERS_PULLS_URL",
                           f"https://api.github.com/repositories/{REPO_ID}/pulls?state=all&per_page=50")
PAGE_ONLY = "<!-- page GitHub -->"  # la suite ne concerne que la page de téléchargement
MONTHS = ("janvier février mars avril mai juin juillet août septembre octobre novembre décembre").split()


@dataclass
class Note:
    version: str
    text: str
    date: str = ""  # « 28 décembre 2026 »
    link: str = ""  # page GitHub de la PR, ou de la version
    pull: int = 0  # numéro de la PR
    preparing: bool = False
    title: str = ""  # pour une PR sans numéro de version

    @property
    def key(self) -> str:
        return f"pr-{self.pull}" if self.preparing else self.version


@dataclass
class Pull:
    number: int
    title: str
    text: str
    link: str
    open: bool  # sinon, fusionnée

    @property
    def version(self) -> str:
        match = re.search(r"\b\d+\.\d+(\.\d+)?\b", self.title)
        return match[0] if match else ""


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


def github_link(data: dict) -> str:
    link = str(data.get("html_url") or "")
    return link if link.startswith("https://github.com/") else ""


def pull_text(body: str) -> str:
    """La partie « Ce qui change » d'une PR, sans les cases à cocher ni les tableaux."""
    body = re.sub(r"<!--.*?-->", "", (body or "").replace("\r", ""), flags=re.S)
    match = re.search(r"^## +(?:ce qui change|nouveautés|quoi de neuf)[^\n]*\n(.*?)(?=^## |\Z)", body,
                      flags=re.M | re.S | re.I)
    lines = match[1].splitlines() if match else []
    return "\n".join(line for line in lines if not re.match(r"\s*(\||[-*] \[[ xX]\])", line)).strip()


def fetch_pulls(url: str | None = None, timeout: float = 15.0) -> list[Pull]:
    with _get(url or PULLS_URL, timeout) as resp:
        data = json.load(resp)
    pulls = []
    for p in data:
        head, base = p.get("head") or {}, p.get("base") or {}
        ours = (head.get("repo") or {}).get("id") == REPO_ID
        to_users = base.get("ref") == (base.get("repo") or {}).get("default_branch")
        active = p.get("state") == "open" and not p.get("draft")
        if ours and to_users and (active or p.get("merged_at")):
            pulls.append(Pull(int(p["number"]), str(p.get("title") or ""), pull_text(str(p.get("body") or "")),
                              github_link(p), active))
    return pulls


def add_pulls(notes: list[Note], pulls: list[Pull]) -> list[Note]:
    """Relie chaque version à sa PR, et place en tête les versions en préparation."""
    versions = {n.version: n for n in notes}
    latest = max((parse_version(n.version) for n in notes if n.date), default=(0,))
    preparing = []
    for pull in sorted(pulls, key=lambda p: p.number):
        note = versions.get(pull.version)
        if not pull.open:
            if note:
                note.link, note.pull = pull.link, pull.number
        elif note and not note.date:  # version d'essai : déjà installée, mais pas publiée
            note.link, note.pull = pull.link, pull.number
        else:
            version = pull.version if parse_version(pull.version) > latest else ""  # sinon : suite d'une version sortie
            preparing.append(Note(version, pull.text, link=pull.link, pull=pull.number, preparing=True,
                                  title=pull.title))
    return sorted(preparing, key=lambda n: (parse_version(n.version), n.pull), reverse=True) + notes


def fetch_notes(url: str | None = None, timeout: float = 15.0) -> list[Note]:
    with _get(url or NOTES_URL, timeout) as resp:
        data = json.load(resp)
    return [Note(str(r.get("tag_name") or "").lstrip("vV"), clean(str(r.get("body") or "")),
                 french_date(str(r.get("published_at") or "")), github_link(r))
            for r in data if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")]


def merge(online: list[Note], bundled: list[Note]) -> list[Note]:
    """Le texte de GitHub est prioritaire ; à défaut, celui fourni avec le programme."""
    notes = {n.version: Note(n.version, n.text) for n in bundled}
    for note in online:
        text = note.text or (notes[note.version].text if note.version in notes else "")
        if note.version and text:
            notes[note.version] = Note(note.version, text, note.date, note.link)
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

    def __init__(self, master, on_close, on_update, open_url) -> None:
        super().__init__(master, on_show=self._show)
        self.on_close, self.on_update, self.open_url = on_close, on_update, open_url
        self.source = self.footer
        self.notes = bundled_notes()
        self.update_version, self.update_ready = "", False  # nouvelle version trouvée, puis téléchargée
        self._state = ""  # "" (à demander), "loading", "done"
        self._result: tuple[list[Note], list[Pull] | None] | Exception | None = None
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
            notes = fetch_notes()
        except Exception as exc:
            self._result = exc
            return
        try:
            pulls = fetch_pulls()
        except Exception as exc:
            log.info("versions en préparation non récupérées : %s", exc)
            pulls = None
        self._result = notes, pulls

    def _poll(self) -> None:
        if self._result is None:
            self.after(100, self._poll)
        elif isinstance(self._result, Exception):
            log.info("notes de version non récupérées : %s", self._result)
            self._state = ""  # nouvel essai la prochaine fois que l'onglet est ouvert
            self.source.configure(text="GitHub est injoignable : voici les notes fournies avec le programme.")
        else:
            notes, pulls = self._result
            self._state = "done" if pulls is not None else ""
            self.notes = add_pulls(merge(notes, bundled_notes()), pulls or [])
            arrived = self.update_version if self.update_version not in self.items else ""
            self.source.configure(text="Notes lues sur GitHub." if pulls is not None else
                                  "Notes lues sur GitHub. Les versions en préparation n'ont pas pu être lues.")
            self.render(arrived)

    def set_update(self, version: str, ready: bool) -> None:
        """Une nouvelle version existe ; `ready` : elle est déjà téléchargée."""
        new = version != self.update_version
        self.update_version, self.update_ready = version, ready
        if new and self._state == "done":
            self._state = ""  # notre liste date d'avant cette version
        self.render(version if new else "")

    def show_update(self) -> None:
        if self.update_version in self.items:
            self.select(self.update_version)

    # ---------------------------------------------------------- affichage --
    def _status(self, note: Note) -> tuple[str, str]:
        """(en bref pour la liste, phrase pour la page)"""
        if note.preparing:
            return "en préparation", "En préparation : pas encore disponible, et son contenu peut changer."
        if note.version == __version__:
            if note.pull and not note.date:
                return "version d'essai", "Version d'essai : tu l'utilises, mais elle n'est pas encore publiée."
            return "installée", "C'est la version que tu utilises."
        if note.version == self.update_version and self.update_ready:
            return "prête", "Prête : elle s'installera à la fermeture du programme."
        return ("disponible", "Disponible.") if is_newer(note.version) else ("", "")

    def render(self, key: str = "") -> None:
        """Refait la liste ; garde la page affichée, sauf si `key` en désigne une autre."""
        items = []
        for note in self.notes:
            status = self._status(note)[0]
            color = "fixed" if note.preparing else "fill" if status in ("prête", "disponible") else "muted"
            items.append((note.key, f"Version {note.version}" if note.version else short_end(note.title, 24),
                          status or note.date, color))
        self.set_items(items)
        wanted = key or self.current
        if wanted not in self.items:
            wanted = next((v for v in (self.current, __version__, *self.items) if v in self.items), "")
        self.select(wanted)

    def _show(self, key: str) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        page = ttk.Frame(self.inner)
        page.grid(row=0, column=0, sticky="ew")
        page.columnconfigure(0, weight=1)
        header = ttk.Frame(page)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 18))
        header.columnconfigure(0, weight=1)
        note = next((n for n in self.notes if n.key == key), None)
        title = "Aucune note pour l'instant" if note is None else f"Version {note.version}" if note.version else note.title
        wrapping_label(header, title, "PageTitle.TLabel").grid(row=0, column=0, sticky="ew")
        update = note is not None and not note.preparing and note.version == self.update_version
        ttk.Button(header, text="Mettre à jour maintenant" if update else "Aller au tri", style="Accent.TButton",
                   command=self.on_update if update else self.on_close, takefocus=False).grid(
            row=0, column=1, sticky="ne", padx=(16, 0))
        if note is None:
            return
        details = "   ·   ".join(filter(None, (note.date, self._status(note)[1])))
        if details:
            wrapping_label(header, details, "Fixed.TLabel" if note.preparing else "Muted.TLabel").grid(
                row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        if note.link:
            text = f"Voir la PR n° {note.pull} sur GitHub" if note.pull else "Voir cette version sur GitHub"
            link = ttk.Label(header, text=text, style="Link.TLabel", cursor="hand2")
            link.grid(row=2, column=0, sticky="w", pady=(6, 0))
            link.bind("<Button-1>", lambda e: self.open_url(note.link))
        groups = parse(note.text)
        if not groups:
            ttk.Label(page, text="Le détail n'est pas encore écrit.", style="Muted.TLabel").grid(
                row=1, column=0, sticky="w")
        for name, lines in groups:
            card = Card(page, name, title_style=GROUP_STYLES.get(name.lower(), "Strong.TLabel"))
            for title, detail in lines:
                card.text(title, detail, strong=bool(detail))
