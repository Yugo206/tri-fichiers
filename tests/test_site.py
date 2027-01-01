"""Le site, la publication et les mises à jour doivent parler des mêmes fichiers."""

import re
from pathlib import Path

from trifichiers import updater

ROOT = Path(__file__).resolve().parent.parent
PUBLISHED = set(re.search(r'FILES="([^"]+)"', (ROOT / ".github/workflows/build.yml").read_text(encoding="utf-8"))[1].split())


def test_downloads_exist_in_the_release():
    offered = re.findall(r'data-f="([^"]+)"', (ROOT / "site/index.html").read_text(encoding="utf-8"))
    assert len(offered) == 5 and set(offered) <= PUBLISHED


def test_updates_exist_in_the_release():
    assert {updater.EXE_ASSET, updater.ZIP_ASSET, updater.LINUX_ASSET, *updater.MAC_ASSETS.values()} <= PUBLISHED


def test_release_page_names_real_files():
    page = (ROOT / "tools/note_de_version.py").read_text(encoding="utf-8")
    assert set(re.findall(r"`(TriFichiers[^`]+)`", page)) <= PUBLISHED
