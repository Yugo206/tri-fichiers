"""Lecture des vidéos et des musiques dans la fenêtre (ffpyplayer = FFmpeg + SDL).

Toutes les commandes vers le lecteur passent par son propre thread (le lecteur n'aime
pas être appelé depuis plusieurs threads à la fois). L'interface envoie des commandes
et lit des valeurs mises à jour par ce thread (position, durée, pause, dernière image).
`close()` libère le fichier : à appeler avant de le déplacer ou de le supprimer
(sinon Windows le considère « utilisé par un autre programme »).
"""

from __future__ import annotations

import logging
import queue
import threading
import time

log = logging.getLogger("trifichiers")

try:
    from ffpyplayer.player import MediaPlayer
    from ffpyplayer.tools import set_loglevel

    set_loglevel("quiet")
    AVAILABLE = True
except Exception:  # pragma: no cover - bibliothèque absente
    MediaPlayer = None
    AVAILABLE = False


class MediaController:
    def __init__(self) -> None:
        self.available = AVAILABLE
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._commands: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._frame = None
        self._new_frame = False
        self._box: tuple[int, int] | None = None
        self._reset_state()

    def _reset_state(self) -> None:
        self.has_video = False
        self.ended = False
        self.error: str | None = None
        self.path: str | None = None
        self._duration = 0.0
        self._position = 0.0
        self._paused = False
        self._frame = None
        self._new_frame = False

    # --- ouverture / fermeture ------------------------------------------------
    def open(self, path: str, *, video: bool, autoplay: bool, volume: float, muted: bool) -> None:
        self.close()
        if not self.available:
            raise RuntimeError("lecteur indisponible")
        self._reset_state()
        self.path = path
        self.has_video = video
        self._paused = not autoplay
        self._stop = threading.Event()
        self._commands = queue.Queue()
        self._thread = threading.Thread(
            target=self._run, args=(path, video, autoplay, volume, muted, self._stop, self._commands),
            name="lecteur", daemon=True)
        self._thread.start()

    def close(self) -> None:
        thread = self._thread
        self._thread = None
        self._stop.set()
        if thread is not None:
            thread.join(timeout=3)
        self.path = None

    @property
    def is_open(self) -> bool:
        return self._thread is not None

    # --- thread de lecture ---------------------------------------------------
    def _run(self, path, video, autoplay, volume, muted, stop: threading.Event, commands: queue.Queue) -> None:
        from PIL import Image

        # Sans lecture auto, on démarre quand même (son coupé) pour afficher la 1re image,
        # puis on met en pause dès qu'elle arrive.
        # Horloge « vidéo » : l'image ne se fige jamais, même si le son n'a pas pu démarrer
        # (pas de carte son, format audio exotique…).
        ff_opts = {"out_fmt": "rgb24", "paused": False, "sync": "video"}
        if not video:
            ff_opts["vn"] = True  # ignore la pochette intégrée aux MP3
        try:
            player = MediaPlayer(path, ff_opts=ff_opts)
        except Exception as exc:
            self.error = str(exc)
            return
        pause_after_first = not autoplay
        want_muted = muted
        try:
            player.set_volume(volume)
            player.set_mute(muted or not autoplay)
            if not autoplay and not video:
                player.set_pause(True)
                pause_after_first = False
                player.set_mute(muted)
            started = False
            got_frame = False
            size_applied = None
            estimate = 0.0
            last_tick = time.monotonic()
            while not stop.is_set():
                # commandes de l'interface
                while True:
                    try:
                        name, arg = commands.get_nowait()
                    except queue.Empty:
                        break
                    if name == "toggle":
                        if self.ended:
                            player.seek(0, relative=False, accurate=False)
                            self.ended = False
                            player.set_pause(False)
                        else:
                            player.toggle_pause()
                    elif name == "seek" and self._duration:
                        player.seek(arg * self._duration, relative=False, accurate=False)
                        estimate = arg * self._duration
                        self.ended = False
                    elif name == "volume":
                        player.set_volume(arg)
                    elif name == "mute":
                        want_muted = arg
                        player.set_mute(arg)

                frame, val = player.get_frame()
                started = True
                if val == "eof":
                    self.ended = True
                elif frame is not None:
                    got_frame = True
                    self.ended = False
                    img, _pts = frame
                    try:
                        w, h = img.get_size()
                        stride = img.get_linesizes()[0]
                        data = bytes(img.to_bytearray()[0])
                        pil = Image.frombuffer("RGB", (w, h), data, "raw", "RGB", stride, 1)
                    except Exception:
                        pil = None
                    if pil is not None:
                        with self._lock:
                            self._frame = pil
                            self._new_frame = True
                    if pause_after_first:
                        pause_after_first = False
                        player.set_pause(True)
                        player.set_mute(want_muted)

                # informations pour l'interface
                if started:
                    meta = player.get_metadata()
                    if not self._duration:
                        self._duration = float(meta.get("duration") or 0)
                    self._paused = bool(player.get_pause())
                    now = time.monotonic()
                    if not self._paused and not self.ended:
                        estimate += now - last_tick
                    last_tick = now
                    # get_pts() plante s'il est appelé avant que le flux soit prêt.
                    pts = player.get_pts() if (got_frame or (not video and self._duration)) else 0
                    if pts and pts > 0:
                        estimate = float(pts)
                    if self._duration:
                        estimate = min(estimate, self._duration)
                    self._position = estimate
                    if video and self._box:
                        target = self._fit(meta.get("src_vid_size"))
                        if target and target != size_applied:
                            player.set_size(*target)
                            size_applied = target

                delay = val if isinstance(val, (int, float)) and val > 0 else 0.01
                stop.wait(min(delay, 0.03))
        except Exception as exc:
            self.error = str(exc)
            log.warning("lecture interrompue : %s", exc)
        finally:
            try:
                player.close_player()
            except Exception:
                pass

    def _fit(self, src_size):
        if not src_size or not src_size[0] or not src_size[1]:
            return None
        sw, sh = src_size
        bw, bh = self._box
        scale = min(bw / sw, bh / sh, 1.0)
        return max(2, int(sw * scale)) // 2 * 2, max(2, int(sh * scale)) // 2 * 2

    # --- commandes (depuis l'interface) --------------------------------------
    def set_box(self, width: int, height: int) -> None:
        """Taille maximale d'affichage (les images sont réduites par FFmpeg)."""
        if width > 10 and height > 10:
            self._box = (width, height)

    def take_frame(self):
        """Renvoie la nouvelle image si elle a changé depuis le dernier appel, sinon None."""
        with self._lock:
            if not self._new_frame:
                return None
            self._new_frame = False
            return self._frame

    def last_frame(self):
        with self._lock:
            return self._frame

    def toggle_pause(self) -> None:
        if self.is_open:
            self._paused = not self._paused
            self._commands.put(("toggle", None))

    def seek_fraction(self, fraction: float) -> None:
        if self.is_open:
            fraction = max(0.0, min(1.0, fraction))
            self._position = fraction * self._duration
            self._commands.put(("seek", fraction))

    def set_volume(self, volume: float) -> None:
        if self.is_open:
            self._commands.put(("volume", volume))

    def set_muted(self, muted: bool) -> None:
        if self.is_open:
            self._commands.put(("mute", muted))

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def position(self) -> float:
        return self._duration if self.ended and self._duration else self._position


def wait_first_frame(controller: MediaController, timeout: float = 5.0):
    """Utilitaire (tests / auto-test) : attend la première image décodée."""
    end = time.time() + timeout
    while time.time() < end:
        frame = controller.last_frame()
        if frame is not None:
            return frame
        time.sleep(0.02)
    return None
