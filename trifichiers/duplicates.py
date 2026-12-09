"""Détection des doublons (fichiers au contenu identique), en arrière-plan.

Méthode rapide et sûre :
1. on ne compare que des fichiers de même taille ;
2. on compare d'abord le début et la fin du fichier (très rapide) ;
3. on confirme avec le contenu complet (ou de nombreux morceaux pour les très gros fichiers).
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections import defaultdict

from .scanner import FileItem, norm

log = logging.getLogger("trifichiers")

QUICK_BYTES = 64 * 1024
FULL_HASH_LIMIT = 512 * 1024 * 1024  # au-delà : 32 morceaux répartis dans le fichier
SAMPLES = 32
SAMPLE_BYTES = 256 * 1024


class Cancelled(Exception):
    pass


def _quick_signature(path: str, size: int) -> bytes:
    h = hashlib.blake2b(digest_size=16)
    with open(path, "rb") as f:
        h.update(f.read(QUICK_BYTES))
        if size > QUICK_BYTES:
            f.seek(max(QUICK_BYTES, size - QUICK_BYTES))
            h.update(f.read(QUICK_BYTES))
    return h.digest()


def _full_signature(path: str, size: int, cancel: threading.Event | None) -> bytes:
    h = hashlib.blake2b(digest_size=32)
    with open(path, "rb") as f:
        if size <= FULL_HASH_LIMIT:
            while chunk := f.read(1024 * 1024):
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                h.update(chunk)
        else:
            step = size // SAMPLES
            for i in range(SAMPLES):
                if cancel is not None and cancel.is_set():
                    raise Cancelled
                f.seek(i * step)
                h.update(f.read(SAMPLE_BYTES))
            f.seek(max(0, size - SAMPLE_BYTES))
            h.update(f.read(SAMPLE_BYTES))
    return h.digest()


def _split(paths: list[str], key, cancel) -> list[list[str]]:
    groups: dict[bytes, list[str]] = defaultdict(list)
    for path in paths:
        if cancel is not None and cancel.is_set():
            raise Cancelled
        try:
            groups[key(path)].append(path)
        except Cancelled:
            raise
        except OSError as exc:  # fichier illisible ou disparu : ignoré
            log.info("doublons : %s ignoré (%s)", path, exc)
    return [g for g in groups.values() if len(g) > 1]


def find_duplicate_groups(items: list[FileItem], cancel: threading.Event | None = None) -> list[list[str]]:
    """Renvoie les groupes de fichiers identiques (chemins), en ignorant les fichiers vides."""
    by_size: dict[int, list[str]] = defaultdict(list)
    for item in items:
        if item.size > 0:
            by_size[item.size].append(item.path)
    result: list[list[str]] = []
    for size, paths in by_size.items():
        if len(paths) < 2:
            continue
        for quick_group in _split(paths, lambda p: _quick_signature(p, size), cancel):
            if size <= 2 * QUICK_BYTES:
                result.append(quick_group)  # le fichier a été lu en entier
                continue
            result.extend(_split(quick_group, lambda p: _full_signature(p, size, cancel), cancel))
    return result


class DuplicateIndex:
    """Retrouve les copies d'un fichier, en suivant les déplacements faits pendant le tri."""

    def __init__(self, groups: list[list[str]] | None = None) -> None:
        self._groups: list[list[str]] = []
        self._where: dict[str, int] = {}
        for group in groups or []:
            self._groups.append(list(group))
            for path in group:
                self._where[norm(path)] = len(self._groups) - 1

    def __len__(self) -> int:
        return len(self._groups)

    @property
    def extra_copies(self) -> int:
        """Nombre de fichiers en trop (une copie gardée par groupe)."""
        return sum(len(g) - 1 for g in self._groups)

    def others(self, path: str) -> list[str]:
        """Les autres copies du fichier qui existent encore."""
        index = self._where.get(norm(path))
        if index is None:
            return []
        me = norm(path)
        return [p for p in self._groups[index] if norm(p) != me and os.path.exists(p)]

    def moved(self, old: str, new: str) -> None:
        index = self._where.pop(norm(old), None)
        if index is None:
            return
        group = self._groups[index]
        group[:] = [new if norm(p) == norm(old) else p for p in group]
        self._where[norm(new)] = index

    def forget(self, path: str) -> None:
        """Le fichier a changé (ex. photo pivotée) : ce n'est plus une copie."""
        index = self._where.pop(norm(path), None)
        if index is not None:
            self._groups[index] = [p for p in self._groups[index] if norm(p) != norm(path)]
