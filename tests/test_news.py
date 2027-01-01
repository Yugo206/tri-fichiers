"""Onglet « Quoi de neuf ? »."""

import json
import sys
import threading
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
    prepare(tmp_path, monkeypatch, [])
    return publish


def prepare(tmp_path, monkeypatch, pulls):
    path = tmp_path / "pulls.json"
    path.write_text(json.dumps(pulls), encoding="utf-8")
    monkeypatch.setattr(news, "PULLS_URL", path.as_uri())


def pull(number, title, body="", state="open", repo=news.REPO_ID, base="main", **more):
    return {"number": number, "title": title, "body": body, "state": state, "draft": False, "merged_at": None,
            "html_url": f"https://github.com/Yugo206/tri-fichiers/pull/{number}",
            "head": {"repo": repo and {"id": repo}}, "base": {"ref": base, "repo": {"default_branch": "main"}}, **more}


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


def test_shown_after_an_update_even_with_a_folder(make_app, online, tmp_path):
    """« Mettre à jour maintenant » rouvre le dossier en cours : il attend qu'on ait lu les nouveautés."""
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version="1.3.0"))
    app = make_app(initial_folder=str(tmp_path))
    end = time.time() + 0.4
    while time.time() < end:
        app.root.update()
    assert current_tab(app) == 2 and app.session is None
    app.tab_news.on_close()  # « Aller au tri »
    end = time.time() + 5
    while app.session is None and time.time() < end:
        app.root.update()
    assert current_tab(app) == 0 and app.session is not None


def test_next_version_is_announced_before_installing(make_app, online):
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version=__version__))
    app = make_app()
    online([{"tag_name": "v9.0.0", "body": "- Une **grande** nouveauté [ici](https://x)"}])
    app._update_ready("9.0.0")
    app.show_news()
    app.root.update()
    wait_loaded(app)
    assert app.update_bar.winfo_manager() == "pack"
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


def test_versions_in_preparation(tmp_path, monkeypatch, online):
    body = ("Intro technique\r\n\r\n## Ce qui change\r\n\r\n### Nouveau\r\n- **Tri rapide** : plus vite\r\n"
            "<!-- caché -->- [x] case\r\n| a | b |\r\n\r\n## Essais\r\n- secret")
    prepare(tmp_path, monkeypatch, [
        pull(9, "Version 2.0.0 : tri rapide", body),
        pull(8, "Brouillon 3.0.0", draft=True),
        pull(7, "Version 9.9.9 d'un inconnu", repo=123),
        pull(6, "Copie effacée", repo=None),
        pull(5, "Vers une autre branche", base="essai"),
        pull(4, "Abandonnée 1.5.0", state="closed"),
        pull(3, "Traduction en anglais"),
        pull(2, "Petite correction de la 1.3.0"),
        pull(1, "Version 1.3.0 : guidée", state="closed", merged_at="2026-12-28T22:00:00Z"),
    ])
    notes = news.add_pulls([news.Note("1.3.0", "- a", "28 décembre 2026", "https://github.com/release"),
                            news.Note("1.2.0", "- b", "9 décembre 2026", "https://github.com/ancienne")],
                           news.fetch_pulls())
    assert [(n.key, n.version, n.pull, n.preparing) for n in notes] == [
        ("pr-9", "2.0.0", 9, True), ("pr-3", "", 3, True), ("pr-2", "", 2, True),
        ("1.3.0", "1.3.0", 1, False), ("1.2.0", "1.2.0", 0, False)]
    assert news.parse(notes[0].text) == [("Nouveau", [("Tri rapide", "Plus vite")])]
    assert notes[3].link.endswith("/pull/1") and notes[4].link.endswith("/ancienne")


