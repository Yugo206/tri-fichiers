"""Préparation des aperçus (exécutée dans un thread, sans toucher à l'interface)."""

from __future__ import annotations

import datetime as _dt
import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree

from .scanner import FileItem, human_size

try:
    from PIL import Image, ImageFilter, ImageOps
    Image.MAX_IMAGE_PIXELS = 400_000_000
except ImportError:  # pragma: no cover
    Image = None
    ImageFilter = None
    ImageOps = None

try:  # photos HEIC des iPhone
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:  # pragma: no cover
    pass

MAX_IMAGE_SIDE = 2400
ANIMATED_FORMATS = {"GIF", "PNG", "WEBP"}  # pas TIFF : ses images sont des pages
MAX_ANIMATION_BYTES = 100 * 1024 * 1024  # au-delà, seule la première image est montrée
TEXT_PREVIEW_BYTES = 64 * 1024
TEXT_PREVIEW_CHARS = 20_000

TEXT_EXTENSIONS = {
    ".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".htm", ".ini", ".cfg",
    ".py", ".js", ".css", ".bat", ".cmd", ".ps1", ".yaml", ".yml", ".srt", ".sub",
    ".tsv", ".sql", ".nfo", ".reg", ".toml",
}

TYPE_NAMES = {
    "image": "Image",
    "video": "Vidéo",
    "audio": "Audio",
    "document": "Document",
    "other": "Fichier",
}


class Animation:
    """Images successives d'un GIF (ou PNG, WebP animé), décodées à la demande.

    Le fichier est lu en mémoire : il ne reste pas ouvert, on peut donc le supprimer pendant l'animation.
    """

    def __init__(self, data: bytes, size: tuple[int, int]) -> None:
        self._image = Image.open(io.BytesIO(data))
        self._size = size
        self.count = self._image.n_frames

    def frame(self, index: int):
        """(image, durée d'affichage en millisecondes)"""
        self._image.seek(index % self.count)
        self._image.load()
        duration = float(self._image.info.get("duration") or 0)
        image = _prepare_image(self._image.copy())
        if image.size != self._size:
            image = image.resize(self._size)
        # comme les navigateurs : une durée absente ou minuscule vaut 100 ms
        return image, int(duration) if duration > 10 else 100


@dataclass
class Preview:
    kind: str  # "image" | "text" | "info"
    image: object | None = None  # PIL.Image
    text: str | None = None
    details: list[tuple[str, str]] = field(default_factory=list)
    message: str = ""  # texte affiché quand il n'y a pas d'aperçu
    playable_audio: bool = False
    animated: bool = False
    animation: Animation | None = None
    warnings: list[str] = field(default_factory=list)  # ex. « Photo floue ? »


def format_date(timestamp: float) -> str:
    try:
        return _dt.datetime.fromtimestamp(timestamp).strftime("%d/%m/%Y à %H:%M")
    except (OSError, OverflowError, ValueError):
        return "?"


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def base_details(item: FileItem) -> list[tuple[str, str]]:
    ext = item.extension.lstrip(".").upper() or "sans extension"
    return [
        ("Type", f"{TYPE_NAMES.get(item.category, 'Fichier')} ({ext})"),
        ("Taille", human_size(item.size)),
        ("Modifié le", format_date(item.mtime)),
        ("Dossier", item.folder),
    ]


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

_EXIF_DATE_ORIGINAL = 36867
_EXIF_MODEL = 272
_EXIF_MAKE = 271


def _prepare_image(img):
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    return img


# --- photos ratées --------------------------------------------------------
QUALITY_SIDE = 640          # analyse sur une copie réduite (rapide, indépendant de la résolution)
QUALITY_MIN_SIDE = 320      # petites images (icônes, logos) : pas d'analyse
BLUR_THRESHOLD = 15         # netteté (contours les plus marqués) sous laquelle la photo semble floue
DARK_MEAN = 32              # luminosité moyenne (0-255) d'une photo très sombre
DARK_BRIGHT = 90            # … et même ses parties claires restent sombres
_LAPLACIAN = (0, 1, 0, 1, -4, 1, 0, 1, 0)


def _percentile(histogram: list[int], fraction: float) -> int:
    total = sum(histogram)
    if not total:
        return 0
    target = total * fraction
    seen = 0
    for value, count in enumerate(histogram):
        seen += count
        if seen >= target:
            return value
    return len(histogram) - 1


