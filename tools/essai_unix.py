"""Essai réel de l'app macOS ou de l'AppImage Linux, avant de publier (utilisé par la CI).

    python tools/essai_unix.py <AppImage ou .app> <mise à jour : AppImage ou .zip>

Le programme est vraiment lancé, télécharge la « version 999 », s'échange avec elle à la
fermeture puis avec « Redémarrer maintenant », et chaque version passe son auto-test.
"""

import hashlib
import json
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

MAC = sys.platform == "darwin"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))


def check(what, ok) -> None:
    if not ok:
        raise SystemExit(f"ÉCHEC : {what}")
    print(f"  ok : {what}", flush=True)


def wait(what, condition, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return check(what, True)
        time.sleep(0.25)
    check(f"{what} (délai de {timeout} s dépassé)", False)


def place(source: pathlib.Path, target: pathlib.Path) -> None:
    if MAC:
        shutil.rmtree(target, ignore_errors=True)
        subprocess.run(["ditto", str(source), str(target)], check=True)
    else:  # par renommage : l'image précédente peut mettre un instant à se démonter
        fresh = target.with_name("copie")
        shutil.copy2(source, fresh)
        os.replace(fresh, target)


def is_new(program: pathlib.Path, update: pathlib.Path) -> bool:
    if MAC:
        if not program.exists():
            return False
        with open(program / "Contents" / "Info.plist", "rb") as fh:
            return plistlib.load(fh)["CFBundleShortVersionString"] == "999.0.0"
    return program.read_bytes() == update.read_bytes()


NEWS_OPENED = "nouvelle version : "  # écrit dans le journal quand l'onglet s'ouvre (app.py)


def use_program(data: pathlib.Path) -> None:
    """Comme quelqu'un qui utilise déjà cette version : configuration de départ terminée."""
    import trifichiers

    path = data / "TriFichiers_parametres.json"
    settings = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    path.write_text(json.dumps({**settings, "setup_done": True, "last_version": trifichiers.__version__}),
                    encoding="utf-8")


def main() -> None:
    source, update = (pathlib.Path(p).resolve() for p in sys.argv[1:3])
    work = pathlib.Path(tempfile.mkdtemp(prefix="essai_maj_"))
    folder = work / "Dossier avec espaces"
    folder.mkdir()
    program = folder / source.name
    command = [str(program / "Contents/MacOS/TriFichiers" if MAC else program)]
    env = {**os.environ, "HOME": str(work / "home"), "XDG_CONFIG_HOME": str(work / "home/.config")}
    if MAC:
        env.pop("HOME")  # « open » ne transmet pas l'environnement : on garde le vrai dossier de l'utilisateur
        data = pathlib.Path.home() / "Library/Application Support/TriFichiers"
        check("aucun Tri Fichiers déjà utilisé sur cette machine", not data.exists())
    else:
        (work / "home").mkdir()
        data = work / "home/.config/TriFichiers"
    log = data / "TriFichiers_journal.log"
    meta = work / "publication.json"
    meta.write_text(json.dumps({"tag_name": "v999.0.0", "assets": [
        {"name": update.name, "size": update.stat().st_size, "browser_download_url": update.as_uri(),
         "digest": "sha256:" + hashlib.sha256(update.read_bytes()).hexdigest()}]}), encoding="utf-8")
    env["TRIFICHIERS_UPDATE_URL"] = meta.as_uri()

    def journal() -> str:
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""

    try:
        print("== Auto-test et démarrage")
        place(source, program)
        # comme sur l'ordinateur de quelqu'un : aucun certificat là où OpenSSL les cherche
        bare = {**env, "SSL_CERT_FILE": "/inexistant", "SSL_CERT_DIR": "/inexistant"}
        check("connexion sécurisée à GitHub", subprocess.run([*command, "--test-connexion"], env=bare,
                                                             timeout=120).returncode == 0)
        check("auto-test réussi", subprocess.run([*command, "--self-test"], env=env, timeout=120).returncode == 0)
        check("rien d'écrit à côté du programme", [p.name for p in folder.iterdir()] == [program.name])

        print("== Mise à jour à la fermeture")
        start = time.perf_counter()
        process = subprocess.Popen(command, env={**env, "TRIFICHIERS_TEST_MAJ": "fermer"})
        count = journal().count("démarrage de")
        wait("programme démarré", lambda: journal().count("démarrage de") > count)
        print(f"  DÉMARRAGE : {time.perf_counter() - start:.1f} s", flush=True)
        check("fermé normalement", process.wait(timeout=180) == 0)
        check("nouvelle version en place", is_new(program, update))
        check("installation notée dans le journal", "mise à jour installée" in journal())
        check("auto-test de la nouvelle version", subprocess.run([*command, "--self-test"], env=env,
                                                                 timeout=120).returncode == 0)

        print("== Mise à jour avec « Redémarrer maintenant »")
        place(source, program)
        use_program(data)
        photos = work / "Dossier à trier"
        photos.mkdir()
        (photos / "liste.txt").write_text("pain, lait", encoding="utf-8")
        size = len(journal())
        process = subprocess.Popen([*command, str(photos)], env={**env, "TRIFICHIERS_TEST_MAJ": "redemarrer"})
        process.wait(timeout=180)
        wait("redémarré tout seul", lambda: journal()[size:].count("démarrage de") >= 2)
        check("nouvelle version en place", is_new(program, update))
        wait("« Quoi de neuf ? » ouvert par la nouvelle version", lambda: NEWS_OPENED in journal()[size:])
        time.sleep(6)
        out = subprocess.run(["pgrep", "-f", "TriFichiers"], capture_output=True, text=True).stdout.split()
        check("la nouvelle version reste ouverte, sans erreur", out and "ERROR" not in journal()[size:])
    finally:
        print("--- journal du programme\n" + journal()[-5000:], flush=True)
        subprocess.run(["pkill", "-x", "TriFichiers"])
        time.sleep(1)
        shutil.rmtree(work, ignore_errors=True)
        if MAC and os.environ.get("CI"):
            shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    main()