def test_preparation_is_clearly_marked(make_app, tmp_path, monkeypatch, online):
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version=__version__))
    prepare(tmp_path, monkeypatch, [pull(9, "Version 99.0.0 : suite"), pull(2, f"Version {__version__} : en cours")])
    app = make_app()
    opened = []
    monkeypatch.setattr(app.tab_news, "open_url", opened.append)
    app.show_news()
    app.root.update()
    wait_loaded(app)
    assert app.tab_news.current == __version__ and "pas encore publiée" in shown(app)
    app.tab_news.select("pr-9")
    assert "Version 99.0.0" in shown(app) and "pas encore disponible" in shown(app)
    app.root.update()
    link = next(w for w in everything(app.tab_news.inner) if str(w.cget("style")) == "Link.TLabel")
    link.event_generate("<Button-1>")
    assert opened == ["https://github.com/Yugo206/tri-fichiers/pull/9"] and "n° 9" in link.cget("text")


def everything(widget):
    for child in widget.winfo_children():
        yield child
        yield from everything(child)


class FakeUpdater:
    asset = "TriFichiers.exe"
    can_update = True
    fail = False

    def __init__(self):
        self.downloaded, self.gate = [], threading.Event()

    def cleanup(self):
        pass

    def staged_version(self):
        return None

    def download(self, info):
        self.gate.wait(5)
        if self.fail:
            raise OSError("coupé")
        self.downloaded.append(info.version)


@pytest.fixture
def updating(make_app, monkeypatch, online):
    """Programme ouvert alors que la version 9.0.0 vient de sortir."""
    from trifichiers import app as app_mod

    def start(auto):
        monkeypatch.setattr(app_mod, "fetch_latest", lambda **kw: app_mod.UpdateInfo("9.0.0", "", 1, None))
        settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version=__version__, auto_update=auto))
        online([{"tag_name": "v9.0.0", "body": "- Neuf", "published_at": "2027-01-01T10:00:00Z"}])
        app = make_app()
        app.updater = FakeUpdater()
        app.restarted = []
        monkeypatch.setattr(app, "restart_for_update", lambda: app.restarted.append(1))
        app._start_update_check()
        return app

    return start


def until(app, condition):
    end = time.time() + 5
    while not condition() and time.time() < end:
        app.root.update()
        time.sleep(0.01)
    return condition()


def bar(app):
    return app.update_bar.label.cget("text") if app.update_bar.winfo_manager() else ""


def test_update_bar_before_the_download_ends(updating):
    app = updating(auto=True)
    assert until(app, lambda: "9.0.0 est disponible" in bar(app))
    app.update_now()
    assert "Téléchargement" in bar(app) and not app.restarted
    app.updater.gate.set()
    assert until(app, lambda: app.restarted) and app.updater.downloaded == ["9.0.0"]


def test_update_bar_then_install_on_close(updating):
    app = updating(auto=True)
    app.updater.gate.set()
    assert until(app, lambda: "prête" in bar(app)) and not app.restarted
    app.show_update_news()
    app.root.update()
    wait_loaded(app)
    assert current_tab(app) == 2 and "Version 9.0.0" in shown(app)
    app.update_now()
    assert app.restarted


def test_without_automatic_updates_nothing_is_downloaded(updating):
    app = updating(auto=False)
    app.updater.gate.set()
    assert until(app, lambda: "disponible" in bar(app))
    assert app._update_state == "available" and not app.updater.downloaded
    app.update_now()
    assert until(app, lambda: app.restarted)


def test_failed_download_can_be_retried(updating):
    app = updating(auto=True)
    app.updater.fail = True
    assert until(app, lambda: "disponible" in bar(app))
    app.update_now()
    app.updater.gate.set()
    assert until(app, lambda: "pas abouti" in bar(app))
    app.updater.fail = False
    app.update_now()
    assert until(app, lambda: app.restarted)


def test_closed_update_bar_stays_closed(updating):
    app = updating(auto=True)
    assert until(app, lambda: bar(app))
    app._dismiss_update_bar()
    app.updater.gate.set()
    assert until(app, lambda: app._update_state == "ready") and not bar(app)
