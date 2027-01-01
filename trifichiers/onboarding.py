"""Configuration à la première ouverture : quatre petites étapes, qu'on peut passer.

Chaque choix est enregistré tout de suite, avec les mêmes réglages que l'onglet « Paramètres » :
on peut donc quitter à tout moment sans rien perdre, et tout modifier plus tard.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk

from .settings import MAX_FAVORITES, save_settings


class SetupWizard:
    """Écran posé par-dessus la fenêtre principale."""

    def __init__(self, app, on_done=None) -> None:
        self.app = app
        self.on_done = on_done
        self.index = 0
        self.steps = [self._step_theme, self._step_keep, self._step_favorites, self._step_media]
        self.frame = ttk.Frame(app.root)
        self.frame.place(x=0, y=0, relwidth=1, relheight=1)
        self.box = ttk.Frame(self.frame)
        self.box.place(relx=0.5, rely=0.46, anchor="center")
        self.header = ttk.Label(self.box, style="Muted.TLabel")
        self.header.grid(row=0, column=0, sticky="w")
        self.title = ttk.Label(self.box, style="Big.TLabel")
        self.title.grid(row=1, column=0, sticky="w", pady=(4, 6))
        self.subtitle = ttk.Label(self.box, style="Body.TLabel", wraplength=620, justify="left")
        self.subtitle.grid(row=2, column=0, sticky="w")
        # Hauteur fixe : les boutons ne bougent pas d'une étape à l'autre.
        self.body = ttk.Frame(self.box, width=640, height=250)
        self.body.grid(row=3, column=0, sticky="nw", pady=(22, 12))
        self.body.grid_propagate(False)
        self.body.columnconfigure(0, weight=1)
        nav = ttk.Frame(self.box)
        nav.grid(row=4, column=0, sticky="ew")
        nav.columnconfigure(1, weight=1)
        self.btn_skip = ttk.Button(nav, text="Passer", command=self.finish, takefocus=False)
        self.btn_skip.grid(row=0, column=0)
        self.btn_back = ttk.Button(nav, text="Retour", command=self.back, takefocus=False)
        self.btn_back.grid(row=0, column=2, padx=(0, 8))
        self.btn_next = ttk.Button(nav, command=self.next, style="Accent.TButton", takefocus=False)
        self.btn_next.grid(row=0, column=3)
        self.frame.bind("<Return>", lambda e: self.next())
        self.frame.bind("<KP_Enter>", lambda e: self.next())
        self.show()

    # ------------------------------------------------------- navigation --
    def show(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        last = self.index == len(self.steps) - 1
        self.header.configure(text=f"Bienvenue dans Tri Fichiers   ·   étape {self.index + 1} sur {len(self.steps)}")
        self.btn_next.configure(text="Commencer" if last else "Suivant")
        self.btn_back.state(["disabled"] if self.index == 0 else ["!disabled"])
        self.btn_skip.state(["disabled"] if last else ["!disabled"])
        self.steps[self.index]()
        self.frame.lift()
        self.frame.focus_set()

    def next(self) -> None:
        if self.index < len(self.steps) - 1:
            self.index += 1
            self.show()
        else:
            self.finish()

    def back(self) -> None:
        if self.index > 0:
            self.index -= 1
            self.show()

    def finish(self) -> None:
        self.app.settings.setup_done = True
        save_settings(self.app.settings)
        self.frame.destroy()
        self.app.wizard = None
        self.app.root.focus_set()
        if self.on_done:
            self.on_done()

    # ----------------------------------------------------------- étapes --
    def _texts(self, title: str, subtitle: str) -> None:
        self.title.configure(text=title)
        self.subtitle.configure(text=subtitle)

    def _choice(self, row: int, text: str, help_text: str, variable: tk.Variable, value, command) -> None:
        ttk.Radiobutton(self.body, text=text, variable=variable, value=value, command=command,
                        takefocus=False).grid(row=row, column=0, sticky="w")
        ttk.Label(self.body, text=help_text, style="Muted.TLabel", wraplength=580, justify="left").grid(
            row=row + 1, column=0, sticky="w", padx=(30, 0), pady=(0, 14))

    def _step_theme(self) -> None:
        app = self.app
        self._texts("Quel thème préfères-tu ?", "Tout pourra être changé plus tard dans l'onglet « Paramètres ».")
        self._choice(0, "Comme l'ordinateur", "Clair ou sombre selon ta machine, et change en même temps qu'elle.",
                     app.var_theme, "system", self._theme_changed)
        self._choice(2, "Sombre", "Reposant pour les yeux, les photos ressortent mieux.",
                     app.var_theme, "dark", self._theme_changed)
        self._choice(4, "Clair", "Plus lisible dans une pièce très éclairée.",
                     app.var_theme, "light", self._theme_changed)

    def _theme_changed(self) -> None:
        self.app.on_theme_changed()
        self.show()

    def _step_keep(self) -> None:
        app = self.app
        self._texts("Que faire des fichiers gardés ?", "Quand tu appuies sur « Garder » (flèche →) :")
        self._choice(0, "Les laisser à leur place", "Rien ne bouge, le fichier est juste marqué comme trié.",
                     app.var_keep_action, "stay", self._keep_changed)
        folder = app.settings.keep_folder
        self._choice(2, "Les déplacer dans un dossier", folder or "Tu choisis le dossier juste après.",
                     app.var_keep_action, "move", self._keep_changed)
        if folder and app.settings.keep_action == "move":
            ttk.Button(self.body, text="Changer de dossier…", command=self._change_keep_folder,
                       takefocus=False).grid(row=4, column=0, sticky="w", padx=(30, 0))

    def _keep_changed(self) -> None:
        self.app.on_settings_changed()  # demande le dossier s'il manque
        self.show()

    def _change_keep_folder(self) -> None:
        self.app.choose_keep_folder()
        self.show()

    def _step_favorites(self) -> None:
        app = self.app
        self._texts("Tes dossiers favoris (facultatif)",
                    "Pendant le tri, les touches 1 à 9 y rangent le fichier directement.")
        favorites = app.settings.favorite_folders
        shown = favorites[:4]
        for i, folder in enumerate(shown):
            row = ttk.Frame(self.body)
            row.grid(row=i, column=0, sticky="ew", pady=2)
            row.columnconfigure(1, weight=1)
            ttk.Label(row, text=str(i + 1), style="Strong.TLabel", width=3).grid(row=0, column=0)
            ttk.Label(row, text=os.path.basename(folder.rstrip("\\/")) or folder).grid(row=0, column=1, sticky="w")
            ttk.Button(row, text="Retirer", takefocus=False,
                       command=lambda f=folder: self._remove_favorite(f)).grid(row=0, column=2)
        if len(favorites) > len(shown):
            ttk.Label(self.body, text=f"… et {len(favorites) - len(shown)} de plus", style="Muted.TLabel").grid(
                row=8, column=0, sticky="w", pady=(4, 0))
        if len(favorites) < MAX_FAVORITES:
            ttk.Button(self.body, text="Ajouter un dossier…", command=self._add_favorite, takefocus=False).grid(
                row=9, column=0, sticky="w", pady=(10, 0))

    def _add_favorite(self) -> None:
        self.app.add_favorite()
        self.show()

    def _remove_favorite(self, folder: str) -> None:
        self.app.remove_favorite(folder)
        self.show()

    def _step_media(self) -> None:
        app = self.app
        self._texts("Et pour les vidéos et musiques ?", "Elles sont lues directement dans la fenêtre.")
        for row, text, help_text, variable, command in (
            (0, "Lancer la lecture automatiquement", "Sinon, la barre d'espace lance la lecture.",
             app.var_autoplay, app.on_settings_changed),
            (2, "Couper le son au départ", "La touche M remet ou coupe le son à tout moment.",
             app.var_start_muted, app.on_mute_setting_changed),
        ):
            ttk.Checkbutton(self.body, text=text, variable=variable, command=command, takefocus=False).grid(
                row=row, column=0, sticky="w")
            ttk.Label(self.body, text=help_text, style="Muted.TLabel").grid(
                row=row + 1, column=0, sticky="w", padx=(30, 0), pady=(0, 14))
