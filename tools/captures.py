"""Génère un dossier de démonstration et prend des captures d'écran de l'application.

Usage : python tools/captures.py <dossier_de_sortie>
(sur la CI Windows, les captures montrent le rendu réel sous Windows)
"""

from __future__ import annotations

import faulthandler
import math
import os
import pathlib
import shutil
import sys
import tempfile
import wave
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "captures").resolve()
if os.environ.get("CI") and sys.platform == "win32":
    WORK = pathlib.Path("C:/Mes fichiers")  # chemin plus parlant sur les images
    WORK.mkdir(exist_ok=True)
else:
    WORK = pathlib.Path(tempfile.mkdtemp(prefix="trifichiers_demo_"))
DEMO = WORK / "Photos de famille"
RANGEMENT = WORK / "Rangement"

os.environ["APPDATA"] = str(WORK / "appdata")
os.environ["XDG_DATA_HOME"] = str(WORK / "xdg")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy" if sys.platform != "win32" else "directsound")

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402


# ---------------------------------------------------------------------------
# Fichiers de démonstration
# ---------------------------------------------------------------------------

def landscape(path, sky_top, sky_bottom, sun, mountains, water=None, size=(1600, 1067), blur=1.2, turned=False):
    w, h = size
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(sky_top, sky_bottom)))
    sx, sy, sr, scol = sun
    glow = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((sx - sr * 2, sy - sr * 2, sx + sr * 2, sy + sr * 2), fill=scol + (90,))
    img.paste(glow.filter(ImageFilter.GaussianBlur(60)), (0, 0), glow.filter(ImageFilter.GaussianBlur(60)))
    d.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), fill=scol)
    for color, base, amp, freq, phase in mountains:
        pts = [(0, h)]
        for x in range(0, w + 20, 20):
            pts.append((x, base - amp * (0.6 * math.sin(x / freq + phase) + 0.4 * math.sin(x / (freq / 2.7) + phase * 2))))
        pts.append((w, h))
        d.polygon(pts, fill=color)
    if water:
        d.rectangle((0, int(h * 0.78), w, h), fill=water)
        for i in range(40):
            y = int(h * 0.8) + i * 6
            d.line([(sx - 120 + i * 2, y), (sx + 120 - i * 2, y)], fill=tuple(min(255, c + 40) for c in water), width=2)
    img = img.filter(ImageFilter.GaussianBlur(blur))
    if turned:  # photo enregistrée de travers (à corriger avec R)
        img = img.rotate(90, expand=True)
    exif = Image.Exif()
    exif[0x0110] = "iPhone 13"
    exif[0x010F] = "Apple"
    exif[0x8769] = {36867: "2024:07:14 19:42:10"}
    img.save(path, quality=88, exif=exif.tobytes())


def make_video(path):
    from ffpyplayer.pic import Image as FImage
    from ffpyplayer.writer import MediaWriter

    w, h, fps = 640, 360, 25
    writer = MediaWriter(str(path), [{"pix_fmt_in": "rgb24", "width_in": w, "height_in": h, "codec": "mpeg4",
                                      "frame_rate": (fps, 1), "pix_fmt_out": "yuv420p", "bit_rate": 2_000_000}])
    for i in range(fps * 6):
        img = Image.new("RGB", (w, h))
        d = ImageDraw.Draw(img)
        for y in range(h):
            t = y / h
            d.line([(0, y), (w, y)], fill=(int(40 + 180 * t), int(90 + 80 * t), int(170 - 40 * t)))
        x = 80 + i * 3
        d.ellipse((x - 40, 120 - 40, x + 40, 120 + 40), fill=(255, 214, 120))
        d.polygon([(0, h), (0, 260), (160, 190), (330, 250), (480, 180), (640, 240), (640, h)], fill=(36, 72, 60))
        d.rectangle((0, 300, w, h), fill=(30, 80, 120))
        writer.write_frame(img=FImage(plane_buffers=[img.tobytes()], pix_fmt="rgb24", size=(w, h)),
                           pts=i / fps, stream=0)
    writer.close()


