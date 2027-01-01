"""Opérations sur les fichiers : corbeille, déplacement, suppression et restauration.

Sous Windows, la mise à la corbeille passe par SHFileOperationW (comme l'Explorateur).
Pour pouvoir annuler (Ctrl+Z), on retrouve ensuite le fichier dans le dossier
caché « $Recycle.Bin » du lecteur : chaque élément y est stocké sous la forme
d'une paire $R…(le contenu) / $I…(les métadonnées dont le chemin d'origine).

macOS : corbeille du Finder (NSFileManager). Linux : corbeille au format freedesktop.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from .scanner import norm
from .system import IS_MAC, IS_WINDOWS

TRASH_FOLDER_NAME = "_A_supprimer"


class ActionError(Exception):
    """Erreur affichable à l'utilisateur."""


# ---------------------------------------------------------------------------
# Utilitaires de chemins
# ---------------------------------------------------------------------------

def unique_path(folder: str, name: str) -> str:
    """Renvoie un chemin libre dans `folder` : « nom.ext », sinon « nom (2).ext »…"""
    candidate = os.path.join(folder, name)
    if not os.path.lexists(candidate):
        return candidate
    stem, ext = os.path.splitext(name)
    n = 2
    while True:
        candidate = os.path.join(folder, f"{stem} ({n}){ext}")
        if not os.path.lexists(candidate):
            return candidate
        n += 1


def describe_os_error(exc: OSError, path: str) -> str:
    name = os.path.basename(path)
    if isinstance(exc, FileNotFoundError):
        return f"Le fichier « {name} » est introuvable (déjà déplacé ou supprimé ?)."
    if getattr(exc, "winerror", None) == 112 or exc.errno == 28:
        return f"Plus assez de place sur le disque pour déplacer « {name} »."
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33):
        return (
            f"Impossible de modifier « {name} » : il est peut-être ouvert dans un autre "
            "programme, ou protégé. Ferme-le puis réessaie."
        )
    return f"Erreur avec « {name} » : {exc.strerror or exc}"


_TEMP_SUFFIX = ".trifichiers-copie"


def safe_move(src: str, dest: str) -> str:
    """Déplace un fichier sans risque de perte.

    Sur le même disque : simple renommage (instantané).
    Entre deux disques (ex. PC -> clé USB) : copie sous un nom temporaire, vérification
    de la taille, renommage, puis seulement ensuite suppression de l'original.
    """
    if os.path.lexists(dest):
        raise FileExistsError(dest)
    try:
        os.rename(src, dest)
        return dest
    except OSError as exc:
        cross_device = exc.errno == 18 or getattr(exc, "winerror", None) == 17
        if not cross_device:
            raise
    tmp = dest + _TEMP_SUFFIX
    try:
        shutil.copy2(src, tmp)
        if os.path.getsize(tmp) != os.path.getsize(src):
            raise OSError(f"copie incomplète de « {os.path.basename(src)} » (disque plein ?)")
        os.rename(tmp, dest)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    try:
        os.remove(src)
    except OSError:
        # L'original est bloqué : on annule la copie pour ne pas créer de doublon.
        try:
            os.remove(dest)
        except OSError:
            pass
        raise
    return dest


def move_to_folder(src: str, dest_folder: str) -> str:
    """Déplace `src` dans `dest_folder` (créé si besoin) sans rien écraser."""
    try:
        os.makedirs(dest_folder, exist_ok=True)
        return safe_move(src, unique_path(dest_folder, os.path.basename(src)))
    except OSError as exc:
        raise ActionError(describe_os_error(exc, src)) from exc


def move_back(current: str, original: str) -> str:
    """Remet un fichier à son emplacement d'origine (renommé si la place est prise)."""
    folder = os.path.dirname(original)
    try:
        os.makedirs(folder, exist_ok=True)
        dest = original if not os.path.lexists(original) else unique_path(folder, os.path.basename(original))
        return safe_move(current, dest)
    except OSError as exc:
        raise ActionError(describe_os_error(exc, current)) from exc


def delete_permanently(path: str) -> None:
    try:
        os.remove(path)
    except PermissionError:
        # Fichier en lecture seule : on retire l'attribut puis on réessaie.
        try:
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            os.remove(path)
        except OSError as exc:
            raise ActionError(describe_os_error(exc, path)) from exc
    except OSError as exc:
        raise ActionError(describe_os_error(exc, path)) from exc


