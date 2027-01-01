"""Petits composants d'interface sobres (dessinés sur Canvas)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .system import IS_MAC, IS_WINDOWS

FONT_FAMILY = "Segoe UI" if IS_WINDOWS else ".AppleSystemUIFont" if IS_MAC else "DejaVu Sans"


def pt(size: int) -> int:
    """Taille de texte : à nombre égal, macOS affiche les polices un quart plus petites que Windows."""
    return round(size * 4 / 3) if IS_MAC else size



def short_path(path: str, limit: int = 60) -> str:
    return path if len(path) <= limit else "…" + path[-(limit - 1):]


def short_end(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def capitalized(text: str) -> str:
    return text[:1].upper() + text[1:]


PALETTES = {
    "dark": {
        "bg": "#1c1c1c", "surface": "#262626", "hover": "#303030", "border": "#333333",
        "text": "#ececec", "muted": "#8c8c8c", "faint": "#5a5a5a", "text_bg": "#222222",
        "delete": "#f07167", "keep": "#5cc98a", "move": "#72a7ff", "skip": "#c8c8c8",
        "track": "#3a3a3a", "fill": "#72a7ff", "banner": "#25303f", "fixed": "#e0a856",
    },
    "light": {
        "bg": "#fafafa", "surface": "#ffffff", "hover": "#f0f0f0", "border": "#dedede",
        "text": "#1f1f1f", "muted": "#6b6b6b", "faint": "#b5b5b5", "text_bg": "#ffffff",
        "delete": "#d64541", "keep": "#23955a", "move": "#2c6fd1", "skip": "#4a4a4a",
        "track": "#e2e2e2", "fill": "#2c6fd1", "banner": "#e8f0fc", "fixed": "#a86a00",
    },
}


def rounded_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundButton(tk.Canvas):
    """Bouton arrondi avec un libellé et un petit rappel de touche dessous."""

    def __init__(self, master, text: str, hint: str = "", command=None, accent: str = "text",
                 width: int = 150, height: int = 58, font_size: int = 12) -> None:
        super().__init__(master, width=width, height=height, highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.hint, self.command, self.accent = text, hint, command, accent
        self.w, self.h = width, height
        self.font = (FONT_FAMILY, pt(font_size), "bold")
        self.hint_font = (FONT_FAMILY, pt(9))
        self.palette = PALETTES["dark"]
        self.enabled = True
        self.hover = False
        self.flashing = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._on_click)
        self._draw()

    def set_palette(self, palette: dict) -> None:
        self.palette = palette
        self.configure(bg=palette["bg"])
        self._draw()

    def set_text(self, text: str, hint: str | None = None) -> None:
        self.text = text
        if hint is not None:
            self.hint = hint
        self._draw()

    def set_enabled(self, enabled: bool) -> None:
        if enabled != self.enabled:
            self.enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
            self._draw()

    def flash(self) -> None:
        """Retour visuel quand l'action est déclenchée au clavier."""
        self.flashing = True
        self._draw()
        self.after(140, self._end_flash)

    def _end_flash(self) -> None:
        self.flashing = False
        self._draw()

    def _set_hover(self, value: bool) -> None:
        self.hover = value
        self._draw()

    def _on_click(self, event) -> None:
        if self.enabled and self.command and 0 <= event.x <= self.w and 0 <= event.y <= self.h:
            self.command()

    def _draw(self) -> None:
        p = self.palette
        self.delete("all")
        accent = p.get(self.accent, p["text"])
        if self.flashing:
            fill, outline, color, hint_color = accent, accent, p["bg"], p["bg"]
        else:
            fill = p["hover"] if self.hover and self.enabled else p["surface"]
            outline = p["border"]
            color = accent if self.enabled else p["faint"]
            hint_color = p["muted"] if self.enabled else p["faint"]
        rounded_rect(self, 1, 1, self.w - 2, self.h - 2, 14, fill=fill, outline=outline)
        if self.hint:
            self.create_text(self.w / 2, self.h / 2 - 8, text=self.text, fill=color, font=self.font)
            self.create_text(self.w / 2, self.h / 2 + 13, text=self.hint, fill=hint_color, font=self.hint_font)
        else:
            self.create_text(self.w / 2, self.h / 2, text=self.text, fill=color, font=self.font)


class SeekBar(tk.Canvas):
    """Fine barre de progression cliquable (lecture vidéo / audio)."""

    def __init__(self, master, on_seek=None, height: int = 16) -> None:
        super().__init__(master, height=height, highlightthickness=0, bd=0, cursor="hand2")
        self.on_seek = on_seek
        self.fraction = 0.0
        self.palette = PALETTES["dark"]
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", self._click)

    def set_palette(self, palette: dict) -> None:
        self.palette = palette
        self.configure(bg=palette["bg"])
        self._draw()

    def set_fraction(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, fraction))
        if abs(fraction - self.fraction) > 0.001:
            self.fraction = fraction
            self._draw()

    def _click(self, event) -> None:
        width = max(self.winfo_width(), 1)
        if self.on_seek:
            self.on_seek(max(0.0, min(1.0, event.x / width)))

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        y = h / 2
        self.create_line(6, y, w - 6, y, fill=self.palette["track"], width=4, capstyle="round")
        x = 6 + (w - 12) * self.fraction
        if self.fraction > 0:
            self.create_line(6, y, x, y, fill=self.palette["fill"], width=4, capstyle="round")
        self.create_oval(x - 6, y - 6, x + 6, y + 6, fill=self.palette["fill"], outline="")


