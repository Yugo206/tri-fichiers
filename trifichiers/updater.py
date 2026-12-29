"""Mise à jour automatique depuis les « Releases » GitHub.

Fonctionnement (sans intervention) :
1. au lancement, on interroge GitHub en arrière-plan ;
2. si une version plus récente existe, elle est téléchargée à côté du .exe
   (« TriFichiers.new.exe »), puis vérifiée (taille, empreinte SHA-256) ;
3. à la fermeture du programme (ou sur « Redémarrer »), le .exe en cours est renommé
   en « .old.exe » (Windows l'autorise même s'il tourne) et le nouveau prend sa place ;
4. au lancement suivant, l'ancien fichier est supprimé.

La version installée (voir installation.py) suit les mêmes étapes avec un fichier .zip : son
dossier « bin-<version> » est décompressé à côté de celui qui tourne, puis seul le petit .exe
est échangé à la fermeture. Sous Linux, le fichier AppImage est remplacé comme le .exe portable.
Sous macOS, c'est toute l'application qui est échangée (MacUpdater).

Le dépôt est désigné par son numéro GitHub, qui ne change pas s'il est renommé.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .connexion import urlopen
from .installation import BIN_PREFIX, appimage, bin_dir, mac_app, mac_app_misplaced
from .settings import user_config_dir
from .system import clean_env

log = logging.getLogger("trifichiers")

REPO_ID = 1490216863  # numéro permanent de Yugo206/tri-fichiers
LATEST_URL = os.environ.get("TRIFICHIERS_UPDATE_URL", f"https://api.github.com/repositories/{REPO_ID}/releases/latest")
EXE_ASSET = "TriFichiers.exe"  # version portable
ZIP_ASSET = "TriFichiers-installe.zip"  # version installée
LINUX_ASSET = "TriFichiers-linux-x86_64.AppImage"
MAC_ASSETS = {"arm64": "TriFichiers-mac-arm64.zip", "x86_64": "TriFichiers-mac-x86_64.zip"}
MAGIC = {ZIP_ASSET: b"PK", LINUX_ASSET: b"\x7fELF", **dict.fromkeys(MAC_ASSETS.values(), b"PK")}  # sinon b"MZ"
USER_AGENT = "TriFichiers-mise-a-jour"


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


def _get(url: str, timeout: float = 15.0, accept: str = "application/vnd.github+json"):
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
    return urlopen(request, timeout)


def fetch_latest(url: str = LATEST_URL, timeout: float = 15.0, asset: str = EXE_ASSET) -> UpdateInfo | None:
    """Renvoie la dernière version publiée (ou None si introuvable), avec le fichier demandé."""
    with _get(url, timeout) as resp:
        data = json.load(resp)
    version = str(data.get("tag_name") or "").lstrip("vV")
    assets = {a.get("name"): a for a in data.get("assets", []) if isinstance(a, dict)}
    file = assets.get(asset)
    if not version or not file:
        return None
    sha256 = None
    digest = file.get("digest") or ""
    if digest.startswith("sha256:"):
        sha256 = digest.split(":", 1)[1].lower()
    elif asset + ".sha256" in assets:
        try:
            with _get(assets[asset + ".sha256"]["browser_download_url"], timeout, "application/octet-stream") as resp:
                sha256 = resp.read(200).decode("ascii", "ignore").split()[0].lower()
        except Exception:
            sha256 = None
    return UpdateInfo(version, file["browser_download_url"], int(file.get("size") or 0), sha256,
                      str(data.get("body") or ""))


def _move(source: Path, target: Path) -> None:
    """os.replace, en insistant un peu : un antivirus peut examiner les fichiers tout juste écrits."""
    for attempt in range(20):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.5)


class Updater:
    def __init__(self, exe_path: str | None = None, bin_path: str | None = None) -> None:
        """bin_path : dossier « bin-… » en cours d'utilisation (version installée seulement)."""
        image = appimage() if exe_path is None else None
        if exe_path is None and getattr(sys, "frozen", False):
            exe_path, bin_path = image or sys.executable, bin_dir()
        self.bin = Path(bin_path) if bin_path else None
        self.asset = LINUX_ASSET if image else ZIP_ASSET if self.bin else EXE_ASSET
        self.exe = Path(exe_path) if exe_path else None
        if self.exe:
            stem = self.exe.stem
            self.new_exe = self.exe.with_name(f"{stem}.new.exe")
            self.old_exe = self.exe.with_name(f"{stem}.old.exe")
            self.marker = self.exe.with_name(f"{stem}.new.json")
            self.part = self.exe.with_name(f"{stem}.new.{'zip' if self.bin else 'exe'}.part")

    @property
    def can_update(self) -> bool:
        if self.exe is None:
            return False
        if self.asset == LINUX_ASSET:
            return os.access(self.exe.parent, os.W_OK)
        return sys.platform == "win32" or os.environ.get("TRIFICHIERS_UPDATE_TEST") == "1"

    @property
    def blocked_reason(self) -> str:
        """Pourquoi can_update est faux, en clair."""
        if self.exe is not None:
            return f"mise à jour impossible : le dossier « {self.exe.parent} » est protégé."
        return "mise à jour possible uniquement depuis le programme téléchargé."

    def cleanup(self) -> None:
        """Supprime ce que la mise à jour précédente a laissé."""
        if not self.exe:
            return
        for leftover in (self.old_exe, self.part):
            try:
                leftover.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                log.info("nettoyage reporté (%s) : %s", leftover.name, exc)
        if not self.bin:
            return
        keep = {self.bin.name, self._marker_data().get("folder")}
        for folder in self.exe.parent.glob(BIN_PREFIX + "*"):
            if folder.name in keep or not folder.is_dir():
                continue
            # Windows refuse de renommer un dossier dont un fichier est ouvert : on n'efface donc
            # jamais une ancienne version encore ouverte dans une autre fenêtre.
            trash = folder if folder.suffix == ".del" else folder.with_name(folder.name + ".del")
            try:
                if trash != folder:
                    os.replace(folder, trash)
                shutil.rmtree(trash)
            except OSError as exc:
                log.info("nettoyage reporté (%s) : %s", folder.name, exc)

    def _marker_data(self) -> dict:
        try:
            data = json.loads(self.marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def staged_version(self) -> str | None:
        """Version déjà téléchargée et prête à être installée, s'il y en a une."""
        if not self.exe or not self.new_exe.exists():
            return None
        data = self._marker_data()
        version = data.get("version")
        if self.bin and not (data.get("folder") and (self.exe.parent / data["folder"]).is_dir()):
            return None
        return version if version and is_newer(version) else None

    def download(self, info: UpdateInfo, progress=None) -> None:
        """Télécharge et vérifie la nouvelle version (lève une exception en cas de problème)."""
        part = self.part
        digest = hashlib.sha256()
        received = 0
        try:
            with _get(info.url, timeout=60, accept="application/octet-stream") as resp, open(part, "wb") as out:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    if received == 0 and not chunk.startswith(MAGIC.get(self.asset, b"MZ")):
                        raise ValueError("le fichier téléchargé n'est pas le programme attendu")
                    out.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
                    if progress and info.size:
                        progress(received / info.size)
            if info.size and received != info.size:
                raise ValueError(f"téléchargement incomplet ({received} / {info.size} octets)")
            if info.sha256 and digest.hexdigest() != info.sha256:
                raise ValueError("empreinte SHA-256 incorrecte")
            staged = {"version": info.version, **self._stage(part)}
            self.marker.write_text(json.dumps(staged), encoding="utf-8")
        except BaseException:
            try:
                part.unlink()
            except OSError:
                pass
            raise

    def _stage(self, part: Path) -> dict:
        """Prépare le fichier vérifié ; renvoie ce qu'il faut retenir pour l'installer."""
        if self.bin:
            folder = self._unpack(part)
            part.unlink()
            return {"folder": folder}
        if self.asset == LINUX_ASSET:
            part.chmod(0o755)
        os.replace(part, self.new_exe)
        return {}

    def _unpack(self, archive: Path) -> str:
        """Prépare le nouveau dossier « bin-… » et le nouveau .exe. Renvoie le nom du dossier."""
        root = self.exe.parent
        with zipfile.ZipFile(archive) as bundle:
            names = [n for n in bundle.namelist() if not n.endswith("/")]
            folders = {n.split("/", 1)[0] for n in names if n != EXE_ASSET}
            folder = folders.pop() if len(folders) == 1 else ""
            if EXE_ASSET not in names or not folder.startswith(BIN_PREFIX) or folder in names:
                raise ValueError("contenu de la mise à jour inattendu")
            if folder == self.bin.name:
                raise ValueError(f"le dossier {folder} est déjà celui de cette version")
            tmp = root / (folder + ".del")  # effacé par cleanup() si l'on est interrompu
            shutil.rmtree(tmp, ignore_errors=True)
            bundle.extractall(tmp)
        shutil.rmtree(root / folder, ignore_errors=True)
        _move(tmp / folder, root / folder)
        _move(tmp / EXE_ASSET, self.new_exe)
        shutil.rmtree(tmp, ignore_errors=True)
        return folder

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
        # Sans cette variable, le nouveau .exe croit être une partie de l'ancien et réutilise
        # son dossier temporaire, qui est effacé à la fermeture (particularité de PyInstaller).
        env = {**clean_env(), "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        env.pop("TRIFICHIERS_TEST_MAJ", None)
        subprocess.Popen([str(self.exe), *(args or [])], close_fds=True, env=env)


class MacUpdater(Updater):
    """macOS : l'application est un dossier « .app ». La nouvelle est préparée dans le dossier de
    réglages de l'utilisateur, puis les deux dossiers sont échangés à la fermeture."""

    def __init__(self, app: Path, stage: Path | None = None) -> None:
        self.exe = self.app = Path(app)
        self.bin = None
        self.asset = MAC_ASSETS.get(platform.machine(), MAC_ASSETS["arm64"])
        self.stage = stage or user_config_dir() / "mise-a-jour"
        self.fresh = self.stage / "nouvelle"
        self.old_app = self.stage / "ancienne.app"
        self.marker = self.stage / "prete.json"
        self.part = self.stage / "telechargement.zip.part"

    @property
    def can_update(self) -> bool:
        return not mac_app_misplaced() and os.access(self.app.parent, os.W_OK)

    @property
    def blocked_reason(self) -> str:
        if mac_app_misplaced():
            return "glisse d'abord Tri Fichiers dans le dossier Applications."
        return super().blocked_reason

    def cleanup(self) -> None:
        shutil.rmtree(self.old_app, ignore_errors=True)
        self.part.unlink(missing_ok=True)
        if not self.staged_version():
            shutil.rmtree(self.fresh, ignore_errors=True)

    def _new_app(self) -> Path | None:
        name = self._marker_data().get("app")
        return self.fresh / name if name and (self.fresh / name).is_dir() else None

    def staged_version(self) -> str | None:
        version = self._marker_data().get("version")
        return version if version and self._new_app() and is_newer(version) else None

    def download(self, info: UpdateInfo, progress=None) -> None:
        self.stage.mkdir(parents=True, exist_ok=True)
        super().download(info, progress)

    def _stage(self, part: Path) -> dict:
        shutil.rmtree(self.fresh, ignore_errors=True)
        # ditto conserve les liens et les droits, contrairement au module zipfile
        subprocess.run(["/usr/bin/ditto", "-x", "-k", str(part), str(self.fresh)], check=True, capture_output=True)
        part.unlink()
        apps = list(self.fresh.glob("*.app"))
        if len(apps) != 1:
            raise ValueError("contenu de la mise à jour inattendu")
        if subprocess.run(["/usr/bin/codesign", "--verify", "--deep", str(apps[0])], capture_output=True).returncode:
            raise ValueError("application téléchargée abîmée")
        return {"app": apps[0].name}

    def apply(self) -> bool:
        new_app = self._new_app()
        if not self.staged_version() or new_app is None:
            return False
        shutil.rmtree(self.old_app, ignore_errors=True)
        try:
            os.rename(self.app, self.old_app)
        except OSError as exc:
            log.warning("mise à jour impossible (déplacement) : %s", exc)
            return False
        try:
            os.rename(new_app, self.app)
        except OSError as exc:
            log.warning("mise à jour impossible, retour à l'ancienne version : %s", exc)
            os.rename(self.old_app, self.app)
            return False
        self.marker.unlink(missing_ok=True)
        log.info("mise à jour installée")
        return True

    def restart(self, args: list[str] | None = None) -> None:
        subprocess.Popen(["/usr/bin/open", "-n", str(self.app), *(["--args", *args] if args else [])])


def create_updater() -> Updater:
    app = mac_app()
    return MacUpdater(app) if app else Updater()