_INVALID_CHARS = set('<>:"/\\|?*')
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def check_file_name(name: str) -> str | None:
    """Renvoie un message si le nom n'est pas accepté par Windows, sinon None."""
    if not name.strip():
        return "Le nom ne peut pas être vide."
    bad = sorted({c for c in name if c in _INVALID_CHARS or ord(c) < 32})
    if bad:
        shown = " ".join(c if ord(c) >= 32 else "?" for c in bad)
        return f"Ces caractères ne sont pas autorisés dans un nom de fichier : {shown}"
    if name != name.rstrip(" ."):
        return "Le nom ne peut pas finir par un espace ou un point."
    if name.split(".")[0].strip().upper() in _RESERVED_NAMES:
        return "Ce nom est réservé par Windows, choisis-en un autre."
    if len(name) > 240:
        return "Ce nom est trop long."
    return None


def rename_file(path: str, new_name: str) -> str:
    """Renomme le fichier dans son dossier (sans jamais écraser un autre fichier)."""
    problem = check_file_name(new_name)
    if problem:
        raise ActionError(problem)
    new_path = os.path.join(os.path.dirname(path), new_name)
    if new_path == path:
        return path
    same_file = os.path.normcase(new_path) == os.path.normcase(path)  # simple changement de majuscules
    if os.path.lexists(new_path) and not same_file:
        raise ActionError(f"Un fichier « {new_name} » existe déjà dans ce dossier.")
    try:
        os.rename(path, new_path)
    except OSError as exc:
        raise ActionError(describe_os_error(exc, path)) from exc
    return new_path


def folder_content(folder: str) -> tuple[int, int]:
    """(nombre de fichiers, taille totale) d'un dossier et de ses sous-dossiers."""
    count = total = 0
    for base, _dirs, files in os.walk(folder):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(base, name))
                count += 1
            except OSError:
                pass
    return count, total


def empty_folder(folder: str) -> None:
    """Supprime définitivement un dossier et tout son contenu (fichiers en lecture seule compris)."""
    def retry_writable(func, target, _exc):
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(target)

    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(long_path(folder), onexc=retry_writable)
        else:  # pragma: no cover
            shutil.rmtree(long_path(folder), onerror=retry_writable)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise ActionError(describe_os_error(exc, folder)) from exc


# ---------------------------------------------------------------------------
# Fichiers $I de la corbeille Windows (lisibles sur tout système, pour les tests)
# ---------------------------------------------------------------------------

@dataclass
class RecycleInfo:
    original_path: str
    size: int
    deleted_filetime: int


def parse_recycle_info(data: bytes) -> RecycleInfo | None:
    """Décode un fichier $I (format Vista/7/8 = version 1, Windows 10/11 = version 2)."""
    if len(data) < 24:
        return None
    version = int.from_bytes(data[0:8], "little")
    size = int.from_bytes(data[8:16], "little")
    filetime = int.from_bytes(data[16:24], "little")
    if version == 1:
        raw = data[24:24 + 520]
    elif version == 2:
        if len(data) < 28:
            return None
        length = int.from_bytes(data[24:28], "little")
        raw = data[28:28 + length * 2]
    else:
        return None
    path = raw.decode("utf-16-le", errors="replace").split("\0", 1)[0]
    if not path:
        return None
    return RecycleInfo(path, size, filetime)


