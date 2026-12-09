"""Mémoire des fichiers déjà triés, pour reprendre un tri là où on l'a laissé.

Un petit fichier caché « .trifichiers_progression.json » est écrit dans le dossier trié
(il voyage donc avec les photos, par exemple sur une clé USB). Si ce dossier est en
lecture seule, la progression est gardée dans les données de l'application.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time

from .scanner import FileItem, norm
from .settings import data_dirs

PROGRESS_FILENAME = ".trifichiers_progression.json"


def _hide(path: str) -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x2)  # FILE_ATTRIBUTE_HIDDEN
        except Exception:
            pass


class ProgressStore:
    def __init__(self, root_folder: str) -> None:
        self.root = os.path.abspath(root_folder)
        digest = hashlib.sha1(norm(self.root).encode("utf-8")).hexdigest()[:16]
        self.paths = [os.path.join(self.root, PROGRESS_FILENAME)] + [
            str(d / "progression" / f"{digest}.json") for d in data_dirs()
        ]
        self.entries: dict[str, dict] = {}
        self.dirty = False
        self.load()

    # --- clés ----------------------------------------------------------------
    def _key(self, path: str) -> str | None:
        try:
            rel = os.path.relpath(os.path.abspath(path), self.root)
        except ValueError:  # autre lecteur
            return None
        if rel.startswith(".."):
            return None
        return os.path.normcase(rel).replace("\\", "/")

    # --- lecture / écriture ---------------------------------------------------
    def load(self) -> None:
        merged: dict[str, dict] = {}
        for path in self.paths:
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                files = data.get("files", {}) if isinstance(data, dict) else {}
                for k, v in files.items():
                    if isinstance(v, dict) and k not in merged:
                        merged[k] = v
            except (OSError, ValueError):
                continue
        self.entries = merged

    def save(self) -> bool:
        if not self.dirty:
            return True
        payload = json.dumps({"app": "Tri Fichiers", "root": self.root, "files": self.entries},
                             ensure_ascii=False, separators=(",", ":"))
        for path in self.paths:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(payload)
                if os.path.exists(path) and sys.platform == "win32":
                    # os.replace échoue sur un fichier caché sous Windows : on retire l'attribut.
                    try:
                        import ctypes

                        ctypes.windll.kernel32.SetFileAttributesW(path, 0x80)
                    except Exception:
                        pass
                os.replace(tmp, path)
                if path == self.paths[0]:
                    _hide(path)
                self.dirty = False
                return True
            except OSError:
                try:
                    os.remove(path + ".tmp")
                except OSError:
                    pass
                continue
        return False

    # --- marques -------------------------------------------------------------
    def decision(self, item: FileItem) -> str | None:
        key = self._key(item.path)
        entry = self.entries.get(key) if key else None
        if not entry or entry.get("s") != item.size:
            return None  # inconnu, ou fichier modifié depuis
        return entry.get("d")

    def mark(self, path: str, size: int, decision: str) -> None:
        key = self._key(path)
        if key:
            self.entries[key] = {"d": decision, "s": size, "t": int(time.time())}
            self.dirty = True

    def unmark(self, path: str) -> None:
        key = self._key(path)
        if key and self.entries.pop(key, None) is not None:
            self.dirty = True

    def clear(self) -> None:
        if self.entries:
            self.entries = {}
            self.dirty = True

    def __len__(self) -> int:
        return len(self.entries)
