"""Interface graphique (Tkinter)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import tkinter as tk
from concurrent.futures import Future, ThreadPoolExecutor
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageTk

from . import APP_NAME, __version__
from .actions import ActionError, TRASH_FOLDER_NAME
from .audio import AudioPlayer
from .previews import Preview, build_preview
from .scanner import CATEGORY_LABELS, FileItem, norm, scan_folder
from .session import FOLDER_TRASH, KEEP_MOVE, PERMANENT, SKIP, TRASH, SortSession
from .settings import CATEGORY_KEYS, SORT_ORDERS, candidate_paths, load_settings, save_settings

IS_WINDOWS = sys.platform == "win32"
FONT_FAMILY = "Segoe UI" if IS_WINDOWS else "DejaVu Sans"

COLORS = {
    "dark": {"bg": "#1c1c1c", "text_bg": "#242424", "fg": "#fafafa", "muted": "#9e9e9e"},
    "light": {"bg": "#fafafa", "text_bg": "#ffffff", "fg": "#1c1c1c", "muted": "#5f5f5f"},
}
KEEP_COLORS = ("#2e7d32", "#388e3c")
DELETE_COLORS = ("#c62828", "#d84343")
DISABLED_BG = {"dark": "#3a3a3a", "light": "#d6d6d6"}

CATEGORY_GLYPHS = {"image": "▣", "video": "▶", "audio": "♪", "document": "≣", "other": "◆"}

PREFETCH_COUNT = 3
KEY_GUARD_SECONDS = 0.12

SHORTCUTS = [
    ("→", "Garder"),
    ("←  ou  Suppr", "Supprimer"),
    ("↓  ou  Espace", "Passer (décider plus tard)"),
    ("Ctrl+Z  ou  Retour arrière", "Annuler le dernier choix"),
    ("Entrée  ou  double-clic", "Ouvrir le fichier"),
    ("Ctrl+O", "Choisir un dossier"),
]


def resource_path(relative: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, relative)


def open_with_default_app(path: str) -> None:
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def show_in_file_manager(path: str) -> None:
    if IS_WINDOWS:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)])


class TriFichiersApp:
    def __init__(self, root: tk.Tk, initial_folder: str | None = None) -> None:
        self.root = root
        self.settings = load_settings()
        self.player = AudioPlayer()
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="apercu")
        self.session: SortSession | None = None
        self.preview_cache: dict[tuple[str, float], Future] = {}
        self.current_preview: Preview | None = None
        self.current_item: FileItem | None = None
        self._photo = None
        self._fitted_size = None
        self._display_token = 0
        self._status_job = None
        self._resize_job = None
        self._last_action_time = 0.0
        self._keys_down: dict[str, float] = {}
        self._permanent_ok_for: str | None = None
        self._scan_future: Future | None = None

        root.title(f"{APP_NAME} {__version__}")
        root.minsize(940, 640)
        self._set_icon()
        self._apply_ttk_theme()
        self._build_ui()
        self.apply_theme()
        self._bind_keys()
        self._restore_geometry()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.refresh()
        if initial_folder:
            root.after(100, lambda: self.open_folder(initial_folder))

    # ------------------------------------------------------------------ UI --
    def _set_icon(self) -> None:
        try:
            if IS_WINDOWS:
                self.root.iconbitmap(default=resource_path(os.path.join("assets", "icon.ico")))
            else:
                self._icon_img = tk.PhotoImage(file=resource_path(os.path.join("assets", "icon.png")))
                self.root.iconphoto(True, self._icon_img)
        except Exception:
            pass

    def _build_ui(self) -> None:
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)
        self.tab_sort = ttk.Frame(self.notebook, padding=(12, 10))
        self.tab_settings = ttk.Frame(self.notebook, padding=(16, 12))
        self.notebook.add(self.tab_sort, text="  Tri  ")
        self.notebook.add(self.tab_settings, text="  Paramètres  ")
        self._build_sort_tab()
        self._build_settings_tab()

    def _build_sort_tab(self) -> None:
        tab = self.tab_sort
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)

        # Barre du haut
        top = ttk.Frame(tab)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.columnconfigure(1, weight=1)
        ttk.Button(top, text="Choisir un dossier…", style="Accent.TButton",
                   command=self.choose_folder, takefocus=False).grid(row=0, column=0, padx=(0, 12))
        self.folder_label = ttk.Label(top, text="Aucun dossier choisi", style="Muted.TLabel", anchor="w")
        self.folder_label.grid(row=0, column=1, sticky="ew")
        self.progress_label = ttk.Label(top, text="", anchor="e")
        self.progress_label.grid(row=0, column=2, padx=(12, 8))
        self.progressbar = ttk.Progressbar(top, length=220, maximum=100)
        self.progressbar.grid(row=0, column=3)

        # Zone centrale : aperçu + informations
        middle = ttk.Frame(tab)
        middle.grid(row=1, column=0, sticky="nsew")
        middle.columnconfigure(0, weight=1)
        middle.rowconfigure(0, weight=1)

        self.preview_area = ttk.Frame(middle)
        self.preview_area.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        self.preview_area.columnconfigure(0, weight=1)
        self.preview_area.rowconfigure(0, weight=1)

        self.canvas = tk.Canvas(self.preview_area, highlightthickness=0, bd=0)
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        self.canvas.bind("<Double-Button-1>", lambda e: self.open_current())

        self.text_frame = ttk.Frame(self.preview_area)
        self.text_frame.columnconfigure(0, weight=1)
        self.text_frame.rowconfigure(0, weight=1)
        self.text = tk.Text(self.text_frame, wrap="word", relief="flat", bd=0, padx=14, pady=12,
                            font=(FONT_FAMILY, 11), state="disabled", takefocus=False)
        self.text.grid(row=0, column=0, sticky="nsew")
        text_scroll = ttk.Scrollbar(self.text_frame, orient="vertical", command=self.text.yview)
        text_scroll.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=text_scroll.set)

        # Taille demandée non nulle : sinon Tk peut ne jamais afficher ce cadre (contenu placé avec place()).
        self.message_frame = ttk.Frame(self.preview_area, width=400, height=300)

        info = ttk.Frame(middle, width=320)
        info.grid(row=0, column=1, sticky="ns")
        info.grid_propagate(False)
        info.columnconfigure(0, weight=1)
        self.name_label = ttk.Label(info, text="", style="Title.TLabel", wraplength=300, justify="left")
        self.name_label.grid(row=0, column=0, sticky="w", pady=(0, 10))
        self.details_frame = ttk.Frame(info)
        self.details_frame.grid(row=1, column=0, sticky="new")
        self.details_frame.columnconfigure(1, weight=1)
        buttons = ttk.Frame(info)
        buttons.grid(row=2, column=0, sticky="ew", pady=(14, 0))
        buttons.columnconfigure(0, weight=1)
        self.btn_open = ttk.Button(buttons, text="Ouvrir le fichier  (Entrée)", command=self.open_current,
                                   takefocus=False)
        self.btn_open.grid(row=0, column=0, sticky="ew", pady=2)
        self.btn_show = ttk.Button(buttons, text="Afficher dans le dossier", command=self.show_current_in_folder,
                                   takefocus=False)
        self.btn_show.grid(row=1, column=0, sticky="ew", pady=2)
        self.btn_play = ttk.Button(buttons, text="▶  Écouter", command=self.toggle_audio, takefocus=False)
        self.delete_hint = ttk.Label(info, text="", style="Muted.TLabel", wraplength=300, justify="left")
        self.delete_hint.grid(row=3, column=0, sticky="w", pady=(16, 0))
        info.rowconfigure(4, weight=1)
        self.upcoming_label = ttk.Label(info, text="", style="Muted.TLabel", wraplength=300, justify="left")
        self.upcoming_label.grid(row=5, column=0, sticky="sw")

        # Barre du bas : actions
        bottom = ttk.Frame(tab)
        bottom.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        bottom.columnconfigure(1, weight=1)
        bottom.columnconfigure(3, weight=1)
        self.btn_undo = ttk.Button(bottom, text="⟲  Annuler  (Ctrl+Z)", command=self.do_undo, takefocus=False)
        self.btn_undo.grid(row=0, column=0, sticky="w")
        actions = ttk.Frame(bottom)
        actions.grid(row=0, column=2)
        big_font = (FONT_FAMILY, 14, "bold")
        self.btn_delete = tk.Button(actions, text="✖   Supprimer   ←", font=big_font, fg="white",
                                    bg=DELETE_COLORS[0], activebackground=DELETE_COLORS[1],
                                    activeforeground="white", relief="flat", bd=0, padx=26, pady=10,
                                    cursor="hand2", command=self.do_delete, takefocus=False)
        self.btn_delete.grid(row=0, column=0, padx=8)
        self.btn_skip = ttk.Button(actions, text="Passer  ↓", command=self.do_skip, takefocus=False)
        self.btn_skip.grid(row=0, column=1, padx=8, ipady=6)
        self.btn_keep = tk.Button(actions, text="Garder   →   ✔", font=big_font, fg="white",
                                  bg=KEEP_COLORS[0], activebackground=KEEP_COLORS[1],
                                  activeforeground="white", relief="flat", bd=0, padx=26, pady=10,
                                  cursor="hand2", command=self.do_keep, takefocus=False)
        self.btn_keep.grid(row=0, column=2, padx=8)
        self.stats_label = ttk.Label(bottom, text="", style="Muted.TLabel", anchor="e")
        self.stats_label.grid(row=0, column=4, sticky="e")

        self.status_label = ttk.Label(tab, text="", style="Status.TLabel", anchor="w")
        self.status_label.grid(row=3, column=0, sticky="ew", pady=(8, 0))

    def _build_settings_tab(self) -> None:
        s = self.settings
        tab = self.tab_settings
        tab.columnconfigure(0, weight=1, uniform="col")
        tab.columnconfigure(1, weight=1, uniform="col")

        self.var_keep_action = tk.StringVar(value=s.keep_action)
        self.var_keep_folder = tk.StringVar(value=s.keep_folder)
        self.var_confirm = tk.BooleanVar(value=s.confirm_delete)
        self.var_no_trash = tk.StringVar(value=s.no_trash_action)
        self.var_subfolders = tk.BooleanVar(value=s.include_subfolders)
        self.var_hidden = tk.BooleanVar(value=s.include_hidden)
        self.var_categories = {c: tk.BooleanVar(value=c in s.categories) for c in CATEGORY_KEYS}
        self.var_sort = tk.StringVar(value=SORT_ORDERS[s.sort_order])
        self.var_theme = tk.StringVar(value=s.theme)

        left = ttk.Frame(tab)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        right = ttk.Frame(tab)
        right.grid(row=0, column=1, sticky="nsew", padx=(12, 0))
        left.columnconfigure(0, weight=1)
        right.columnconfigure(0, weight=1)

        # Garder
        keep = ttk.LabelFrame(left, text=" Quand je garde un fichier ", padding=12)
        keep.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        keep.columnconfigure(0, weight=1)
        ttk.Radiobutton(keep, text="Le laisser à sa place", value="stay", variable=self.var_keep_action,
                        command=self.on_settings_changed).grid(row=0, column=0, sticky="w", pady=2)
        ttk.Radiobutton(keep, text="Le déplacer dans ce dossier :", value="move", variable=self.var_keep_action,
                        command=self.on_settings_changed).grid(row=1, column=0, sticky="w", pady=2)
        folder_row = ttk.Frame(keep)
        folder_row.grid(row=2, column=0, sticky="ew", pady=(4, 0), padx=(28, 0))
        folder_row.columnconfigure(0, weight=1)
        ttk.Entry(folder_row, textvariable=self.var_keep_folder, state="readonly").grid(row=0, column=0, sticky="ew")
        ttk.Button(folder_row, text="Parcourir…", command=self.choose_keep_folder).grid(row=0, column=1, padx=(8, 0))

        # Supprimer
        delete = ttk.LabelFrame(left, text=" Quand je supprime un fichier ", padding=12)
        delete.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(delete, text="Il part dans la Corbeille Windows : tu peux le récupérer\n"
                               "avec Ctrl+Z ou depuis la Corbeille.", justify="left").grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(delete, text="Demander une confirmation avant chaque suppression",
                        variable=self.var_confirm, command=self.on_settings_changed).grid(
            row=1, column=0, sticky="w", pady=(10, 2))
        ttk.Label(delete, text="Sur une clé USB ou un lecteur réseau (pas de Corbeille) :",
                  style="Strong.TLabel").grid(row=2, column=0, sticky="w", pady=(12, 4))
        ttk.Radiobutton(delete, text=f"Déplacer dans un dossier « {TRASH_FOLDER_NAME} » (conseillé)",
                        value="folder", variable=self.var_no_trash, command=self.on_settings_changed).grid(
            row=3, column=0, sticky="w", pady=2)
        ttk.Radiobutton(delete, text="Supprimer définitivement (impossible à récupérer)",
                        value="permanent", variable=self.var_no_trash, command=self.on_settings_changed).grid(
            row=4, column=0, sticky="w", pady=2)

        # Fichiers à trier
        files = ttk.LabelFrame(right, text=" Fichiers à trier ", padding=12)
        files.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        files.columnconfigure(1, weight=1)
        ttk.Checkbutton(files, text="Inclure les sous-dossiers", variable=self.var_subfolders,
                        command=self.on_filters_changed).grid(row=0, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Checkbutton(files, text="Inclure les fichiers cachés", variable=self.var_hidden,
                        command=self.on_filters_changed).grid(row=1, column=0, columnspan=2, sticky="w", pady=2)
        ttk.Label(files, text="Types de fichiers :", style="Strong.TLabel").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(10, 2))
        for i, key in enumerate(CATEGORY_KEYS):
            ttk.Checkbutton(files, text=CATEGORY_LABELS[key], variable=self.var_categories[key],
                            command=self.on_filters_changed).grid(
                row=3 + i // 2, column=i % 2, sticky="w", pady=2, padx=(0, 12))
        ttk.Label(files, text="Ordre :", style="Strong.TLabel").grid(row=7, column=0, sticky="w", pady=(10, 0))
        sort_box = ttk.Combobox(files, textvariable=self.var_sort, values=list(SORT_ORDERS.values()),
                                state="readonly", width=28)
        sort_box.grid(row=7, column=1, sticky="w", pady=(10, 0))
        sort_box.bind("<<ComboboxSelected>>", lambda e: self.on_filters_changed())

        # Apparence
        look = ttk.LabelFrame(right, text=" Apparence ", padding=12)
        look.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ttk.Radiobutton(look, text="Thème sombre", value="dark", variable=self.var_theme,
                        command=self.on_theme_changed).grid(row=0, column=0, sticky="w", padx=(0, 20))
        ttk.Radiobutton(look, text="Thème clair", value="light", variable=self.var_theme,
                        command=self.on_theme_changed).grid(row=0, column=1, sticky="w")

        # Raccourcis
        keys = ttk.LabelFrame(right, text=" Raccourcis clavier ", padding=12)
        keys.grid(row=2, column=0, sticky="ew")
        for i, (key, label) in enumerate(SHORTCUTS):
            ttk.Label(keys, text=key, style="Strong.TLabel").grid(row=i, column=0, sticky="w", padx=(0, 16), pady=1)
            ttk.Label(keys, text=label).grid(row=i, column=1, sticky="w", pady=1)

        self.settings_path_label = ttk.Label(tab, text="", style="Muted.TLabel")
        self.settings_path_label.grid(row=1, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self._update_settings_path_label()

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
        c = COLORS[theme]
        style.configure("Muted.TLabel", foreground=c["muted"])
        style.configure("Status.TLabel", foreground=c["muted"], font=(FONT_FAMILY, 10))
        style.configure("Title.TLabel", font=(FONT_FAMILY, 15, "bold"))
        style.configure("Strong.TLabel", font=(FONT_FAMILY, 10, "bold"))
        style.configure("Big.TLabel", font=(FONT_FAMILY, 26, "bold"))
        style.configure("Glyph.TLabel", font=(FONT_FAMILY, 72), foreground=c["muted"])
        style.configure("Body.TLabel", font=(FONT_FAMILY, 12))
        self.root.configure(bg=c["bg"])

    def apply_theme(self) -> None:
        self._apply_ttk_theme()
        c = COLORS[self.settings.theme]
        self.canvas.configure(bg=c["bg"])
        self.text.configure(bg=c["text_bg"], fg=c["fg"], insertbackground=c["fg"],
                            selectbackground="#3d6fb4", selectforeground="white")
        self._update_action_buttons()

    # ---------------------------------------------------------- clavier ----
    def _bind_keys(self) -> None:
        bindings = {
            "<Right>": self.do_keep,
            "<Left>": self.do_delete,
            "<Delete>": self.do_delete,
            "<Down>": self.do_skip,
            "<space>": self.do_skip,
            "<Control-z>": self.do_undo,
            "<Control-Z>": self.do_undo,
            "<BackSpace>": self.do_undo,
            "<Return>": self.open_current,
        }
        for sequence, handler in bindings.items():
            self.root.bind_all(sequence, lambda e, h=handler: self._on_shortcut(e, h))
        self.root.bind_all("<Control-o>", lambda e: self.choose_folder())
        self.root.bind_all("<KeyRelease>", lambda e: self._keys_down.pop(e.keysym, None))

    def _on_shortcut(self, event, handler):
        if self.notebook.index("current") != 0:
            return None
        if isinstance(event.widget, (ttk.Entry, tk.Entry, ttk.Combobox)):
            return None
        # Touche maintenue enfoncée : on ignore la répétition automatique pour éviter
        # de supprimer plusieurs fichiers d'un coup par accident.
        now = time.monotonic()
        last = self._keys_down.get(event.keysym)
        self._keys_down[event.keysym] = now
        if last is not None and now - last < 1.0:
            return "break"
        handler()
        return "break"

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
        exclude_files = [str(p) for p in candidate_paths()]
        if getattr(sys, "frozen", False):
            exclude_files.append(sys.executable)
        return dict(
            include_subfolders=s.include_subfolders,
            include_hidden=s.include_hidden,
            categories=list(s.categories),
            sort_order=s.sort_order,
            exclude_dirs=exclude_dirs,
            exclude_files=exclude_files,
        )

    def open_folder(self, folder: str, *, keep_session: bool = False) -> None:
        folder = os.path.abspath(folder)
        if not os.path.isdir(folder):
            messagebox.showerror(APP_NAME, f"Le dossier n'existe pas :\n{folder}", parent=self.root)
            return
        self.player.stop()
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
            messagebox.showerror(APP_NAME, f"Impossible de lire le dossier :\n{exc}", parent=self.root)
            return
        if keep_session and self.session and norm(self.session.root_folder) == norm(folder):
            self.session.replace_items(items)
        else:
            self.session = SortSession(folder, items, self.settings, owner_hwnd=self._hwnd())
            self._permanent_ok_for = None
        self.preview_cache.clear()
        self.settings.last_folder = folder
        save_settings(self.settings)
        self.root.title(f"{APP_NAME} — {os.path.basename(folder) or folder}")
        self.folder_label.configure(text=folder)
        n = len(self.session.items)
        self.set_status(f"{n} fichier{'s' if n > 1 else ''} à trier." if n else "")
        self.refresh()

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
        self.player.stop()
        self._update_play_button()
        session = self.session
        if session is None:
            self._show_welcome()
        elif session.finished:
            self._show_finished()
        else:
            self._show_item(session.current)
        self._update_progress()
        self._update_action_buttons()
        self._prefetch()

    def _update_progress(self) -> None:
        s = self.session
        if s is None:
            self.progress_label.configure(text="")
            self.progressbar.configure(value=0)
            self.stats_label.configure(text="")
            return
        total = s.total
        if total and not s.finished:
            self.progress_label.configure(text=f"Fichier {s.index + 1} / {total}")
        else:
            self.progress_label.configure(text=f"{total} / {total}" if total else "")
        self.progressbar.configure(value=(s.index / total * 100) if total else 0)
        st = s.stats
        self.stats_label.configure(text=f"Gardés : {st.kept}   ·   Supprimés : {st.deleted}   ·   Passés : {st.skipped}")

    def _update_action_buttons(self) -> None:
        has_item = self.session is not None and not self.session.finished
        theme = self.settings.theme
        keep_text = "Garder et ranger   →   ✔" if self.settings.keep_action == "move" else "Garder   →   ✔"
        for btn, colors, text in (
            (self.btn_keep, KEEP_COLORS, keep_text),
            (self.btn_delete, DELETE_COLORS, "✖   Supprimer   ←"),
        ):
            btn.configure(text=text, state="normal" if has_item else "disabled",
                          bg=colors[0] if has_item else DISABLED_BG[theme],
                          cursor="hand2" if has_item else "arrow")
        for btn in (self.btn_skip, self.btn_open, self.btn_show):
            btn.state(["!disabled"] if has_item else ["disabled"])
        self.btn_undo.state(["!disabled"] if self.session and self.session.can_undo else ["disabled"])
        if has_item:
            mode = self.session.delete_mode()
            hint = {
                TRASH: "Supprimer = mettre à la Corbeille (récupérable).",
                FOLDER_TRASH: f"Pas de Corbeille sur ce lecteur : « Supprimer » déplace le fichier "
                              f"dans le dossier « {TRASH_FOLDER_NAME} ».",
                PERMANENT: "Attention : pas de Corbeille sur ce lecteur, « Supprimer » efface "
                           "définitivement le fichier.",
            }[mode]
            self.delete_hint.configure(text=hint)
            names = [it.name for it in self.session.upcoming(3)]
            self.upcoming_label.configure(text=("Ensuite :\n" + "\n".join("· " + n for n in names)) if names else "")
        else:
            self.delete_hint.configure(text="")
            self.upcoming_label.configure(text="")

    def _show_only(self, widget) -> None:
        for w in (self.canvas, self.text_frame, self.message_frame):
            if w is not widget:
                w.grid_remove()
        widget.grid(row=0, column=0, sticky="nsew")

    def _set_details(self, title: str, details: list[tuple[str, str]]) -> None:
        self.name_label.configure(text=title)
        for child in self.details_frame.winfo_children():
            child.destroy()
        for row, (label, value) in enumerate(details):
            ttk.Label(self.details_frame, text=label, style="Muted.TLabel").grid(
                row=row, column=0, sticky="nw", padx=(0, 10), pady=2)
            ttk.Label(self.details_frame, text=value, wraplength=200, justify="left").grid(
                row=row, column=1, sticky="nw", pady=2)

    def _show_message(self, glyph: str, title: str, body: str = "", buttons=()) -> None:
        for child in self.message_frame.winfo_children():
            child.destroy()
        inner = ttk.Frame(self.message_frame)
        inner.place(relx=0.5, rely=0.45, anchor="center")
        if glyph:
            ttk.Label(inner, text=glyph, style="Glyph.TLabel").pack()
        if title:
            ttk.Label(inner, text=title, style="Big.TLabel", justify="center").pack(pady=(4, 8))
        if body:
            ttk.Label(inner, text=body, style="Body.TLabel", justify="center", wraplength=560).pack()
        if buttons:
            row = ttk.Frame(inner)
            row.pack(pady=(18, 0))
            for i, (label, command, accent) in enumerate(buttons):
                ttk.Button(row, text=label, command=command, takefocus=False,
                           style="Accent.TButton" if accent else "TButton").grid(row=0, column=i, padx=6)
        self._show_only(self.message_frame)

    def _show_welcome(self) -> None:
        self.current_item = None
        self.current_preview = None
        self._set_details("", [])
        buttons = [("Choisir un dossier…", self.choose_folder, True)]
        last = self.settings.last_folder
        if last and os.path.isdir(last):
            short = last if len(last) < 50 else "…" + last[-48:]
            buttons.append((f"Reprendre : {short}", lambda: self.open_folder(last), False))
        self._show_message(
            "▣",
            "Bienvenue dans Tri Fichiers",
            "Choisis un dossier : ses fichiers s'affichent un par un et tu décides "
            "pour chacun s'il faut le garder ou le supprimer.\n\n"
            "→  Garder        ←  Supprimer        ↓  Passer        Ctrl+Z  Annuler",
            buttons,
        )

    def _show_finished(self) -> None:
        s = self.session
        self.current_item = None
        self.current_preview = None
        self._set_details("", [])
        buttons = []
        if s.skipped:
            buttons.append((f"Revoir les {len(s.skipped)} fichier(s) passé(s)", self.review_skipped, True))
        trash_dir = s.trash_folder
        if os.path.isdir(trash_dir):
            buttons.append((f"Ouvrir « {TRASH_FOLDER_NAME} »", lambda: open_with_default_app(trash_dir), False))
        buttons.append(("Choisir un autre dossier…", self.choose_folder, not s.skipped))
        if s.stats.total == 0 and s.total == 0:
            body = "Aucun fichier ne correspond aux réglages actuels dans ce dossier."
            if not self.settings.include_subfolders:
                body += "\nAstuce : active « Inclure les sous-dossiers » dans l'onglet Paramètres."
            self._show_message("◇", "Rien à trier ici", body, buttons)
            return
        st = s.stats
        body = (f"{st.total} fichier(s) triés :\n"
                f"{st.kept} gardé(s)  ·  {st.deleted} supprimé(s)  ·  {st.skipped} passé(s)")
        self._show_message("✔", "Tri terminé !", body, buttons)

    def _show_item(self, item: FileItem) -> None:
        self.current_item = item
        self._display_token += 1
        token = self._display_token
        future = self._request_preview(item)
        if future.done():
            self._render_preview(item, future.result())
        else:
            self._set_details(item.name, [])
            self.canvas.delete("all")
            self._photo = None
            self.canvas.create_text(self.canvas.winfo_width() // 2, self.canvas.winfo_height() // 2,
                                    text="Chargement…", fill=COLORS[self.settings.theme]["muted"],
                                    font=(FONT_FAMILY, 14))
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
        self._set_details(item.name, preview.details)
        self._update_play_button(preview)
        if preview.kind == "image" and preview.image is not None:
            self._fitted_size = None
            self._show_only(self.canvas)
            self._draw_image()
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

    def _on_canvas_resize(self, _event=None) -> None:
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(60, self._draw_image)

    def _draw_image(self) -> None:
        self._resize_job = None
        preview = self.current_preview
        if preview is None or preview.kind != "image" or preview.image is None:
            return
        cw, ch = max(self.canvas.winfo_width(), 50), max(self.canvas.winfo_height(), 50)
        if self._fitted_size == (cw, ch) and self._photo is not None:
            return
        img = preview.image
        scale = min(cw / img.width, ch / img.height, 1.0)
        size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        shown = img if size == img.size else img.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
        self._photo = ImageTk.PhotoImage(shown)
        self._fitted_size = (cw, ch)
        self.canvas.delete("all")
        self.canvas.create_image(cw // 2, ch // 2, image=self._photo, anchor="center")

    # ------------------------------------------------------------ actions --
    def _guard(self) -> bool:
        """Évite les doubles déclenchements trop rapprochés."""
        now = time.monotonic()
        if now - self._last_action_time < KEY_GUARD_SECONDS:
            return False
        self._last_action_time = now
        return True

    def _run(self, func, success_message) -> None:
        self.player.stop()
        try:
            action = func()
        except ActionError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self.root)
            self.refresh()
            return
        if action is not None and success_message:
            self.set_status(success_message(action))
        self.refresh()

    def do_keep(self) -> None:
        if not self.session or self.session.finished or not self._guard():
            return
        if self.settings.keep_action == "move" and not self.settings.keep_folder:
            if not self.choose_keep_folder():
                return
        self._run(self.session.keep, lambda a: (
            f"« {a.item.name} » gardé et rangé dans {os.path.dirname(a.item.path)}"
            if a.kind == KEEP_MOVE else f"« {a.item.name} » gardé."))

    def do_skip(self) -> None:
        if not self.session or self.session.finished or not self._guard():
            return
        self._run(self.session.skip, lambda a: f"« {a.item.name} » passé (tu pourras le revoir à la fin).")

    def do_delete(self) -> None:
        if not self.session or self.session.finished or not self._guard():
            return
        item = self.session.current
        mode = self.session.delete_mode(item)
        if mode == PERMANENT:
            drive = os.path.splitdrive(item.path)[0] or item.folder
            if self._permanent_ok_for != drive:
                if not messagebox.askyesno(
                    APP_NAME,
                    "Ce lecteur (clé USB ou réseau) n'a pas de Corbeille.\n\n"
                    "D'après tes paramètres, les fichiers supprimés ici seront effacés "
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
            TRASH: "« {name} » mis à la Corbeille.  (Ctrl+Z pour annuler)",
            FOLDER_TRASH: "« {name} » déplacé dans « " + TRASH_FOLDER_NAME + " ».  (Ctrl+Z pour annuler)",
            PERMANENT: "« {name} » supprimé définitivement.",
        }
        self._run(lambda: self.session.delete(mode), lambda a: messages[a.kind].format(name=a.item.name))

    def do_undo(self) -> None:
        if not self.session or not self.session.can_undo or not self._guard():
            return
        labels = {SKIP: "repris", TRASH: "récupéré de la Corbeille", FOLDER_TRASH: "remis à sa place",
                  KEEP_MOVE: "remis à sa place"}
        self._run(self.session.undo,
                  lambda a: f"Annulé : « {a.item.name} » {labels.get(a.kind, 'à nouveau à trier')}.")

    def review_skipped(self) -> None:
        if self.session:
            n = self.session.review_skipped()
            self.preview_cache.clear()
            self.set_status(f"{n} fichier(s) passé(s) à revoir.")
            self.refresh()

    def open_current(self) -> None:
        item = self.current_item
        if item is None:
            return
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

    # -------------------------------------------------------------- audio --
    def _update_play_button(self, preview: Preview | None = None) -> None:
        if preview is not None and preview.playable_audio and self.player.available:
            self.btn_play.configure(text="▶  Écouter")
            self.btn_play.grid(row=2, column=0, sticky="ew", pady=2)
        else:
            self.btn_play.grid_remove()

    def toggle_audio(self) -> None:
        if self.player.is_playing():
            self.player.stop()
            self.btn_play.configure(text="▶  Écouter")
            return
        if self.current_item is None:
            return
        try:
            self.player.play(self.current_item.path)
        except Exception as exc:
            messagebox.showinfo(APP_NAME, f"Lecture impossible dans l'application ({exc}).\n"
                                          "Utilise « Ouvrir le fichier » pour l'écouter.", parent=self.root)
            return
        self.btn_play.configure(text="■  Arrêter")
        self._watch_audio(self.current_item)

    def _watch_audio(self, item: FileItem) -> None:
        if self.current_item is not item:
            return
        if self.player.is_playing():
            self.root.after(500, lambda: self._watch_audio(item))
        else:
            self.player.stop()
            self.btn_play.configure(text="▶  Écouter")

    # ---------------------------------------------------------- réglages --
    def _update_settings_path_label(self) -> None:
        self.settings_path_label.configure(
            text="Les changements sont enregistrés automatiquement.")

    def _collect_settings(self) -> None:
        s = self.settings
        s.keep_action = self.var_keep_action.get()
        s.keep_folder = self.var_keep_folder.get()
        s.confirm_delete = self.var_confirm.get()
        s.no_trash_action = self.var_no_trash.get()
        s.include_subfolders = self.var_subfolders.get()
        s.include_hidden = self.var_hidden.get()
        s.categories = [c for c in CATEGORY_KEYS if self.var_categories[c].get()]
        label_to_key = {v: k for k, v in SORT_ORDERS.items()}
        s.sort_order = label_to_key.get(self.var_sort.get(), "name")
        s.theme = self.var_theme.get()

    def on_settings_changed(self) -> None:
        self._collect_settings()
        if self.settings.keep_action == "move" and not self.settings.keep_folder:
            if not self.choose_keep_folder():
                self.var_keep_action.set("stay")
                self._collect_settings()
        path = save_settings(self.settings)
        if path is None:
            self.set_status("Attention : impossible d'enregistrer les paramètres.")
        self._update_action_buttons()

    def on_filters_changed(self) -> None:
        self.on_settings_changed()
        if self.session is not None:
            self.open_folder(self.session.root_folder, keep_session=True)

    def on_theme_changed(self) -> None:
        self.on_settings_changed()
        self.apply_theme()
        self._fitted_size = None
        if self.current_preview is None or self.current_preview.kind != "image":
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
        self._update_action_buttons()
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
        geometry = self.settings.window_geometry
        if geometry:
            try:
                self.root.geometry(geometry)
                return
            except tk.TclError:
                pass
        self.root.geometry("1180x760")

    def on_close(self) -> None:
        self.player.stop()
        try:
            if self.root.state() == "normal":
                self.settings.window_geometry = self.root.geometry()
        except tk.TclError:
            pass
        save_settings(self.settings)
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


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


def run(initial_folder: str | None = None) -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    TriFichiersApp(root, initial_folder)
    root.mainloop()
