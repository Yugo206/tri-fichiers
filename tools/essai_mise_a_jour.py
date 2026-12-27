"""Essai réel de la mise à jour sous Windows (utilisé par la CI, avant de publier).

    python tools/essai_mise_a_jour.py fermeture  <exe installé> [<nouvel exe>]
    python tools/essai_mise_a_jour.py redemarrage <exe installé> <nouvel exe>

Le programme est vraiment lancé, télécharge la nouvelle version, puis on ferme sa fenêtre
(ou il redémarre) et on vérifie que le .exe a été remplacé et fonctionne.
Sans <nouvel exe>, la mise à jour vient de la vraie dernière version publiée sur GitHub.
"""

import ctypes
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes

user32 = ctypes.windll.user32
WM_CLOSE = 0x0010


def windows() -> list[int]:
    """Fenêtres visibles de Tri Fichiers."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        title = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, title, 200)
        cls = ctypes.create_unicode_buffer(100)
        user32.GetClassNameW(hwnd, cls, 100)
        if user32.IsWindowVisible(hwnd) and cls.value == "TkTopLevel" and title.value.endswith("Tri Fichiers"):
            found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq TriFichiers.exe"], capture_output=True, text=True).stdout
    return "TriFichiers.exe" in out


def wait(what: str, condition, timeout: float):
    end = time.time() + timeout
    while time.time() < end:
        value = condition()
        if value:
            print(f"  ok : {what}", flush=True)
            return value
        time.sleep(0.5)
    raise SystemExit(f"ÉCHEC : {what} (délai de {timeout:.0f} s dépassé)")


def close_window() -> None:
    for hwnd in windows():
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def sha(path) -> str:
    with open(path, "rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def main() -> None:
    mode, old = sys.argv[1], pathlib.Path(sys.argv[2])
    new = pathlib.Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else None
    folder = pathlib.Path(tempfile.mkdtemp(prefix="essai_maj_"))
    exe = folder / "TriFichiers.exe"
    shutil.copy2(old, exe)
    log = folder / "TriFichiers_journal.log"
    env = dict(os.environ)
    if new:
        meta = folder / "publication.json"
        meta.write_text(json.dumps({"tag_name": "v999.0.0", "assets": [
            {"name": "TriFichiers.exe", "size": new.stat().st_size, "digest": "sha256:" + sha(new),
             "browser_download_url": new.as_uri()}]}), encoding="utf-8")
        env["TRIFICHIERS_UPDATE_URL"] = meta.as_uri()
    if mode == "redemarrage":
        env["TRIFICHIERS_TEST_RESTART"] = "1"
    before = sha(exe)

    def journal() -> str:
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""

    try:
        subprocess.Popen([str(exe)], env=env)
        wait("fenêtre ouverte", windows, 90)
        if mode == "fermeture":
            staged = folder / "TriFichiers.new.json"
            wait("nouvelle version téléchargée et vérifiée", staged.exists, 240)
            expected = sha(folder / "TriFichiers.new.exe")
            print("  version téléchargée :", staged.read_text(encoding="utf-8"))
            close_window()
            wait("programme fermé", lambda: not running(), 60)
            assert sha(exe) == expected != before or new, "le .exe n'a pas été remplacé"
            assert "mise à jour installée" in journal(), "remplacement absent du journal"
        else:
            wait("redémarré tout seul", lambda: journal().count("démarrage de") >= 2, 240)
            wait("fenêtre de la nouvelle version ouverte", windows, 90)
            time.sleep(10)
            assert windows(), "la nouvelle version s'est arrêtée"
            temps = re.findall(r"_MEI\w+", journal())
            assert len(set(temps)) >= 2, f"le nouveau programme réutilise l'ancien dossier temporaire : {temps}"
            assert "erreur" not in journal().lower(), "erreur dans le journal"
            close_window()
            wait("programme fermé", lambda: not running(), 60)
        code = subprocess.run([str(exe), "--self-test"], timeout=180).returncode
        assert code == 0, f"auto-test de la version installée : code {code}"
        print("  ok : la version installée réussit son auto-test")
    finally:
        print("--- journal du programme\n" + journal(), flush=True)
        subprocess.run(["taskkill", "/F", "/IM", "TriFichiers.exe"], capture_output=True)
        shutil.rmtree(folder, ignore_errors=True)


if __name__ == "__main__":
    main()
