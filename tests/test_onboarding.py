"""Configuration à la première ouverture."""

import json

from trifichiers import settings as settings_mod


def saved(tmp_path):
    return json.loads((tmp_path / settings_mod.SETTINGS_FILENAME).read_text(encoding="utf-8"))


def test_old_settings_file_skips_the_wizard(tmp_path, make_app):
    """Un PC déjà équipé qui se met à jour garde ses réglages et ne voit pas cet écran."""
    (tmp_path / settings_mod.SETTINGS_FILENAME).write_text('{"settings_version": 2, "theme": "light"}', encoding="utf-8")
    app = make_app()
    assert app.wizard is None and app.settings.theme == "light"


def test_first_run_choices_are_saved_and_not_asked_again(tmp_path, make_app, monkeypatch):
    kept, favorite = tmp_path / "Gardés", tmp_path / "Vacances"
    app = make_app()
    wizard = app.wizard
    assert wizard is not None
    app.var_theme.set("light")
    wizard._theme_changed()
    wizard.next()
    monkeypatch.setattr("trifichiers.app.filedialog.askdirectory", lambda **kw: str(kept))
    app.var_keep_action.set("move")
    wizard._keep_changed()
    wizard.next()
    monkeypatch.setattr("trifichiers.app.filedialog.askdirectory", lambda **kw: str(favorite))
    wizard._add_favorite()
    wizard.next()
    app.var_autoplay.set(False)
    app.on_settings_changed()
    wizard.next()
    assert app.wizard is None
    data = saved(tmp_path)
    assert (data["setup_done"], data["theme"], data["keep_action"], data["autoplay"]) == (True, "light", "move", False)
    assert data["keep_folder"] == str(kept) and data["favorite_folders"] == [str(favorite)]
    app.on_close()
    assert make_app().wizard is None


def test_cancelled_folder_choice_keeps_files_in_place(make_app, monkeypatch):
    app = make_app()
    app.wizard.next()
    monkeypatch.setattr("trifichiers.app.filedialog.askdirectory", lambda **kw: "")
    app.var_keep_action.set("move")
    app.wizard._keep_changed()
    assert app.settings.keep_action == "stay"


def test_skip_and_close(tmp_path, make_app):
    app = make_app()
    app.on_close()  # fermé sans répondre : l'écran revient la fois suivante
    assert saved(tmp_path)["setup_done"] is False
    app = make_app()
    app.wizard.finish()  # « Passer »
    assert app.settings.setup_done and app.settings.theme == "dark"


def test_shortcuts_are_off_and_dropped_folder_opens_after(tmp_path, make_app):
    folder = tmp_path / "Photos"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")
    app = make_app(initial_folder=str(folder))
    app.root.focus_force()
    app.root.event_generate("<Left>")
    app.root.update()
    assert app.session is None and (folder / "a.txt").exists()
    app.wizard.finish()
    app._scan_future.result(5)
    for _ in range(50):
        app.root.update()
        app.root.after(10)
        if app.session:
            break
    assert app.session.current.name == "a.txt"
