"""Ouvre et ferme le programme en boucle, à des moments variés (utilisé par la CI).

    python tools/essai_fermeture.py [nombre d'essais]

Il doit toujours se terminer : un programme sans fenêtre mais encore lancé bloquerait sa réouverture
et ses mises à jour. En cas de blocage, l'état de chaque thread est affiché.
"""

import faulthandler
import os
import pathlib
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
LIMIT = 25  # secondes


def child(index: int, folder: str) -> None:
    faulthandler.dump_traceback_later(LIMIT, exit=True)
    from trifichiers import app as app_mod
    from trifichiers import settings

    settings.save_settings(settings.Settings(setup_done=True, last_version=app_mod.__version__))

    class App(app_mod.TriFichiersApp):
        def __init__(self, root, initial_folder):
            super().__init__(root, initial_folder, check_updates=False)
            if index % 2:
                root.after(500, self.show_news)
                root.after(700, lambda: (self.var_theme.set("light"), self.on_theme_changed()))
            root.after(400 + 170 * (index % 12), self.finish)

        def finish(self):
            print("lecture en cours :", self.media.is_open, flush=True)
            self.on_close()
            print("fenêtre détruite", flush=True)

    app_mod.TriFichiersApp = App
    app_mod.run(folder)
    print("boucle terminée", flush=True)


def make_files(folder: pathlib.Path) -> None:
    from ffpyplayer.pic import Image as FImage
    from ffpyplayer.writer import MediaWriter

    size = (640, 360)
    writer = MediaWriter(str(folder / "film.mp4"), [{
        "pix_fmt_in": "rgb24", "width_in": size[0], "height_in": size[1], "codec": "mpeg4",
        "frame_rate": (25, 1), "pix_fmt_out": "yuv420p"}])
    for i in range(150):
        writer.write_frame(img=FImage(plane_buffers=[bytes([i, 80, 160]) * (size[0] * size[1])], pix_fmt="rgb24",
                                      size=size), pts=i / 25, stream=0)
    writer.close()


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = pathlib.Path(tmp)
        video, music = work / "video", work / "musique"
        video.mkdir()
        music.mkdir()
        make_files(video)
        os.environ.setdefault("SDL_AUDIODRIVER", "directsound" if sys.platform == "win32" else "dummy")
        sys.argv[1:] = []
        from captures import make_music

        make_music(music / "air.wav")

        def attempt(i: int) -> bool:
            home = work / f"reglages{i}"
            home.mkdir()
            env = {**os.environ, "HOME": str(home), "APPDATA": str(home), "XDG_CONFIG_HOME": str(home),
                   "PYTHONUTF8": "1"}
            start = time.perf_counter()
            try:
                run = subprocess.run([sys.executable, __file__, "--enfant", str(i), str(music if i % 3 == 2 else video)],
                                     env=env, capture_output=True, text=True, encoding="utf-8", timeout=LIMIT + 20)
                code, output = run.returncode, run.stdout + run.stderr
            except subprocess.TimeoutExpired as exc:
                code, output = "bloqué", f"{exc.stdout}\n{exc.stderr}"
            ok = code == 0
            print(f"  {'ok' if ok else 'ÉCHEC'} : essai {i}, {time.perf_counter() - start:.1f} s, code {code}", flush=True)
            if not ok:
                print(output, flush=True)
            return ok

        with ThreadPoolExecutor(3) as pool:
            results = list(pool.map(attempt, range(count)))
    failures = results.count(False)
    print(f"FERMETURES : {count - failures} réussies sur {count}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--enfant"]:
        child(int(sys.argv[2]), sys.argv[3])
    else:
        main()
