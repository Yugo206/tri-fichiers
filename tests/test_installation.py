"""Version installée : reconnaissance, emplacement des réglages, mise à jour par dossier."""

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

from trifichiers import installation, settings, updater

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def app(tmp_path, monkeypatch):
    """Programme installé en version 1.4.0, prêt à être mis à jour."""
    monkeypatch.setenv("TRIFICHIERS_UPDATE_TEST", "1")
    folder = tmp_path / "Tri Fichiers"
    (folder / "bin-1.4.0").mkdir(parents=True)
    (folder / "bin-1.4.0" / "python.dll").write_bytes(b"ancien")
    (folder / "TriFichiers.exe").write_bytes(b"MZ ancien")
    return folder


def release(tmp_path, files, version="9.0.0"):
    archive = tmp_path / updater.ZIP_ASSET
    with zipfile.ZipFile(archive, "w") as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    data = archive.read_bytes()
    meta = tmp_path / "latest.json"
    meta.write_text(json.dumps({"tag_name": f"v{version}", "assets": [
        {"name": updater.EXE_ASSET, "size": 1, "browser_download_url": "file:///portable"},
        {"name": updater.ZIP_ASSET, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
         "browser_download_url": archive.as_uri()}]}), encoding="utf-8")
    return updater.fetch_latest(meta.as_uri(), asset=updater.ZIP_ASSET)


GOOD = {"TriFichiers.exe": b"MZ nouveau", "bin-9.0.0/python.dll": b"nouveau", "bin-9.0.0/a/b.txt": b"x"}


def names(folder):
    return sorted(p.name for p in folder.iterdir())


def make_updater(app, folder="bin-1.4.0"):
    return updater.Updater(str(app / "TriFichiers.exe"), str(app / folder))


def test_installed_update(app, tmp_path):
    up = make_updater(app)
    assert up.asset == updater.ZIP_ASSET
    up.download(release(tmp_path, GOOD))
    # tant que le programme est ouvert, rien de ce qu'il utilise n'a bougé
    assert (app / "TriFichiers.exe").read_bytes() == b"MZ ancien"
    assert (app / "bin-1.4.0" / "python.dll").read_bytes() == b"ancien"
    assert up.staged_version() == "9.0.0"
    up.cleanup()  # une 2e fenêtre qui fait le ménage ne doit pas effacer la version préparée
    assert up.staged_version() == "9.0.0"
    assert up.apply()
    assert (app / "TriFichiers.exe").read_bytes() == b"MZ nouveau"
    assert (app / "bin-1.4.0").is_dir()  # encore utilisé jusqu'à la fin de la fermeture
    make_updater(app, "bin-9.0.0").cleanup()
    assert names(app) == ["TriFichiers.exe", "bin-9.0.0"]
    assert (app / "bin-9.0.0" / "a" / "b.txt").exists()


@pytest.mark.parametrize("files", [
    {"TriFichiers.exe": b"MZ"},
    {"bin-9.0.0/python.dll": b"x"},
    {**GOOD, "autre/fichier.txt": b"x"},
    {**GOOD, "../dehors.txt": b"x"},
    {"TriFichiers.exe": b"MZ", "bin-1.4.0/python.dll": b"celui qui tourne"},
])
def test_unexpected_archive_is_refused(app, tmp_path, files):
    up = make_updater(app)
    with pytest.raises(ValueError):
        up.download(release(tmp_path, files))
    assert not up.apply()
    assert names(app) == ["TriFichiers.exe", "bin-1.4.0"]
    assert (app / "bin-1.4.0" / "python.dll").read_bytes() == b"ancien"


def test_missing_folder_is_not_installed(app, tmp_path):
    up = make_updater(app)
    up.download(release(tmp_path, GOOD))
    updater.shutil.rmtree(app / "bin-9.0.0")
    assert up.staged_version() is None and not up.apply()
    assert (app / "TriFichiers.exe").read_bytes() == b"MZ ancien"


def test_interrupted_preparation_is_cleaned(app):
    (app / "bin-9.0.0.del").mkdir()
    make_updater(app).cleanup()
    assert names(app) == ["TriFichiers.exe", "bin-1.4.0"]


def test_release_without_installed_version(tmp_path):
    meta = tmp_path / "latest.json"
    meta.write_text(json.dumps({"tag_name": "v9.0.0", "assets": [{"name": updater.EXE_ASSET}]}), encoding="utf-8")
    assert updater.fetch_latest(meta.as_uri(), asset=updater.ZIP_ASSET) is None


def test_installed_or_portable(app, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "executable", str(app / "TriFichiers.exe"))
    assert not installation.is_installed()  # code source
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(app / "bin-1.4.0"), raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    assert installation.is_installed()
    assert settings.data_dirs() == [tmp_path / "appdata" / "TriFichiers"]
    assert updater.Updater().asset == updater.ZIP_ASSET
    # version portable, même lancée depuis le dossier temporaire où elle se décompresse
    monkeypatch.setattr(sys, "_MEIPASS", str(app / "_MEI12345"))
    assert not installation.is_installed()
    assert settings.data_dirs()[0] == app
    assert updater.Updater().asset == updater.EXE_ASSET


def test_installer_uses_the_same_names():
    script = (ROOT / "installer" / "TriFichiers.iss").read_text(encoding="utf-8")
    assert re.search(r"^AppMutex=(.+)$", script, re.M).group(1) == installation.MUTEX_NAME
    app_id = re.search(r"^AppId=(.+)$", script, re.M).group(1)
    assert installation.UNINSTALL_KEY.endswith(f"\\{app_id}_is1")
    assert f'{{app}}\\{installation.BIN_PREFIX}*' in script
