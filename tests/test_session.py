import os
import sys

import pytest

from trifichiers import actions
from trifichiers.actions import ActionError, build_recycle_info, find_in_recycle_folders, parse_recycle_info
from trifichiers.scanner import scan_folder
from trifichiers.session import FOLDER_TRASH, KEEP, KEEP_MOVE, PERMANENT, SKIP, TRASH, SortSession
from trifichiers.settings import Settings


@pytest.fixture(autouse=True)
def isolated_trash(tmp_path, monkeypatch):
    # Hors Windows, la corbeille de test va dans un dossier temporaire.
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))


def make_files(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_text(f"contenu de {n}", encoding="utf-8")


def new_session(folder, **settings):
    return SortSession(str(folder), scan_folder(str(folder)), Settings(**settings))


def test_keep_skip_and_stats(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt", "b.txt", "c.txt"])
    s = new_session(d)
    assert s.current.name == "a.txt"
    assert s.keep().kind == KEEP
    assert s.skip().kind == SKIP
    assert s.current.name == "c.txt"
    assert (s.stats.kept, s.stats.skipped) == (1, 1)
    assert s.undo().kind == SKIP
    assert s.current.name == "b.txt"
    assert s.stats.skipped == 0


def test_keep_move_and_undo(tmp_path):
    d, dest = tmp_path / "tri", tmp_path / "garde"
    make_files(d, ["a.txt"])
    make_files(dest, ["a.txt"])  # conflit de nom
    s = new_session(d, keep_action="move", keep_folder=str(dest))
    action = s.keep()
    assert action.kind == KEEP_MOVE
    assert not (d / "a.txt").exists()
    assert (dest / "a (2).txt").read_text(encoding="utf-8") == "contenu de a.txt"
    assert s.finished
    s.undo()
    assert (d / "a.txt").exists() and not (dest / "a (2).txt").exists()
    assert s.current.path == str(d / "a.txt")


def test_keep_move_without_folder_is_refused(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt"])
    s = new_session(d, keep_action="move", keep_folder="")
    with pytest.raises(ActionError):
        s.keep()
    assert s.index == 0


def test_delete_to_trash_and_undo(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt", "b.txt"])
    s = new_session(d)
    assert s.delete_mode() == TRASH
    action = s.delete()
    assert action.kind == TRASH
    assert not (d / "a.txt").exists()
    assert action.current_path and os.path.exists(action.current_path)
    assert s.stats.deleted == 1
    s.undo()
    assert (d / "a.txt").read_text(encoding="utf-8") == "contenu de a.txt"
    assert s.current.name == "a.txt"
    assert s.stats.deleted == 0
    if sys.platform.startswith("linux"):
        assert not os.listdir(tmp_path / "xdg" / "Trash" / "info")


@pytest.mark.skipif(sys.platform != "darwin", reason="Corbeille du Mac")
def test_real_mac_trash(tmp_path):
    name = "Été à l'océan « test » 1.txt"
    paths = [tmp_path / name, tmp_path / "autre" / name]  # deux fichiers de même nom
    trashed = []
    for i, path in enumerate(paths):
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"contenu {i}", encoding="utf-8")
        assert actions.has_recycle_bin(str(path))
        trashed.append(actions.send_to_trash(str(path))[0])
        assert not path.exists() and "/.Trash/" in trashed[-1]
    assert trashed[0] != trashed[1]
    for i, path in enumerate(paths):
        actions.restore_from_trash(trashed[i], None, str(path))
        assert path.read_text(encoding="utf-8") == f"contenu {i}"
    with pytest.raises(ActionError):
        actions.send_to_trash(str(tmp_path / "absent.txt"))


def test_folder_trash_and_permanent(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt", "b.txt"])
    s = new_session(d)
    assert s.delete(FOLDER_TRASH).kind == FOLDER_TRASH
    assert (d / "_A_supprimer" / "a.txt").exists()
    assert s.delete(PERMANENT).kind == PERMANENT
    assert not (d / "b.txt").exists()
    with pytest.raises(ActionError):
        s.undo()  # suppression définitive : impossible
    s.undo()
    assert (d / "a.txt").exists() and not (d / "_A_supprimer" / "a.txt").exists()
    # le dossier _A_supprimer n'est pas reproposé au tri
    assert [it.name for it in scan_folder(str(d), include_subfolders=True,
                                          exclude_dirs=[s.trash_folder])] == ["a.txt"]


def test_no_trash_drive_uses_settings(tmp_path, monkeypatch):
    d = tmp_path / "tri"
    make_files(d, ["a.txt"])
    monkeypatch.setattr(actions, "has_recycle_bin", lambda p: False)
    assert new_session(d).delete_mode() == FOLDER_TRASH
    assert new_session(d, no_trash_action="permanent").delete_mode() == PERMANENT


def test_missing_file_is_reported(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt"])
    s = new_session(d)
    os.remove(d / "a.txt")
    with pytest.raises(ActionError):
        s.delete()
    assert s.index == 0


def test_replace_items_and_review_skipped(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["a.txt", "b.txt", "c.txt"])
    s = new_session(d)
    s.keep()
    s.skip()
    s.replace_items(scan_folder(str(d)))  # ex. changement de filtres
    assert [it.name for it in s.items] == ["c.txt"]
    s.keep()
    assert s.finished
    assert s.review_skipped() == 1
    assert s.current.name == "b.txt"
    s.undo()  # annule le « garder » de c.txt : il revient dans la liste
    assert s.current.name == "c.txt"


def test_recycle_info_formats(tmp_path):
    v2 = build_recycle_info(r"C:\Users\Moi\Images\été.jpg", 1234, 99)
    info = parse_recycle_info(v2)
    assert (info.original_path, info.size, info.deleted_filetime) == (r"C:\Users\Moi\Images\été.jpg", 1234, 99)
    path = "C:\\a.txt"
    v1 = (1).to_bytes(8, "little") + (5).to_bytes(8, "little") + (0).to_bytes(8, "little") \
        + path.encode("utf-16-le").ljust(520, b"\0")
    assert parse_recycle_info(v1).original_path == path
    assert parse_recycle_info(b"court") is None


def test_find_in_recycle_folders(tmp_path):
    bin_dir = tmp_path / "S-1-5-21"
    bin_dir.mkdir()
    original = str(tmp_path / "photos" / "Vacances.JPG")
    for suffix, target in (("AAAAAA", str(tmp_path / "autre.jpg")), ("BBBBBB", original)):
        (bin_dir / f"$I{suffix}.JPG").write_bytes(build_recycle_info(target, 1))
        (bin_dir / f"$R{suffix}.JPG").write_bytes(b"data")
    found = find_in_recycle_folders(original, [str(bin_dir), str(tmp_path / "absent")])
    assert found == (str(bin_dir / "$RBBBBBB.JPG"), str(bin_dir / "$IBBBBBB.JPG"))
    assert find_in_recycle_folders(str(tmp_path / "rien.jpg"), [str(bin_dir)]) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Corbeille Windows réelle")
def test_real_windows_recycle_bin(tmp_path):
    d = tmp_path / "tri"
    make_files(d, ["à_supprimer.txt"])
    s = new_session(d)
    assert s.delete_mode() == TRASH
    action = s.delete()
    assert not (d / "à_supprimer.txt").exists()
    assert action.current_path, "fichier introuvable dans $Recycle.Bin"
    assert os.path.basename(action.current_path).upper().startswith("$R")
    s.undo()
    assert (d / "à_supprimer.txt").read_text(encoding="utf-8") == "contenu de à_supprimer.txt"
    assert not os.path.exists(action.info_path)
