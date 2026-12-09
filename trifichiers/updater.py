"""Mise à jour automatique depuis les « Releases » GitHub.

Fonctionnement (sans intervention) :
1. au lancement, on interroge GitHub en arrière-plan ;
2. si une version plus récente existe, elle est téléchargée à côté du .exe
   (« TriFichiers.new.exe »), puis vérifiée (taille, empreinte SHA-256) ;
3. à la fermeture du programme (ou sur « Redémarrer »), le .exe en cours est renommé
   en « .old.exe » (Windows l'autorise même s'il tourne) et le nouveau prend sa place ;
4. au lancement suivant, l'ancien fichier est supprimé.

Dépôt privé : un jeton GitHub en lecture seule peut être intégré au .exe lors de la
construction (secret « UPDATE_TOKEN » de GitHub Actions → fichier _update_token.py,
jamais enregistré dans le code source). Il n'est envoyé qu'à api.github.com.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__

log = logging.getLogger("trifichiers")

REPO = "Yugo206/file-filter2222"
LATEST_URL = os.environ.get("TRIFICHIERS_UPDATE_URL", f"https://api.github.com/repos/{REPO}/releases/latest")
EXE_ASSET = "TriFichiers.exe"
USER_AGENT = "TriFichiers-mise-a-jour"
API_HOST = "api.github.com"


def _token() -> str:
    token = os.environ.get("TRIFICHIERS_GITHUB_TOKEN", "")
    if not token:
        try:
            from ._update_token import TOKEN as token  # généré par la CI, absent du code source
        except Exception:
            token = ""
    return token.strip()


def parse_version(text: str) -> tuple[int, ...]:
    numbers = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in numbers[:4]) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


@dataclass
class UpdateInfo:
    version: str
    url: str
    size: int
    sha256: str | None
    notes: str = ""


def _request(url: str, accept: str = "application/vnd.github+json") -> urllib.request.Request:
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
    token = _token()
    if token and urllib.parse.urlsplit(url).hostname == API_HOST:
        # « unredirected » : le jeton n'est pas transmis au serveur de téléchargement
        # vers lequel GitHub redirige.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    return request


def _get(url: str, timeout: float = 15.0, accept: str = "application/vnd.github+json"):
    return urllib.request.urlopen(_request(url, accept), timeout=timeout)


def _asset_url(asset: dict) -> str:
    """Adresse de téléchargement : l'API (qui accepte le jeton) pour un dépôt privé."""
    if _token() and asset.get("url"):
        return str(asset["url"])
    return str(asset.get("browser_download_url") or asset.get("url") or "")


def fetch_latest(url: str = LATEST_URL, timeout: float = 15.0) -> UpdateInfo | None:
    """Renvoie la dernière version publiée (ou None si introuvable)."""
    with _get(url, timeout) as resp:
        data = json.load(resp)
    version = str(data.get("tag_name") or "").lstrip("vV")
    assets = {a.get("name"): a for a in data.get("assets", []) if isinstance(a, dict)}
    exe = assets.get(EXE_ASSET)
    if not version or not exe:
        return None
    sha256 = None
    digest = exe.get("digest") or ""
    if digest.startswith("sha256:"):
        sha256 = digest.split(":", 1)[1].lower()
    elif EXE_ASSET + ".sha256" in assets:
        try:
            with _get(_asset_url(assets[EXE_ASSET + ".sha256"]), timeout, "application/octet-stream") as resp:
                sha256 = resp.read(200).decode("ascii", "ignore").split()[0].lower()
        except Exception:
            sha256 = None
    return UpdateInfo(version, _asset_url(exe), int(exe.get("size") or 0), sha256,
                      str(data.get("body") or ""))


class Updater:
    def __init__(self, exe_path: str | None = None) -> None:
        if exe_path is None and getattr(sys, "frozen", False):
            exe_path = sys.executable
        self.exe = Path(exe_path) if exe_path else None
        if self.exe:
            stem = self.exe.stem
            self.new_exe = self.exe.with_name(f"{stem}.new.exe")
            self.old_exe = self.exe.with_name(f"{stem}.old.exe")
            self.marker = self.exe.with_name(f"{stem}.new.json")

    @property
    def can_update(self) -> bool:
        return self.exe is not None and (sys.platform == "win32" or os.environ.get("TRIFICHIERS_UPDATE_TEST") == "1")

    def cleanup(self) -> None:
        """Supprime l'ancien .exe laissé par la mise à jour précédente."""
        if not self.exe:
            return
        for leftover in (self.old_exe, self.new_exe.with_suffix(".exe.part")):
            try:
                leftover.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                log.info("nettoyage reporté (%s) : %s", leftover.name, exc)

    def staged_version(self) -> str | None:
        """Version déjà téléchargée et prête à être installée, s'il y en a une."""
        if not self.exe or not self.new_exe.exists():
            return None
        try:
            version = json.loads(self.marker.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError):
            return None
        return version if version and is_newer(version) else None

    def download(self, info: UpdateInfo, progress=None) -> None:
        """Télécharge et vérifie la nouvelle version (lève une exception en cas de problème)."""
        part = self.new_exe.with_suffix(".exe.part")
        digest = hashlib.sha256()
        received = 0
        try:
            with _get(info.url, timeout=60, accept="application/octet-stream") as resp, open(part, "wb") as out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    if received == 0 and not chunk.startswith(b"MZ"):
                        raise ValueError("le fichier téléchargé n'est pas un programme Windows")
                    out.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    if progress and info.size:
                        progress(received / info.size)
            if info.size and received != info.size:
                raise ValueError(f"téléchargement incomplet ({received} / {info.size} octets)")
            if info.sha256 and digest.hexdigest() != info.sha256:
                raise ValueError("empreinte SHA-256 incorrecte")
            os.replace(part, self.new_exe)
            self.marker.write_text(json.dumps({"version": info.version}), encoding="utf-8")
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise

    def apply(self) -> bool:
        """Remplace le .exe par la version téléchargée. Renvoie True si c'est fait."""
        if not self.staged_version():
            return False
        try:
            if self.old_exe.exists():
                self.old_exe.unlink()
            os.replace(self.exe, self.old_exe)
        except OSError as exc:
            log.warning("mise à jour impossible (renommage) : %s", exc)
            return False
        try:
            os.replace(self.new_exe, self.exe)
        except OSError as exc:
            log.warning("mise à jour impossible, retour à l'ancienne version : %s", exc)
            try:
                os.replace(self.old_exe, self.exe)
            except OSError:
                pass
            return False
        try:
            self.marker.unlink()
        except OSError:
            pass
        log.info("mise à jour installée")
        return True

    def restart(self, args: list[str] | None = None) -> None:
        subprocess.Popen([str(self.exe), *(args or [])], close_fds=True)
