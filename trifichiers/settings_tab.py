"""Onglet « Paramètres » : une page par sujet.

Les variables (`app.var_…`) sont partagées avec la configuration de la première ouverture ;
`app.on_…` enregistre et applique chaque changement aussitôt.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

from . import __version__
from .actions import TRASH_FOLDER_NAME
from .installation import appimage
from .pages import Card, SidePages
from .scanner import CATEGORY_LABELS
from .settings import CATEGORY_KEYS, MAX_FAVORITES, ORGANIZE_MODES, SORT_ORDERS
from .system import TRASH_NAME
from .widgets import short_path


def create_variables(app) -> None:
    s = app.settings
    app.var_keep_action = tk.StringVar(value=s.keep_action)
    app.var_keep_folder = tk.StringVar(value=s.keep_folder)
    app.var_organize = tk.StringVar(value=ORGANIZE_MODES[s.organize_by])
    app.var_confirm = tk.BooleanVar(value=s.confirm_delete)
    app.var_no_trash = tk.StringVar(value=s.no_trash_action)
    app.var_subfolders = tk.BooleanVar(value=s.include_subfolders)
    app.var_hidden = tk.BooleanVar(value=s.include_hidden)
    app.var_group = tk.BooleanVar(value=s.group_by_type)
    app.var_categories = {c: tk.BooleanVar(value=c in s.categories) for c in CATEGORY_KEYS}
    app.var_sort = tk.StringVar(value=SORT_ORDERS[s.sort_order])
    app.var_autoplay = tk.BooleanVar(value=s.autoplay)
    app.var_start_muted = tk.BooleanVar(value=s.muted)
    app.var_theme = tk.StringVar(value=s.theme)
    app.var_auto_update = tk.BooleanVar(value=s.auto_update)
    app.var_duplicates = tk.BooleanVar(value=s.detect_duplicates)
    app.var_bad_photos = tk.BooleanVar(value=s.detect_bad_photos)


class SettingsTab(SidePages):
    PAGES = [("files", "Fichiers à trier"), ("keep", "Garder et ranger"), ("delete", "Supprimer"),
             ("look", "Affichage et lecture"), ("program", "Programme")]

    def __init__(self, master, app) -> None:
        super().__init__(master, on_show=self._show)
        self.app = app
        create_variables(app)
        self.pages: dict[str, ttk.Frame] = {}
        for key, title in self.PAGES:
            page = self.pages[key] = ttk.Frame(self.inner)
            page.columnconfigure(0, weight=1)
            ttk.Label(page, text=title, style="PageTitle.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 18))
            getattr(self, f"_build_{key}")(page)
        self.footer.configure(text="Tout est enregistré automatiquement.")
        self.set_items([(key, title, "") for key, title in self.PAGES])
        self.select("files")

    def _show(self, key: str) -> None:
        for name, page in self.pages.items():
            if name == key:
                page.grid(row=0, column=0, sticky="ew")
            else:
                page.grid_remove()

    # ---------------------------------------------------- fichiers à trier --
    def _build_files(self, page) -> None:
        app = self.app
        card = Card(page, "Où chercher")
        card.switch("Inclure les sous-dossiers", "Trie aussi les dossiers rangés dans celui que tu ouvres.",
                    app.var_subfolders, app.on_filters_changed)
        card.switch("Inclure les fichiers cachés", "Ils servent surtout aux programmes.",
                    app.var_hidden, app.on_filters_changed)
        card = Card(page, "Types de fichiers", "Décoche ceux que tu ne veux pas voir. Les flèches changent l'ordre.")
        self.order_frame = card.add()
        self.build_order_rows()
        card = Card(page, "Ordre de passage")
        card.switch("Un type après l'autre", "Sinon, tous les types sont mélangés.",
                    app.var_group, app.on_filters_changed)
        card.menu("Trier par", "", app.var_sort, list(SORT_ORDERS.values()), app.on_filters_changed)

    def build_order_rows(self) -> None:
        frame, app = self.order_frame, self.app
        frame.columnconfigure(1, weight=1)
        for child in frame.winfo_children():
            child.destroy()
        order = app.settings.category_order
        for i, key in enumerate(order):
            ttk.Checkbutton(frame, text=CATEGORY_LABELS[key], variable=app.var_categories[key], takefocus=False,
                            command=app.on_filters_changed).grid(row=i, column=1, sticky="w", pady=2)
            for column, arrow, delta, last in ((2, "▲", -1, 0), (3, "▼", 1, len(order) - 1)):
                button = ttk.Button(frame, text=arrow, width=3, takefocus=False,
                                    command=lambda k=key, d=delta: app.move_category(k, d))
                button.grid(row=i, column=column, padx=(4, 0), pady=2)
                if i == last:
                    button.state(["disabled"])

    # ---------------------------------------------------- garder et ranger --
    def _build_keep(self, page) -> None:
        app = self.app
        card = Card(page, "Quand tu gardes un fichier")
        card.choice("Le laisser à sa place", "Il est juste marqué comme trié.",
                    app.var_keep_action, "stay", app.on_settings_changed)
        line = card.choice("Le déplacer dans un dossier", " ", app.var_keep_action, "move", app.on_settings_changed)
        ttk.Button(line, text="Choisir…", command=app.choose_keep_folder, takefocus=False).grid(
            row=0, column=2, padx=(20, 0))
        folder_label = line.labels[1]

        def show_folder(*_):
            folder = app.var_keep_folder.get()
            folder_label.configure(text=short_path(folder, 60) if folder else "Aucun dossier choisi.")

        app.var_keep_folder.trace_add("write", show_folder)
        show_folder()
        self.favorites_card = Card(page, "Dossiers favoris",
                                   "Pendant le tri, les touches 1 à 9 y rangent le fichier directement.")
        self.favorites_frame = self.favorites_card.add()
        self.build_favorite_rows()
        card = Card(page, "Classement automatique")
        card.menu("Créer des sous-dossiers", "Pour les fichiers rangés, ou gardés et déplacés.",
                  app.var_organize, list(ORGANIZE_MODES.values()), app.on_settings_changed, width=30)

    def build_favorite_rows(self) -> None:
        frame, app = self.favorites_frame, self.app
        for child in frame.winfo_children():
            child.destroy()
        favorites = app.settings.favorite_folders
        for i, folder in enumerate(favorites):
            ttk.Label(frame, text=str(i + 1), style="Strong.TLabel", width=3).grid(row=i, column=0, sticky="w")
            texts = ttk.Frame(frame)
            texts.grid(row=i, column=1, sticky="ew", pady=5)
            ttk.Label(texts, text=short_path(os.path.basename(folder.rstrip("\\/")) or folder, 45)).grid(
                row=0, column=0, sticky="w")
            ttk.Label(texts, text=short_path(folder, 60), style="Small.TLabel").grid(row=1, column=0, sticky="w")
            ttk.Button(frame, text="Retirer", takefocus=False, command=lambda f=folder: app.remove_favorite(f)).grid(
                row=i, column=2, padx=(20, 0))
        if not favorites:
            ttk.Label(frame, text="Aucun pour l'instant. Par exemple : « Vacances », « Papiers ».",
                      style="Muted.TLabel").grid(row=0, column=0, columnspan=2, sticky="w")
        if len(favorites) < MAX_FAVORITES:
            ttk.Button(frame, text="Ajouter un dossier…", command=app.add_favorite, takefocus=False).grid(
                row=len(favorites) + 1, column=0, columnspan=3, sticky="w", pady=(8, 2))

    # ----------------------------------------------------------- supprimer --
    def _build_delete(self, page) -> None:
        app = self.app
        card = Card(page, "Quand tu supprimes un fichier",
                    f"Il va dans {TRASH_NAME} : tu peux toujours le récupérer.")
        card.switch("Demander confirmation", "Une question avant chaque suppression.",
                    app.var_confirm, app.on_settings_changed)
        card = Card(page, "Sur une clé USB ou un disque réseau", "Il n'y a pas de Corbeille à cet endroit.")
        card.choice("Mettre le fichier de côté",
                    f"Conseillé. Il va dans « {TRASH_FOLDER_NAME} », que tu vides quand tu es sûr.",
                    app.var_no_trash, "folder", app.on_settings_changed)
        card.choice("Le supprimer définitivement", "Impossible de revenir en arrière.",
                    app.var_no_trash, "permanent", app.on_settings_changed)

    # ------------------------------------------------ affichage et lecture --
    def _build_look(self, page) -> None:
        app = self.app
        card = Card(page, "Thème")
        card.choice("Comme l'ordinateur", "Clair ou sombre selon ta machine, et change en même temps qu'elle.",
                    app.var_theme, "system", app.on_theme_changed)
        card.choice("Sombre", "Les photos ressortent mieux.", app.var_theme, "dark", app.on_theme_changed)
        card.choice("Clair", "Plus lisible dans une pièce très éclairée.", app.var_theme, "light", app.on_theme_changed)
        card = Card(page, "Vidéos et musiques")
        card.switch("Lancer la lecture automatiquement", "Sinon, la barre d'espace la lance.",
                    app.var_autoplay, app.on_settings_changed)
        card.switch("Couper le son au départ", "La touche M remet ou coupe le son.",
                    app.var_start_muted, app.on_mute_setting_changed)
        card = Card(page, "Aide pendant le tri")
        card.switch("Signaler les doublons", "Quand le même fichier existe ailleurs dans le dossier.",
                    app.var_duplicates, app.on_duplicates_setting_changed)
        card.switch("Signaler les photos ratées", "Floues ou très sombres.",
                    app.var_bad_photos, app.on_bad_photos_setting_changed)

    # ----------------------------------------------------------- programme --
    def _build_program(self, page) -> None:
        app = self.app
        card = Card(page, "Mises à jour")
        card.switch("Mettre à jour automatiquement", "La nouvelle version s'installe quand tu fermes le programme.",
                    app.var_auto_update, app.on_settings_changed)
        line = card.button(f"Version {__version__}", " ", "Vérifier maintenant",
                           lambda: app._start_update_check(manual=True))
        self.update_label = line.labels[1]
        self.set_update_status("")
        card = Card(page, "Aide")
        card.button("Configuration de départ", "Reprend les questions de la première ouverture.", "Refaire",
                    app.start_wizard)
        card.button("Journal", "Le détail de ce que le programme a fait, utile en cas de problème.", "Ouvrir",
                    app.open_log)
        if appimage():
            card.button("Menu des applications", "Pour ouvrir Tri Fichiers comme tes autres programmes.", "Ajouter",
                        app.add_to_menu)

    def set_update_status(self, text: str) -> None:
        self.update_label.configure(text=text or "Les nouveautés sont dans l'onglet « Quoi de neuf ? ».")