def photo_measures(img) -> tuple[float, float, float]:
    """(netteté, luminosité moyenne, luminosité des parties claires) d'une image PIL."""
    gray = img.convert("L")
    gray.thumbnail((QUALITY_SIDE, QUALITY_SIDE))
    histogram = gray.histogram()
    total = sum(histogram) or 1
    mean = sum(i * c for i, c in enumerate(histogram)) / total
    bright = _percentile(histogram, 0.95)
    # Laplacien : fort sur les contours nets. On regarde les contours les plus marqués
    # (centile élevé), ce qui évite de trouver floue une photo avec beaucoup de ciel.
    edges = gray.filter(ImageFilter.Kernel((3, 3), _LAPLACIAN, scale=1, offset=128))
    mx, my = max(3, edges.width // 50), max(3, edges.height // 50)  # bords de l'image ignorés
    edges = edges.crop((mx, my, edges.width - mx, edges.height - my))
    folded = [0] * 129
    for value, count in enumerate(edges.histogram()):
        folded[min(128, abs(value - 128))] += count
    sharpness = _percentile(folded, 0.995)
    # Une photo sombre a naturellement des contours moins contrastés : on compense.
    if bright > 0:
        sharpness = sharpness * 255 / max(bright, 60)
    return float(sharpness), mean, float(bright)


def photo_warnings(img) -> list[str]:
    if min(img.size) < QUALITY_MIN_SIDE:
        return []
    try:
        sharpness, mean, bright = photo_measures(img)
    except Exception:
        return []
    warnings = []
    if mean < DARK_MEAN and bright < DARK_BRIGHT:
        warnings.append("Photo très sombre")
    elif sharpness < BLUR_THRESHOLD:
        warnings.append("Photo floue ?")
    return warnings


def image_preview(item: FileItem) -> Preview:
    details = base_details(item)
    with Image.open(item.path) as img:
        width, height = img.size
        frames = getattr(img, "n_frames", 1)
        animated = frames > 1 and img.format in ANIMATED_FORMATS
        exif_lines = []
        try:
            exif = img.getexif()
            date_taken = exif.get_ifd(0x8769).get(_EXIF_DATE_ORIGINAL) or exif.get(306)
            if date_taken:
                try:
                    date_taken = _dt.datetime.strptime(str(date_taken), "%Y:%m:%d %H:%M:%S").strftime("%d/%m/%Y à %H:%M")
                except ValueError:
                    pass
                exif_lines.append(("Photo prise le", str(date_taken)))
            make = str(exif.get(_EXIF_MAKE, "")).strip("\0 ")
            model = str(exif.get(_EXIF_MODEL, "")).strip("\0 ")
            camera = model if model.lower().startswith(make.lower()) else f"{make} {model}".strip()
            if camera:
                exif_lines.append(("Appareil", camera))
        except Exception:
            pass
        if img.format == "JPEG":
            img.draft("RGB", (MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        img.load()
        prepared = _prepare_image(img)
    details.insert(1, ("Dimensions", f"{width} × {height} pixels"))
    animation = None
    if animated:
        details.insert(2, ("Animation", f"{frames} images"))
        if os.path.getsize(item.path) <= MAX_ANIMATION_BYTES:
            with open(item.path, "rb") as fh:
                animation = Animation(fh.read(), prepared.size)
    details[2:2] = exif_lines
    warnings = photo_warnings(prepared) if frames == 1 else []
    return Preview("image", image=prepared, details=details, warnings=warnings,
                   animated=animated, animation=animation)


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

def pdf_preview(item: FileItem) -> Preview:
    import pypdfium2 as pdfium

    details = base_details(item)
    pdf = pdfium.PdfDocument(item.path)
    try:
        pages = len(pdf)
        details.insert(1, ("Pages", str(pages)))
        if pages == 0:
            return Preview("info", details=details, message="PDF vide")
        page = pdf[0]
        try:
            width, height = page.get_size()
            scale = min(3.0, 1600 / max(width, height, 1))
            bitmap = page.render(scale=scale)
            try:
                image = bitmap.to_pil().convert("RGB")
            finally:
                bitmap.close()
        finally:
            page.close()
    finally:
        pdf.close()
    return Preview("image", image=image, details=details)


def decode_text(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start >= len(data) - 3:  # caractère coupé par la limite de lecture
            return data[:exc.start].decode("utf-8", errors="replace")
    return data.decode("cp1252", errors="replace")


def text_preview(item: FileItem) -> Preview:
    with open(item.path, "rb") as fh:
        data = fh.read(TEXT_PREVIEW_BYTES)
    if b"\0" in data[:4096] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return Preview("info", details=base_details(item), message="Fichier binaire : pas d'aperçu texte.")
    text = decode_text(data)
    if item.size > TEXT_PREVIEW_BYTES:
        text += "\n\n[…] (aperçu limité au début du fichier)"
    return Preview("text", text=text, details=base_details(item))


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_ODF_TEXT_NS = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def docx_text(path: str) -> str:
    with zipfile.ZipFile(path) as zf:
        root = ElementTree.fromstring(zf.read("word/document.xml"))
    paragraphs = []
    for para in root.iter(_W_NS + "p"):
        parts = []
        for node in para.iter():
            if node.tag == _W_NS + "t" and node.text:
                parts.append(node.text)
            elif node.tag == _W_NS + "tab":
                parts.append("\t")
            elif node.tag in (_W_NS + "br", _W_NS + "cr"):
                parts.append("\n")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs)


def odt_text(path: str) -> str:
    with zipfile.ZipFile(path) as zf:
        root = ElementTree.fromstring(zf.read("content.xml"))
    paragraphs = []
    for para in root.iter():
        if para.tag in (_ODF_TEXT_NS + "p", _ODF_TEXT_NS + "h"):
            paragraphs.append("".join(para.itertext()))
    return "\n".join(paragraphs)


def rtf_text(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read(TEXT_PREVIEW_BYTES).decode("cp1252", errors="replace")
    raw = re.sub(r"\\par[d]?", "\n", raw)
    raw = re.sub(r"\{\\\*[^{}]*\}", "", raw)
    raw = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1252", "replace"), raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", raw)
    return re.sub(r"[{}]", "", raw).strip()


def office_preview(item: FileItem) -> Preview:
    ext = item.extension
    text = {".docx": docx_text, ".odt": odt_text, ".rtf": rtf_text}[ext](item.path)
    text = text.strip() or "(document sans texte)"
    if len(text) > TEXT_PREVIEW_CHARS:
        text = text[:TEXT_PREVIEW_CHARS] + "\n\n[…]"
    return Preview("text", text=text, details=base_details(item))


# ---------------------------------------------------------------------------
# Audio / vidéo
# ---------------------------------------------------------------------------

def _cover_from_tags(media) -> bytes | None:
    try:
        tags = media.tags
        if tags is None:
            pictures = getattr(media, "pictures", None)
            return pictures[0].data if pictures else None
        if hasattr(tags, "getall"):  # ID3 (mp3)
            apic = tags.getall("APIC")
            if apic:
                return apic[0].data
        if "covr" in tags:  # MP4 / M4A
            return bytes(tags["covr"][0])
        pictures = getattr(media, "pictures", None)  # FLAC
        if pictures:
            return pictures[0].data
    except Exception:
        return None
    return None


def media_preview(item: FileItem) -> Preview:
    details = base_details(item)
    preview = Preview("info", details=details)
    preview.playable_audio = item.category == "audio"
    preview.message = "Vidéo : utilise « Ouvrir » pour la regarder." if item.category == "video" else "Fichier audio"
    try:
        import mutagen

        media = mutagen.File(item.path)
    except Exception:
        media = None
    if media is None:
        return preview
    info = getattr(media, "info", None)
    length = getattr(info, "length", 0) or 0
    if length:
        details.insert(1, ("Durée", format_duration(length)))
    bitrate = getattr(info, "bitrate", 0) or 0
    if bitrate and item.category == "audio":
        details.insert(2, ("Qualité", f"{bitrate // 1000} kbit/s"))
    try:
        import mutagen

        easy = mutagen.File(item.path, easy=True)
        tags = easy.tags if easy is not None else None
    except Exception:
        tags = None
    if tags:
        for key, label in (("title", "Titre"), ("artist", "Artiste"), ("album", "Album")):
            try:
                value = tags.get(key)
            except Exception:
                value = None
            if value:
                details.insert(1, (label, ", ".join(str(v) for v in value)))
    cover = _cover_from_tags(media)
    if cover and Image is not None:
        import io

        try:
            with Image.open(io.BytesIO(cover)) as img:
                img.load()
                preview.image = _prepare_image(img)
                preview.kind = "image"
        except Exception:
            pass
    return preview


# ---------------------------------------------------------------------------

def build_preview(item: FileItem) -> Preview:
    """Construit l'aperçu d'un fichier. Ne lève jamais d'exception."""
    try:
        ext = item.extension
        if item.category == "image" and Image is not None:
            return image_preview(item)
        if ext == ".pdf":
            return pdf_preview(item)
        if ext in (".docx", ".odt", ".rtf"):
            return office_preview(item)
        if ext in TEXT_EXTENSIONS:
            return text_preview(item)
        if item.category in ("audio", "video"):
            return media_preview(item)
        return Preview("info", details=base_details(item), message="Pas d'aperçu pour ce type de fichier.\nUtilise « Ouvrir » pour le voir.")
    except Exception as exc:  # fichier abîmé, format non pris en charge…
        try:
            details = base_details(item)
        except Exception:
            details = []
        return Preview("info", details=details, message=f"Aperçu impossible :\n{exc}")
