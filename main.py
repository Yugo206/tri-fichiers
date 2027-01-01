"""Point d'entrée de Tri Fichiers.

Usage :
    TriFichiers.exe                 -> ouvre l'application
    TriFichiers.exe "C:\\Photos"     -> ouvre directement ce dossier
                                       (on peut aussi glisser un dossier sur l'icône du .exe)
    TriFichiers.exe --self-test     -> vérifie que tout est bien embarqué (utilisé par la CI)
    TriFichiers.exe --test-connexion -> vérifie qu'une connexion sécurisée à GitHub s'établit (idem)
"""

import os
import sys


def self_test() -> int:
    import tempfile
    import tkinter as tk

    from PIL import Image

    from trifichiers.previews import build_preview
    from trifichiers.scanner import scan_folder

    with tempfile.TemporaryDirectory() as tmp:
        Image.new("RGB", (64, 48), "red").save(os.path.join(tmp, "a.jpg"))
        Image.new("RGB", (64, 48), "blue").save(os.path.join(tmp, "b.heic"))
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument.new()
        pdf.new_page(200, 300)
        pdf.save(os.path.join(tmp, "c.pdf"))
        pdf.close()
        with open(os.path.join(tmp, "d.txt"), "w", encoding="utf-8") as fh:
            fh.write("bonjour")
        items = scan_folder(tmp)
        assert [it.name for it in items] == ["a.jpg", "b.heic", "c.pdf", "d.txt"], items
        kinds = [build_preview(it).kind for it in items]
        assert kinds == ["image", "image", "image", "text"], kinds
        # lecture vidéo (FFmpeg embarqué)
        from ffpyplayer.pic import Image as FImage
        from ffpyplayer.writer import MediaWriter

        from trifichiers.media import MediaController, wait_first_frame

        video = os.path.join(tmp, "e.mp4")
        writer = MediaWriter(video, [{"pix_fmt_in": "rgb24", "width_in": 64, "height_in": 48, "codec": "mpeg4",
                                      "frame_rate": (10, 1), "pix_fmt_out": "yuv420p"}])
        for i in range(10):
            writer.write_frame(img=FImage(plane_buffers=[bytes([i * 20, 80, 160]) * (64 * 48)], pix_fmt="rgb24",
                                          size=(64, 48)), pts=i / 10, stream=0)
        writer.close()
        player = MediaController()
        player.open(video, video=True, autoplay=True, volume=0, muted=True)
        frame = wait_first_frame(player, 10)
        player.close()
        assert frame is not None and frame.size == (64, 48), frame
        # doublons et rotation
        from trifichiers.duplicates import find_duplicate_groups
        from trifichiers.imageedit import rotate_file

        Image.new("RGB", (64, 48), "red").save(os.path.join(tmp, "a copie.jpg"))
        groups = find_duplicate_groups(scan_folder(tmp))
        assert sorted(map(sorted, groups)) == [sorted([os.path.join(tmp, "a.jpg"), os.path.join(tmp, "a copie.jpg")])]
        rotate_file(os.path.join(tmp, "a copie.jpg"), 90)
        with Image.open(os.path.join(tmp, "a copie.jpg")) as im:
            assert im.size == (48, 64), im.size
    import mutagen  # noqa: F401
    import sv_ttk

    root = tk.Tk()
    root.withdraw()
    sv_ttk.set_theme("dark")
    from trifichiers.app import TriFichiersApp

    app = TriFichiersApp(root, check_updates=False)
    root.update()
    app.on_close()
    return 0


def close_splash() -> None:
    if "_PYI_SPLASH_IPC" not in os.environ:
        return  # pas d'écran de chargement (macOS, Linux)
    try:  # écran de chargement du .exe (PyInstaller --splash)
        import pyi_splash  # type: ignore

        pyi_splash.close()
    except Exception:
        pass


def main() -> None:
    args = sys.argv[1:]
    close_splash()
    if "--self-test" in args:
        try:
            code = self_test()
        except Exception:
            import traceback

            traceback.print_exc()
            code = 1
        sys.exit(code)
    if "--test-connexion" in args:
        from trifichiers.connexion import check
        from trifichiers.updater import LATEST_URL

        problem = check(LATEST_URL)
        if problem and sys.stderr:
            print(problem, file=sys.stderr)
        sys.exit(1 if problem else 0)
    folder = next((a for a in args if os.path.isdir(a)), None)
    from trifichiers.app import run

    run(folder)


if __name__ == "__main__":
    main()
