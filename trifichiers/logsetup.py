"""Journal (fichier texte) : actions effectuées et erreurs, pour comprendre ce qui s'est passé."""

from __future__ import annotations

import logging
import logging.handlers
import os
from pathlib import Path

from .settings import data_dirs

LOG_FILENAME = "TriFichiers_journal.log"
_log_path: Path | None = None


def setup_logging() -> Path | None:
    global _log_path
    logger = logging.getLogger("trifichiers")
    if logger.handlers:
        return _log_path
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for folder in data_dirs():
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / LOG_FILENAME
            handler = logging.handlers.RotatingFileHandler(path, maxBytes=512_000, backupCount=1, encoding="utf-8")
        except OSError:
            continue
        handler.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%d/%m/%Y %H:%M:%S"))
        logger.addHandler(handler)
        _log_path = path
        return path
    logger.addHandler(logging.NullHandler())
    return None


def log_path() -> Path | None:
    return _log_path if _log_path and os.path.exists(_log_path) else None
