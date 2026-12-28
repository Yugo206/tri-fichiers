"""Écrit la page GitHub d'une version : ses nouveautés, puis quel fichier télécharger.

    python tools/note_de_version.py 1.4.0

N'utilise que des modules fournis avec Python (la machine qui publie n'installe rien).
"""

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE_ONLY = "<!-- page GitHub -->"  # même repère que trifichiers/news.py
DOWNLOADS = """
## Quel fichier télécharger ?

| Ton ordinateur | Fichier |
| --- | --- |
| **Windows** | `TriFichiers-Installation.exe` |
| **Windows, sur clé USB** (sans installation) | `TriFichiers.exe` |
| **Mac avec puce Apple** (M1 et suivantes) | `TriFichiers-mac-arm64.dmg` |
| **Mac avec processeur Intel** | `TriFichiers-mac-x86_64.dmg` |
| **Linux** 64 bits | `TriFichiers-linux-x86_64.AppImage` |

Les autres fichiers servent aux mises à jour automatiques.
"""


def note(version: str) -> str:
    content = (ROOT / "assets" / "nouveautes.md").read_text(encoding="utf-8")
    match = re.search(rf"^## +{re.escape(version)}\s*$(.*?)(?=^## |\Z)", content, flags=re.M | re.S)
    if not match or not match[1].strip():
        sys.exit(f"Pas de note pour la version {version} dans assets/nouveautes.md")
    return f"{match[1].strip()}\n\n{PAGE_ONLY}\n{DOWNLOADS}"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(note(sys.argv[1]))