def build_recycle_info(original_path: str, size: int, filetime: int = 0) -> bytes:
    """Construit un fichier $I version 2 (utilisé par les tests)."""
    encoded = (original_path + "\0").encode("utf-16-le")
    return (
        (2).to_bytes(8, "little")
        + size.to_bytes(8, "little")
        + filetime.to_bytes(8, "little")
        + (len(encoded) // 2).to_bytes(4, "little")
        + encoded
    )


def find_in_recycle_folders(original: str, folders: list[str]) -> tuple[str, str] | None:
    """Cherche le couple ($R, $I) correspondant à `original`, le plus récent d'abord."""
    target = norm(original)
    ext = os.path.splitext(original)[1].lower()
    candidates: list[tuple[float, str]] = []
    for folder in folders:
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            if not entry.name.upper().startswith("$I"):
                continue
            if os.path.splitext(entry.name)[1].lower() != ext:
                continue
            try:
                candidates.append((entry.stat().st_mtime, entry.path))
            except OSError:
                continue
    candidates.sort(reverse=True)
    for _, info_path in candidates:
        try:
            with open(info_path, "rb") as fh:
                info = parse_recycle_info(fh.read(4096))
        except OSError:
            continue
        if info is None or norm(info.original_path) != target:
            continue
        base = os.path.basename(info_path)
        data_path = os.path.join(os.path.dirname(info_path), "$R" + base[2:])
        if os.path.lexists(data_path):
            return data_path, info_path
    return None


# ---------------------------------------------------------------------------
# Spécifique Windows
# ---------------------------------------------------------------------------

if IS_WINDOWS:  # pragma: no cover - testé sur la CI Windows
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_uint16),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    _shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    _shell32.SHFileOperationW.restype = ctypes.c_int
    _kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetDriveTypeW.restype = wintypes.UINT
    _kernel32.GetLongPathNameW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
    _kernel32.GetLongPathNameW.restype = wintypes.DWORD
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    _kernel32.LocalFree.restype = ctypes.c_void_p
    _advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    _advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL

    _FO_DELETE = 0x0003
    _FOF_SILENT = 0x0004
    _FOF_NOCONFIRMATION = 0x0010
    _FOF_ALLOWUNDO = 0x0040
    _FOF_NOERRORUI = 0x0400
    _FOF_WANTNUKEWARNING = 0x4000  # prévient si Windows devait supprimer définitivement
    _DRIVE_FIXED = 3

    def long_path(path: str) -> str:
        buf = ctypes.create_unicode_buffer(32768)
        n = _kernel32.GetLongPathNameW(path, buf, len(buf))
        return buf.value if 0 < n < len(buf) else path

    def _current_user_sid() -> str | None:
        token = wintypes.HANDLE()
        if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return None
        try:
            size = wintypes.DWORD(0)
            _advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
            if not size.value:
                return None
            buf = ctypes.create_string_buffer(size.value)
            if not _advapi32.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)):
                return None
            psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            sid_text = wintypes.LPWSTR()
            if not _advapi32.ConvertSidToStringSidW(psid, ctypes.byref(sid_text)):
                return None
            try:
                return sid_text.value
            finally:
                _kernel32.LocalFree(ctypes.cast(sid_text, ctypes.c_void_p))
        finally:
            _kernel32.CloseHandle(token)

    def _recycle_folders(path: str) -> list[str]:
        drive = os.path.splitdrive(path)[0]
        base = os.path.join(drive + os.sep, "$Recycle.Bin")
        folders: list[str] = []
        try:
            sid = _current_user_sid()
        except Exception:
            sid = None
        if sid:
            folders.append(os.path.join(base, sid))
        try:
            for entry in os.scandir(base):
                if entry.path not in folders:
                    folders.append(entry.path)
        except OSError:
            pass
        return folders

    def has_recycle_bin(path: str) -> bool:
        path = os.path.abspath(path)
        if path.startswith("\\\\"):
            return False  # chemin réseau
        drive = os.path.splitdrive(path)[0]
        if not drive:
            return False
        return _kernel32.GetDriveTypeW(drive + "\\") == _DRIVE_FIXED

    def send_to_trash(path: str, owner_hwnd: int = 0) -> tuple[str | None, str | None]:
        """Met le fichier à la corbeille. Renvoie (chemin $R, chemin $I) si retrouvés."""
        path = long_path(os.path.abspath(path))
        if not os.path.lexists(path):
            raise ActionError(describe_os_error(FileNotFoundError(), path))
        op = _SHFILEOPSTRUCTW(
            hwnd=owner_hwnd or None,
            wFunc=_FO_DELETE,
            pFrom=path + "\0",  # double zéro final exigé par l'API
            pTo=None,
            fFlags=_FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_NOERRORUI | _FOF_SILENT | _FOF_WANTNUKEWARNING,
        )
        result = _shell32.SHFileOperationW(ctypes.byref(op))
        if op.fAnyOperationsAborted:
            raise ActionError("Suppression annulée.")
        if result != 0 or os.path.lexists(path):
            raise ActionError(
                f"Impossible de mettre « {os.path.basename(path)} » à la corbeille "
                f"(code {result:#x}). Le fichier est peut-être ouvert dans un autre programme."
            )
        found = find_in_recycle_folders(path, _recycle_folders(path))
        return found if found else (None, None)

    def restore_from_trash(data_path: str, info_path: str | None, original: str) -> str:
        dest = move_back(data_path, original)
        if info_path:
            try:
                os.remove(info_path)
            except OSError:
                pass
        return dest