def make_music(path, seconds=24):
    rate = 22050
    notes = [262, 330, 392, 523, 392, 330]
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        frames = bytearray()
        for n in range(rate * seconds):
            f = notes[(n // (rate // 2)) % len(notes)]
            v = int(6000 * math.sin(2 * math.pi * f * n / rate) * (1 - (n % (rate // 2)) / (rate // 2)))
            frames += v.to_bytes(2, "little", signed=True)
        wav.writeframes(bytes(frames))


def make_invoice_pdf(path):
    page = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(page)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 34)
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 60)
    except OSError:
        try:
            font, big = ImageFont.truetype("arial.ttf", 34), ImageFont.truetype("arialbd.ttf", 60)
        except OSError:
            font = big = ImageFont.load_default()
    d.text((100, 120), "FACTURE n° 2024-0187", fill="black", font=big)
    d.text((100, 230), "Électricité — période juin / juillet 2024", fill=(70, 70, 70), font=font)
    y = 380
    for label, amount in [("Abonnement", "24,90 €"), ("Consommation 412 kWh", "98,30 €"),
                          ("Taxes et contributions", "21,15 €")]:
        d.text((100, y), label, fill="black", font=font)
        d.text((900, y), amount, fill="black", font=font)
        y += 70
    d.line([(100, y + 10), (1140, y + 10)], fill=(150, 150, 150), width=3)
    d.text((100, y + 40), "Total à payer", fill="black", font=big)
    d.text((820, y + 40), "144,35 €", fill="black", font=big)
    page.save(path, "PDF", resolution=150)


def make_docx(path, paragraphs):
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t xml:space=\"preserve\">{p}</w:t></w:r></w:p>" for p in paragraphs)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')


def build_demo():
    (DEMO / "Vacances 2024").mkdir(parents=True)
    RANGEMENT.mkdir()
    for name in ("Albums famille", "Papiers importants", "Fonds d'écran"):
        (RANGEMENT / name).mkdir()
    landscape(DEMO / "IMG_2041.jpg", (255, 140, 90), (255, 214, 150), (1100, 520, 120, (255, 236, 180)),
              [((120, 70, 90), 700, 120, 260, 0.5), ((70, 40, 70), 820, 90, 190, 2.0)], (90, 60, 110))
    landscape(DEMO / "IMG_2042.jpg", (40, 110, 190), (170, 215, 245), (380, 260, 80, (255, 250, 220)),
              [((90, 120, 150), 640, 180, 300, 1.0), ((40, 90, 70), 830, 110, 170, 0.3)], (40, 100, 140))
    landscape(DEMO / "IMG_2043 (copie).jpg", (40, 110, 190), (170, 215, 245), (380, 260, 80, (255, 250, 220)),
              [((90, 120, 150), 640, 180, 300, 1.0), ((40, 90, 70), 830, 110, 170, 0.3)], (40, 100, 140))
    landscape(DEMO / "IMG_2044.jpg", (230, 120, 160), (255, 200, 170), (700, 400, 110, (255, 240, 200)),
              [((110, 60, 100), 760, 140, 240, 2.2), ((60, 30, 70), 860, 80, 160, 0.7)], blur=14)
    landscape(DEMO / "IMG_2045.jpg", (60, 140, 210), (200, 230, 250), (1200, 300, 90, (255, 250, 210)),
              [((70, 110, 80), 700, 160, 280, 0.2), ((40, 80, 50), 850, 100, 180, 1.1)], (50, 110, 160),
              turned=True)
    landscape(DEMO / "Vacances 2024" / "plage.jpg", (90, 180, 230), (210, 240, 250), (1300, 200, 90, (255, 255, 230)),
              [((230, 210, 160), 900, 30, 400, 0.0)], (40, 150, 190))
    landscape(DEMO / "Vacances 2024" / "montagne.jpg", (20, 30, 70), (240, 140, 120), (800, 600, 100, (255, 200, 150)),
              [((60, 60, 90), 560, 260, 220, 1.4), ((30, 35, 55), 780, 160, 150, 0.9)])
    make_video(DEMO / "Vacances 2024" / "coucher de soleil.mp4")
    make_music(DEMO / "Mélodie de l'été.wav")
    make_invoice_pdf(DEMO / "Facture électricité.pdf")
    make_docx(DEMO / "Lettre à Mamie.docx", [
        "Chère Mamie,",
        "",
        "Nous sommes bien arrivés au bord de la mer ! Il fait un temps magnifique et les enfants passent "
        "leurs journées à construire des châteaux de sable.",
        "",
        "Je t'envoie quelques photos dès que j'ai fini de les trier.",
        "",
        "Gros bisous à toi et à Papy.",
    ])
    (DEMO / "liste de courses.txt").write_text("Pain\nFromage\nTomates\nCafé\nCrème solaire !\n", encoding="utf-8")
    (DEMO / "installation_ancienne.exe").write_bytes(b"MZ" + b"\0" * 300_000)


# ---------------------------------------------------------------------------
# Scénario de captures
# ---------------------------------------------------------------------------

def main() -> None:
    faulthandler.dump_traceback_later(200, exit=True)  # en cas de blocage, dire où
    build_demo()
    OUT.mkdir(parents=True, exist_ok=True)

    import tkinter as tk

    from PIL import ImageGrab

    from trifichiers import settings as settings_mod
    from trifichiers import __version__
    from trifichiers.app import TriFichiersApp, enable_dpi_awareness
    from trifichiers.session import FOLDER_TRASH

    settings_mod.app_dir = lambda: WORK / "appdir"
    s = settings_mod.Settings(favorite_folders=[str(RANGEMENT / n) for n in
                                                ("Albums famille", "Papiers importants", "Fonds d'écran")],
                              window_geometry="" if sys.platform == "win32" else "1280x820+20+20")
    settings_mod.save_settings(s)

    enable_dpi_awareness()
    root = tk.Tk()
    app = TriFichiersApp(root, check_updates=False)
    windows = sys.platform == "win32"
    steps = []

    def shot(name):
        def do():
            # sur un Mac lent, update() enchaînerait sans fin les images de la vidéo en cours
            root.update_idletasks() if sys.platform == "darwin" else root.update()
            x, y = root.winfo_rootx(), root.winfo_rooty()
            w, h = root.winfo_width(), root.winfo_height()
            kwargs = {} if windows else {"xdisplay": os.environ.get("DISPLAY")}
            ImageGrab.grab(bbox=(x, y, x + w, y + h), **kwargs).save(OUT / f"{name}.png")
            print("capture", name, flush=True)
        return do

    def act(fn):
        def do():
            app._last_action_time = 0
            fn()
        return do

    def add(delay, fn):
        steps.append((delay, fn))

    # première ouverture
    wizard = app.wizard
    add(1200, shot("23_premiere_ouverture_theme"))
    add(100, wizard.next)
    add(400, shot("24_premiere_ouverture_garder"))
    add(100, wizard.next)
    add(400, shot("25_premiere_ouverture_dossiers"))
    add(100, wizard.next)
    add(400, shot("26_premiere_ouverture_lecture"))
    add(100, wizard.next)
    add(600, shot("01_accueil"))
    add(100, lambda: app.open_folder(str(DEMO)))
    add(1500, shot("02_photo"))
    add(100, act(app.do_keep))
    add(900, shot("03_photo_suivante"))
    if sys.platform == "linux":  # ailleurs, le menu est celui du système : il attend un clic
        add(100, app.open_move_menu)
        add(600, shot("04_menu_ranger"))
        add(100, lambda: app.move_menu.unpost())
    add(100, act(lambda: app.move_to_favorite(0)))  # ranger dans « Albums famille »
    add(900, shot("16_doublon"))
    add(100, act(app.do_delete))
    add(1000, shot("17_photo_floue"))
    add(100, act(app.do_delete))
    add(1000, shot("18_photo_de_travers"))
    add(100, app.rotate_current)
    add(600, shot("19_photo_pivotee"))
    add(100, lambda: app.zoom(1.6, app.canvas.winfo_width() // 2 + 120, app.canvas.winfo_height() // 2 - 60))
    add(100, lambda: app.zoom(1.6, app.canvas.winfo_width() // 2 + 120, app.canvas.winfo_height() // 2 - 60))
    add(600, shot("20_zoom"))
    add(100, app.reset_zoom)
    add(100, act(app.do_keep))  # la rotation est enregistrée dans le fichier
    add(1000, app.rename_current)
    add(300, lambda: (app.rename_window.winfo_children()[0].winfo_children()[1].delete(0, "end"),
                      app.rename_window.winfo_children()[0].winfo_children()[1].insert(
                          0, "Coucher de soleil sur la montagne")))
    add(500, shot("21_renommer"))
    add(100, lambda: app.rename_window.winfo_children()[0].winfo_children()[1].event_generate("<Return>"))
    add(800, shot("22_renomme"))
    add(100, act(app.do_skip))
    add(300, act(app.do_keep))
    add(2000, shot("05_video"))
    add(100, act(app.do_keep))
    add(1800, shot("06_musique"))
    add(100, act(app.do_keep))
    add(1200, shot("07_pdf"))
    add(100, act(lambda: app.move_to_favorite(1)))
    add(900, shot("08_document_word"))
    add(100, act(app.do_keep))
    add(100, act(app.do_keep))
    add(900, shot("09_autre_fichier"))
    # comme sur une clé USB : mis de côté dans « _A_supprimer »
    add(100, act(lambda: app._run(lambda: app.session.delete(FOLDER_TRASH), None, keep_rotation=False)))
    add(900, shot("10_termine"))
    add(100, lambda: app.notebook.select(1))
    add(700, shot("11_parametres"))
    for number, key in ((12, "keep"), (29, "delete"), (30, "look"), (31, "program")):
        add(100, lambda k=key: app.tab_settings.select(k))
        add(500, shot(f"{number}_parametres_{key}"))
    add(100, lambda: app.notebook.select(0))
    # reprise : on rouvre le dossier, les fichiers déjà triés sont masqués
    add(100, lambda: app.open_folder(str(DEMO)))
    add(1200, shot("13_reprise_du_tri"))
    add(100, lambda: (app.var_theme.set("light"), app.on_theme_changed()))
    add(1000, shot("14_theme_clair"))
    add(100, lambda: app.show_banner("update", f"La version {__version__} est prête. Elle s'installera toute seule "
                                               "à la fermeture.", [("Quoi de neuf ?", app.show_news),
                                                                   ("Redémarrer maintenant", lambda: None)]))
    add(500, shot("15_mise_a_jour_prete"))
    add(100, app.show_news)
    add(2500, shot("27_quoi_de_neuf_clair"))
    add(100, lambda: (app.var_theme.set("dark"), app.on_theme_changed()))
    add(800, shot("28_quoi_de_neuf"))
    add(100, lambda: app.on_close())

    t = 0
    for delay, fn in steps:
        t += delay
        root.after(t, fn)
    root.mainloop()
    shutil.rmtree(WORK, ignore_errors=True)
    print("captures dans", OUT)


if __name__ == "__main__":
    main()
