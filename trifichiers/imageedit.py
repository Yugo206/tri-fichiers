"""Rotation des photos, enregistrée dans le fichier.

- JPEG avec une étiquette « Orientation » (cas des téléphones et appareils photo) :
  on modifie seulement cette étiquette (2 octets) : aucune perte de qualité.
- Autres JPEG : l'image est pivotée puis réenregistrée avec les mêmes réglages de
  compression que l'original (perte invisible), en conservant les infos EXIF.
- PNG et BMP : pivotés sans aucune perte.

La date de modification du fichier est conservée (le tri par date ne change pas).
"""

from __future__ import annotations

import os
import stat
import struct
import tempfile

from PIL import Image, ImageOps, JpegImagePlugin

from .actions import ActionError, describe_os_error

ORIENTATION_TAG = 0x0112
JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}
ROTATABLE_EXTENSIONS = JPEG_EXTENSIONS | {".png", ".bmp"}

# Orientation EXIF <-> (miroir horizontal, rotation horaire à appliquer pour l'affichage)
_ORIENTATIONS = {1: (False, 0), 6: (False, 90), 3: (False, 180), 8: (False, 270),
                 2: (True, 0), 7: (True, 90), 4: (True, 180), 5: (True, 270)}
_FROM_TRANSFORM = {v: k for k, v in _ORIENTATIONS.items()}


def can_rotate_file(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in ROTATABLE_EXTENSIONS


def combine_orientation(orientation: int, degrees_cw: int) -> int:
    """Nouvelle valeur d'orientation après une rotation horaire supplémentaire."""
    mirror, rotation = _ORIENTATIONS.get(orientation, (False, 0))
    return _FROM_TRANSFORM[(mirror, (rotation + degrees_cw) % 360)]


def find_jpeg_orientation(data: bytes) -> tuple[int, int, str] | None:
    """Position (dans le fichier) et valeur de l'étiquette Orientation d'un JPEG, si elle existe."""
    if data[:2] != b"\xff\xd8":
        return None
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            return None
        marker = data[pos + 1]
        if marker in (0xD9, 0xDA):  # fin d'image / début des données : plus d'en-têtes
            return None
        if marker == 0xFF:
            pos += 1
            continue
        length = struct.unpack(">H", data[pos + 2:pos + 4])[0]
        segment = pos + 4
        if marker == 0xE1 and data[segment:segment + 6] == b"Exif\0\0":
            tiff = segment + 6
            order = data[tiff:tiff + 2]
            if order not in (b"II", b"MM"):
                return None
            e = "<" if order == b"II" else ">"
            ifd = tiff + struct.unpack(e + "I", data[tiff + 4:tiff + 8])[0]
            if ifd + 2 > len(data):
                return None
            count = struct.unpack(e + "H", data[ifd:ifd + 2])[0]
            for i in range(count):
                entry = ifd + 2 + 12 * i
                if entry + 12 > min(len(data), segment + length):
                    return None
                tag, typ, n = struct.unpack(e + "HHI", data[entry:entry + 8])
                if tag == ORIENTATION_TAG and typ == 3 and n == 1:
                    value = struct.unpack(e + "H", data[entry + 8:entry + 10])[0]
                    return entry + 8, value, e
            return None
        pos += 2 + length
    return None


def _patch_orientation(path: str, degrees_cw: int) -> bool:
    with open(path, "rb") as f:
        head = f.read(256 * 1024)
    found = find_jpeg_orientation(head)
    if found is None:
        return False
    offset, value, endian = found
    if value not in _ORIENTATIONS:
        value = 1
    with open(path, "r+b") as f:
        f.seek(offset)
        f.write(struct.pack(endian + "H", combine_orientation(value, degrees_cw)))
    return True


_TRANSPOSE = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}


def _resave_rotated(path: str, degrees_cw: int) -> None:
    folder = os.path.dirname(path)
    ext = os.path.splitext(path)[1].lower()
    with Image.open(path) as img:
        if ext == ".png" and getattr(img, "n_frames", 1) > 1:
            raise ActionError("Une image animée ne peut pas être pivotée : elle perdrait son animation.")
        img.load()
        options: dict = {}
        icc = img.info.get("icc_profile")
        if icc:
            options["icc_profile"] = icc
        exif = img.getexif()
        exif.pop(ORIENTATION_TAG, None)
        if ext in JPEG_EXTENSIONS:
            fmt = "JPEG"
            if getattr(img, "quantization", None):
                options["qtables"] = img.quantization
            sampling = JpegImagePlugin.get_sampling(img)
            if sampling != -1:
                options["subsampling"] = sampling
            if "progression" in img.info or "progressive" in img.info:
                options["progressive"] = True
        else:
            fmt = "PNG" if ext == ".png" else "BMP"
        if len(exif) and fmt != "BMP":
            options["exif"] = exif.tobytes()
        if img.info.get("dpi"):
            options["dpi"] = img.info["dpi"]
        rotated = ImageOps.exif_transpose(img).transpose(_TRANSPOSE[degrees_cw])
    fd, tmp = tempfile.mkstemp(prefix=".rotation_", suffix=ext, dir=folder)
    os.close(fd)
    try:
        rotated.save(tmp, fmt, **options)
        os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))  # mêmes droits que l'original
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def rotate_file(path: str, degrees_cw: int) -> None:
    """Pivote la photo de 90, 180 ou 270 degrés (sens horaire), dans le fichier lui-même."""
    degrees_cw %= 360
    if degrees_cw == 0:
        return
    if not can_rotate_file(path):
        raise ActionError("Ce format de photo ne peut pas être pivoté ici.")
    try:
        stat = os.stat(path)
        lossless = os.path.splitext(path)[1].lower() in JPEG_EXTENSIONS and _patch_orientation(path, degrees_cw)
        if not lossless:
            _resave_rotated(path, degrees_cw)
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    except OSError as exc:
        raise ActionError(describe_os_error(exc, path)) from exc
    except ActionError:
        raise
    except Exception as exc:
        raise ActionError(f"Impossible de pivoter « {os.path.basename(path)} » : {exc}") from exc
