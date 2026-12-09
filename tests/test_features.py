"""Ranger, classement auto, reprise du tri, déplacements sûrs, mises à jour."""

import errno
import json
import os
import shutil
import subprocess
import sys
import time

import pytest
from PIL import Image

from trifichiers import actions, updater
from trifichiers.actions import ActionError, safe_move
from trifichiers.organize import subfolder_for
from trifichiers.progress import PROGRESS_FILENAME, ProgressStore
from trifichiers.scanner import scan_folder
from trifichiers.session import KEEP, MOVE, SortSession
from trifichiers.settings import Settings


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setattr("trifichiers.progress.data_dirs", lambda: [tmp_path / "appdata"])


def make(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_text(f"contenu de {n}", encoding="utf-8")


def session(folder, progress=True, **settings):
    return SortSession(str(folder), scan_folder(str(folder), include_subfolders=True,
                                                exclude_files=[str(folder / PROGRESS_FILENAME)]),
                       Settings(**settings), progress=ProgressStore(str(folder)) if progress else None)


def test_move_to_folder_with_organize_by_type_and_undo(tmp_path):
    src, dest = tmp_path / "tri", tmp_path / "rangement"
    make(src, ["note.txt"])
    s = session(src, organize_by="type")
    action = s.move_to(str(dest))
    assert action.kind == MOVE
    assert (dest / "Documents" / "note.txt").exists()
    assert s.stats.moved == 1
    s.undo()
    assert (src / "note.txt").exists() and not (dest / "Documents" / "note.txt").exists()
    assert s.stats.moved == 0


def test_organize_by_date_uses_photo_date(tmp_path):
    exif = Image.Exif()
    exif[0x8769] = {36867: "2023:08:05 10:00:00"}
    Image.new("RGB", (10, 10)).save(tmp_path / "p.jpg", exif=exif.tobytes())
    (tmp_path / "t.txt").write_text("x")
    old = time.mktime((2021, 3, 2, 12, 0, 0, 0, 0, -1))
    os.utime(tmp_path / "t.txt", (old, old))
    items = {it.name: it for it in scan_folder(str(tmp_path))}
    assert subfolder_for(items["p.jpg"], "year") == "2023"
    assert subfolder_for(items["p.jpg"], "month") == os.path.join("2023", "08 - Août")
    assert subfolder_for(items["t.txt"], "month") == os.path.join("2021", "03 - Mars")
    assert subfolder_for(items["t.txt"], "type") == "Documents"
    assert subfolder_for(items["t.txt"], "none") == ""


def test_resume_hides_already_sorted_files(tmp_path):
    d = tmp_path / "tri"
    make(d, ["a.txt", "b.txt", "c.txt"])
    make(d / "sous", ["d.txt"])
    s = session(d)
    s.keep()            # a.txt gardé -> marqué
    s.skip()            # b.txt passé -> pas marqué
    s.move_to(str(d / "rangé ici"))  # c.txt rangé dans un sous-dossier du dossier trié -> marqué
    s.save_progress()
    assert (d / PROGRESS_FILENAME).exists()

    s2 = session(d)
    assert s2.resumed_count == 2
    names = [it.name for it in s2.items]
    assert names == ["b.txt", "d.txt"]

    # un fichier modifié depuis est reproposé
    (d / "a.txt").write_text("nouveau contenu, plus long", encoding="utf-8")
    assert "a.txt" in [it.name for it in session(d).items]


def test_undo_unmarks_and_progress_falls_back_when_folder_read_only(tmp_path, monkeypatch):
    d = tmp_path / "tri"
    make(d, ["a.txt"])
    s = session(d)
    s.keep()
    s.undo()
    s.save_progress()
    assert session(d).resumed_count == 0

    store = ProgressStore(str(d))
    real_replace = os.replace

    def refuse_in_folder(src, dst):
        if os.path.dirname(str(dst)) == str(d):
            raise PermissionError("lecture seule")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", refuse_in_folder)
    store.mark(str(d / "a.txt"), os.path.getsize(d / "a.txt"), KEEP)
    assert store.save()
    monkeypatch.setattr(os, "replace", real_replace)
    assert list((tmp_path / "appdata" / "progression").glob("*.json"))
    assert ProgressStore(str(d)).decision(scan_folder(str(d))[0]) == KEEP


def test_progress_file_can_be_saved_twice(tmp_path):
    d = tmp_path / "tri"
    make(d, ["a.txt", "b.txt"])
    s = session(d)
    s.keep()
    s.save_progress()
    s.keep()
    s.save_progress()  # réécriture d'un fichier caché (Windows)
    data = json.loads((d / PROGRESS_FILENAME).read_text(encoding="utf-8"))
    assert set(data["files"]) == {"a.txt", "b.txt"}


def test_safe_move_across_drives(tmp_path, monkeypatch):
    src = tmp_path / "a.bin"
    src.write_bytes(b"x" * 10_000)
    dest = tmp_path / "autre" / "a.bin"
    dest.parent.mkdir()

    def cross_device(a, b):
        raise OSError(errno.EXDEV, "cross-device link")

    real_rename = os.rename
    calls = []

    def fake_rename(a, b):
        calls.append(b)
        if str(a) == str(src):  # l'original est sur « un autre disque »
            return cross_device(a, b)
        return real_rename(a, b)

    monkeypatch.setattr(os, "rename", fake_rename)
    safe_move(str(src), str(dest))
    assert dest.read_bytes() == b"x" * 10_000 and not src.exists()
    assert not list(dest.parent.glob("*.trifichiers-copie"))


def test_safe_move_never_overwrites(tmp_path):
    (tmp_path / "a").write_text("1")
    (tmp_path / "b").write_text("2")
    with pytest.raises(FileExistsError):
        safe_move(str(tmp_path / "a"), str(tmp_path / "b"))
    assert (tmp_path / "b").read_text() == "2"


def test_usb_unplugged_message(tmp_path):
    d = tmp_path / "cle"
    make(d, ["a.txt"])
    s = session(d, progress=False)
    shutil.rmtree(d)
    with pytest.raises(ActionError, match="clé USB"):
        s.keep()


# --- mises à jour -------------------------------------------------------------

def test_version_compare():
    assert updater.is_newer("v1.2.0", "1.1.9")
    assert updater.is_newer("1.10.0", "1.9.3")
    assert not updater.is_newer("v1.1.0", "1.1.0")
    assert not updater.is_newer("", "1.0.0")


def _fake_release(tmp_path, version, payload):
    exe = tmp_path / "release" / "TriFichiers.exe"
    exe.parent.mkdir(exist_ok=True)
    exe.write_bytes(payload)
    import hashlib

    digest = hashlib.sha256(payload).hexdigest()
    meta = tmp_path / "release" / "latest.json"
    meta.write_text(json.dumps({"tag_name": f"v{version}", "assets": [
        {"name": "TriFichiers.exe", "size": len(payload), "digest": f"sha256:{digest}",
         "browser_download_url": exe.as_uri()}]}), encoding="utf-8")
    return meta.as_uri()


def test_update_download_and_swap(tmp_path, monkeypatch):
    monkeypatch.setenv("TRIFICHIERS_UPDATE_TEST", "1")
    app_dir = tmp_path / "cle_usb"
    app_dir.mkdir()
    current = app_dir / "TriFichiers.exe"
    current.write_bytes(b"MZ ancienne version")
    url = _fake_release(tmp_path, "9.0.0", b"MZ nouvelle version" + b"\0" * 1000)

    info = updater.fetch_latest(url)
    assert info.version == "9.0.0" and info.sha256
    up = updater.Updater(str(current))
    assert up.can_update
    up.download(info)
    assert up.staged_version() == "9.0.0"
    assert up.apply()
    assert current.read_bytes().startswith(b"MZ nouvelle version")
    assert (app_dir / "TriFichiers.old.exe").exists()
    up.cleanup()
    assert sorted(p.name for p in app_dir.iterdir()) == ["TriFichiers.exe"]


def test_update_rejects_bad_download(tmp_path, monkeypatch):
    monkeypatch.setenv("TRIFICHIERS_UPDATE_TEST", "1")
    current = tmp_path / "TriFichiers.exe"
    current.write_bytes(b"MZ ancienne")
    info = updater.fetch_latest(_fake_release(tmp_path, "9.0.0", b"MZ vraie"))
    info.sha256 = "0" * 64  # empreinte qui ne correspond pas
    up = updater.Updater(str(current))
    with pytest.raises(ValueError):
        up.download(info)
    assert up.staged_version() is None
    assert not up.apply()
    assert current.read_bytes() == b"MZ ancienne"
    info = updater.fetch_latest(_fake_release(tmp_path, "9.0.0", b"<html>pas un exe</html>"))
    with pytest.raises(ValueError):
        up.download(info)


@pytest.mark.skipif(sys.platform != "win32", reason="propre à Windows")
def test_running_exe_can_be_renamed(tmp_path):
    """La mise à jour repose sur le renommage du .exe en cours d'exécution."""
    exe = tmp_path / "copie_python.exe"
    shutil.copy2(sys.executable, exe)
    proc = subprocess.Popen([str(exe), "-c", "import time; time.sleep(20)"])
    try:
        time.sleep(1)
        os.replace(exe, tmp_path / "copie_python.old.exe")
        shutil.copy2(sys.executable, exe)
        assert exe.exists()
    finally:
        proc.kill()
        proc.wait()
