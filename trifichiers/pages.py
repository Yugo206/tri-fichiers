"""Pages rangées : une liste de sujets à gauche, le sujet choisi à droite (Paramètres, Quoi de neuf ?)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .widgets import FONT_FAMILY, PALETTES, ScrollableFrame, pt, rounded_rect

NAV_WIDTH = 210
PAGE_WIDTH = 720  # au-delà, les lignes deviennent trop longues à lire


class NavItem(tk.Canvas):
    def __init__(self, master, text: str, detail: str, color: str, command) -> None:
        self.text, self.detail, self.color = text, detail, color  # color : nom dans la palette
        self.h = 54 if detail else 38
        super().__init__(master, width=NAV_WIDTH, height=self.h, highlightthickness=0, bd=0, cursor="hand2")
        self.palette, self.selected, self.hover = PALETTES["dark"], False, False
        self.bind("<ButtonRelease-1>", lambda e: command())
        self.bind("<Enter>", lambda e: self.update_look(hover=True))
        self.bind("<Leave>", lambda e: self.update_look(hover=False))

    def update_look(self, **changes) -> None:
        for name, value in changes.items():
            setattr(self, name, value)
        p = self.palette
        self.configure(bg=p["bg"])
        self.delete("all")
        if self.selected or self.hover:
            rounded_rect(self, 1, 1, NAV_WIDTH - 2, self.h - 2, 10, fill=p["hover"] if self.selected else p["surface"])
        if self.selected:
            self.create_line(6, self.h / 2 - 7, 6, self.h / 2 + 7, fill=p["fill"], width=3, capstyle="round")
        font = (FONT_FAMILY, pt(10), "bold") if self.selected else (FONT_FAMILY, pt(10))
        y = self.h / 2 - (9 if self.detail else 0)
        self.create_text(18, y, text=self.text, anchor="w", font=font, fill=p["text"])
        if self.detail:
            self.create_text(18, y + 19, text=self.detail, anchor="w", font=(FONT_FAMILY, pt(9)), fill=p[self.color])


class SidePages(ttk.Frame):
    """Cadre à deux colonnes. `on_show(clé)` est appelé quand un sujet est choisi."""

    def __init__(self, master, on_show) -> None:
        super().__init__(master, padding=(8, 16, 0, 8))
        self.on_show = on_show
        self.current = ""
        self.palette = PALETTES["dark"]
        self.items: dict[str, NavItem] = {}
        self.columnconfigure(1, weight=1)
        self.rowconfigure(0, weight=1)
        side = ttk.Frame(self)
        side.grid(row=0, column=0, sticky="ns", padx=(0, 26))
        side.rowconfigure(0, weight=1)
        self.nav = ttk.Frame(side)
        self.nav.grid(row=0, column=0, sticky="n")
        self.footer = ttk.Label(side, style="Small.TLabel", wraplength=NAV_WIDTH - 20, justify="left")
        self.footer.grid(row=1, column=0, sticky="sw", padx=(8, 0))
        self.scroll = ScrollableFrame(self, max_width=PAGE_WIDTH)
        self.scroll.grid(row=0, column=1, sticky="nsew")
        self.inner = self.scroll.inner
        self.inner.columnconfigure(0, weight=1)

    def set_items(self, items: list[tuple[str, str, str, str]]) -> None:
        """[(clé, titre, détail, couleur du détail)] : remplace la liste de gauche."""
        for item in self.items.values():
            item.destroy()
        self.items = {}
        for row, (key, text, detail, color) in enumerate(items):
            item = NavItem(self.nav, text, detail, color, lambda k=key: self.select(k))
            item.grid(row=row, column=0, pady=1)
            item.update_look(palette=self.palette, selected=key == self.current)
            self.items[key] = item

    def select(self, key: str) -> None:
        self.current = key
        for name, item in self.items.items():
            item.update_look(selected=name == key)
        self.on_show(key)
        self.scroll.to_top()

    def set_palette(self, palette: dict) -> None:
        self.palette = palette
        self.scroll.set_background(palette["bg"])
        for item in self.items.values():
            item.update_look(palette=palette)


class Card(ttk.Frame):
    """Encadré avec un titre au-dessus, et des lignes « texte à gauche, réglage à droite »."""

    def __init__(self, master, title: str = "", note: str = "", title_style: str = "Strong.TLabel") -> None:
        self.outer = ttk.Frame(master)
        self.outer.columnconfigure(0, weight=1)
        if title:
            ttk.Label(self.outer, text=title, style=title_style).grid(row=0, column=0, sticky="w", padx=2)
        if note:
            wrapping_label(self.outer, note, "Muted.TLabel").grid(row=1, column=0, sticky="ew", padx=2, pady=(2, 0))
        super().__init__(self.outer, style="Card.TFrame", padding=(18, 6))
        super().grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.columnconfigure(0, weight=1)
        self._rows = 0
        self.outer.grid(row=master.grid_size()[1], column=0, sticky="ew", pady=(0, 24))

    def add(self) -> ttk.Frame:
        """Nouvelle ligne vide, séparée de la précédente par un trait."""
        if self._rows:
            ttk.Separator(self).grid(row=self._rows * 2 - 1, column=0, sticky="ew")
        line = ttk.Frame(self, padding=(0, 9))
        line.grid(row=self._rows * 2, column=0, sticky="ew")
        line.columnconfigure(1, weight=1)
        self._rows += 1
        return line

    def text(self, title: str, detail: str = "", strong: bool = False) -> ttk.Frame:
        line = self.add()
        texts = ttk.Frame(line)
        texts.grid(row=0, column=1, sticky="ew")
        texts.columnconfigure(0, weight=1)
        line.labels = [wrapping_label(texts, title, "Strong.TLabel" if strong else "TLabel")]
        if detail:
            line.labels.append(wrapping_label(texts, detail, "Muted.TLabel"))
        for row, label in enumerate(line.labels):
            label.grid(row=row, column=0, sticky="ew", pady=(2, 0) if row else 0)
        return line

    def switch(self, title: str, detail: str, variable, command) -> None:
        line = self.text(title, detail)
        control = ttk.Checkbutton(line, variable=variable, command=command, style="Switch.TCheckbutton", takefocus=False)
        control.grid(row=0, column=2, padx=(20, 0))
        clickable(line, control)

    def choice(self, title: str, detail: str, variable, value: str, command) -> ttk.Frame:
        line = self.text(title, detail)
        control = ttk.Radiobutton(line, variable=variable, value=value, command=command, takefocus=False)
        control.grid(row=0, column=0, padx=(0, 8))
        clickable(line, control)
        return line

    def menu(self, title: str, detail: str, variable, values: list[str], command, width: int = 26) -> None:
        line = self.text(title, detail)
        box = ttk.Combobox(line, textvariable=variable, values=values, state="readonly", width=width, takefocus=False)
        box.grid(row=0, column=2, padx=(20, 0))
        box.bind("<<ComboboxSelected>>", lambda e: (box.selection_clear(), command()))

    def button(self, title: str, detail: str, label: str, command) -> ttk.Frame:
        line = self.text(title, detail)
        ttk.Button(line, text=label, command=command, takefocus=False).grid(row=0, column=2, padx=(20, 0))
        return line


def clickable(line: ttk.Frame, control) -> None:
    """Cliquer sur le texte revient à cliquer sur le réglage."""
    for label in line.labels:
        label.configure(cursor="hand2")
        label.bind("<Button-1>", lambda e: control.invoke())


def wrapping_label(master, text: str, style: str) -> ttk.Label:
    """Texte qui revient à la ligne selon la place disponible."""
    label = ttk.Label(master, text=text, style=style, wraplength=300, justify="left")

    def fit(event) -> None:
        width = max(120, event.width)
        if str(label.cget("wraplength")) != str(width):
            label.configure(wraplength=width)

    label.bind("<Configure>", fit)
    return label
