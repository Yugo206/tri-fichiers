"""Classement automatique dans des sous-dossiers (par année, mois ou type)."""

from __future__ import annotations

import datetime as _dt
import os

from .scanner import CATEGORY_LABELS, FileItem

MONTHS = ["Janvier", "Février", "Mars", "Avril", "Mai", "Juin", "Juillet", "Août",
          "Septembre", "Octobre", "Novembre", "Décembre"]

TYPE_FOLDERS = {
    "image": "Images",
    "video": "Vidéos",
    "audio": "Musique",
    "document": "Documents",
    "other": "Autres",
}


def photo_date(path: str) -> _dt.datetime | None:
    """Date de prise de vue (EXIF) d'une photo, si disponible."""
    try:
        from PIL import Image

        with Image.open(path) as img:
            exif = img.getexif()
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        if raw:
            return _dt.datetime.strptime(str(raw).strip("\0 ")[:19], "%Y:%m:%d %H:%M:%S")
    except Exception:
        return None
    return None


def file_date(item: FileItem) -> _dt.datetime:
    if item.category == "image":
        taken = photo_date(item.path)
        if taken is not None:
            return taken
    try:
        return _dt.datetime.fromtimestamp(item.mtime)
    except (OSError, OverflowError, ValueError):
        return _dt.datetime.now()


def subfolder_for(item: FileItem, mode: str) -> str:
    """Sous-dossier relatif où ranger le fichier ('' = aucun)."""
    if mode == "year":
        return str(file_date(item).year)
    if mode == "month":
        d = file_date(item)
        return os.path.join(str(d.year), f"{d.month:02d} - {MONTHS[d.month - 1]}")
    if mode == "type":
        return TYPE_FOLDERS.get(item.category, CATEGORY_LABELS.get(item.category, "Autres"))
    return ""


def destination_folder(base: str, item: FileItem, mode: str) -> str:
    sub = subfolder_for(item, mode)
    return os.path.join(base, sub) if sub else base
