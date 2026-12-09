"""Lecture audio intégrée (Windows uniquement, via MCI, sans dépendance)."""

from __future__ import annotations

import sys

ALIAS = "trifichiers_audio"


class AudioPlayer:
    def __init__(self) -> None:
        self.available = False
        self._opened = False
        if sys.platform == "win32":
            try:
                import ctypes

                self._winmm = ctypes.WinDLL("winmm")
                self._winmm.mciSendStringW.argtypes = [
                    ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p
                ]
                self._winmm.mciSendStringW.restype = ctypes.c_uint
                self._winmm.mciGetErrorStringW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_uint]
                self._ctypes = ctypes
                self.available = True
            except Exception:
                self.available = False

    def _send(self, command: str) -> str:
        buf = self._ctypes.create_unicode_buffer(256)
        err = self._winmm.mciSendStringW(command, buf, len(buf), None)
        if err:
            msg = self._ctypes.create_unicode_buffer(256)
            self._winmm.mciGetErrorStringW(err, msg, len(msg))
            raise RuntimeError(msg.value or f"erreur MCI {err}")
        return buf.value

    def play(self, path: str) -> None:
        if not self.available:
            raise RuntimeError("Lecture audio indisponible sur ce système.")
        self.stop()
        self._send(f'open "{path}" type mpegvideo alias {ALIAS}')
        self._opened = True
        try:
            self._send(f"play {ALIAS}")
        except Exception:
            self.stop()
            raise

    def is_playing(self) -> bool:
        if not (self.available and self._opened):
            return False
        try:
            return self._send(f"status {ALIAS} mode") == "playing"
        except Exception:
            return False

    def stop(self) -> None:
        """Arrête la lecture et libère le fichier (indispensable avant de le supprimer)."""
        if self.available and self._opened:
            for cmd in (f"stop {ALIAS}", f"close {ALIAS}"):
                try:
                    self._send(cmd)
                except Exception:
                    pass
        self._opened = False
