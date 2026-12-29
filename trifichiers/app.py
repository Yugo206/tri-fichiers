"""Interface graphique (Tkinter)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import traceback
from concurrent.futures import Future, ThreadPoolExecutor
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from . import APP_NAME, __version__
from .actions import TRASH_FOLDER_NAME, ActionError, check_file_name
from .duplicates import Cancelled, DuplicateIndex, find_duplicate_groups
from .imageedit import can_rotate_file, rotate_file
from .logsetup import log_path, setup_logging
from .media import MediaController
from .onboarding import SetupWizard
from .previews import Preview, build_preview, format_duration
from .progress import PROGRESS_FILENAME, ProgressStore
from .scanner import CATEGORY_LABELS, FileItem, human_size, norm, scan_folder
from .session import FOLDER_TRASH, KEEP_MOVE, MOVE, PERMANENT, RENAME, SKIP, TRASH, SortSession
from .settings import (CATEGORY_KEYS, MAX_FAVORITES, ORGANIZE_MODES, SORT_ORDERS, candidate_paths,
                       load_settings, save_settings)
from .installation import add_to_linux_menu, appimage, mac_app_misplaced, register_running, uses_user_folder
from .news import NewsTab
from .system import IS_MAC, IS_WINDOWS, MOD, MOD_EVENT, TRASH_NAME, clean_env
from .updater import create_updater, fetch_latest, is_newer
from .widgets import FONT_FAMILY, PALETTES, RoundButton, ScrollableFrame, SeekBar, pt

log = logging.getLogger("trifichiers")

PREFETCH_COUNT = 3
KEY_GUARD_SECONDS = 0.12
MEDIA_TICK_MS = 30
ZOOM_STEP = 1.25
MAX_PIXEL_ZOOM = 4.0  # agrandissement maximal par rapport aux pixels de l'aperçu

TYPE_NAMES = {"image": "Image", "video": "Vidéo", "audio": "Audio", "document": "Document", "other": "Fichier"}
CATEGORY_GLYPHS = {"image": "▣", "video": "▶", "audio": "♪", "document": "≣", "other": "◆"}


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, relative)


def open_with_default_app(path: str) -> None:
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    elif IS_MAC:
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path], env=clean_env())


def show_in_file_manager(path: str) -> None:
    if IS_WINDOWS:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    elif IS_MAC:
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)], env=clean_env())


def plural(n: int, word: str, plural_word: str | None = None) -> str:
    """plural(2, "gardé") -> « 2 gardés »."""
    return f"{n} {word if n <= 1 else (plural_word or word + 's')}"


def short_path(path: str, limit: int = 60) -> str:
    return path if len(path) <= limit else "…" + path[-(limit - 1):]


class TriFichiersApp:
    def __init__(self, root: tk.Tk, initial_folder: str | None = None, *, check_updates: bool = True) -> None:
        self.root = root
        setup_logging()
        log.info("démarrage de %s %s %s (%s)", APP_NAME, __version__, "installé" if uses_user_folder() else "portable",
                 getattr(sys, "_MEIPASS", "code source"))
        register_running()
        self.settings = load_settings()
        self.media = MediaController()
        self.updater = create_updater()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="apercu")
        self.session: SortSession | None = None
        self.preview_cache: dict[tuple[str, float], Future] = {}
        self.current_preview: Preview | None = None
        self.current_item: FileItem | None = None
        self.palette = PALETTES[self.settings.theme]
        self._photo = None
        self._fitted_size = None
        self._display_token = 0
        self._status_job = None
        self._resize_job = None
        self._media_job = None
        self._progress_job = None
        self._last_action_time = 0.0
        self._keys_down: dict[str, float] = {}
        self._permanent_ok_for: str | None = None
        self._scan_future: Future | None = None
        self._banners: dict[str, tuple] = {}
        self._last_error_time = 0.0
        self._update_state = ""
        # zoom / rotation de la photo affichée
        self._rotation = 0
        self._zoom = 1.0
        self._view_center: tuple[float, float] | None = None
        self._drag_from: tuple[int, int, float, float] | None = None
        self._rotated_cache: tuple | None = None
        self._anim_image = None  # image en cours d'un GIF animé
        self._anim_paused = False
        # doublons
        self.duplicates = DuplicateIndex()
        self._dup_cancel: threading.Event | None = None
        self._path_moves: list[tuple[str, str]] = []
        self._upcoming_names: list[str] = []

        root.title(APP_NAME)
        root.minsize(900, 600)
        root.report_callback_exception = self._on_tk_error
        self._set_icon()
        self._apply_ttk_theme()
        self._build_ui()
        self.apply_theme()
        self._bind_keys()
        self._restore_geometry()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if IS_MAC:
            root.createcommand("::tk::mac::Quit", self.on_close)  # Cmd+Q
            root.createcommand("::tk::mac::OpenDocument", self._on_mac_open)  # dossier glissé sur l'icône
        self.refresh()
        self.wizard: SetupWizard | None = None
        open_initial = (lambda: self.open_folder(initial_folder)) if initial_folder else None
        self._announce_new_version(initial_folder is not None)
        if not self.settings.setup_done:
            self.wizard = SetupWizard(self, on_done=open_initial)
        elif open_initial:
            root.after(100, open_initial)
        if check_updates:
            root.after(1500, self._start_update_check)
        if mac_app_misplaced():
            self.show_banner("applications", "Glisse Tri Fichiers dans le dossier Applications : sans cela, "
                                             "il ne peut pas se mettre à jour.")

    def _on_mac_open(self, *paths) -> None:
        folder = next((p for p in paths if os.path.isdir(p)), None)
        if folder and self.wizard is None:
            self.open_folder(folder)

    # ------------------------------------------------------------ erreurs --
    def _on_tk_error(self, exc_type, exc, tb) -> None:
        log.error("erreur inattendue :\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
        now = time.monotonic()
        if now - self._last_error_time < 5:
            return
        self._last_error_time = now
        where = log_path()
        messagebox.showwarning(
            APP_NAME,
            "Un problème inattendu est survenu, mais tes fichiers ne risquent rien et le programme continue.\n\n"
            f"Détail : {exc}" + (f"\n\nLe détail est noté dans le journal :\n{where}" if where else ""),
            parent=self.root,
        )
        try:
            self.refresh()
        except Exception:
            pass

    # ------------------------------------------------------------------ UI --
    def _set_icon(self) -> None:
        try:
            if IS_WINDOWS:
                icon = resource_path(os.path.join("assets", "icon.ico"))
                self.root.iconbitmap(default=icon)  # les fenêtres à venir
                self.root.iconbitmap(icon)  # celle-ci, déjà créée
            elif not IS_MAC:  # sur Mac, l'icône vient de l'application elle-même
                self._icon_img = tk.PhotoImage(file=resource_path(os.path.join("assets", "icon.png")))
                self.root.iconphoto(True, self._icon_img)
        except Exception as exc:
            log.warning("icône de la fenêtre : %s", exc)

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=(8, 10))
        self.tab_sort = ttk.Frame(self.notebook, padding=(14, 12, 14, 8))
        self.tab_settings = ScrollableFrame(self.notebook, padding=(10, 8, 0, 0))
        self.notebook.add(self.tab_sort, text="   Tri   ")
        self.tab_news = NewsTab(self.notebook, on_close=lambda: self.notebook.select(self.tab_sort))
        self.notebook.add(self.tab_settings, text="   Paramètres   ")
        self.notebook.add(self.tab_news, text="   Quoi de neuf ?   ")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        # Un clic sur un onglet lui donnerait le clavier : ← et → changeraient d'onglet au lieu de trier.
        self.notebook.configure(takefocus=False)
        self.notebook.bind("<FocusIn>", lambda e: self.root.focus_set())
        for key in ("<Left>", "<Right>"):
            self.root.unbind_class("TNotebook", key)
        self._build_sort_tab()
        self._build_settings_tab(self.tab_settings.inner)

    def _build_sort_tab(self) -> None:
        tab = self.tab_sort
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)

        # --- barre du haut
        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Button(top, text="Ouvrir un dossier…", command=self.choose_folder,
                   takefocus=False).grid(row=0, column=0, rowspan=2, padx=(0, 14), sticky="w")
        self.folder_title = ttk.Label(top, text="", style="Heading.TLabel", anchor="w")
        self.folder_title.grid(row=0, column=1, sticky="ew")
        self.folder_path = ttk.Label(top, text="", style="Small.TLabel", anchor="w")
        self.folder_path.grid(row=1, column=1, sticky="ew")
        self.progress_label = ttk.Label(top, text="", style="Muted.TLabel", anchor="e")
        self.progress_label.grid(row=0, column=2, sticky="e")
        self.progressbar = ttk.Progressbar(top, length=220, maximum=100)
        self.progressbar.grid(row=1, column=2, sticky="e", pady=(4, 0))

        # --- bandeau d'information (mise à jour, reprise…)
        self.banner = tk.Frame(tab, bd=0, highlightthickness=0)
        self.banner_label = tk.Label(self.banner, text="", anchor="w", justify="left", font=(FONT_FAMILY, pt(10)))
        self.banner_label.pack(side="left", padx=(12, 8), pady=7)
        self.banner_close = tk.Label(self.banner, text="✕", cursor="hand2", font=(FONT_FAMILY, pt(10)))
        self.banner_close.pack(side="right", padx=(4, 10))
        self.banner_close.bind("<Button-1>", lambda e: self._close_banner())
        self.banner_buttons = tk.Frame(self.banner, bd=0)
        self.banner_buttons.pack(side="right")

        # --- zone centrale : aperçu + informations
        middle = ttk.Frame(tab)
        middle.grid(row=2, column=0, sticky="nsew", pady=(12, 0))
        middle.columnconfigure(0, weight=1)
        middle.rowconfigure(0, weight=1)

        self.preview_area = ttk.Frame(middle)
        self.preview_area.grid(row=0, column=0, sticky="nsew", padx=(0, 18))
        self.preview_area.columnconfigure(0, weight=1)
        self.preview_area.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(self.preview_area, highlightthickness=0, bd=0)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<Double-Button-1>", lambda e: self.open_current())
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda e: self._end_drag())
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.zoom(ZOOM_STEP, e.x, e.y))
        self.canvas.bind("<Button-5>", lambda e: self.zoom(1 / ZOOM_STEP, e.x, e.y))

        self.text_frame = ttk.Frame(self.preview_area)
        self.text_frame.columnconfigure(0, weight=1)
        self.text_frame.rowconfigure(0, weight=1)
        self.text = tk.Text(self.text_frame, wrap="word", relief="flat", bd=0, padx=18, pady=14,
                            font=(FONT_FAMILY, pt(11)), state="disabled", takefocus=False)
        self.text.grid(row=0, column=0, sticky="nsew")
        text_scroll = ttk.Scrollbar(self.text_frame, orient="vertical", command=self.text.yview)
        text_scroll.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=text_scroll.set)

        # Taille demandée non nulle : sinon Tk peut ne jamais afficher ce cadre (contenu placé avec place()).
        self.message_frame = ttk.Frame(self.preview_area, width=400, height=300)

        # barre de lecture (vidéo / musique)
        self.media_bar = ttk.Frame(self.preview_area)
        self.media_bar.columnconfigure(2, weight=1)
        self.btn_play = RoundButton(self.media_bar, "❚❚", command=self.toggle_play, width=46, height=34,
                                    font_size=11)
        self.btn_play.grid(row=0, column=0, padx=(0, 10))
        self.time_label = ttk.Label(self.media_bar, text="0:00 / 0:00", style="Muted.TLabel", width=13)
        self.time_label.grid(row=0, column=1)
        self.seekbar = SeekBar(self.media_bar, on_seek=self.seek_media)
        self.seekbar.grid(row=0, column=2, sticky="ew", padx=8)
        self.btn_mute = RoundButton(self.media_bar, "Son activé", command=self.toggle_mute, width=118,
                                    height=34, font_size=9)
        self.btn_mute.grid(row=0, column=3, padx=(8, 0))

        # panneau d'informations
        info = self.info_panel = ttk.Frame(middle, width=290)
        info.bind("<Configure>", lambda e: self._fit_info_panel())
        info.grid(row=0, column=1, sticky="ns")
        info.grid_propagate(False)
        info.columnconfigure(0, weight=1)
        info.rowconfigure(6, weight=1)
        self.name_label = ttk.Label(info, text="", style="Title.TLabel", wraplength=280, justify="left")
        self.name_label.grid(row=0, column=0, sticky="w")
        self.subtitle_label = ttk.Label(info, text="", style="Muted.TLabel", wraplength=280, justify="left")
        self.subtitle_label.grid(row=1, column=0, sticky="w", pady=(2, 14))
        self.details_frame = ttk.Frame(info)
        self.details_frame.grid(row=2, column=0, sticky="new")
        self.details_frame.columnconfigure(1, weight=1)
        self.badges_frame = ttk.Frame(info)
        self.badges_frame.grid(row=3, column=0, sticky="ew")
        self.badges_frame.columnconfigure(0, weight=1)
        self.links = links = ttk.Frame(info)
        links.grid(row=4, column=0, sticky="ew", pady=(16, 0))
        links.columnconfigure(0, weight=1)
        links.columnconfigure(1, weight=1)
        self.btn_open = ttk.Button(links, text="Ouvrir", command=self.open_current, takefocus=False)
        self.btn_open.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.btn_show = ttk.Button(links, text="Voir dans le dossier", command=self.show_current_in_folder,
                                   takefocus=False)
        self.btn_show.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self.warning_label = ttk.Label(info, text="", style="Warning.TLabel", wraplength=280, justify="left")
        self.warning_label.grid(row=5, column=0, sticky="w", pady=(16, 0))
        self.hint_label = ttk.Label(info, text="", style="Small.TLabel", wraplength=280, justify="left")
        self.hint_label.grid(row=7, column=0, sticky="sw", pady=(0, 12))
        self.upcoming_label = ttk.Label(info, text="", style="Small.TLabel", wraplength=280, justify="left")
        self.upcoming_label.grid(row=8, column=0, sticky="sw")

        # --- barre d'actions
        bottom = ttk.Frame(tab)
        bottom.grid(row=3, column=0, sticky="ew", pady=(14, 0))
        bottom.columnconfigure(0, weight=1, uniform="cote")
        bottom.columnconfigure(2, weight=1, uniform="cote")
        self.btn_undo = RoundButton(bottom, "Annuler", f"{MOD}+Z", command=self.do_undo, width=118,
                                    height=58, font_size=10)
        self.btn_undo.grid(row=0, column=0, sticky="w")
        actions = ttk.Frame(bottom)
        actions.grid(row=0, column=1)
        self.btn_delete = RoundButton(actions, "Supprimer", "←", command=self.do_delete, accent="delete")
        self.btn_skip = RoundButton(actions, "Passer", "↓", command=self.do_skip, accent="skip")
        self.btn_move = RoundButton(actions, "Ranger…", "↑  ou  1 à 9", command=self.open_move_menu, accent="move")
        self.btn_keep = RoundButton(actions, "Garder", "→", command=self.do_keep, accent="keep")
        for i, btn in enumerate((self.btn_delete, self.btn_skip, self.btn_move, self.btn_keep)):
            btn.grid(row=0, column=i, padx=6)
        self.round_buttons = [self.btn_undo, self.btn_delete, self.btn_skip, self.btn_move, self.btn_keep,
                              self.btn_play, self.btn_mute]

        status_row = ttk.Frame(tab)
        status_row.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        status_row.columnconfigure(0, weight=1)
        self.status_label = ttk.Label(status_row, text="", style="Small.TLabel", anchor="w")
        self.status_label.grid(row=0, column=0, sticky="ew")
        self.stats_label = ttk.Label(status_row, text="", style="Small.TLabel", anchor="e")
        self.stats_label.grid(row=0, column=1, sticky="e")

        self.move_menu = tk.Menu(self.root, tearoff=0)

    # ---------------------------------------------------- onglet réglages --
    def _section(self, parent, row: int, col: int, title: str) -> ttk.Frame:
        box = ttk.Frame(self._settings_columns[col])
        box.grid(row=row, column=0, sticky="new", pady=(0, 24))
        box.columnconfigure(0, weight=1)
        ttk.Label(box, text=title, style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        body = ttk.Frame(box)
        body.grid(row=1, column=0, sticky="ew", padx=(2, 0))
        body.columnconfigure(0, weight=1)
        return body

    def _build_settings_tab(self, tab) -> None:
        s = self.settings
        tab.columnconfigure(0, weight=1, uniform="col")
        tab.columnconfigure(1, weight=1, uniform="col")
        self._settings_columns = []
        for col in (0, 1):
            frame = ttk.Frame(tab)
            frame.grid(row=0, column=col, sticky="new", padx=(0, 28) if col == 0 else (0, 0))
            frame.columnconfigure(0, weight=1)
            self._settings_columns.append(frame)

        self.var_keep_action = tk.StringVar(value=s.keep_action)
        self.var_keep_folder = tk.StringVar(value=s.keep_folder)
        self.var_organize = tk.StringVar(value=ORGANIZE_MODES[s.organize_by])
        self.var_confirm = tk.BooleanVar(value=s.confirm_delete)
        self.var_no_trash = tk.StringVar(value=s.no_trash_action)
        self.var_subfolders = tk.BooleanVar(value=s.include_subfolders)
        self.var_hidden = tk.BooleanVar(value=s.include_hidden)
        self.var_group = tk.BooleanVar(value=s.group_by_type)
        self.var_categories = {c: tk.BooleanVar(value=c in s.categories) for c in CATEGORY_KEYS}
        self.var_sort = tk.StringVar(value=SORT_ORDERS[s.sort_order])
        self.var_autoplay = tk.BooleanVar(value=s.autoplay)
        self.var_start_muted = tk.BooleanVar(value=s.muted)
        self.var_theme = tk.StringVar(value=s.theme)
        self.var_auto_update = tk.BooleanVar(value=s.auto_update)
        self.var_duplicates = tk.BooleanVar(value=s.detect_duplicates)
        self.var_bad_photos = tk.BooleanVar(value=s.detect_bad_photos)

        # ---- colonne gauche
        files = self._section(tab, 0, 0, "Fichiers à trier")
        ttk.Checkbutton(files, text="Inclure les sous-dossiers", variable=self.var_subfolders,
                        command=self.on_filters_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(files, text="Inclure les fichiers cachés", variable=self.var_hidden,
                        command=self.on_filters_changed).grid(row=1, column=0, sticky="w", pady=2)
        ttk.Label(files, text="Types de fichiers, dans l'ordre où ils sont proposés :",
                  style="Muted.TLabel").grid(row=2, column=0, sticky="w", pady=(12, 4))
        self.order_frame = ttk.Frame(files)
        self.order_frame.grid(row=3, column=0, sticky="ew")
        self._build_order_rows()
        ttk.Checkbutton(files, text="Regrouper par type (sinon tout est mélangé)", variable=self.var_group,
                        command=self.on_filters_changed).grid(row=4, column=0, sticky="w", pady=(8, 2))
        sort_row = ttk.Frame(files)
        sort_row.grid(row=5, column=0, sticky="w", pady=(8, 0))
        ttk.Label(sort_row, text="Ordre :").grid(row=0, column=0, padx=(0, 10))
        sort_box = ttk.Combobox(sort_row, textvariable=self.var_sort, values=list(SORT_ORDERS.values()),
                                state="readonly", width=30)
        sort_box.grid(row=0, column=1)
        sort_box.bind("<<ComboboxSelected>>", lambda e: self.on_filters_changed())

        play = self._section(tab, 1, 0, "Vidéos et musiques")
        ttk.Checkbutton(play, text="Lancer la lecture automatiquement", variable=self.var_autoplay,
                        command=self.on_settings_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(play, text="Son coupé par défaut", variable=self.var_start_muted,
                        command=self.on_mute_setting_changed).grid(row=1, column=0, sticky="w", pady=2)

        helpers = self._section(tab, 2, 0, "Aide au tri")
        ttk.Checkbutton(helpers, text="Signaler les doublons (fichiers identiques)", variable=self.var_duplicates,
                        command=self.on_duplicates_setting_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Checkbutton(helpers, text="Signaler les photos floues ou très sombres", variable=self.var_bad_photos,
                        command=self.on_bad_photos_setting_changed).grid(row=1, column=0, sticky="w", pady=2)

        look = self._section(tab, 3, 0, "Apparence")
        ttk.Radiobutton(look, text="Sombre", value="dark", variable=self.var_theme,
                        command=self.on_theme_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Radiobutton(look, text="Clair", value="light", variable=self.var_theme,
                        command=self.on_theme_changed).grid(row=1, column=0, sticky="w", pady=2)
        ttk.Button(look, text="Refaire la configuration de départ", command=self.start_wizard).grid(
            row=2, column=0, sticky="w", pady=(10, 0))

        # ---- colonne droite
        keep = self._section(tab, 0, 1, "Bouton « Garder »")
        ttk.Radiobutton(keep, text="Laisser le fichier à sa place", value="stay", variable=self.var_keep_action,
                        command=self.on_settings_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Radiobutton(keep, text="Le déplacer dans ce dossier :", value="move", variable=self.var_keep_action,
                        command=self.on_settings_changed).grid(row=1, column=0, sticky="w", pady=2)
        folder_row = ttk.Frame(keep)
        folder_row.grid(row=2, column=0, sticky="ew", pady=(4, 0), padx=(28, 0))
        folder_row.columnconfigure(0, weight=1)
        ttk.Entry(folder_row, textvariable=self.var_keep_folder, state="readonly").grid(row=0, column=0, sticky="ew")
        ttk.Button(folder_row, text="Choisir…", command=self.choose_keep_folder).grid(row=0, column=1, padx=(8, 0))

        move = self._section(tab, 1, 1, "Bouton « Ranger » : dossiers favoris")
        self.favorites_frame = ttk.Frame(move)
        self.favorites_frame.grid(row=0, column=0, sticky="ew")
        self.favorites_frame.columnconfigure(1, weight=1)
        ttk.Button(move, text="Ajouter un dossier…", command=self.add_favorite).grid(
            row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Label(move, text="Classer automatiquement dans des sous-dossiers\n(pour « Ranger » et « Garder et déplacer ») :",
                  style="Muted.TLabel", justify="left").grid(row=2, column=0, sticky="w", pady=(14, 4))
        organize_box = ttk.Combobox(move, textvariable=self.var_organize, values=list(ORGANIZE_MODES.values()),
                                    state="readonly", width=40)
        organize_box.grid(row=3, column=0, sticky="w")
        organize_box.bind("<<ComboboxSelected>>", lambda e: self.on_settings_changed())
        self._build_favorite_rows()

        delete = self._section(tab, 2, 1, "Bouton « Supprimer »")
        ttk.Label(delete, text=f"Les fichiers vont dans {TRASH_NAME} (récupérables).",
                  style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(delete, text="Demander confirmation à chaque fois", variable=self.var_confirm,
                        command=self.on_settings_changed).grid(row=1, column=0, sticky="w", pady=(8, 2))
        ttk.Label(delete, text="Clé USB ou lecteur réseau (pas de Corbeille) :").grid(
            row=2, column=0, sticky="w", pady=(10, 2))
        ttk.Radiobutton(delete, text=f"Mettre de côté dans « {TRASH_FOLDER_NAME} » (conseillé)",
                        value="folder", variable=self.var_no_trash, command=self.on_settings_changed).grid(
            row=3, column=0, sticky="w", pady=2)
        ttk.Radiobutton(delete, text="Supprimer définitivement", value="permanent", variable=self.var_no_trash,
                        command=self.on_settings_changed).grid(row=4, column=0, sticky="w", pady=2)

        about = self._section(tab, 3, 1, "Mises à jour")
        ttk.Checkbutton(about, text="Mettre à jour automatiquement", variable=self.var_auto_update,
                        command=self.on_settings_changed).grid(row=0, column=0, sticky="w", pady=2)
        row = ttk.Frame(about)
        row.grid(row=1, column=0, sticky="w", pady=(8, 0))
        ttk.Button(row, text="Vérifier maintenant", command=lambda: self._start_update_check(manual=True)).grid(
            row=0, column=0)
        ttk.Button(row, text="Ouvrir le journal", command=self.open_log).grid(row=0, column=1, padx=(8, 0))
        self.version_label = ttk.Label(about, text=f"Version {__version__}", style="Muted.TLabel")
        self.version_label.grid(row=2, column=0, sticky="w", pady=(8, 0))
        if appimage():
            ttk.Button(about, text="Ajouter au menu des applications", command=self.add_to_menu).grid(
                row=3, column=0, sticky="w", pady=(8, 0))

        ttk.Label(tab, text="Les réglages sont enregistrés automatiquement.", style="Small.TLabel").grid(
            row=1, column=0, columnspan=2, sticky="w")

    def _build_order_rows(self) -> None:
        for child in self.order_frame.winfo_children():
            child.destroy()
        order = self.settings.category_order
        for i, key in enumerate(order):
            ttk.Label(self.order_frame, text=f"{i + 1}.", style="Muted.TLabel", width=3).grid(row=i, column=0)
            ttk.Checkbutton(self.order_frame, text=CATEGORY_LABELS[key], variable=self.var_categories[key],
                            command=self.on_filters_changed).grid(row=i, column=1, sticky="w", pady=1)
            up = ttk.Button(self.order_frame, text="▲", width=3, command=lambda k=key: self.move_category(k, -1))
            down = ttk.Button(self.order_frame, text="▼", width=3, command=lambda k=key: self.move_category(k, 1))
            up.grid(row=i, column=2, padx=(16, 2), pady=1)
            down.grid(row=i, column=3, pady=1)
            if i == 0:
                up.state(["disabled"])
            if i == len(order) - 1:
                down.state(["disabled"])
        self.order_frame.columnconfigure(1, minsize=170)

    def move_category(self, key: str, delta: int) -> None:
        order = self.settings.category_order
        i = order.index(key)
        j = i + delta
        if 0 <= j < len(order):
            order[i], order[j] = order[j], order[i]
            self._build_order_rows()
            self.on_filters_changed()

    def _build_favorite_rows(self) -> None:
        for child in self.favorites_frame.winfo_children():
            child.destroy()
        favorites = self.settings.favorite_folders
        if not favorites:
            ttk.Label(self.favorites_frame, text="Aucun dossier pour l'instant. Ajoute les dossiers où tu ranges\n"
                                                 "souvent tes fichiers (ex. « Vacances », « Papiers »).",
                      style="Muted.TLabel", justify="left").grid(row=0, column=0, columnspan=3, sticky="w")
        for i, folder in enumerate(favorites):
            ttk.Label(self.favorites_frame, text=f"{i + 1}", style="Strong.TLabel", width=2).grid(
                row=i, column=0, sticky="w", pady=2)
            ttk.Label(self.favorites_frame, text=short_path(folder, 46)).grid(row=i, column=1, sticky="w", pady=2)
            ttk.Button(self.favorites_frame, text="Retirer", width=7,
                       command=lambda f=folder: self.remove_favorite(f)).grid(row=i, column=2, padx=(8, 0), pady=2)
        self._rebuild_move_menu()

    # -------------------------------------------------------------- thème --
    def _apply_ttk_theme(self) -> None:
        theme = self.settings.theme
        style = ttk.Style(self.root)
        try:
            import sv_ttk

            sv_ttk.set_theme(theme)
        except Exception:
            style.theme_use("clam")
            style.configure("Accent.TButton")
        p = PALETTES[theme]
        style.configure("Muted.TLabel", foreground=p["muted"])
        style.configure("Small.TLabel", foreground=p["muted"], font=(FONT_FAMILY, pt(9)))
        style.configure("Warning.TLabel", foreground=p["delete"])
        style.configure("BadgeDelete.TLabel", foreground=p["delete"], font=(FONT_FAMILY, pt(10), "bold"))
        style.configure("BadgeMove.TLabel", foreground=p["move"], font=(FONT_FAMILY, pt(10), "bold"))
        style.configure("Link.TLabel", foreground=p["fill"], font=(FONT_FAMILY, pt(9), "underline"))
        style.configure("Title.TLabel", font=(FONT_FAMILY, pt(14), "bold"))
        style.configure("Heading.TLabel", font=(FONT_FAMILY, pt(12), "bold"))
        style.configure("Section.TLabel", font=(FONT_FAMILY, pt(12), "bold"))
        style.configure("Strong.TLabel", font=(FONT_FAMILY, pt(10), "bold"))
        style.configure("Big.TLabel", font=(FONT_FAMILY, pt(22), "bold"))
        style.configure("Glyph.TLabel", font=(FONT_FAMILY, pt(54)), foreground=p["faint"])
        style.configure("Body.TLabel", font=(FONT_FAMILY, pt(11)), foreground=p["muted"])
        self.root.configure(bg=p["bg"])

    def apply_theme(self) -> None:
        self._apply_ttk_theme()
        p = self.palette = PALETTES[self.settings.theme]
        self.canvas.configure(bg=p["bg"])
        self.text.configure(bg=p["text_bg"], fg=p["text"], insertbackground=p["text"],
                            selectbackground="#3d6fb4", selectforeground="white")
        for btn in self.round_buttons:
            btn.set_palette(p)
        self.seekbar.set_palette(p)
        self.tab_settings.set_background(p["bg"])
        self.tab_news.set_palette(p)
        self.banner.configure(bg=p["banner"])
        self.banner_buttons.configure(bg=p["banner"])
        self.banner_label.configure(bg=p["banner"], fg=p["text"])
        self.banner_close.configure(bg=p["banner"], fg=p["muted"])
        self.move_menu.configure(bg=p["surface"], fg=p["text"], activebackground=p["fill"],
                                 activeforeground="white", bd=0)
        self._render_banner()
        self._update_controls()

    # ---------------------------------------------------------- clavier ----
    def _bind_keys(self) -> None:
        bindings = {
            "<Right>": self.do_keep,
            "<Left>": self.do_delete,
            "<Delete>": self.do_delete,
            "<Down>": self.do_skip,
            "<Up>": self.open_move_menu,
            "<space>": self.toggle_play,
            f"<{MOD_EVENT}-z>": self.do_undo,
            f"<{MOD_EVENT}-Z>": self.do_undo,
            # sur Mac, cette touche s'appelle « supprimer »
            "<BackSpace>": self.do_delete if IS_MAC else self.do_undo,
            "<Return>": self.open_current,
            "<m>": self.toggle_mute,
            "<F2>": self.rename_current,
            "<r>": self.rotate_current,
            "<R>": self.rotate_current,
            "<plus>": lambda: self.zoom(ZOOM_STEP),
            "<KP_Add>": lambda: self.zoom(ZOOM_STEP),
            "<equal>": lambda: self.zoom(ZOOM_STEP),
            "<minus>": lambda: self.zoom(1 / ZOOM_STEP),
            "<KP_Subtract>": lambda: self.zoom(1 / ZOOM_STEP),
            "<Key-0>": self.reset_zoom,
            "<KP_0>": self.reset_zoom,
            "<Escape>": self.reset_zoom,
        }
        for n in range(1, 10):
            bindings[f"<Key-{n}>"] = lambda n=n: self.move_to_favorite(n - 1)
            bindings[f"<KP_{n}>"] = lambda n=n: self.move_to_favorite(n - 1)
        for sequence, handler in bindings.items():
            self.root.bind_all(sequence, lambda e, h=handler: self._on_shortcut(e, h))
        self.root.bind_all(f"<{MOD_EVENT}-o>", lambda e: self.choose_folder() if self.wizard is None else None)
        self.root.bind_all("<KeyRelease>", lambda e: self._keys_down.pop(e.keysym, None))

    def start_wizard(self) -> None:
        """Refait la configuration de départ (bouton des Paramètres)."""
        if self.wizard is None:
            self._stop_media()
            self.wizard = SetupWizard(self, on_done=self.refresh)

    def _on_shortcut(self, event, handler):
        if self.wizard is not None:
            return None
        if self.notebook.index("current") != 0:
            return None
        if isinstance(event.widget, (ttk.Entry, tk.Entry, ttk.Combobox)):
            return None
        toplevel = getattr(event.widget, "winfo_toplevel", None)
        if toplevel is not None and toplevel() is not self.root:
            return None  # fenêtre « Renommer » ouverte
        # Touche maintenue enfoncée : on ignore la répétition automatique pour éviter
        # de supprimer plusieurs fichiers d'un coup par accident.
        now = time.monotonic()
        last = self._keys_down.get(event.keysym)
        self._keys_down[event.keysym] = now
        if last is not None and now - last < 1.0:
            return "break"
        handler()
        return "break"

    # ---------------------------------------------------------- bandeau ----
    def show_banner(self, key: str, text: str, buttons=()) -> None:
        self._banners.pop(key, None)
        self._banners[key] = (text, buttons)
        self._render_banner()

    def hide_banner(self, key: str) -> None:
        if self._banners.pop(key, None) is not None:
            self._render_banner()

    def _close_banner(self) -> None:
        if self._banners:
            self._banners.pop(next(reversed(self._banners)))
            self._render_banner()

    def _render_banner(self) -> None:
        for child in self.banner_buttons.winfo_children():
            child.destroy()
        if not self._banners:
            self.banner.grid_remove()
            return
        text, buttons = self._banners[next(reversed(self._banners))]
        self.banner_label.configure(text=text)
        p = self.palette
        for label, command in buttons:
            lbl = tk.Label(self.banner_buttons, text=label, cursor="hand2", bg=p["banner"], fg=p["fill"],
                           font=(FONT_FAMILY, pt(10), "bold"))
            lbl.pack(side="left", padx=8)
            lbl.bind("<Button-1>", lambda e, c=command: c())
        self.banner.grid(row=1, column=0, sticky="ew", pady=(12, 0))

    # ---------------------------------------------------------- dossier ----
    def choose_folder(self) -> None:
        initial = self.settings.last_folder if os.path.isdir(self.settings.last_folder) else None
        folder = filedialog.askdirectory(parent=self.root, title="Choisis le dossier à trier", initialdir=initial)
        if folder:
            self.open_folder(folder)

    def _scan_options(self, root_folder: str) -> dict:
        s = self.settings
        exclude_dirs = [os.path.join(root_folder, TRASH_FOLDER_NAME)]
        if s.keep_action == "move" and s.keep_folder:
            exclude_dirs.append(s.keep_folder)
        exclude_dirs.extend(s.favorite_folders)
        exclude_files = [str(p) for p in candidate_paths()]
        exclude_files.append(os.path.join(root_folder, PROGRESS_FILENAME))
        if getattr(sys, "frozen", False):
            exclude_files.append(sys.executable)
        return dict(
            include_subfolders=s.include_subfolders,
            include_hidden=s.include_hidden,
            categories=list(s.categories),
            sort_order=s.sort_order,
            category_order=list(s.category_order),
            group_by_type=s.group_by_type,
            exclude_dirs=exclude_dirs,
            exclude_files=exclude_files,
        )

    def open_folder(self, folder: str, *, keep_session: bool = False) -> None:
        folder = os.path.abspath(folder)
        if not os.path.isdir(folder):
            messagebox.showerror(APP_NAME, f"Ce dossier est introuvable :\n{folder}\n\n"
                                           "S'il était sur une clé USB, vérifie qu'elle est branchée.",
                                 parent=self.root)
            return
        self._commit_rotation()
        self._stop_media()
        if self.session is not None and not keep_session:
            self.session.save_progress()
        if not keep_session:
            self.notebook.select(0)
        self.set_status("Recherche des fichiers…", sticky=True)
        self._scan_future = self.executor.submit(scan_folder, folder, **self._scan_options(folder))
        self._poll_scan(self._scan_future, folder, keep_session)

    def _poll_scan(self, future: Future, folder: str, keep_session: bool) -> None:
        if future is not self._scan_future:
            return  # un autre scan a été lancé entre-temps
        if not future.done():
            self.root.after(40, lambda: self._poll_scan(future, folder, keep_session))
            return
        try:
            items = future.result()
        except Exception as exc:
            self.set_status("")
            log.exception("lecture du dossier impossible")
            messagebox.showerror(APP_NAME, f"Impossible de lire le dossier :\n{exc}", parent=self.root)
            return
        if keep_session and self.session and norm(self.session.root_folder) == norm(folder):
            self.session.replace_items(items)
        else:
            self.session = SortSession(folder, items, self.settings, owner_hwnd=self._hwnd(),
                                       progress=ProgressStore(folder))
            self._permanent_ok_for = None
            log.info("dossier ouvert : %s (%d fichiers à trier, %d déjà triés)",
                     folder, len(self.session.items), self.session.resumed_count)
        self.preview_cache.clear()
        self._start_duplicate_search(items)
        self.settings.last_folder = folder
        save_settings(self.settings)
        name = os.path.basename(folder.rstrip("\\/")) or folder
        self.root.title(f"{name} — {APP_NAME}")
        self.folder_title.configure(text=name)
        self.folder_path.configure(text=short_path(folder, 90))
        n = len(self.session.items)
        self.set_status(f"{n} fichier{'s' if n > 1 else ''} à trier." if n else "")
        resumed = self.session.resumed_count
        if resumed and not keep_session:
            self.show_banner(
                "resume",
                f"Reprise du tri : {resumed} fichier{'s' if resumed > 1 else ''} déjà trié{'s' if resumed > 1 else ''} "
                f"{'sont masqués' if resumed > 1 else 'est masqué'}.",
                [("Tout revoir", self.restart_folder)],
            )
        elif not keep_session:
            self.hide_banner("resume")
        self.refresh()

    def restart_folder(self) -> None:
        """Oublie les fichiers déjà triés de ce dossier et recommence."""
        if self.session is None:
            return
        if not messagebox.askyesno(APP_NAME, "Revoir tous les fichiers de ce dossier, y compris ceux déjà triés ?",
                                   parent=self.root):
            return
        store = self.session.progress or ProgressStore(self.session.root_folder)
        store.clear()
        store.save()
        self.hide_banner("resume")
        self.open_folder(self.session.root_folder)

    def _hwnd(self) -> int:
        if not IS_WINDOWS:
            return 0
        try:
            return int(self.root.wm_frame(), 16)
        except Exception:
            return 0

    # ---------------------------------------------------------- affichage --
    def refresh(self) -> None:
        """Met à jour tout l'écran de tri selon l'état de la session."""
        self._stop_media()
        session = self.session
        if session is None:
            self._show_welcome()
        elif session.finished:
            self._show_finished()
        else:
            self._show_item(session.current)
        self._update_progress()
        self._update_controls()
        self._prefetch()

    def _update_progress(self) -> None:
        s = self.session
        if s is None:
            self.progress_label.configure(text="")
            self.progressbar.configure(value=0)
            self.stats_label.configure(text="")
            self.folder_title.configure(text="")
            self.folder_path.configure(text="")
            return
        total = s.total
        done = min(s.index, total)
        remaining = total - done
        self.progress_label.configure(
            text=(f"{done + 1} sur {total}  ·  reste {remaining}" if not s.finished else f"{total} sur {total}")
            if total else "")
        self.progressbar.configure(value=(done / total * 100) if total else 0)
        st = s.stats
        parts = [plural(st.kept, "gardé")]
        if st.moved:
            parts.append(plural(st.moved, "rangé"))
        parts.append(plural(st.deleted, "supprimé"))
        if st.skipped:
            parts.append(plural(st.skipped, "passé"))
        text = "  ·  ".join(parts) if st.total else ""
        if st.freed_bytes:
            text += f"  ·  {human_size(st.freed_bytes)} libérés"
        self.stats_label.configure(text=text)

    def _update_controls(self) -> None:
        has_item = self.session is not None and not self.session.finished
        keep_text = "Garder et ranger" if self.settings.keep_action == "move" else "Garder"
        self.btn_keep.set_text(keep_text)
        for btn in (self.btn_keep, self.btn_delete, self.btn_skip, self.btn_move):
            btn.set_enabled(has_item)
        self.btn_undo.set_enabled(bool(self.session and self.session.can_undo))
        if has_item:
            self.links.grid()
        else:
            self.links.grid_remove()
        if self.session is not None and self.session.total:
            self.progressbar.grid()
        else:
            self.progressbar.grid_remove()
        warning = ""
        if has_item:
            mode = self.session.delete_mode()
            if mode == FOLDER_TRASH:
                warning = (f"Clé USB : « Supprimer » met les fichiers de côté dans le dossier "
                           f"« {TRASH_FOLDER_NAME} ».")
            elif mode == PERMANENT:
                warning = "Clé USB : « Supprimer » efface définitivement le fichier."
            self._upcoming_names = [it.name for it in self.session.upcoming(3)]
        else:
            self._upcoming_names = []
        self.warning_label.configure(text=warning)
        self._fit_info_panel()

    def _fit_info_panel(self) -> None:
        """Raccourcit la liste « Ensuite » quand la place manque (petits écrans)."""
        panel, names = self.info_panel, self._upcoming_names
        used = 0
        for child in panel.grid_slaves():
            if child is not self.upcoming_label:
                pad = child.grid_info()["pady"]
                used += child.winfo_reqheight() + (sum(pad) if isinstance(pad, tuple) else 2 * int(pad))
        for count in range(len(names), -1, -1):
            text = "Ensuite :\n" + "\n".join(names[:count]) if count else ""
            self.upcoming_label.configure(text=text)
            if not count or used + self.upcoming_label.winfo_reqheight() <= panel.winfo_height():
                break

    def _show_only(self, widget) -> None:
        for w in (self.canvas, self.text_frame, self.message_frame):
            if w is not widget:
                w.grid_remove()
        widget.grid(row=0, column=0, sticky="nsew")

    def _relative_folder(self, item: FileItem) -> str:
        if self.session is None:
            return item.folder
        try:
            rel = os.path.relpath(item.folder, self.session.root_folder)
        except ValueError:
            return item.folder
        return "(dossier principal)" if rel == "." else rel

    def _set_details(self, item: FileItem | None, details: list[tuple[str, str]]) -> None:
        for child in self.details_frame.winfo_children():
            child.destroy()
        if item is None:
            self.name_label.configure(text="")
            self.subtitle_label.configure(text="")
            self._set_badges(None)
            self.hint_label.configure(text="")
            return
        self.name_label.configure(text=item.name)
        ext = item.extension.lstrip(".").upper() or "sans extension"
        self.subtitle_label.configure(text=f"{TYPE_NAMES.get(item.category, 'Fichier')}  ·  {ext}  ·  "
                                           f"{human_size(item.size)}")
        rows = [(k, v) for k, v in details if k not in ("Type", "Taille", "Dossier")]
        rows.append(("Dossier", self._relative_folder(item)))
        for row, (label, value) in enumerate(rows):
            ttk.Label(self.details_frame, text=label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, 12), pady=3)
            ttk.Label(self.details_frame, text=value, wraplength=180, justify="left").grid(
                row=row, column=1, sticky="nw", pady=3)
        self._set_badges(item)
        if item.category == "image":
            pause = "   ·   Espace : pause" if self.current_preview and self.current_preview.animated else ""
            self.hint_label.configure(text=f"Molette ou + / − : zoom   ·   R : pivoter\nF2 : renommer{pause}")
        else:
            self.hint_label.configure(text="F2 : renommer")

    def _set_badges(self, item: FileItem | None) -> None:
        self._fill_badges(item)
        self.root.after_idle(self._fit_info_panel)  # une fois les hauteurs calculées

    def _fill_badges(self, item: FileItem | None) -> None:
        """Signalements sous les détails : doublon, photo floue ou sombre."""
        for child in self.badges_frame.winfo_children():
            child.destroy()
        if item is None:
            return
        row = 0

        def badge(title: str, body: str, style: str):
            nonlocal row
            ttk.Label(self.badges_frame, text=title, style=style).grid(row=row, column=0, sticky="w",
                                                                         pady=(14 if row == 0 else 8, 0))
            row += 1
            if body:
                ttk.Label(self.badges_frame, text=body, style="Muted.TLabel", wraplength=280,
                          justify="left").grid(row=row, column=0, sticky="w")
                row += 1

        preview = self.current_preview
        if self.settings.detect_bad_photos and preview is not None and preview.warnings:
            for warning in preview.warnings:
                badge(warning, "Elle est peut-être ratée.", "BadgeDelete.TLabel")
        if self.settings.detect_duplicates:
            others = self.duplicates.others(item.path)
            if others:
                other = others[0]
                where = self._relative_folder(FileItem(other, 0, 0, item.category))
                if where.startswith(".."):  # hors du dossier trié (ex. déjà rangé ailleurs)
                    where = short_path(os.path.dirname(other), 40)
                more = f"\n(et {plural(len(others) - 1, 'autre copie', 'autres copies')})" if len(others) > 1 else ""
                badge("Doublon", f"Le même fichier existe aussi :\n« {os.path.basename(other)} »\n"
                                 f"dans {where}{more}\nTu peux supprimer celui-ci sans rien perdre.",
                      "BadgeMove.TLabel")
                link = ttk.Label(self.badges_frame, text="Voir la copie", style="Link.TLabel", cursor="hand2")
                link.grid(row=row, column=0, sticky="w", pady=(2, 0))
                link.bind("<Button-1>", lambda e, p=other: self._show_path(p))
                row += 1

    def _show_path(self, path: str) -> None:
        try:
            show_in_file_manager(path)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Impossible d'ouvrir le dossier :\n{exc}", parent=self.root)

    def _show_message(self, glyph: str, title: str, body: str = "", buttons=()) -> None:
        for child in self.message_frame.winfo_children():
            child.destroy()
        inner = ttk.Frame(self.message_frame)
        inner.place(relx=0.5, rely=0.45, anchor="center")
        if glyph:
            ttk.Label(inner, text=glyph, style="Glyph.TLabel").pack()
        if title:
            ttk.Label(inner, text=title, style="Big.TLabel", justify="center").pack(pady=(4, 10))
        if body:
            ttk.Label(inner, text=body, style="Body.TLabel", justify="center", wraplength=560).pack()
        if buttons:
            row = ttk.Frame(inner)
            row.pack(pady=(22, 0))
            per_row = 2 if len(buttons) > 3 else len(buttons)  # petits écrans : sur deux lignes
            for i, (label, command, accent) in enumerate(buttons):
                ttk.Button(row, text=label, command=command, takefocus=False,
                           style="Accent.TButton" if accent else "TButton").grid(
                    row=i // per_row, column=i % per_row, padx=6, pady=4, sticky="ew")
        self._show_only(self.message_frame)

    def _show_welcome(self) -> None:
        self.current_item = None
        self.current_preview = None
        self._set_details(None, [])
        buttons = [("Ouvrir un dossier…", self.choose_folder, True)]
        last = self.settings.last_folder
        if last and os.path.isdir(last):
            name = os.path.basename(last.rstrip("\\/")) or last
            buttons.append((f"Reprendre « {name} »", lambda: self.open_folder(last), False))
        self._show_message(
            "",
            "Trier ses fichiers, un par un",
            "Choisis un dossier : chaque fichier s'affiche en grand,\n"
            "et tu décides avec les flèches du clavier.\n\n"
            "←  Supprimer      ↓  Passer      ↑  Ranger      →  Garder\n\n"
            f"{MOD}+Z annule le dernier choix. Le tri reprend où tu t'es arrêté.",
            buttons,
        )

    def _show_finished(self) -> None:
        s = self.session
        self.current_item = None
        self.current_preview = None
        self._set_details(None, [])
        buttons = []
        if s.skipped:
            buttons.append(("Revoir le fichier passé" if len(s.skipped) == 1
                            else f"Revoir les {len(s.skipped)} fichiers passés", self.review_skipped, True))
        trash_dir = s.trash_folder
        trash_count, trash_size = s.trash_folder_content()
        if trash_count:
            buttons.append((f"Ouvrir « {TRASH_FOLDER_NAME} »", lambda: open_with_default_app(trash_dir), False))
            buttons.append((f"Vider « {TRASH_FOLDER_NAME} » ({plural(trash_count, 'fichier')}, "
                            f"{human_size(trash_size)})", self.empty_trash_folder, False))
        buttons.append(("Ouvrir un autre dossier…", self.choose_folder, not s.skipped))
        if s.stats.total == 0 and s.total == 0:
            if s.resumed_count:
                body = f"Les {s.resumed_count} fichiers de ce dossier ont déjà été triés."
                buttons.insert(0, ("Tout revoir", self.restart_folder, False))
                self._show_message("✓", "Ce dossier est déjà trié", body, buttons)
                return
            body = "Aucun fichier ne correspond aux réglages actuels dans ce dossier."
            if not self.settings.include_subfolders:
                body += "\nAstuce : active « Inclure les sous-dossiers » dans les Paramètres."
            self._show_message("", "Rien à trier ici", body, buttons)
            return
        st = s.stats
        lines = [plural(st.kept, "gardé"), plural(st.deleted, "supprimé")]
        if st.moved:
            lines.insert(1, plural(st.moved, "rangé"))
        if st.skipped:
            lines.append(plural(st.skipped, "passé"))
        body = "   ·   ".join(lines)
        if st.freed_bytes:
            body += f"\n\n{human_size(st.freed_bytes)} d'espace libéré"
        self._show_message("✓", "Tri terminé", body, buttons)

    def _show_item(self, item: FileItem) -> None:
        if item is not self.current_item:
            self._rotation = 0
        self._zoom = 1.0
        self._view_center = None
        self._anim_image, self._anim_paused = None, False
        self.current_item = item
        self.current_preview = None
        self._display_token += 1
        token = self._display_token
        self._set_details(item, [])
        is_media = item.category in ("video", "audio") and self.media.available
        if is_media:
            self._start_media(item)
        future = self._request_preview(item)
        if future.done():
            self._render_preview(item, future.result())
        else:
            if not is_media:
                self.canvas.delete("all")
                self._photo = None
                self._show_only(self.canvas)
            self._poll_preview(item, future, token)

    def _poll_preview(self, item: FileItem, future: Future, token: int) -> None:
        if token != self._display_token:
            return
        if future.done():
            self._render_preview(item, future.result())
        else:
            self.root.after(30, lambda: self._poll_preview(item, future, token))

    def _request_preview(self, item: FileItem) -> Future:
        key = (item.path, item.mtime)
        future = self.preview_cache.get(key)
        if future is None:
            future = self.executor.submit(build_preview, item)
            self.preview_cache[key] = future
        return future

    def _prefetch(self) -> None:
        if self.session is None or self.session.finished:
            return
        wanted = [self.session.current] + self.session.upcoming(PREFETCH_COUNT)
        keys = {(it.path, it.mtime) for it in wanted}
        for key in list(self.preview_cache):
            if key not in keys:
                self.preview_cache.pop(key).cancel()
        for it in wanted[1:]:
            self._request_preview(it)

    def _render_preview(self, item: FileItem, preview: Preview) -> None:
        self.current_preview = preview
        self._set_details(item, preview.details)
        if self.media.is_open:
            if not self.media.has_video:
                # musique : pochette si disponible, sinon titre
                if preview.kind == "image" and preview.image is not None:
                    self._fitted_size = None
                    self._show_only(self.canvas)
                    self._draw_image()
                else:
                    title = dict(preview.details).get("Titre") or os.path.splitext(item.name)[0]
                    artist = dict(preview.details).get("Artiste", "")
                    self._show_message("♪", "", f"{title}\n{artist}".strip())
            return
        if preview.kind == "image" and preview.image is not None:
            self._fitted_size = None
            self._show_only(self.canvas)
            self._draw_image()
            if preview.animation is not None:
                self._animate(preview.animation, self._display_token)
        elif preview.kind == "text":
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            self.text.insert("1.0", preview.text or "")
            self.text.configure(state="disabled")
            self.text.yview_moveto(0)
            self._show_only(self.text_frame)
        else:
            self._show_message(CATEGORY_GLYPHS.get(item.category, "◆"), "", preview.message,
                               [("Ouvrir le fichier", self.open_current, False)])

    # --- GIF et autres images animées ---
    def _animate(self, animation, token: int, index: int = 0, due: float = 0.0, future: Future | None = None) -> None:
        """Affiche les images l'une après l'autre ; la suivante est préparée en arrière-plan."""
        if token != self._display_token:
            return
        if future is None:
            future = self.executor.submit(animation.frame, index)
        wait = due - time.monotonic()
        hidden = self.notebook.index("current") != 0
        if self._anim_paused or hidden or wait > 0 or not future.done():
            delay = 100 if self._anim_paused or hidden else max(5, int(wait * 1000))
            self.root.after(delay, lambda: self._animate(animation, token, index, due, future))
            return
        try:
            self._anim_image, duration = future.result()
        except Exception as exc:  # fichier abîmé : on garde la dernière image lisible
            log.info("animation interrompue : %s", exc)
            return
        self._draw_image(force=True)
        due = max(due + duration / 1000, time.monotonic())
        self._animate(animation, token, (index + 1) % animation.count, due)

    def _on_canvas_resize(self, _event=None) -> None:
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(60, self._after_resize)

    def _after_resize(self) -> None:
        self._resize_job = None
        if self.media.is_open and self.media.has_video:
            self.media.set_box(self.canvas.winfo_width(), self.canvas.winfo_height())
            frame = self.media.last_frame()
            if frame is not None:
                self._draw_pil(frame)
        else:
            self._draw_image()

    def _display_image(self):
        """Image de l'aperçu, pivotée selon la rotation demandée (R)."""
        preview = self.current_preview
        if preview is None or preview.kind != "image" or preview.image is None:
            return None
        image = self._anim_image or preview.image
        if self._rotation % 360 == 0:
            return image
        cache = self._rotated_cache
        if cache is None or cache[0] is not image or cache[1] != self._rotation:
            transpose = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180,
                         270: Image.Transpose.ROTATE_90}[self._rotation % 360]
            self._rotated_cache = (image, self._rotation, image.transpose(transpose))
        return self._rotated_cache[2]

    def _draw_image(self, force: bool = False) -> None:
        img = self._display_image()
        if img is None:
            return
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        if not force and self._fitted_size == (cw, ch) and self._photo is not None:
            return
        self._fitted_size = (cw, ch)
        if self._zoom <= 1.0:
            self._draw_pil(img)
            return
        scale, (cx, cy) = self._fit_scale(img) * self._zoom, self._clamped_center(img)
        vw, vh = cw / scale, ch / scale
        left, top = max(0.0, cx - vw / 2), max(0.0, cy - vh / 2)
        right, bottom = min(float(img.width), cx + vw / 2), min(float(img.height), cy + vh / 2)
        size = (max(1, round((right - left) * scale)), max(1, round((bottom - top) * scale)))
        resample = Image.Resampling.BICUBIC if scale > 1 else Image.Resampling.LANCZOS
        shown = img.resize(size, resample, box=(left, top, right, bottom))
        self._photo = ImageTk.PhotoImage(shown)
        self.canvas.delete("all")
        x0, y0 = (left - cx) * scale + cw / 2, (top - cy) * scale + ch / 2
        self.canvas.create_image(round(x0), round(y0), image=self._photo, anchor="nw")
        label = f"Zoom ×{self._zoom:.1f}".replace(".", ",") + "   ·   0 : taille normale"
        self.canvas.create_text(15, 15, text=label, anchor="nw", fill="black", font=(FONT_FAMILY, pt(9), "bold"))
        self.canvas.create_text(14, 14, text=label, anchor="nw", fill="white", font=(FONT_FAMILY, pt(9), "bold"))

    # -------------------------------------------------- zoom et rotation --
    def _fit_scale(self, img) -> float:
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        return min(cw / img.width, ch / img.height, 1.0)

    def _clamped_center(self, img) -> tuple[float, float]:
        """Centre de la vue, limité pour que l'image ne sorte pas du cadre."""
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        scale = self._fit_scale(img) * self._zoom
        cx, cy = self._view_center or (img.width / 2, img.height / 2)
        half_w, half_h = cw / scale / 2, ch / scale / 2
        cx = img.width / 2 if half_w * 2 >= img.width else min(max(cx, half_w), img.width - half_w)
        cy = img.height / 2 if half_h * 2 >= img.height else min(max(cy, half_h), img.height - half_h)
        self._view_center = (cx, cy)
        return cx, cy

    def _zoomable(self) -> bool:
        return (self.current_item is not None and not self.media.is_open
                and self._display_image() is not None and self.canvas.winfo_ismapped())

    def zoom(self, factor: float, x: int | None = None, y: int | None = None) -> None:
        if not self._zoomable():
            return
        img = self._display_image()
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        fit = self._fit_scale(img)
        max_zoom = max(1.0, MAX_PIXEL_ZOOM / fit)
        new_zoom = min(max(self._zoom * factor, 1.0), max_zoom)
        if abs(new_zoom - self._zoom) < 1e-6:
            return
        x = cw / 2 if x is None else x
        y = ch / 2 if y is None else y
        old_scale, new_scale = fit * self._zoom, fit * new_zoom
        cx, cy = self._clamped_center(img)
        # le point sous la souris reste au même endroit
        px, py = (x - cw / 2) / old_scale + cx, (y - ch / 2) / old_scale + cy
        self._view_center = (px - (x - cw / 2) / new_scale, py - (y - ch / 2) / new_scale)
        self._zoom = new_zoom
        self._draw_image(force=True)

    def reset_zoom(self) -> None:
        if self._zoom != 1.0 and self._zoomable():
            self._zoom = 1.0
            self._view_center = None
            self._draw_image(force=True)

    def _on_wheel(self, event) -> None:
        if event.delta:
            self.zoom(ZOOM_STEP if event.delta > 0 else 1 / ZOOM_STEP, event.x, event.y)

    def _on_canvas_press(self, event) -> None:
        if self.media.is_open:
            self.toggle_play()
        elif self._zoom > 1.0 and self._view_center is not None:
            self._drag_from = (event.x, event.y, *self._view_center)
            self.canvas.configure(cursor="fleur")

    def _on_canvas_drag(self, event) -> None:
        if self._drag_from is None or not self._zoomable():
            return
        x0, y0, cx, cy = self._drag_from
        scale = self._fit_scale(self._display_image()) * self._zoom
        self._view_center = (cx - (event.x - x0) / scale, cy - (event.y - y0) / scale)
        self._draw_image(force=True)

    def _end_drag(self) -> None:
        self._drag_from = None
        self.canvas.configure(cursor="")

    def rotate_current(self) -> None:
        item = self.current_item
        if item is None or item.category != "image" or not self._zoomable():
            return
        self._rotation = (self._rotation + 90) % 360
        self._zoom, self._view_center = 1.0, None
        self._draw_image(force=True)
        if not self._can_save_rotation(item):
            self.set_status("Rotation affichée seulement : ce format de photo ne peut pas être modifié ici.")
        elif self._rotation:
            self.set_status("Photo pivotée. Elle sera enregistrée ainsi quand tu passeras à la suite "
                            "(sauf si tu la supprimes).")
        else:
            self.set_status("Photo remise dans son sens d'origine.")

    def _can_save_rotation(self, item: FileItem) -> bool:
        animated = self.current_preview is not None and self.current_preview.animated
        return can_rotate_file(item.path) and not animated  # l'animation serait perdue

    def _commit_rotation(self) -> bool:
        """Enregistre dans le fichier la rotation demandée avec R. Renvoie False en cas d'échec."""
        item, rotation = self.current_item, self._rotation % 360
        if item is None or rotation == 0 or not self._can_save_rotation(item):
            self._rotation = 0
            return True
        try:
            rotate_file(item.path, rotation)
        except ActionError as exc:
            messagebox.showerror(APP_NAME, f"{exc}\n\nAppuie sur R pour remettre la photo dans son sens "
                                           "d'origine, ou réessaie.", parent=self.root)
            return False
        self._rotation = 0
        log.info("photo pivotée de %d° : %s", rotation, item.path)
        self.preview_cache.pop((item.path, item.mtime), None)
        try:
            st = os.stat(item.path)
            item.size, item.mtime = st.st_size, st.st_mtime
        except OSError:
            pass
        self.duplicates.forget(item.path)
        return True

    def _draw_pil(self, img) -> None:
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        scale = min(cw / img.width, ch / img.height, 1.0)
        size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        shown = img if size == img.size else img.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
        self._photo = ImageTk.PhotoImage(shown)
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, image=self._photo, anchor="center")

    # -------------------------------------------------------------- média --
    def _start_media(self, item: FileItem) -> None:
        video = item.category == "video"
        try:
            if video:
                self.canvas.delete("all")
                self._photo = None
                self._show_only(self.canvas)
                self.root.update_idletasks()
                self.media.set_box(self.canvas.winfo_width(), self.canvas.winfo_height())
            else:
                self._show_message("♪", "", os.path.splitext(item.name)[0])
            self.media.open(item.path, video=video, autoplay=self.settings.autoplay,
                            volume=self.settings.volume, muted=self.settings.muted)
        except Exception as exc:
            log.warning("lecture impossible de %s : %s", item.path, exc)
            self.media.close()
            return
        self.media_bar.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self._update_media_controls()
        self._media_tick(self._display_token)

    def _stop_media(self) -> None:
        if self._media_job:
            self.root.after_cancel(self._media_job)
            self._media_job = None
        self.media.close()
        self.media_bar.grid_remove()

    def _media_tick(self, token: int) -> None:
        self._media_job = None
        if token != self._display_token or not self.media.is_open:
            return
        if self.media.error:
            self._stop_media()
            self._show_message(CATEGORY_GLYPHS["video"], "", "Lecture impossible dans l'application.\n"
                               "Utilise « Ouvrir » pour la regarder.", [("Ouvrir le fichier", self.open_current, False)])
            return
        if self.media.has_video:
            frame = self.media.take_frame()
            if frame is not None:
                self._draw_pil(frame)
        self._update_media_controls()
        self._media_job = self.root.after(MEDIA_TICK_MS, lambda: self._media_tick(token))

    def _update_media_controls(self) -> None:
        duration = self.media.duration
        position = min(self.media.position, duration) if duration else self.media.position
        self.time_label.configure(text=f"{format_duration(position)} / {format_duration(duration)}")
        self.seekbar.set_fraction(position / duration if duration else 0)
        playing = self.media.is_open and not self.media.paused and not self.media.ended
        self.btn_play.set_text("❚❚" if playing else "▶")
        self.btn_mute.set_text("Son coupé" if self.settings.muted else "Son activé")

    def toggle_play(self) -> None:
        if self.media.is_open:
            self.media.toggle_pause()
            self._update_media_controls()
        elif self._anim_image is not None:
            self._anim_paused = not self._anim_paused

    def toggle_mute(self) -> None:
        self.settings.muted = not self.settings.muted
        self.var_start_muted.set(self.settings.muted)
        self.media.set_muted(self.settings.muted)
        save_settings(self.settings)
        self._update_media_controls()

    def seek_media(self, fraction: float) -> None:
        self.media.seek_fraction(fraction)
        self._update_media_controls()

    # ------------------------------------------------------------ actions --
    def _guard(self) -> bool:
        """Évite les doubles déclenchements trop rapprochés."""
        now = time.monotonic()
        if now - self._last_action_time < KEY_GUARD_SECONDS:
            return False
        self._last_action_time = now
        return True

    def _run(self, func, success_message, button: RoundButton | None = None, *,
             keep_rotation: bool = True, undo: bool = False) -> None:
        # La rotation demandée avec R est enregistrée quand on quitte la photo (sauf suppression).
        if keep_rotation and not self._commit_rotation():
            return
        self._stop_media()  # libère le fichier avant de le déplacer
        if button is not None:
            button.flash()
        try:
            action = func()
        except ActionError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            self.refresh()
            return
        if action is not None:
            self._track_path_change(action, undo)
        if action is not None and success_message:
            self.set_status(success_message(action))
        self._schedule_progress_save()
        self.refresh()

    def _track_path_change(self, action, undone: bool) -> None:
        """Suit les fichiers déplacés ou renommés (pour retrouver leurs doublons)."""
        if action.kind in (TRASH, FOLDER_TRASH, PERMANENT):
            return  # le fichier n'est plus là : son ancien chemin n'existe plus
        old, new = (action.current_path, action.item.path) if undone else (action.original_path, action.item.path)
        if old and new and old != new:
            self._path_moves.append((old, new))
            self.duplicates.moved(old, new)

    def _schedule_progress_save(self) -> None:
        if self._progress_job:
            self.root.after_cancel(self._progress_job)
        self._progress_job = self.root.after(1500, self._save_progress)

    def _save_progress(self) -> None:
        self._progress_job = None
        if self.session is not None:
            self.session.save_progress()

    def _ready(self) -> bool:
        return bool(self.session and not self.session.finished and self._guard())

    def do_keep(self) -> None:
        if not self._ready():
            return
        if self.settings.keep_action == "move" and not self.settings.keep_folder:
            if not self.choose_keep_folder():
                return
        self._run(self.session.keep, lambda a: (
            f"« {a.item.name} » gardé et rangé dans {os.path.dirname(a.item.path)}"
            if a.kind == KEEP_MOVE else f"« {a.item.name} » gardé."), self.btn_keep)

    def do_skip(self) -> None:
        if not self._ready():
            return
        self._run(self.session.skip, lambda a: f"« {a.item.name} » passé : il sera reproposé à la fin.",
                  self.btn_skip)

    def do_delete(self) -> None:
        if not self._ready():
            return
        item = self.session.current
        mode = self.session.delete_mode(item)
        if mode == PERMANENT:
            drive = os.path.splitdrive(item.path)[0] or item.folder
            if self._permanent_ok_for != drive:
                if not messagebox.askyesno(
                    APP_NAME,
                    "Ce lecteur (clé USB ou réseau) n'a pas de Corbeille.\n\n"
                    "D'après tes réglages, les fichiers supprimés ici seront effacés "
                    "DÉFINITIVEMENT, sans retour possible.\n\nContinuer ?",
                    icon="warning", parent=self.root,
                ):
                    return
                self._permanent_ok_for = drive
        if self.settings.confirm_delete and not messagebox.askyesno(
            APP_NAME, f"Supprimer « {item.name} » ?", parent=self.root
        ):
            return
        messages = {
            TRASH: "« {name} » mis à la Corbeille.",
            FOLDER_TRASH: "« {name} » mis de côté dans « " + TRASH_FOLDER_NAME + " ».",
            PERMANENT: "« {name} » supprimé définitivement.",
        }
        self._run(lambda: self.session.delete(mode), lambda a: messages[a.kind].format(name=a.item.name),
                  self.btn_delete, keep_rotation=False)

    def do_undo(self) -> None:
        if not self.session or not self.session.can_undo or not self._guard():
            return
        labels = {SKIP: "repris", TRASH: "récupéré de la Corbeille", FOLDER_TRASH: "remis à sa place",
                  KEEP_MOVE: "remis à sa place", MOVE: "remis à sa place"}

        def message(a) -> str:
            if a.kind == RENAME:
                return f"Annulé : le fichier a retrouvé son nom « {a.item.name} »."
            return f"Annulé : « {a.item.name} » {labels.get(a.kind, 'à nouveau à trier')}."

        self._run(self.session.undo, message, self.btn_undo, undo=True)

    # --- ranger ---
    def _rebuild_move_menu(self) -> None:
        menu = self.move_menu
        menu.delete(0, "end")
        for i, folder in enumerate(self.settings.favorite_folders):
            name = os.path.basename(folder.rstrip("\\/")) or folder
            menu.add_command(label=f"  {name}", accelerator=str(i + 1),
                             command=lambda i=i: self.move_to_favorite(i, from_menu=True))
        if self.settings.favorite_folders:
            menu.add_separator()
        menu.add_command(label="  Choisir un dossier…", command=self.move_to_other_folder)
        menu.add_command(label="  Gérer les dossiers favoris…", command=lambda: self.notebook.select(1))

    def open_move_menu(self) -> None:
        if not self.session or self.session.finished:
            return
        x = self.btn_move.winfo_rootx()
        y = self.btn_move.winfo_rooty()
        self.move_menu.update_idletasks()
        height = self.move_menu.winfo_reqheight()
        try:
            self.move_menu.tk_popup(x, y - height - 6)
        finally:
            self.move_menu.grab_release()

    def move_to_favorite(self, index: int, from_menu: bool = False) -> None:
        favorites = self.settings.favorite_folders
        if index >= len(favorites):
            if not from_menu:
                self.set_status(f"Pas de dossier favori n°{index + 1} : ajoute-le dans les Paramètres "
                                "(Bouton « Ranger »).")
            return
        self._move_to(favorites[index])

    def move_to_other_folder(self) -> None:
        if not self.session or self.session.finished:
            return
        folder = filedialog.askdirectory(parent=self.root, title="Ranger le fichier dans…",
                                         initialdir=self.session.root_folder)
        if not folder:
            return
        folder = os.path.abspath(folder)
        favorites = self.settings.favorite_folders
        if folder not in favorites and len(favorites) < MAX_FAVORITES:
            favorites.append(folder)
            save_settings(self.settings)
            self._build_favorite_rows()
        self._move_to(folder)

    def _move_to(self, folder: str) -> None:
        if not self._ready():
            return
        self._run(lambda: self.session.move_to(folder),
                  lambda a: f"« {a.item.name} » rangé dans {os.path.dirname(a.item.path)}", self.btn_move)

    def add_favorite(self) -> None:
        if len(self.settings.favorite_folders) >= MAX_FAVORITES:
            messagebox.showinfo(APP_NAME, f"{MAX_FAVORITES} dossiers maximum.", parent=self.root)
            return
        folder = filedialog.askdirectory(parent=self.root, title="Dossier favori pour « Ranger »")
        if folder:
            folder = os.path.abspath(folder)
            if folder not in self.settings.favorite_folders:
                self.settings.favorite_folders.append(folder)
                save_settings(self.settings)
                self._build_favorite_rows()

    def remove_favorite(self, folder: str) -> None:
        if folder in self.settings.favorite_folders:
            self.settings.favorite_folders.remove(folder)
            save_settings(self.settings)
            self._build_favorite_rows()

    # --- renommer ---
    def rename_current(self) -> None:
        """Fenêtre « Renommer » (F2). Le nouveau nom peut être annulé avec Ctrl+Z."""
        item = self.current_item
        if item is None or self.session is None or self.session.finished or item is not self.session.current:
            return
        if getattr(self, "rename_window", None) is not None and self.rename_window.winfo_exists():
            self.rename_window.lift()
            return
        stem, ext = os.path.splitext(item.name)
        if not stem:  # fichier du type « .config »
            stem, ext = item.name, ""
        win = self.rename_window = tk.Toplevel(self.root)
        win.title("Renommer")
        win.transient(self.root)
        win.resizable(False, False)
        win.configure(bg=self.palette["bg"])
        frame = ttk.Frame(win, padding=(22, 18, 22, 18))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="Nouveau nom :", style="Strong.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        name_var = tk.StringVar(value=stem)
        entry = ttk.Entry(frame, textvariable=name_var, width=46)
        entry.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(frame, text=ext, style="Muted.TLabel").grid(row=1, column=1, sticky="w", padx=(6, 0), pady=(8, 0))
        error = ttk.Label(frame, text="", style="Warning.TLabel", wraplength=420, justify="left")
        error.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, columnspan=2, sticky="e", pady=(12, 0))

        def close(_event=None):
            win.grab_release()
            win.destroy()
            self.rename_window = None
            self.root.focus_force()
            return "break"

        def validate(_event=None):
            new_name = name_var.get().strip() + ext
            if new_name == item.name:
                return close()
            problem = check_file_name(new_name)
            if problem:
                error.configure(text=problem)
                return "break"
            close()
            self._rename_to(new_name)
            return "break"

        ttk.Button(buttons, text="Annuler", command=close).grid(row=0, column=0, padx=(0, 8))
        ttk.Button(buttons, text="Renommer", style="Accent.TButton", command=validate).grid(row=0, column=1)
        entry.bind("<Return>", validate)
        entry.bind("<KP_Enter>", validate)
        win.bind("<Escape>", close)
        win.protocol("WM_DELETE_WINDOW", close)
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        entry.focus_set()
        entry.select_range(0, "end")
        entry.icursor("end")
        try:
            win.grab_set()
        except tk.TclError:
            pass

    def _rename_to(self, new_name: str) -> None:
        if not self.session or self.session.finished:
            return
        if not self._commit_rotation():
            return
        self._stop_media()  # Windows refuse de renommer un fichier en cours de lecture
        item = self.session.current
        old_key = (item.path, item.mtime)
        try:
            action = self.session.rename_current(new_name)
        except ActionError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            self.refresh()
            return
        self.preview_cache.pop(old_key, None)
        self._track_path_change(action, False)
        self.set_status(f"Renommé en « {item.name} ». ({MOD}+Z pour annuler)")
        self.current_item = None  # force le réaffichage
        self.refresh()

    # --- doublons ---
    def _start_duplicate_search(self, items: list[FileItem]) -> None:
        if self._dup_cancel is not None:
            self._dup_cancel.set()
        self.duplicates = DuplicateIndex()
        self._dup_cancel = None
        if not self.settings.detect_duplicates or len(items) < 2:
            return
        cancel = self._dup_cancel = threading.Event()
        snapshot = [FileItem(it.path, it.size, it.mtime, it.category) for it in items]
        moves_start = len(self._path_moves)

        result: dict = {}

        def worker():  # ne touche jamais à l'interface : le résultat est relevé par _poll_duplicates
            try:
                result["groups"] = find_duplicate_groups(snapshot, cancel)
            except Cancelled:
                result["groups"] = None
            except Exception:
                log.exception("recherche des doublons")
                result["groups"] = []

        threading.Thread(target=worker, daemon=True, name="doublons").start()
        self.root.after(200, lambda: self._poll_duplicates(result, cancel, moves_start))

    def _poll_duplicates(self, result: dict, cancel: threading.Event, moves_start: int) -> None:
        if cancel is not self._dup_cancel or cancel.is_set():
            return
        if "groups" not in result:
            self.root.after(200, lambda: self._poll_duplicates(result, cancel, moves_start))
            return
        if result["groups"] is not None:
            self._duplicates_found(result["groups"], moves_start)

    def _duplicates_found(self, groups, moves_start: int) -> None:
        index = DuplicateIndex(groups)
        for old, new in self._path_moves[moves_start:]:  # fichiers déplacés pendant la recherche
            index.moved(old, new)
        self.duplicates = index
        if len(index):
            log.info("%d groupes de doublons", len(index))
            self.set_status(f"Doublons : {plural(index.extra_copies, 'fichier identique', 'fichiers identiques')} "
                            "à un autre. Ils sont signalés à droite pendant le tri.")
        if self.current_item is not None:
            self._set_badges(self.current_item)

    def on_duplicates_setting_changed(self) -> None:
        self.on_settings_changed()
        if self.session is not None and self.settings.detect_duplicates:
            self.open_folder(self.session.root_folder, keep_session=True)
        elif not self.settings.detect_duplicates:
            self._start_duplicate_search([])
            if self.current_item is not None:
                self._set_badges(self.current_item)

    def on_bad_photos_setting_changed(self) -> None:
        self.on_settings_changed()
        if self.current_item is not None:
            self._set_badges(self.current_item)

    # --- dossier _A_supprimer ---
    def empty_trash_folder(self) -> None:
        if self.session is None:
            return
        count, size = self.session.trash_folder_content()
        if not count:
            return
        if not messagebox.askyesno(
            APP_NAME,
            f"Supprimer définitivement {plural(count, 'fichier')} ({human_size(size)}) du dossier "
            f"« {TRASH_FOLDER_NAME} » ?\n\nIls ne pourront plus être récupérés.",
            icon="warning", parent=self.root,
        ):
            return
        try:
            self.session.empty_trash_folder()
        except ActionError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
        else:
            self.set_status(f"« {TRASH_FOLDER_NAME} » vidé : {human_size(size)} libérés.")
        self.refresh()

    def review_skipped(self) -> None:
        if self.session:
            n = self.session.review_skipped()
            self.preview_cache.clear()
            self.set_status(f"{plural(n, 'fichier')} à revoir.")
            self.refresh()

    def open_current(self) -> None:
        item = self.current_item
        if item is None:
            return
        self._stop_media()
        try:
            open_with_default_app(item.path)
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Impossible d'ouvrir le fichier :\n{exc}", parent=self.root)

    def show_current_in_folder(self) -> None:
        if self.current_item is not None:
            try:
                show_in_file_manager(self.current_item.path)
            except Exception as exc:
                messagebox.showerror(APP_NAME, f"Impossible d'ouvrir le dossier :\n{exc}", parent=self.root)

    def open_log(self) -> None:
        path = log_path()
        if path is None:
            messagebox.showinfo(APP_NAME, "Le journal est vide pour l'instant.", parent=self.root)
            return
        try:
            open_with_default_app(str(path))
        except Exception as exc:
            messagebox.showerror(APP_NAME, f"Impossible d'ouvrir le journal :\n{exc}", parent=self.root)

    def add_to_menu(self) -> None:
        try:
            add_to_linux_menu(resource_path(os.path.join("assets", "icon.png")))
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Impossible de l'ajouter au menu :\n{exc}", parent=self.root)
        else:
            messagebox.showinfo(APP_NAME, "Tri Fichiers est dans le menu des applications.\n\n"
                                          "Si tu déplaces le fichier, clique à nouveau sur ce bouton.",
                                parent=self.root)

    # ------------------------------------------------------ mises à jour --
    def _start_update_check(self, manual: bool = False) -> None:
        if not manual and not self.settings.auto_update:
            return
        if not self.updater.can_update:
            if manual:
                self.version_label.configure(text=f"Version {__version__} — {self.updater.blocked_reason}")
            return
        if self._update_state in ("checking", "downloading"):
            return
        staged = self.updater.staged_version()
        if staged:
            self._update_ready(staged)
            return
        self._update_state = "checking"
        if manual:
            self.version_label.configure(text=f"Version {__version__} — recherche d'une mise à jour…")
        threading.Thread(target=self._update_worker, args=(manual,), daemon=True, name="maj").start()

    def _update_worker(self, manual: bool) -> None:
        try:
            self.updater.cleanup()
            info = fetch_latest(asset=self.updater.asset)
            if info is None or not is_newer(info.version):
                self._update_state = ""
                self.root.after(0, lambda: self._update_up_to_date(manual))
                return
            self._update_state = "downloading"
            log.info("téléchargement de la version %s", info.version)
            self.updater.download(info)
            self._update_state = "ready"
            self.root.after(0, lambda: self._update_ready(info.version))
        except Exception as exc:
            self._update_state = ""
            log.info("mise à jour non disponible : %s", exc)
            if manual:
                self.root.after(0, lambda: self.version_label.configure(
                    text=f"Version {__version__} — impossible de vérifier pour l'instant "
                         "(pas d'internet, ou versions pas encore accessibles)."))

    def _update_up_to_date(self, manual: bool) -> None:
        if manual:
            self.version_label.configure(text=f"Version {__version__} — c'est la plus récente.")

    def _update_ready(self, version: str) -> None:
        self._update_state = "ready"
        self.version_label.configure(text=f"Version {__version__} — la version {version} sera installée "
                                          "à la fermeture.")
        self.show_banner("update", f"La version {version} est prête. Elle s'installera toute seule à la fermeture.",
                         [("Quoi de neuf ?", self.show_news), ("Redémarrer maintenant", self.restart_for_update)])
        self.tab_news.set_ready(version)
        # essais automatiques (tools/essai_*.py)
        test = os.environ.get("TRIFICHIERS_TEST_MAJ")
        if test:
            self.root.after(500, self.restart_for_update if test == "redemarrer" else self.on_close)

    def show_news(self) -> None:
        self.notebook.select(self.tab_news)

    def _on_tab_changed(self, _event=None) -> None:
        self.root.focus_set()  # les touches ne restent pas dans un champ de l'onglet quitté
        if self.notebook.select() == str(self.tab_news):
            self.tab_news.load()

    def _announce_new_version(self, opening_folder: bool) -> None:
        """Au premier lancement après une mise à jour, montre ce qui a changé."""
        previous, self.settings.last_version = self.settings.last_version, __version__
        if previous == __version__:
            return
        if self.settings.setup_done:
            save_settings(self.settings)
            if is_newer(__version__, previous):
                if opening_folder:  # ne pas cacher le tri (ni une vidéo en lecture) derrière un autre onglet
                    self.show_banner("news", f"Tri Fichiers est passé en version {__version__}.",
                                     [("Quoi de neuf ?", self.show_news)])
                else:
                    self.show_news()

    def restart_for_update(self) -> None:
        self.on_close(restart=True)

    # ---------------------------------------------------------- réglages --
    def _collect_settings(self) -> None:
        s = self.settings
        s.keep_action = self.var_keep_action.get()
        s.keep_folder = self.var_keep_folder.get()
        s.confirm_delete = self.var_confirm.get()
        s.no_trash_action = self.var_no_trash.get()
        s.include_subfolders = self.var_subfolders.get()
        s.include_hidden = self.var_hidden.get()
        s.group_by_type = self.var_group.get()
        s.categories = [c for c in CATEGORY_KEYS if self.var_categories[c].get()]
        s.sort_order = {v: k for k, v in SORT_ORDERS.items()}.get(self.var_sort.get(), "name")
        s.organize_by = {v: k for k, v in ORGANIZE_MODES.items()}.get(self.var_organize.get(), "none")
        s.autoplay = self.var_autoplay.get()
        s.muted = self.var_start_muted.get()
        s.theme = self.var_theme.get()
        s.auto_update = self.var_auto_update.get()
        s.detect_duplicates = self.var_duplicates.get()
        s.detect_bad_photos = self.var_bad_photos.get()

    def on_settings_changed(self) -> None:
        self._collect_settings()
        if self.settings.keep_action == "move" and not self.settings.keep_folder:
            if not self.choose_keep_folder():
                self.var_keep_action.set("stay")
                self._collect_settings()
        if save_settings(self.settings) is None:
            self.set_status("Attention : impossible d'enregistrer les réglages.")
        self._update_controls()

    def on_mute_setting_changed(self) -> None:
        self.on_settings_changed()
        self.media.set_muted(self.settings.muted)

    def on_filters_changed(self) -> None:
        self.on_settings_changed()
        if self.session is not None:
            self.open_folder(self.session.root_folder, keep_session=True)

    def on_theme_changed(self) -> None:
        self.on_settings_changed()
        self.apply_theme()
        self._fitted_size = None
        self.refresh()

    def choose_keep_folder(self) -> bool:
        initial = self.settings.keep_folder or self.settings.last_folder or None
        folder = filedialog.askdirectory(parent=self.root, title="Dossier où ranger les fichiers gardés",
                                         initialdir=initial if initial and os.path.isdir(initial) else None)
        if not folder:
            return False
        self.var_keep_folder.set(os.path.abspath(folder))
        self.var_keep_action.set("move")
        self._collect_settings()
        save_settings(self.settings)
        self._update_controls()
        return True

    # ------------------------------------------------------------- divers --
    def set_status(self, text: str, sticky: bool = False) -> None:
        self.status_label.configure(text=text)
        if self._status_job:
            self.root.after_cancel(self._status_job)
            self._status_job = None
        if text and not sticky:
            self._status_job = self.root.after(7000, lambda: self.status_label.configure(text=""))

    def _restore_geometry(self) -> None:
        """Taille de fenêtre qui tient toujours dans l'écran (barre des tâches comprise)."""
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        max_w, max_h = screen_w - 40, screen_h - 110
        if max_w < 1100 or max_h < 700:
            # petit écran (portable) : fenêtre agrandie
            try:
                self.root.state("zoomed")
                return
            except tk.TclError:
                self.root.geometry(f"{screen_w}x{screen_h - 80}+0+0")
                return
        match = re.match(r"(\d+)x(\d+)([+-]-?\d+)?([+-]-?\d+)?", self.settings.window_geometry or "")
        width, height = (int(match.group(1)), int(match.group(2))) if match else (1220, 800)
        width, height = min(max(width, 900), max_w), min(max(height, 600), max_h)
        x = y = None
        if match and match.group(3) and match.group(4):
            x, y = int(match.group(3)), int(match.group(4))
            if not (0 <= x <= screen_w - 200 and 0 <= y <= screen_h - 200):
                x = y = None  # fenêtre sur un écran débranché : on la recentre
        if x is None:
            x, y = (screen_w - width) // 2, max(0, (screen_h - height) // 2 - 30)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def on_close(self, restart: bool = False) -> None:
        if self._dup_cancel is not None:
            self._dup_cancel.set()
        self._commit_rotation()
        self._stop_media()
        if self.session is not None:
            self.session.save_progress()
        try:
            if self.root.state() == "normal":
                self.settings.window_geometry = self.root.geometry()
        except tk.TclError:
            pass
        save_settings(self.settings)
        self.executor.shutdown(wait=False, cancel_futures=True)
        installed = False
        if self.updater.can_update and self.updater.staged_version():
            installed = self.updater.apply()
        log.info("fermeture")
        self.root.destroy()
        if restart and installed:
            args = [self.session.root_folder] if self.session else []
            self.updater.restart(args)


def enable_dpi_awareness() -> None:
    if not IS_WINDOWS:
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_running: TriFichiersApp | None = None


def run(initial_folder: str | None = None) -> None:
    enable_dpi_awareness()
    global _running
    root = tk.Tk()
    # Gardée jusqu'à la fin du processus : effacée par un aperçu encore en cours à la fermeture, elle ferait planter Tk.
    _running = TriFichiersApp(root, initial_folder)
    root.after(50, lambda: (root.lift(), root.focus_force()))  # devant les autres fenêtres à l'ouverture
    root.mainloop()
