"""Nouveautés 1.2 : doublons, photos ratées, rotation, renommage, vider _A_supprimer, dépôt privé."""

import os
import random

import pytest
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from trifichiers import updater
from trifichiers.actions import TRASH_FOLDER_NAME, ActionError, check_file_name
from trifichiers.duplicates import DuplicateIndex, find_duplicate_groups
from trifichiers.imageedit import combine_orientation, find_jpeg_orientation, rotate_file
from trifichiers.previews import build_preview, photo_warnings
from trifichiers.scanner import FileItem, scan_folder
from trifichiers.session import FOLDER_TRASH, PERMANENT, RENAME, SortSession
from trifichiers.settings import Settings


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("TRIFICHIERS_GITHUB_TOKEN", raising=False)


def items_of(folder):
    return scan_folder(str(folder), include_subfolders=True)


def photo(size=(1200, 800), seed=1):
    """Image « photo » avec des détails nets (formes, texte, grain)."""
    rnd = random.Random(seed)
    img = Image.new("RGB", size, (120, 140, 160))
    d = ImageDraw.Draw(img)
    for _ in range(140):
        x, y = rnd.randrange(size[0]), rnd.randrange(size[1])
        r = rnd.randrange(8, 90)
        color = tuple(rnd.randrange(256) for _ in range(3))
        (d.ellipse if rnd.random() < 0.5 else d.rectangle)((x, y, x + r, y + r * 0.7), fill=color)
    for i in range(20):
        d.text((rnd.randrange(max(1, size[0] - 100)), rnd.randrange(max(1, size[1] - 20))), f"Texte {i}",
               fill="white")
    return img


# --- doublons ----------------------------------------------------------------

def test_duplicates_found_by_content(tmp_path):
    d = tmp_path / "tri"
    (d / "sous").mkdir(parents=True)
    big = os.urandom(300_000)
    (d / "a.bin").write_bytes(big)
    (d / "sous" / "a copie.bin").write_bytes(big)
    (d / "b.bin").write_bytes(big[:-1] + b"X")  # même taille, contenu différent à la fin
    (d / "c.txt").write_text("petit", encoding="utf-8")
    (d / "c2.txt").write_text("petit", encoding="utf-8")
    (d / "d.txt").write_text("autre", encoding="utf-8")
    (d / "vide1").write_bytes(b"")
    (d / "vide2").write_bytes(b"")
    groups = find_duplicate_groups(items_of(d))
    names = sorted(sorted(os.path.basename(p) for p in g) for g in groups)
    assert names == [["a copie.bin", "a.bin"], ["c.txt", "c2.txt"]]


def test_duplicate_index_follows_moves(tmp_path):
    a, b, c = (tmp_path / n for n in ("a.jpg", "b.jpg", "c.jpg"))
    for p in (a, b, c):
        p.write_bytes(b"pareil")
    index = DuplicateIndex([[str(a), str(b), str(c)]])
    assert index.extra_copies == 2
    assert sorted(index.others(str(a))) == sorted([str(b), str(c)])
    moved = tmp_path / "rangé" / "b.jpg"
    moved.parent.mkdir()
    os.replace(b, moved)
    index.moved(str(b), str(moved))
    assert str(moved) in index.others(str(a))
    c.unlink()  # supprimé : ce n'est plus une copie existante
    assert index.others(str(a)) == [str(moved)]
    index.forget(str(a))
    assert index.others(str(a)) == []
    assert index.others(str(tmp_path / "inconnu.jpg")) == []


# --- photos ratées -------------------------------------------------------------

def test_sharp_photo_not_flagged_blurry_and_dark_flagged():
    sharp = photo()
    assert photo_warnings(sharp) == []
    assert photo_warnings(sharp.filter(ImageFilter.GaussianBlur(6))) == ["Photo floue ?"]
    assert photo_warnings(ImageEnhance.Brightness(sharp).enhance(0.15)) == ["Photo très sombre"]
    assert photo_warnings(sharp.resize((200, 130))) == []  # trop petite pour juger


def test_preview_reports_blurry_photo(tmp_path):
    path = tmp_path / "flou.jpg"
    photo().filter(ImageFilter.GaussianBlur(8)).save(path, quality=90)
    item = FileItem(str(path), path.stat().st_size, path.stat().st_mtime, "image")
    assert build_preview(item).warnings == ["Photo floue ?"]


# --- rotation ------------------------------------------------------------------

def _displayed(path):
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGB")


@pytest.mark.parametrize("orientation", [1, 2, 3, 4, 5, 6, 7, 8])
def test_combine_orientation_matches_pillow(tmp_path, orientation):
    base = photo((90, 60))
    for degrees in (90, 180, 270):
        exif = Image.Exif()
        exif[0x0112] = orientation
        src = tmp_path / f"o{orientation}.png"
        base.save(src, exif=exif.tobytes())
        before = _displayed(src)
        exif[0x0112] = combine_orientation(orientation, degrees)
        base.save(src, exif=exif.tobytes())
        after = _displayed(src)
        expected = before.rotate(-degrees, expand=True)
        assert after.tobytes() == expected.tobytes(), (orientation, degrees)


