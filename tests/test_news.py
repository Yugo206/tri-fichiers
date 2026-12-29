"""Onglet « Quoi de neuf ? »."""

import json
import sys
import time

import pytest

from trifichiers import __version__, news
from trifichiers import settings as settings_mod


@pytest.fixture
def online(tmp_path, monkeypatch):
    def publish(releases):
        path = tmp_path / "releases.json"
        path.write_text(json.dumps(releases), encoding="utf-8")
        monkeypatch.setattr(news, "NOTES_URL", path.as_uri())

    publish([])
    return publish


def wait_loaded(app):
    end = time.time() + 5
    while app.tab_news._state == "loading" and time.time() < end:
        app.root.update()
        time.sleep(0.02)


def shown(app):
    """Tout le texte de la page affichée."""
    texts, todo = [], [app.tab_news.inner]
    while todo:
        widget = todo.pop(0)
        todo[:0] = widget.winfo_children()
        if widget.winfo_class() == "TLabel":
            texts.append(str(widget.cget("text")))
    return "\n".join(texts)


def current_tab(app):
    return app.notebook.index("current")


def test_every_published_version_has_a_note():
    assert news.bundled_notes()[0].version == __version__
    assert all(n.text for n in news.bundled_notes())


def test_github_page_adds_nothing_to_the_tab():
    sys.path.insert(0, "tools")
    from note_de_version import note

    page = note(__version__)
    assert "AppImage" in page and "TriFichiers-Installation.exe" in page
    assert news.clean(page) == news.bundled_notes()[0].text


def test_github_notes_first_then_bundled(online):
    online([
        {"tag_name": "v9.0.0", "body": f"- Neuf\n\n{news.PAGE_ONLY}\n## Télécharger", "published_at": "2027-01-01T10:00:00Z"},
        {"tag_name": "v1.3.0", "body": "**Full Changelog**: https://github.com/x", "published_at": "2026-12-28T10:00:00Z"},
        {"tag_name": "v9.9.0", "body": "- Brouillon", "draft": True},
    ])
    notes = news.merge(news.fetch_notes(), [news.Note("1.3.0", "- Guidée"), news.Note("1.10.0", "- Dix")])
    assert [(n.version, n.text, n.date) for n in notes] == [
        ("9.0.0", "- Neuf", "1er janvier 2027"), ("1.10.0", "- Dix", ""), ("1.3.0", "- Guidée", "28 décembre 2026")]


def test_shown_once_after_an_update(make_app, online):
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version="1.3.0"))
    app = make_app()
    assert current_tab(app) == 2 and f"Version {__version__}" in shown(app)
    app.on_close()
    assert current_tab(make_app()) == 0


def test_older_settings_count_as_an_update(make_app, online, tmp_path):
    (tmp_path / settings_mod.SETTINGS_FILENAME).write_text('{"theme": "light"}', encoding="utf-8")
    assert current_tab(make_app()) == 2


def test_not_shown_on_first_use(make_app, online):
    app = make_app()
    assert app.wizard is not None and current_tab(app) == 0
    app.wizard.finish()
    app.on_close()
    assert current_tab(make_app()) == 0


def test_opening_a_folder_shows_only_a_banner(make_app, online, tmp_path):
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version="1.3.0"))
    app = make_app(initial_folder=str(tmp_path))
    assert current_tab(app) == 0 and "news" in app._banners


def test_next_version_is_announced_before_installing(make_app, online):
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version=__version__))
    app = make_app()
    online([{"tag_name": "v9.0.0", "body": "- Une **grande** nouveauté [ici](https://x)"}])
    app._update_ready("9.0.0")
    app.show_news()
    app.root.update()
    wait_loaded(app)
    assert "Version 9.0.0" in shown(app) and "Prête" in shown(app)
    assert "Une grande nouveauté ici" in shown(app)


def test_without_internet(make_app, monkeypatch):
    monkeypatch.setattr(news, "NOTES_URL", "file:///introuvable.json")
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version="1.3.0"))
    app = make_app()
    wait_loaded(app)
    assert f"Version {__version__}" in shown(app)
    assert "injoignable" in app.tab_news.source.cget("text")
    assert app.tab_news._state == ""  # on réessaiera


def test_note_layout():
    text = "Bonjour\n### Nouveau\n- **GIF** : ils `bougent` [ici](https://x).\n- Reprise du **tri**\n### Vide\n"
    assert news.parse(text) == [("", [("Bonjour", "")]),
                                ("Nouveau", [("GIF", "Ils bougent ici."), ("Reprise du tri", "")])]


def test_choosing_another_version(make_app, online):
    app = make_app()
    app.tab_news.select("1.1.0")
    assert "Version 1.1.0" in shown(app) and f"Version {__version__}" not in shown(app)
    app.tab_news.render()  # les notes de GitHub arrivent : la version choisie reste affichée
    assert "Version 1.1.0" in shown(app)
