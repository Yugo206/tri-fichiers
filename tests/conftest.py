import gc
import os
import sys
import tkinter as tk

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trifichiers import settings as settings_mod  # noqa: E402


@pytest.fixture
def make_app(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_mod, "app_dir", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    from trifichiers.app import TriFichiersApp

    opened = []

    def factory(**kw):
        root = None
        for _ in range(3):  # sous Windows, Tk échoue parfois quand on ouvre plusieurs fenêtres de suite
            try:
                root = tk.Tk()
                break
            except tk.TclError as exc:
                error = exc
        if root is None:
            if sys.platform == "win32":
                raise error
            pytest.skip("pas d'écran")
        app = TriFichiersApp(root, check_updates=False, **kw)
        root.update()
        opened.append(app)
        return app

    yield factory
    for app in opened:
        try:
            app.on_close()
        except tk.TclError:
            pass  # déjà fermée par le test
    # Tk plante si une fenêtre fermée est effacée de la mémoire par un autre thread (aperçus du test suivant).
    app = None
    opened.clear()
    gc.collect()
