import os
import time

from trifichiers.scanner import category_of, human_size, natural_key, scan_folder


def touch(path, content=b"x", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(content)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def test_categories():
    assert category_of("a.JPG") == "image"
    assert category_of("b.heic") == "image"
    assert category_of("c.mp4") == "video"
    assert category_of("d.mp3") == "audio"
    assert category_of("e.pdf") == "document"
    assert category_of("f.exe") == "other"
    assert category_of("sans_extension") == "other"


def test_scan_filters_and_subfolders(tmp_path):
    touch(tmp_path / "photo2.jpg")
    touch(tmp_path / "photo10.jpg")
    touch(tmp_path / "notes.txt")
    touch(tmp_path / ".cache")
    touch(tmp_path / "sous" / "film.mp4")
    touch(tmp_path / "_A_supprimer" / "vieux.jpg")
    touch(tmp_path / "$RECYCLE.BIN" / "x.jpg")

    names = [it.name for it in scan_folder(str(tmp_path))]
    assert names == ["notes.txt", "photo2.jpg", "photo10.jpg"]

    names = [it.name for it in scan_folder(str(tmp_path), include_subfolders=True,
                                           exclude_dirs=[str(tmp_path / "_A_supprimer")])]
    assert sorted(names) == ["film.mp4", "notes.txt", "photo10.jpg", "photo2.jpg"]

    names = [it.name for it in scan_folder(str(tmp_path), include_hidden=True)]
    assert ".cache" in names

    names = [it.name for it in scan_folder(str(tmp_path), categories=["image"])]
    assert names == ["photo2.jpg", "photo10.jpg"]

    names = [it.name for it in scan_folder(str(tmp_path), exclude_files=[str(tmp_path / "notes.txt")])]
    assert "notes.txt" not in names


def test_sort_orders(tmp_path):
    now = time.time()
    touch(tmp_path / "a.txt", b"1" * 10, mtime=now - 100)
    touch(tmp_path / "b.txt", b"1" * 1000, mtime=now - 300)
    touch(tmp_path / "c.jpg", b"1" * 100, mtime=now - 200)
    order = lambda o: [it.name for it in scan_folder(str(tmp_path), sort_order=o)]  # noqa: E731
    assert order("name") == ["a.txt", "b.txt", "c.jpg"]
    assert order("date_old") == ["b.txt", "c.jpg", "a.txt"]
    assert order("date_new") == ["a.txt", "c.jpg", "b.txt"]
    assert order("size_big") == ["b.txt", "c.jpg", "a.txt"]
    assert order("size_small") == ["a.txt", "c.jpg", "b.txt"]
    assert order("type") == ["c.jpg", "a.txt", "b.txt"]


def test_natural_key_and_size():
    assert sorted(["img10", "img2", "IMG1"], key=natural_key) == ["IMG1", "img2", "img10"]
    assert human_size(500) == "500 octets"
    assert human_size(2048) == "2,0 Ko"
    assert human_size(5 * 1024 ** 3) == "5,0 Go"


def test_custom_category_order(tmp_path):
    for name in ("a.txt", "b.jpg", "c.mp4", "d.mp3", "e.exe"):
        touch(tmp_path / name)
    order = lambda **kw: [it.name for it in scan_folder(str(tmp_path), **kw)]  # noqa: E731
    assert order() == ["a.txt", "b.jpg", "c.mp4", "d.mp3", "e.exe"]
    assert order(group_by_type=True) == ["b.jpg", "c.mp4", "d.mp3", "a.txt", "e.exe"]
    assert order(group_by_type=True, category_order=["video", "other", "image", "audio", "document"]) == \
        ["c.mp4", "e.exe", "b.jpg", "d.mp3", "a.txt"]
