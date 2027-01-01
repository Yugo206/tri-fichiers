"""Paramètres de l'application, enregistrés dans un fichier JSON.

Le fichier est placé à côté du .exe (mode portable, pratique sur clé USB).
Si ce dossier n'est pas accessible en écriture, on se rabat sur %APPDATA%.
La version installée, l'app macOS et l'AppImage Linux utilisent toujours le dossier de
l'utilisateur : les réglages survivent à une réinstallation.
Un fichier abîmé est mis de côté (.bak) et remplacé par les réglages par défaut.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .installation import uses_user_folder
from .system import IS_MAC

SETTINGS_FILENAME = "TriFichiers_parametres.json"
SETTINGS_VERSION = 2

CATEGORY_KEYS = ["image", "video", "audio", "document", "other"]

SORT_ORDERS = {
    "name": "Nom (A → Z)",
    "date_old": "Date (plus ancien d'abord)",
    "date_new": "Date (plus récent d'abord)",
    "size_big": "Taille (plus gros d'abord)",
    "size_small": "Taille (plus petit d'abord)",
}

ORGANIZE_MODES = {
    "none": "Non, tout dans le même dossier",
    "year": "Par année (2024)",
    "month": "Par année puis mois (2024 / 07 - Juillet)",
    "type": "Par type (Images, Vidéos…)",
}

MAX_FAVORITES = 9


def app_dir() -> Path:
    """Dossier de l'application (celui du .exe une fois compilé)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def user_config_dir() -> Path:
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "TriFichiers"
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "TriFichiers"


def data_dirs() -> list[Path]:
    """Dossiers où l'application peut écrire ses données, par ordre de préférence."""
    return [user_config_dir()] if uses_user_folder() else [app_dir(), user_config_dir()]


@dataclass
class Settings:
    settings_version: int = SETTINGS_VERSION
    setup_done: bool = False  # configuration de la première ouverture terminée
    last_version: str = ""  # dernière version ouverte : si elle change, on montre les nouveautés
    # "stay" = le fichier reste à sa place ; "move" = il est déplacé dans keep_folder
    keep_action: str = "stay"
    keep_folder: str = ""
    favorite_folders: list = field(default_factory=list)
    organize_by: str = "none"
    include_subfolders: bool = True
    include_hidden: bool = False
    categories: list = field(default_factory=lambda: list(CATEGORY_KEYS))
    category_order: list = field(default_factory=lambda: list(CATEGORY_KEYS))
    group_by_type: bool = True
    sort_order: str = "name"
    confirm_delete: bool = False
    # Lecteur sans corbeille (clé USB, réseau) : "folder" = dossier _A_supprimer, "permanent"
    no_trash_action: str = "folder"
    detect_duplicates: bool = True
    detect_bad_photos: bool = True
    autoplay: bool = True
    muted: bool = False
    volume: float = 0.8
    auto_update: bool = True
    theme: str = "dark"  # « dark », « light », ou « system » : celui de l'ordinateur
    last_folder: str = ""
    window_geometry: str = ""

    # --- validation -------------------------------------------------------
    def normalize(self) -> "Settings":
        defaults = Settings()
        for f in fields(self):
            default_value = getattr(defaults, f.name)
            value = getattr(self, f.name)
            if isinstance(default_value, bool):
                if not isinstance(value, bool):
                    setattr(self, f.name, default_value)
            elif isinstance(default_value, (int, float)):
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    setattr(self, f.name, default_value)
            elif not isinstance(value, type(default_value)):
                setattr(self, f.name, default_value)

        if self.keep_action not in ("stay", "move"):
            self.keep_action = defaults.keep_action
        if self.sort_order == "type":  # ancien réglage (version 1)
            self.sort_order, self.group_by_type = "name", True
        if self.sort_order not in SORT_ORDERS:
            self.sort_order = defaults.sort_order
        if self.organize_by not in ORGANIZE_MODES:
            self.organize_by = defaults.organize_by
        if self.no_trash_action not in ("folder", "permanent"):
            self.no_trash_action = defaults.no_trash_action
        if self.theme not in ("dark", "light", "system"):
            self.theme = defaults.theme
        self.volume = min(1.0, max(0.0, float(self.volume)))
        self.categories = [c for c in self.categories if c in CATEGORY_KEYS]
        order = [c for c in dict.fromkeys(self.category_order) if c in CATEGORY_KEYS]
        self.category_order = order + [c for c in CATEGORY_KEYS if c not in order]
        favorites = [f for f in self.favorite_folders if isinstance(f, str) and f]
        self.favorite_folders = list(dict.fromkeys(favorites))[:MAX_FAVORITES]

        if self.settings_version < 2:
            # Nouveauté de la version 2 : sous-dossiers inclus par défaut.
            self.include_subfolders = True
        self.settings_version = SETTINGS_VERSION
        return self

    # --- lecture / écriture ----------------------------------------------
    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in data.items() if k in known}
        values.setdefault("settings_version", 1)
        # Réglages enregistrés avant la version 1.3 : ce n'est pas une première ouverture.
        values.setdefault("setup_done", True)
        return cls(**values).normalize()

    def to_dict(self) -> dict:
        return asdict(self)


def candidate_paths() -> list[Path]:
    return [d / SETTINGS_FILENAME for d in data_dirs()]


def load_settings(paths: list[Path] | None = None) -> Settings:
    for path in paths or candidate_paths():
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return Settings.from_dict(data)
            raise ValueError("format inattendu")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError):
            # Fichier abîmé : on le garde de côté pour ne rien perdre, puis on continue.
            try:
                os.replace(path, Path(str(path) + ".bak"))
            except OSError:
                pass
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