class Banner(tk.Frame):
    """Bande d'information : un texte, des actions à droite, et une croix. À placer par l'appelant."""

    def __init__(self, master, on_close) -> None:
        super().__init__(master, bd=0, highlightthickness=0)
        self.palette = PALETTES["dark"]
        self.label = tk.Label(self, text="", anchor="w", justify="left", font=(FONT_FAMILY, pt(10)))
        self.label.pack(side="left", padx=(12, 8), pady=7)
        self.cross = tk.Label(self, text="✕", cursor="hand2", font=(FONT_FAMILY, pt(10)))
        self.cross.pack(side="right", padx=(4, 10))
        self.cross.bind("<Button-1>", lambda e: on_close())
        self.actions = tk.Frame(self, bd=0)
        self.actions.pack(side="right")

    def fill(self, text: str, links=(), main=None) -> None:
        """links : [(texte, action)] ; main : l'action principale, en bouton."""
        for child in self.actions.winfo_children():
            child.destroy()
        self.label.configure(text=text)
        for label, command in links:
            link = tk.Label(self.actions, text=label, cursor="hand2", font=(FONT_FAMILY, pt(10), "bold"))
            link.pack(side="left", padx=8)
            link.bind("<Button-1>", lambda e, c=command: c())
        if main:
            ttk.Button(self.actions, text=main[0], command=main[1], style="Accent.TButton", takefocus=False).pack(
                side="left", padx=8, pady=4)
        self.set_palette(self.palette)

    def set_palette(self, palette: dict) -> None:
        self.palette = palette
        for widget in (self, self.label, self.cross, self.actions, *self.actions.winfo_children()):
            if not isinstance(widget, ttk.Button):
                widget.configure(bg=palette["banner"])
        self.label.configure(fg=palette["text"])
        self.cross.configure(fg=palette["muted"])
        for link in self.actions.winfo_children():
            if not isinstance(link, ttk.Button):
                link.configure(fg=palette["fill"])


HIDDEN_SCROLLBAR = "Hidden.Vertical.TScrollbar"  # sans aucun élément ; défini avec le thème


class ScrollableFrame(ttk.Frame):
    """Cadre qui défile à la molette quand son contenu dépasse la fenêtre."""

    def __init__(self, master, max_width: int = 10_000, **kw) -> None:
        super().__init__(master, **kw)
        self.max_width = max_width
        self.canvas = tk.Canvas(self, highlightthickness=0, bd=0)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas, padding=(4, 4, 18, 12))
        # Largeur toujours imposée : sinon elle dépendrait du texte, qui revient à la ligne selon la largeur.
        self._window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw", width=min(600, max_width))
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, minsize=self.scrollbar.winfo_reqwidth())
        self.rowconfigure(0, weight=1)
        self.inner.bind("<Configure>", self._update_region)
        self.canvas.bind("<Configure>", self._fit_width)
        self.bind_all("<MouseWheel>", self._wheel, add="+")
        self.bind_all("<Button-4>", self._wheel, add="+")
        self.bind_all("<Button-5>", self._wheel, add="+")

    def set_background(self, color: str) -> None:
        self.canvas.configure(bg=color)

    def _update_region(self, _event=None) -> None:
        height = self.inner.winfo_reqheight()
        self.canvas.configure(scrollregion=(0, 0, self.inner.winfo_reqwidth(), height))
        # Barre vidée, pas retirée : le Mac laisserait son image à l'écran. La largeur du contenu ne bouge pas non plus.
        needed = height > self.canvas.winfo_height()
        self.scrollbar.configure(style="Vertical.TScrollbar" if needed else HIDDEN_SCROLLBAR)

    def _fit_width(self, event) -> None:
        if event.width > 100:  # pas encore affiché
            self.canvas.itemconfigure(self._window, width=min(event.width, self.max_width))
        self._update_region()

    def to_top(self) -> None:
        self.canvas.yview_moveto(0)

    def _wheel(self, event) -> None:
        if not self.winfo_ismapped():
            return
        widget = event.widget
        while widget is not None:
            if widget is self:
                break
            widget = getattr(widget, "master", None)
        else:
            return
        if self.inner.winfo_height() <= self.canvas.winfo_height():
            return
        if getattr(event, "num", None) == 4:
            step = -1
        elif getattr(event, "num", None) == 5:
            step = 1
        else:
            step = -1 if event.delta > 0 else 1
        self.canvas.yview_scroll(step * 3, "units")
