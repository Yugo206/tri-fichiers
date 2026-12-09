"""Paramètres de l'application, enregistrés dans un fichier JSON.

Le fichier est placé à côté du .exe (mode portable, pratique sur clé USB).
Si ce dossier n'est pas accessible en écriture, on se rabat sur %APPDATA%.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

SETTINGS_FILENAME = "TriFichiers_parametres.json"

CATEGORY_KEYS = ["image", "video", "audio", "document", "other"]

SORT_ORDERS = {
    "name": "Nom (A → Z)",
    "date_old": "Date (plus ancien d'abord)",
    "date_new": "Date (plus récent d'abord)",
    "size_big": "Taille (plus gros d'abord)",
    "size_small": "Taille (plus petit d'abord)",
    "type": "Type de fichier",
}


def app_dir() -> Path:
    """Dossier de l'application (celui du .exe une fois compilé)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "TriFichiers"


@dataclass
class Settings:
    # "stay" = le fichier reste à sa place ; "move" = il est déplacé dans keep_folder
    keep_action: str = "stay"
    keep_folder: str = ""
    include_subfolders: bool = False
    include_hidden: bool = False
    categories: list = field(default_factory=lambda: list(CATEGORY_KEYS))
    sort_order: str = "name"
    confirm_delete: bool = False
    # Lecteur sans corbeille (clé USB, réseau) : "folder" = dossier _A_supprimer, "permanent"
    no_trash_action: str = "folder"
    theme: str = "dark"
    last_folder: str = ""
    window_geometry: str = ""

    # --- validation -------------------------------------------------------
    def normalize(self) -> "Settings":
        defaults = Settings()
        if self.keep_action not in ("stay", "move"):
            self.keep_action = defaults.keep_action
        if self.sort_order not in SORT_ORDERS:
            self.sort_order = defaults.sort_order
        if self.no_trash_action not in ("folder", "permanent"):
            self.no_trash_action = defaults.no_trash_action
        if self.theme not in ("dark", "light"):
            self.theme = defaults.theme
        if not isinstance(self.categories, list):
            self.categories = list(CATEGORY_KEYS)
        self.categories = [c for c in self.categories if c in CATEGORY_KEYS]
        for f in fields(self):
            default_value = getattr(defaults, f.name)
            value = getattr(self, f.name)
            if isinstance(default_value, bool) and not isinstance(value, bool):
                setattr(self, f.name, default_value)
            elif isinstance(default_value, str) and not isinstance(value, str):
                setattr(self, f.name, default_value)
        return self

    # --- lecture / écriture ----------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known}).normalize()

    def to_dict(self) -> dict:
        return asdict(self)


def candidate_paths() -> list[Path]:
    return [app_dir() / SETTINGS_FILENAME, user_config_dir() / SETTINGS_FILENAME]


def load_settings(paths: list[Path] | None = None) -> Settings:
    for path in paths or candidate_paths():
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return Settings.from_dict(data)
        except (OSError, ValueError, TypeError):
            continue
    return Settings()


def save_settings(settings: Settings, paths: list[Path] | None = None) -> Path | None:
    """Enregistre les paramètres ; renvoie le chemin utilisé (ou None si échec)."""
    payload = json.dumps(settings.to_dict(), ensure_ascii=False, indent=2)
    for path in paths or candidate_paths():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, path)
            return path
        except OSError:
            continue
    return None