def test_rotate_jpeg_with_orientation_tag_is_lossless(tmp_path):
    path = tmp_path / "iphone.jpg"
    exif = Image.Exif()
    exif[0x0112] = 1
    exif[0x010F] = "Apple"
    photo().save(path, quality=90, exif=exif.tobytes())
    os.utime(path, (1_600_000_000, 1_600_000_000))
    before_bytes = path.read_bytes()
    before = _displayed(path)
    rotate_file(str(path), 90)
    after_bytes = path.read_bytes()
    assert len(after_bytes) == len(before_bytes)
    assert sum(a != b for a, b in zip(before_bytes, after_bytes)) <= 2  # seule l'étiquette change
    assert find_jpeg_orientation(after_bytes)[1] == 6
    assert _displayed(path).size == (before.height, before.width)
    assert path.stat().st_mtime == 1_600_000_000  # date conservée
    rotate_file(str(path), 270)
    assert path.read_bytes() == before_bytes  # un tour complet : fichier identique


def test_rotate_jpeg_without_orientation_and_png(tmp_path):
    jpg = tmp_path / "scan.jpg"
    photo().save(jpg, quality=92)
    assert find_jpeg_orientation(jpg.read_bytes()) is None
    rotate_file(str(jpg), 90)
    with Image.open(jpg) as im:
        assert im.size == (800, 1200)
    png = tmp_path / "dessin.png"
    original = photo((300, 200))
    original.save(png)
    rotate_file(str(png), 180)
    with Image.open(png) as im:
        assert im.convert("RGB").tobytes() == original.rotate(180).tobytes()  # sans perte
    with pytest.raises(ActionError):
        rotate_file(str(tmp_path / "film.gif"), 90)


# --- renommer -------------------------------------------------------------------

def test_file_name_rules():
    assert check_file_name("Vacances 2024.jpg") is None
    assert check_file_name("été / plage.jpg")
    assert check_file_name("   ")
    assert check_file_name("CON.txt")
    assert check_file_name("fin.")


def test_rename_and_undo(tmp_path):
    d = tmp_path / "tri"
    d.mkdir()
    for n in ("IMG_001.jpg", "IMG_002.jpg", "IMG_003.jpg"):
        (d / n).write_text(n, encoding="utf-8")
    s = SortSession(str(d), items_of(d), Settings())
    first = s.current
    assert first.name == "IMG_001.jpg"
    action = s.rename_current("Plage.jpg")
    assert action.kind == RENAME and s.current is first and first.name == "Plage.jpg"
    assert (d / "Plage.jpg").exists() and not (d / "IMG_001.jpg").exists()
    with pytest.raises(ActionError):
        s.rename_current("IMG_002.jpg")  # déjà pris : rien n'est écrasé
    with pytest.raises(ActionError):
        s.rename_current("a:b.jpg")
    s.keep()
    assert s.current.name == "IMG_002.jpg"
    s.undo()  # annule « garder »
    assert s.current is first
    s.undo()  # annule le renommage
    assert first.name == "IMG_001.jpg" and (d / "IMG_001.jpg").exists()
    assert s.index == 0 and [it.name for it in s.items] == ["IMG_001.jpg", "IMG_002.jpg", "IMG_003.jpg"]


def test_undo_after_unrecoverable_delete_does_not_duplicate_items(tmp_path):
    d = tmp_path / "tri"
    d.mkdir()
    for n in ("a.txt", "b.txt", "c.txt"):
        (d / n).write_text(n, encoding="utf-8")
    s = SortSession(str(d), items_of(d), Settings())
    s.keep()
    s.delete(PERMANENT)
    with pytest.raises(ActionError):
        s.undo()
    s.undo()  # annule « garder a.txt »
    assert s.current.name == "a.txt"
    names = [it.name for it in s.items]
    assert names.count("a.txt") == 1 and len(names) == 3


# --- vider _A_supprimer -------------------------------------------------------------

def test_empty_trash_folder(tmp_path):
    d = tmp_path / "cle_usb"
    d.mkdir()
    for n in ("a.txt", "b.txt", "c.txt"):
        (d / n).write_text("x" * 100, encoding="utf-8")
    s = SortSession(str(d), items_of(d), Settings())
    s.delete(FOLDER_TRASH)
    s.delete(FOLDER_TRASH)
    trash = d / TRASH_FOLDER_NAME
    os.chmod(trash / "b.txt", 0o444)  # lecture seule : supprimé quand même
    assert s.trash_folder_content() == (2, 200)
    assert s.empty_trash_folder() == (2, 200)
    assert not trash.exists()
    assert s.trash_folder_content() == (0, 0)
    with pytest.raises(ActionError, match="définitivement"):
        s.undo()
    assert (d / "c.txt").exists()


# --- dépôt privé -----------------------------------------------------------------------

def test_token_only_sent_to_github_api(monkeypatch):
    monkeypatch.setenv("TRIFICHIERS_GITHUB_TOKEN", "jeton-de-test")
    api = updater._request("https://api.github.com/repos/x/y/releases/latest")
    assert api.unredirected_hdrs.get("Authorization") == "Bearer jeton-de-test"
    assert "Authorization" not in api.headers  # pas retransmis après une redirection
    other = updater._request("https://objects.githubusercontent.com/fichier")
    assert other.get_header("Authorization") is None
    asset = {"url": "https://api.github.com/repos/x/y/releases/assets/1",
             "browser_download_url": "https://github.com/x/y/releases/download/v1/TriFichiers.exe"}
    assert updater._asset_url(asset) == asset["url"]
    monkeypatch.delenv("TRIFICHIERS_GITHUB_TOKEN")
    monkeypatch.setattr(updater, "_token", lambda: "")
    assert updater._asset_url(asset) == asset["browser_download_url"]
    assert updater._request(asset["url"]).get_header("Authorization") is None
