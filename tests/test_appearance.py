"""Thème « Comme l'ordinateur »."""

import sys
import time

import pytest

from trifichiers import appearance
from trifichiers import settings as settings_mod


@pytest.fixture
def linux(monkeypatch):
    """Réponses des commandes d'un bureau Linux."""
    answers = {}
    monkeypatch.setattr(appearance, "_output", lambda *command: next(
        (text for key, text in answers.items() if key in command), None))
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/x")
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    return answers


@pytest.mark.parametrize("answers, expected", [
    ({"gdbus": "(<<uint32 1>>,)", "gtk-theme": "'Yaru'"}, "dark"),
    ({"gdbus": "(<<uint32 2>>,)", "gtk-theme": "'Yaru-dark'"}, "light"),
    ({"gdbus": "(<<uint32 0>>,)"}, "light"),
    ({"gdbus": "(<<uint32 0>>,)", "color-scheme": "'default'", "gtk-theme": "'Mint-Y-Dark'"}, "dark"),
    ({"color-scheme": "'prefer-dark'"}, "dark"),
    ({"color-scheme": "'prefer-light'", "gtk-theme": "'Adwaita-dark'"}, "light"),
    ({"color-scheme": "'default'", "gtk-theme": "'Yaru'"}, "light"),
    ({}, None),
])
def test_linux_desktops(linux, answers, expected):
    linux.update(answers)
    assert appearance._linux() == expected


def test_xfce(linux, monkeypatch):
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "XFCE")
    linux.update({"xfconf-query": "Greybird-dark", "gtk-theme": "'Yaru'"})
    assert appearance._linux() == "dark"


def test_this_computer_answers():
    if sys.platform.startswith("linux"):
        pytest.skip("dépend du bureau installé")
    assert appearance.system_theme() in ("dark", "light")


def test_follows_the_computer_while_open(make_app, monkeypatch):
    computer = ["light"]
    monkeypatch.setattr(appearance, "system_theme", lambda: computer[0])
    monkeypatch.setattr(appearance, "CHECK_MS", 40)
    settings_mod.save_settings(settings_mod.Settings(setup_done=True, last_version="9.9.9", theme="system"))
    app = make_app()
    refreshed = []
    monkeypatch.setattr(app, "refresh", lambda: refreshed.append(1))

    def wait(theme):
        end = time.time() + 3
        while app.theme != theme and time.time() < end:
            app.root.update()
            time.sleep(0.01)
        return app.theme == theme

    assert app.theme == "light"
    computer[0] = "dark"
    assert wait("dark") and app.palette["bg"] == app.canvas.cget("bg")
    assert not refreshed  # la vidéo en cours continue
    computer[0] = None  # réponse impossible : on garde le thème affiché
    assert not wait("light")
    app.var_theme.set("dark")  # choix fixe : on ne suit plus
    app.on_theme_changed()
    computer[0] = "light"
    app.root.after(300, lambda: computer.append("fin"))
    while "fin" not in computer:
        app.root.update()
    assert app.theme == "dark" and app.settings.theme == "dark"
