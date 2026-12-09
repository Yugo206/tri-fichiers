"""Génère assets/icon.ico et assets/icon.png (lancer : python tools/make_icon.py)."""

from pathlib import Path

from PIL import Image, ImageDraw

S = 512
OUT = Path(__file__).resolve().parent.parent / "assets"


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((16, 16, S - 16, S - 16), radius=110, fill=(32, 92, 168))
    # dossier
    d.rounded_rectangle((92, 150, 260, 220), radius=24, fill=(255, 196, 61))
    d.rounded_rectangle((92, 185, 420, 390), radius=28, fill=(255, 210, 92))
    # pastille verte « garder »
    d.ellipse((300, 280, 470, 450), fill=(46, 125, 50), outline=(255, 255, 255), width=14)
    d.line([(337, 368), (373, 405), (433, 325)], fill="white", width=26, joint="curve")
    return img


def splash(icon: Image.Image) -> Image.Image:
    from PIL import ImageFont

    img = Image.new("RGB", (460, 200), (28, 28, 28))
    img.paste(icon.resize((112, 112), Image.Resampling.LANCZOS), (36, 44), icon.resize((112, 112)))
    d = ImageDraw.Draw(img)
    try:
        title = ImageFont.truetype("DejaVuSans-Bold.ttf", 30)
        small = ImageFont.truetype("DejaVuSans.ttf", 15)
    except OSError:
        title = small = ImageFont.load_default()
    d.text((172, 68), "Tri Fichiers", fill=(236, 236, 236), font=title)
    d.text((174, 114), "Chargement…", fill=(140, 140, 140), font=small)
    return img


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    icon = draw()
    splash(icon).save(OUT / "splash.png")
    icon.resize((256, 256), Image.Resampling.LANCZOS).save(OUT / "icon.png")
    icon.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icônes écrites dans", OUT)
