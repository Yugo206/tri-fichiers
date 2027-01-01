"""Essai réel de la mise à jour sous Windows (utilisé par la CI, avant de publier).

    python tools/essai_mise_a_jour.py fermeture  <exe installé> [<nouvel exe>]
    python tools/essai_mise_a_jour.py redemarrage <exe installé> <nouvel exe>

Le programme est vraiment lancé, télécharge la nouvelle version, puis on ferme sa fenêtre
(ou il redémarre) et on vérifie que le .exe a été remplacé et fonctionne.
Sans <nouvel exe>, la mise à jour vient de la vraie dernière version publiée sur GitHub.
Avec la variable CAPTURES_MAJ=<dossier>, l'écran est photographié à chaque étape.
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


class Camera:
    """Photographie tout l'écran. Un souci de capture ne fait jamais échouer l'essai."""

    def __init__(self, out: str | None) -> None:
        self.out = pathlib.Path(out).resolve() if out else None
        if self.out:
            self.out.mkdir(parents=True, exist_ok=True)

    def shot(self, name: str, delay: float = 0) -> None:
        if not self.out:
            return
        time.sleep(delay)
        try:
            from PIL import ImageGrab

            ImageGrab.grab().save(self.out / f"{name}.png")
            print("  image :", name, flush=True)
        except Exception as exc:
            print("  image impossible :", name, exc, flush=True)

    def settings_tab(self) -> None:
        """Clique sur l'onglet Paramètres et descend jusqu'au numéro de version."""
        if not self.out or not windows():
            return
        hwnd = windows()[0]
        user32.SetForegroundWindow(hwnd)
        origin, size = wintypes.POINT(0, 0), wintypes.RECT()
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        user32.GetClientRect(hwnd, ctypes.byref(size))
        user32.SetCursorPos(origin.x + 147, origin.y + 34)
        user32.mouse_event(0x0002, 0, 0, 0, 0)
        user32.mouse_event(0x0004, 0, 0, 0, 0)
        time.sleep(1)
        user32.SetCursorPos(origin.x + size.right * 3 // 4, origin.y + size.bottom // 2)
        for _ in range(12):
            user32.mouse_event(0x0800, 0, 0, -120, 0)
            time.sleep(0.05)

    def demo_photos(self, parent: pathlib.Path) -> list[str]:
        """Dossier de photos à ouvrir, pour des images plus parlantes."""
        if not self.out:
            return []
        from captures import landscape

        photos = parent / "Photos de famille"
        photos.mkdir()
        landscape(photos / "IMG_2042.jpg", (40, 110, 190), (170, 215, 245), (380, 260, 80, (255, 250, 220)),
                  [((90, 120, 150), 640, 180, 300, 1.0), ((40, 90, 70), 830, 110, 170, 0.3)], (40, 100, 140))
        landscape(photos / "IMG_2045.jpg", (255, 140, 90), (255, 214, 150), (1100, 520, 120, (255, 236, 180)),
                  [((120, 70, 90), 700, 120, 260, 0.5)], (90, 60, 110))
        return [str(photos)]


def main() -> None:
    mode, old = sys.argv[1], pathlib.Path(sys.argv[2])
    new = pathlib.Path(sys.argv[3]).resolve() if len(sys.argv) > 3 else None
    camera = Camera(os.environ.get("CAPTURES_MAJ"))
    base = pathlib.Path(tempfile.mkdtemp(prefix="essai_maj_"))
    folder = base / "Tri Fichiers"
    folder.mkdir()
    photos = camera.demo_photos(base)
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
        env["TRIFICHIERS_TEST_MAJ"] = "redemarrer"
    before = sha(exe)

    def journal() -> str:
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""

    try:
        if camera.out:
            subprocess.Popen(["explorer", str(folder)])
            camera.shot("1_avant", 5)
        subprocess.Popen([str(exe), *photos], env=env)
        if camera.out:
            camera.shot("2_chargement", 2.5)
        wait("fenêtre ouverte", windows, 90)
        if mode == "fermeture":
            staged = folder / "TriFichiers.new.json"
            wait("nouvelle version téléchargée et vérifiée", staged.exists, 240)
            expected = sha(folder / "TriFichiers.new.exe")
            print("  version téléchargée :", staged.read_text(encoding="utf-8"))
            camera.shot("3_mise_a_jour_prete", 3)
            camera.settings_tab()
            camera.shot("4_parametres_avant", 1)
            close_window()
            wait("programme fermé", lambda: not running(), 60)
            camera.shot("5_apres_fermeture", 3)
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
        if camera.out:  # on rouvre le programme, comme le ferait l'utilisateur
            subprocess.Popen([str(exe), *photos], env=env)
            wait("nouvelle version rouverte", windows, 90)
            camera.shot("6_nouvelle_version", 4)
            camera.settings_tab()
            camera.shot("7_parametres_apres", 1)
            close_window()
            wait("programme fermé", lambda: not running(), 60)
        code = subprocess.run([str(exe), "--self-test"], timeout=180).returncode
        assert code == 0, f"auto-test de la version installée : code {code}"
        print("  ok : la version installée réussit son auto-test")
    finally:
        print("--- journal du programme\n" + journal(), flush=True)
        subprocess.run(["taskkill", "/F", "/IM", "TriFichiers.exe"], capture_output=True)
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    main()
