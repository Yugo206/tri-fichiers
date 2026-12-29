"""Change le vrai thème de la machine et vérifie que le programme ouvert le suit (utilisé par la CI).

    python tools/essai_theme.py

Modifie les réglages de la session : ne tourne que sur une machine de construction (variable CI).
"""

import os
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def set_system(theme: str) -> None:
    if sys.platform == "win32":
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, int(theme == "light"))
    elif sys.platform == "darwin":
        if theme == "dark":
            subprocess.run(["defaults", "write", "-g", "AppleInterfaceStyle", "Dark"], check=True)
        else:
            subprocess.run(["defaults", "delete", "-g", "AppleInterfaceStyle"], capture_output=True)
    else:
        subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme",
                        "prefer-dark" if theme == "dark" else "default"], check=True)


def main() -> None:
    if not os.environ.get("CI"):
        sys.exit("Réservé aux machines de construction : ce script change le thème de l'ordinateur.")
    if sys.platform.startswith("linux"):
        os.environ["GSETTINGS_BACKEND"] = "keyfile"  # pas de bureau complet sur ces machines
    import tkinter as tk

    from trifichiers import app as app_mod
    from trifichiers import appearance, settings

    folder = pathlib.Path(tempfile.mkdtemp())
    settings.app_dir = lambda: folder
    before = appearance.system_theme()
    print("thème de départ :", before)
    set_system("light")
    settings.save_settings(settings.Settings(setup_done=True, last_version=app_mod.__version__, theme="system"))
    root = tk.Tk()
    app = app_mod.TriFichiersApp(root, check_updates=False)
    try:
        assert app.theme == "light", f"à l'ouverture : {app.theme}"
        for theme in ("dark", "light", "dark"):
            set_system(theme)
            start = time.time()
            while app.theme != theme:
                assert time.time() - start < 15, f"{theme} : pas suivi après 15 s"
                root.update()
                time.sleep(0.02)
            assert root.tk.call("ttk::style", "theme", "use") == f"sun-valley-{theme}"
            print(f"{theme} : suivi en {time.time() - start:.1f} s")
    finally:
        app.on_close()
        set_system(before or "light")
    print("THÈME DE L'ORDINATEUR : suivi")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
