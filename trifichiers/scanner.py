"""Recherche des fichiers à trier dans un dossier."""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from typing import Iterable

EXTENSIONS = {
    "image": {
        ".jpg", ".jpeg", ".jfif", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff",
        ".ico", ".heic", ".heif", ".avif",
    },
    "video": {
        ".mp4", ".m4v", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".webm", ".mpg",
        ".mpeg", ".3gp", ".mts", ".m2ts", ".ts",
    },
    "audio": {
        ".mp3", ".wav", ".flac", ".aac", ".ogg", ".oga", ".opus", ".m4a", ".wma",
        ".aiff", ".aif", ".mid", ".midi",
    },
    "document": {
        ".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt", ".md", ".csv", ".log",
        ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp", ".json", ".xml",
        ".html", ".htm", ".ini", ".cfg", ".epub",
    },
}

CATEGORY_LABELS = {
    "image": "Images",
    "video": "Vidéos",
    "audio": "Musique / audio",
    "document": "Documents",
    "other": "Autres fichiers",
}

# Dossiers système à ne jamais parcourir.
SKIPPED_DIR_NAMES = {"$recycle.bin", "system volume information", "recycler", "$recycled"}

_FILE_ATTRIBUTE_HIDDEN = 0x2
_FILE_ATTRIBUTE_SYSTEM = 0x4


def category_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    for cat, exts in EXTENSIONS.items():
        if ext in exts:
            return cat
    return "other"


@dataclass(eq=False)
class FileItem:
    path: str
    size: int
    mtime: float
    category: str

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def folder(self) -> str:
        return os.path.dirname(self.path)

    @property
    def extension(self) -> str:
        return os.path.splitext(self.path)[1].lower()


def norm(path: str) -> str:
    """Chemin normalisé pour les comparaisons (casse ignorée sous Windows)."""
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def _is_hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith("."):
        return True
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & (_FILE_ATTRIBUTE_HIDDEN | _FILE_ATTRIBUTE_SYSTEM))


_natural_split = re.compile(r"(\d+)")


def natural_key(text: str):
    """Tri « naturel » : photo2 avant photo10."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in _natural_split.split(text.casefold())]


def sort_items(items: list[FileItem], order: str) -> list[FileItem]:
    by_name = lambda it: natural_key(it.path)  # noqa: E731
    if order == "date_old":
        return sorted(items, key=lambda it: (it.mtime, by_name(it)))
    if order == "date_new":
        return sorted(items, key=lambda it: (-it.mtime, by_name(it)))
    if order == "size_big":
        return sorted(items, key=lambda it: (-it.size, by_name(it)))
    if order == "size_small":
        return sorted(items, key=lambda it: (it.size, by_name(it)))
    if order == "type":
        cat_rank = {c: i for i, c in enumerate(CATEGORY_LABELS)}
        return sorted(items, key=lambda it: (cat_rank.get(it.category, 99), it.extension, by_name(it)))
    return sorted(items, key=by_name)


def scan_folder(
    folder: str,
    *,
    include_subfolders: bool = False,
    include_hidden: bool = False,
    categories: Iterable[str] | None = None,
    sort_order: str = "name",
    exclude_dirs: Iterable[str] = (),
    exclude_files: Iterable[str] = (),
) -> list[FileItem]:
    """Liste les fichiers du dossier selon les filtres demandés."""
    wanted = set(categories) if categories is not None else set(CATEGORY_LABELS)
    excluded_dirs = {norm(d) for d in exclude_dirs if d}
    excluded_files = {norm(f) for f in exclude_files if f}
    items: list[FileItem] = []
    stack = [folder]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            try:
                if not include_hidden and _is_hidden(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if (
                        include_subfolders
                        and entry.name.casefold() not in SKIPPED_DIR_NAMES
                        and norm(entry.path) not in excluded_dirs
                    ):
                        stack.append(entry.path)
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if norm(entry.path) in excluded_files:
                    continue
                cat = category_of(entry.name)
                if cat not in wanted:
                    continue
                st = entry.stat(follow_symlinks=False)
                if not stat.S_ISREG(st.st_mode):
                    continue
                items.append(FileItem(entry.path, st.st_size, st.st_mtime, cat))
            except OSError:
                continue
    return sort_items(items, sort_order)


def human_size(size: float) -> str:
    units = ["octets", "Ko", "Mo", "Go", "To"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "octets":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}".replace(".", ",")
        value /= 1024
    return f"{size} octets"
