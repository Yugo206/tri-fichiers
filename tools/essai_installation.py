"""Essai réel de la version installée sous Windows (utilisé par la CI, avant de publier).

    python tools/essai_installation.py <portable.exe> <installateur.exe> <nouvelle version.zip>

Installe vraiment le programme, compare les temps de démarrage, le laisse se mettre à jour
(à la fermeture puis avec « Redémarrer »), le réinstalle et le désinstalle.
Avec CAPTURES_INSTALL=<dossier>, une dernière installation « à la souris » est photographiée.
À lancer sur une machine de test : le programme installé pour de bon y serait désinstallé.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import winreg

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from essai_mise_a_jour import Camera, close_window, running, sha, user32, wait, windows  # noqa: E402
from essai_unix import NEWS_OPENED, use_program  # noqa: E402
from trifichiers import __version__  # noqa: E402
from trifichiers.installation import UNINSTALL_KEY  # noqa: E402
from trifichiers.updater import ZIP_ASSET  # noqa: E402

APP = pathlib.Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Tri Fichiers"
EXE = APP / "TriFichiers.exe"
DATA = pathlib.Path(os.environ["APPDATA"]) / "TriFichiers"
LOG = DATA / "TriFichiers_journal.log"
SHORTCUTS = [
    pathlib.Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Tri Fichiers.lnk",
    pathlib.Path(os.environ["USERPROFILE"]) / "Desktop/Tri Fichiers.lnk",
]
SILENT = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]
CURRENT, NEXT = f"bin-{__version__}", "bin-999.0.0"


def check(what: str, ok) -> None:
    if not ok:
        raise SystemExit(f"ÉCHEC : {what}")
    print(f"  ok : {what}", flush=True)


def journal() -> str:
    return LOG.read_text(encoding="utf-8", errors="replace") if LOG.exists() else ""


def folders() -> list[str]:
    return sorted(p.name for p in APP.glob("bin-*"))


def registered_version(value: str | None = None) -> str:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        if value:
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, value)
        return winreg.QueryValueEx(key, "DisplayVersion")[0]


def close() -> None:
    close_window()
    wait("programme fermé", lambda: not running(), 60)


def startup_time(exe: pathlib.Path, env: dict) -> float:
    """Temps entre le lancement et l'apparition de la fenêtre."""
    start = time.perf_counter()
    subprocess.Popen([str(exe)], env=env)
    while not windows():
        if time.perf_counter() - start > 90:
            raise SystemExit("ÉCHEC : fenêtre jamais ouverte")
        time.sleep(0.02)
    elapsed = time.perf_counter() - start
    time.sleep(1)
    close()
    return elapsed


def install(setup: str) -> None:
    code = subprocess.run([setup, *SILENT, "/TASKS=bureau"], timeout=300).returncode
    check(f"installation terminée (code {code})", code == 0 and EXE.exists())
    check(f"un seul dossier de programme : {folders()}", folders() == [CURRENT])


def uninstall() -> None:
    subprocess.run([str(APP / "unins000.exe"), *SILENT], timeout=120)
    wait("dossier du programme supprimé", lambda: not APP.exists(), 60)
    check("raccourcis supprimés", not any(s.exists() for s in SHORTCUTS))


def photographed_install(setup: str, camera: Camera) -> None:
    """Installation comme la ferait une personne ; la touche Entrée valide le bouton principal."""

    def wizard():
        return user32.FindWindowW("TWizardForm", None)

    def enter():
        user32.SetForegroundWindow(wizard())
        time.sleep(0.5)
        user32.keybd_event(0x0D, 0, 0, 0)
        user32.keybd_event(0x0D, 0, 2, 0)

    subprocess.Popen([setup])
    wait("installateur ouvert", wizard, 60)
    camera.shot("1_installateur", 2)
    enter()
    wait("fichiers installés", lambda: (APP / "unins000.dat").exists() and SHORTCUTS[0].exists(), 180)
    camera.shot("2_installation_terminee", 4)
    enter()
    wait("programme ouvert par l'installateur", windows, 60)
    camera.shot("3_premier_lancement", 3)
    user32.SetForegroundWindow(windows()[0])
    camera.shot("3b_premier_lancement_devant", 2)
    close()
    subprocess.run(["powershell", "-c", "(New-Object -ComObject Shell.Application).MinimizeAll()"], timeout=60)
    camera.shot("4_icone_bureau", 2)
    subprocess.Popen(["explorer", "ms-settings:appsfeatures"])
    camera.shot("5_applications_windows", 8)
    subprocess.run(["taskkill", "/F", "/IM", "SystemSettings.exe"], capture_output=True)


