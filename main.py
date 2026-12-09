"""Point d'entrée de Tri Fichiers.

Usage :
    TriFichiers.exe                 -> ouvre l'application
    TriFichiers.exe "C:\\Photos"     -> ouvre directement ce dossier
                                       (on peut aussi glisser un dossier sur l'icône du .exe)
    TriFichiers.exe --self-test     -> vérifie que tout est bien embarqué (utilisé par la CI)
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
    import mutagen  # noqa: F401
    import sv_ttk

    root = tk.Tk()
    root.withdraw()
    sv_ttk.set_theme("dark")
    from trifichiers.app import TriFichiersApp

    app = TriFichiersApp(root)
    root.update()
    app.on_close()
    return 0


def main() -> None:
    args = sys.argv[1:]
    if "--self-test" in args:
        try:
            code = self_test()
        except Exception:
            import traceback

            traceback.print_exc()
            code = 1
        sys.exit(code)
    folder = next((a for a in args if os.path.isdir(a)), None)
    from trifichiers.app import run

    run(folder)


if __name__ == "__main__":
    main()