else:
    def long_path(path: str) -> str:
        return path

    def _trash_base() -> Path:
        if IS_MAC:
            return Path.home() / ".Trash"
        data_home = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        return Path(data_home) / "Trash"

    def has_recycle_bin(path: str) -> bool:
        """Comme sous Windows : la Corbeille sert pour le disque de l'utilisateur, pas pour une
        clé USB ou un dossier réseau (déplacer le fichier d'un disque à l'autre serait très long)."""
        try:
            base = _trash_base()
            while not base.exists():
                base = base.parent
            return os.lstat(path).st_dev == os.stat(base).st_dev
        except OSError:
            return True  # fichier disparu : l'erreur sera expliquée au moment de supprimer

    def restore_from_trash(data_path: str, info_path: str | None, original: str) -> str:
        try:
            dest = move_back(data_path, original)
        except ActionError as exc:
            if IS_MAC and isinstance(exc.__cause__, PermissionError):
                raise ActionError(
                    f"macOS ne me laisse pas reprendre « {os.path.basename(original)} » dans la Corbeille. "
                    "Ouvre la Corbeille, clic droit sur le fichier, puis « Remettre »."
                ) from exc
            raise
        if info_path:
            try:
                os.remove(info_path)
            except OSError:
                pass
        return dest

if IS_MAC:  # pragma: no cover - testé sur la CI macOS
    import ctypes

    _objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ctypes.CDLL("/System/Library/Frameworks/Foundation.framework/Foundation")
    _objc.objc_getClass.argtypes = _objc.sel_registerName.argtypes = [ctypes.c_char_p]
    _objc.objc_getClass.restype = _objc.sel_registerName.restype = ctypes.c_void_p

    def _send(target, selector: str, *args, returns=ctypes.c_void_p, takes=()):
        """[target selector:args…] en Objective-C."""
        call = ctypes.CFUNCTYPE(returns, ctypes.c_void_p, ctypes.c_void_p, *takes)(("objc_msgSend", _objc))
        return call(target, _objc.sel_registerName(selector.encode()), *args)

    def _text(nsstring) -> str:
        raw = _send(nsstring, "UTF8String", returns=ctypes.c_char_p) if nsstring else None
        return raw.decode("utf-8", "replace") if raw else ""

    def send_to_trash(path: str, owner_hwnd: int = 0) -> tuple[str | None, str | None]:
        """Met le fichier à la Corbeille du Mac. Renvoie (chemin dans la Corbeille, None)."""
        path = os.path.abspath(path)
        if not os.path.lexists(path):
            raise ActionError(describe_os_error(FileNotFoundError(), path))
        pointer = ctypes.c_void_p
        pool = _send(_objc.objc_getClass(b"NSAutoreleasePool"), "new")
        try:
            name = _send(_objc.objc_getClass(b"NSString"), "stringWithUTF8String:", os.fsencode(path),
                         takes=(ctypes.c_char_p,))
            url = _send(_objc.objc_getClass(b"NSURL"), "fileURLWithPath:", name, takes=(pointer,))
            manager = _send(_objc.objc_getClass(b"NSFileManager"), "defaultManager")
            result, error = pointer(), pointer()
            done = _send(manager, "trashItemAtURL:resultingItemURL:error:", url, ctypes.byref(result),
                         ctypes.byref(error), returns=ctypes.c_bool,
                         takes=(pointer, ctypes.POINTER(pointer), ctypes.POINTER(pointer)))
            if not done:
                reason = _text(_send(error, "localizedDescription")) if error else ""
                raise ActionError(f"Impossible de mettre « {os.path.basename(path)} » à la Corbeille. {reason}".strip())
            return (_text(_send(result, "path")) or None) if result else None, None
        finally:
            _send(pool, "drain", returns=None)

elif not IS_WINDOWS:
    def send_to_trash(path: str, owner_hwnd: int = 0) -> tuple[str | None, str | None]:
        path = os.path.abspath(path)
        if not os.path.lexists(path):
            raise ActionError(describe_os_error(FileNotFoundError(), path))
        base = _trash_base()
        files_dir, info_dir = base / "files", base / "info"
        try:
            files_dir.mkdir(parents=True, exist_ok=True)
            info_dir.mkdir(parents=True, exist_ok=True)
            dest = unique_path(str(files_dir), os.path.basename(path))
            info_path = info_dir / (os.path.basename(dest) + ".trashinfo")
            info_path.write_text(
                "[Trash Info]\n"
                f"Path={urllib.parse.quote(path)}\n"
                f"DeletionDate={time.strftime('%Y-%m-%dT%H:%M:%S')}\n",
                encoding="utf-8",
            )
            shutil.move(path, dest)
        except OSError as exc:
            raise ActionError(describe_os_error(exc, path)) from exc
        return dest, str(info_path)
