"""Connexions sécurisées à GitHub (mises à jour, notes de version)."""

from __future__ import annotations

import functools
import logging
import ssl
import urllib.error
import urllib.request

from .system import IS_WINDOWS

log = logging.getLogger("trifichiers")


@functools.lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """Certificats du système, plus ceux fournis avec le programme.

    Sur Mac et Linux, la bibliothèque OpenSSL embarquée cherche les certificats dans un dossier de la
    machine qui l'a construite : ailleurs il n'existe pas, et toute connexion serait refusée.
    """
    context = ssl.create_default_context()
    if not IS_WINDOWS:  # Windows fournit lui-même ses certificats
        import certifi

        context.load_verify_locations(certifi.where())
    return context


def urlopen(request, timeout: float):
    return urllib.request.urlopen(request, timeout=timeout, context=ssl_context())


def check(url: str) -> str:
    """Vide si une connexion sécurisée s'établit, sinon la raison (option --test-connexion)."""
    try:
        with urlopen(urllib.request.Request(url, headers={"User-Agent": "TriFichiers"}), 30):
            return ""
    except urllib.error.HTTPError:  # le serveur a répondu (ex. trop de demandes) : la connexion marche
        return ""
    except Exception as exc:
        return f"{type(exc).__name__} : {exc}"