def main() -> None:
    portable, setup, archive = (pathlib.Path(p).resolve() for p in sys.argv[1:4])
    setup = str(setup)
    work = pathlib.Path(tempfile.mkdtemp(prefix="essai_install_"))
    quiet = {**os.environ, "TRIFICHIERS_UPDATE_URL": (work / "rien.json").as_uri()}
    meta = work / "publication.json"
    meta.write_text(json.dumps({"tag_name": "v999.0.0", "assets": [
        {"name": ZIP_ASSET, "size": archive.stat().st_size, "digest": "sha256:" + sha(archive),
         "browser_download_url": archive.as_uri()}]}), encoding="utf-8")
    update = {**os.environ, "TRIFICHIERS_UPDATE_URL": meta.as_uri()}
    try:
        print("== Installation")
        install(setup)
        check("raccourcis du menu Démarrer et du Bureau", all(s.exists() for s in SHORTCUTS))
        check("version connue de Windows", registered_version() == __version__)
        check("connexion sécurisée à GitHub", subprocess.run([str(EXE), "--test-connexion"], timeout=120).returncode == 0)
        check("auto-test réussi", subprocess.run([str(EXE), "--self-test"], timeout=180).returncode == 0)

        print("== Temps de démarrage")
        shutil.copy2(portable, work / "TriFichiers.exe")
        registered_version("0.0")
        times = {name: [startup_time(exe, quiet) for _ in range(4)]
                 for name, exe in (("portable", work / "TriFichiers.exe"), ("installé", EXE))}
        for name, values in times.items():
            print(f"  DÉMARRAGE {name} : " + " / ".join(f"{v:.1f} s" for v in values), flush=True)
        check("version installée plus rapide à démarrer", min(times["installé"]) < min(times["portable"]))
        check("version corrigée dans la liste de Windows", registered_version() == __version__)
        check("réglages dans AppData, pas à côté du programme",
              (DATA / "TriFichiers_parametres.json").exists() and not list(APP.glob("*parametres*")))

        print("== Installateur lancé pendant que le programme est ouvert")
        subprocess.Popen([str(EXE)], env=quiet)
        wait("fenêtre ouverte", windows, 60)
        code = subprocess.run([setup, *SILENT], timeout=120).returncode
        check(f"installation refusée (code {code}), programme intact", code != 0 and windows() and EXE.exists())
        close()

        print("== Mise à jour à la fermeture")
        before = sha(EXE)
        subprocess.Popen([str(EXE)], env=update)
        wait("fenêtre ouverte", windows, 60)
        wait("nouvelle version prête à côté", (APP / "TriFichiers.new.json").exists, 240)
        check(f"les deux versions côte à côte : {folders()}", folders() == sorted([CURRENT, NEXT]))
        close()
        check("programme échangé", sha(EXE) != before and not (APP / "TriFichiers.new.exe").exists())
        subprocess.Popen([str(EXE)], env=update)
        wait("nouvelle version ouverte", windows, 60)
        check("elle utilise son propre dossier", NEXT in journal().rsplit("démarrage de", 1)[1])
        wait("ancienne version effacée", lambda: folders() == [NEXT] and not list(APP.glob("*.old.exe")), 60)
        close()
        check("auto-test réussi", subprocess.run([str(EXE), "--self-test"], timeout=180).returncode == 0)

        print("== Réinstallation, puis mise à jour avec « Redémarrer maintenant »")
        install(setup)
        use_program(DATA)
        photos = work / "Dossier à trier"
        photos.mkdir()
        (photos / "liste.txt").write_text("pain, lait", encoding="utf-8")
        size = len(journal())
        subprocess.Popen([str(EXE), str(photos)], env={**update, "TRIFICHIERS_TEST_MAJ": "redemarrer"})
        wait("redémarré tout seul sur la nouvelle version", lambda: NEXT in journal()[size:].rsplit(
            "démarrage de", 1)[-1], 240)
        wait("fenêtre ouverte", windows, 60)
        wait("« Quoi de neuf ? » ouvert par la nouvelle version", lambda: NEWS_OPENED in journal()[size:], 60)
        time.sleep(5)
        check("toujours ouverte, sans erreur", windows() and "ERROR" not in journal()[size:])
        close()

        print("== Désinstallation")
        uninstall()
        check("réglages conservés", DATA.exists())

        camera = Camera(os.environ.get("CAPTURES_INSTALL"))
        if camera.out:
            print("== Installation photographiée")
            try:
                photographed_install(setup, camera)
            except (SystemExit, Exception) as exc:
                print("  photos incomplètes :", exc)
                camera.shot("probleme")
    finally:
        print("--- journal du programme\n" + journal()[-6000:], flush=True)
        subprocess.run(["taskkill", "/F", "/IM", "TriFichiers.exe"], capture_output=True)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
