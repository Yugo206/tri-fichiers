"""Crée les .zip de mise à jour de la version installée, après « pyinstaller TriFichiers.spec ».

    python tools/empaqueter.py     dist/installee -> dist/TriFichiers-installe.zip (publié)
                                   dist/installee-essai -> dist/essai/TriFichiers-installe.zip
"""

import pathlib
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from trifichiers.updater import ZIP_ASSET  # noqa: E402

for folder, target in (("installee", "."), ("installee-essai", "essai")):
    source, archive = ROOT / "dist" / folder, ROOT / "dist" / target / ZIP_ASSET
    if not source.is_dir():
        continue
    archive.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(p for p in source.rglob("*") if p.is_file()):
            bundle.write(path, path.relative_to(source).as_posix())
    unpacked = sum(p.stat().st_size for p in source.rglob("*") if p.is_file())
    print(f"{archive.relative_to(ROOT)} : {archive.stat().st_size / 1e6:.0f} Mo ({unpacked / 1e6:.0f} Mo décompressé)")
