"""Corrections de la 1.4.0 : GIF animés, clavier et onglets, certificats."""

import ssl
import time

import pytest
from PIL import Image

from trifichiers import connexion
from trifichiers.actions import ActionError
from trifichiers.imageedit import rotate_file
from trifichiers.previews import build_preview
from trifichiers.scanner import scan_folder
from trifichiers.widgets import HIDDEN_SCROLLBAR

COLORS = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]


def animated(path, durations=(40, 40, 40), size=(60, 40)):
    frames = [Image.new("RGB", size, c) for c in COLORS]
    options = {"lossless": True} if path.suffix == ".webp" else {}
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=list(durations), loop=0, **options)


def pump(app, condition, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.root.update()
        if condition():
            return True
        time.sleep(0.005)
    return False


@pytest.mark.parametrize("name", ["a.gif", "a.png", "a.webp"])
def test_animation_frames(tmp_path, name):
    animated(tmp_path / name, (40, 0, 300))
    preview = build_preview(scan_folder(str(tmp_path))[0])
    assert preview.animated and preview.animation.count == 3
    (tmp_path / name).unlink()  # le fichier n'est pas nécessaire (ni bloqué) pendant l'animation
    shown = [preview.animation.frame(i) for i in (0, 1, 2, 3)]
    for (image, _), color in zip(shown, COLORS + COLORS[:1]):
        assert image.size == preview.image.size
        assert all(abs(a - b) < 6 for a, b in zip(image.convert("RGB").getpixel((5, 5)), color))
    assert [ms for _, ms in shown] == [40, 100, 300, 40]


def test_still_images_and_pages_do_not_move(tmp_path):
    Image.new("RGB", (50, 50), "red").save(tmp_path / "fixe.gif")
    animated(tmp_path / "pages.tiff")
    for item in scan_folder(str(tmp_path)):
        preview = build_preview(item)
        assert preview.kind == "image" and not preview.animated and preview.animation is None


def test_rotation_never_destroys_an_animation(tmp_path):
    animated(tmp_path / "a.png")
    before = (tmp_path / "a.png").read_bytes()
    with pytest.raises(ActionError):
        rotate_file(str(tmp_path / "a.png"), 90)
    assert (tmp_path / "a.png").read_bytes() == before


def test_gif_plays_pauses_and_can_be_deleted(tmp_path, make_app):
    folder = tmp_path / "tri"
    folder.mkdir()
    animated(folder / "a.gif")
    Image.new("RGB", (50, 50), "red").save(folder / "b.jpg")
    app = make_app()
    app.settings.setup_done, app.wizard = True, None
    app.open_folder(str(folder))
    seen = set()

    def all_seen():
        if app._anim_image is not None:
            seen.add(app._anim_image.convert("RGB").getpixel((5, 5)))
        return len(seen) == 3

    assert pump(app, all_seen)
    app.toggle_play()
    frozen = app._anim_image
    assert not pump(app, lambda: app._anim_image is not frozen, 0.4)
    app.rotate_current()
    assert app._display_image().size == (40, 60)
    app.toggle_play()
    assert pump(app, lambda: app._anim_image is not frozen)
    app._last_action_time = 0
    app.do_delete()
    assert not (folder / "a.gif").exists()
    assert pump(app, lambda: app.current_item is not None and app.current_item.name == "b.jpg")
    assert app._anim_image is None


def test_arrows_sort_after_clicking_a_tab(tmp_path, make_app):
    folder = tmp_path / "tri"
    folder.mkdir()
    for name in ("a.jpg", "b.jpg"):
        Image.new("RGB", (50, 50), "red").save(folder / name)
    app = make_app()
    app.settings.setup_done = True
    if app.wizard is not None:
        app.wizard.finish()
    app.open_folder(str(folder))
    app.root.geometry("900x700+0+0")
    app.root.focus_force()
    assert pump(app, lambda: app.current_preview is not None)
    for _ in range(2):  # le 2e clic, sur l'onglet déjà ouvert, donnait le clavier à la barre d'onglets
        app.notebook.event_generate("<ButtonPress-1>", x=30, y=15)
        app.notebook.event_generate("<ButtonRelease-1>", x=30, y=15)
        pump(app, lambda: False, 0.1)
    assert app.root.focus_get() is not app.notebook
    app.notebook.focus_force()
    pump(app, lambda: False, 0.1)
    assert app.root.focus_get() is app.root
    app.root.event_generate("<Right>")
    app.root.update()
    assert app.notebook.index("current") == 0
    assert app.session.stats.kept == 1


def test_texts_keep_their_colors(make_app):
    app = make_app()
    for theme in ("light", "dark"):
        app.var_theme.set(theme)
        app.on_theme_changed()
        pump(app, lambda: False, 0.2)
        assert str(app.tab_settings.footer.cget("foreground")) == ""  # couleur du style : gris


def test_settings_rows(make_app):
    app = make_app()
    tab = app.tab_settings
    for key, _ in tab.PAGES:
        tab.select(key)
        app.root.update()
        assert [k for k, page in tab.pages.items() if page.winfo_manager()] == [key]
    app.move_category("video", -1)
    assert app.settings.category_order[0] == "video"
    before = app.settings.include_hidden
    row = next(w for w in walk(tab.pages["files"]) if getattr(w, "labels", None)
               and w.labels[0].cget("text") == "Inclure les fichiers cachés")
    row.labels[0].event_generate("<Button-1>")  # cliquer sur le texte suffit
    assert app.settings.include_hidden is not before


def test_scrollbar_only_when_needed(make_app):
    app = make_app()
    for size in ("900x600", "1024x697", "1280x820"):
        app.root.geometry(size)
        for index, tab in ((1, app.tab_settings), (2, app.tab_news)):
            app.notebook.select(index)
            for key in list(tab.items):
                tab.select(key)
                pump(app, lambda: False, 0.15)
                scroll = tab.scroll
                needed = scroll.inner.winfo_reqheight() > scroll.canvas.winfo_height()
                assert (str(scroll.scrollbar.cget("style")) != HIDDEN_SCROLLBAR) is needed, (size, key)


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def test_certificates_come_with_the_program(monkeypatch):
    connexion.ssl_context.cache_clear()
    monkeypatch.setenv("SSL_CERT_FILE", "/inexistant")
    monkeypatch.setenv("SSL_CERT_DIR", "/inexistant")
    try:
        context = connexion.ssl_context()
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        assert context.cert_store_stats()["x509_ca"] > 20
    finally:
        connexion.ssl_context.cache_clear()
