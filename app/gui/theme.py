"""Modern light theme for the ttk desktop GUI."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

# Soft teal / slate — light workspace look, not dark/purple defaults.
COLORS = {
    "bg": "#EEF2F1",
    "surface": "#FFFFFF",
    "surface_alt": "#F7FAF9",
    "border": "#D5DEDB",
    "border_strong": "#B8C5C1",
    "text": "#15202B",
    "text_muted": "#5B6B73",
    "accent": "#0F766E",
    "accent_hover": "#0D9488",
    "accent_soft": "#CCFBF1",
    "accent_text": "#FFFFFF",
    "danger": "#B42318",
    "danger_soft": "#FEE4E2",
    "warn": "#B54708",
    "warn_soft": "#FEF0C7",
    "ok": "#027A48",
    "ok_soft": "#D1FADF",
    "pending": "#475467",
    "pending_soft": "#EAECF0",
    "select_bg": "#CCFBF1",
    "select_fg": "#134E4A",
    "header_bg": "#0F766E",
    "header_fg": "#F0FDFA",
    "status_bg": "#E6EEEC",
}

FONTS = {
    "ui": ("Segoe UI", 10),
    "ui_bold": ("Segoe UI", 10, "bold"),
    "title": ("Segoe UI", 16, "bold"),
    "subtitle": ("Segoe UI", 11, "bold"),
    "mono": ("Consolas", 10),
    "small": ("Segoe UI", 9),
}


def _pick_fonts() -> dict[str, tuple[Any, ...]]:
    """Prefer Segoe UI / Inter-like; fall back to DejaVu / TkDefaultFont on Linux."""
    root = tk._default_root  # noqa: SLF001
    families: set[str] = set()
    try:
        if root is not None:
            families = {f.lower() for f in root.tk.call("font", "families")}
    except Exception:  # noqa: BLE001
        families = set()

    def pick(*names: str, size: int, weight: str = "normal") -> tuple[Any, ...]:
        for name in names:
            if name.lower() in families:
                return (name, size, weight) if weight != "normal" else (name, size)
        fallback = "TkDefaultFont"
        return (fallback, size, weight) if weight != "normal" else (fallback, size)

    return {
        "ui": pick("Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans", size=10),
        "ui_bold": pick(
            "Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans", size=10, weight="bold"
        ),
        "title": pick(
            "Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans", size=16, weight="bold"
        ),
        "subtitle": pick(
            "Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans", size=11, weight="bold"
        ),
        "mono": pick("Cascadia Mono", "Consolas", "DejaVu Sans Mono", "Courier", size=10),
        "small": pick("Segoe UI", "Ubuntu", "DejaVu Sans", "Noto Sans", size=9),
    }


def apply_theme(root: tk.Tk) -> dict[str, Any]:
    """Configure ttk styles and root chrome. Returns theme dict (colors, fonts)."""
    fonts = _pick_fonts()
    FONTS.update(fonts)
    c = COLORS

    root.configure(bg=c["bg"])
    try:
        root.option_add("*Font", fonts["ui"])
        root.option_add("*TCombobox*Listbox.font", fonts["ui"])
    except Exception:  # noqa: BLE001
        pass

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", background=c["bg"], foreground=c["text"], font=fonts["ui"])
    style.configure("TFrame", background=c["bg"])
    style.configure("Surface.TFrame", background=c["surface"])
    style.configure("Card.TFrame", background=c["surface"])
    style.configure("Header.TFrame", background=c["header_bg"])
    style.configure("Status.TFrame", background=c["status_bg"])

    style.configure(
        "TLabel",
        background=c["surface"],
        foreground=c["text"],
        font=fonts["ui"],
    )
    style.configure(
        "Surface.TLabel",
        background=c["surface"],
        foreground=c["text"],
        font=fonts["ui"],
    )
    style.configure(
        "Title.TLabel",
        background=c["surface"],
        foreground=c["text"],
        font=fonts["title"],
    )
    style.configure(
        "Subtitle.TLabel",
        background=c["surface"],
        foreground=c["text"],
        font=fonts["subtitle"],
    )
    style.configure(
        "Muted.TLabel",
        background=c["surface"],
        foreground=c["text_muted"],
        font=fonts["small"],
    )
    style.configure(
        "Surface.Muted.TLabel",
        background=c["surface"],
        foreground=c["text_muted"],
        font=fonts["small"],
    )
    style.configure(
        "Header.TLabel",
        background=c["header_bg"],
        foreground=c["header_fg"],
        font=fonts["subtitle"],
    )
    style.configure(
        "HeaderBrand.TLabel",
        background=c["header_bg"],
        foreground=c["header_fg"],
        font=fonts["title"],
    )
    style.configure(
        "HeaderMuted.TLabel",
        background=c["header_bg"],
        foreground="#99F6E4",
        font=fonts["small"],
    )
    style.configure(
        "Status.TLabel",
        background=c["status_bg"],
        foreground=c["text_muted"],
        font=fonts["small"],
        padding=(12, 6),
    )

    style.configure(
        "TButton",
        background=c["surface"],
        foreground=c["text"],
        bordercolor=c["border_strong"],
        lightcolor=c["surface"],
        darkcolor=c["border"],
        focuscolor=c["accent_soft"],
        padding=(12, 7),
        font=fonts["ui"],
    )
    style.map(
        "TButton",
        background=[("active", c["surface_alt"]), ("disabled", c["pending_soft"])],
        foreground=[("disabled", c["text_muted"])],
        bordercolor=[("active", c["accent"])],
    )
    style.configure(
        "Accent.TButton",
        background=c["accent"],
        foreground=c["accent_text"],
        bordercolor=c["accent"],
        lightcolor=c["accent_hover"],
        darkcolor=c["accent"],
        focuscolor=c["accent_soft"],
        padding=(14, 8),
        font=fonts["ui_bold"],
    )
    style.map(
        "Accent.TButton",
        background=[
            ("active", c["accent_hover"]),
            ("disabled", "#99B8B4"),
            ("pressed", "#115E59"),
        ],
        foreground=[("disabled", "#E8F5F3")],
        bordercolor=[("active", c["accent_hover"]), ("disabled", "#99B8B4")],
    )
    style.configure(
        "Ghost.TButton",
        background=c["bg"],
        foreground=c["text"],
        bordercolor=c["border"],
        padding=(12, 7),
    )
    style.map(
        "Ghost.TButton",
        background=[("active", c["accent_soft"])],
        bordercolor=[("active", c["accent"])],
    )

    style.configure(
        "TEntry",
        fieldbackground=c["surface"],
        foreground=c["text"],
        bordercolor=c["border_strong"],
        lightcolor=c["border"],
        darkcolor=c["border"],
        insertcolor=c["text"],
        padding=(8, 6),
        font=fonts["ui"],
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", c["accent"])],
        lightcolor=[("focus", c["accent"])],
        darkcolor=[("focus", c["accent"])],
    )

    style.configure(
        "TCheckbutton",
        background=c["surface"],
        foreground=c["text"],
        focuscolor=c["accent_soft"],
        font=fonts["ui"],
        padding=(2, 2),
    )
    style.map(
        "TCheckbutton",
        background=[("active", c["surface"])],
        foreground=[("disabled", c["text_muted"])],
    )
    style.configure(
        "Surface.TCheckbutton",
        background=c["surface"],
        foreground=c["text"],
    )
    style.map(
        "Surface.TCheckbutton",
        background=[("active", c["surface"])],
    )

    style.configure(
        "TNotebook",
        background=c["bg"],
        borderwidth=0,
        tabmargins=(8, 8, 8, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=c["surface_alt"],
        foreground=c["text_muted"],
        padding=(16, 9),
        font=fonts["ui"],
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", c["surface"]), ("active", c["accent_soft"])],
        foreground=[("selected", c["accent"]), ("active", c["text"])],
        expand=[("selected", (0, 0, 0, 2))],
    )

    style.configure(
        "TLabelframe",
        background=c["surface"],
        foreground=c["text"],
        bordercolor=c["border"],
        lightcolor=c["surface"],
        darkcolor=c["border"],
        relief="solid",
        borderwidth=1,
        padding=12,
    )
    style.configure(
        "TLabelframe.Label",
        background=c["surface"],
        foreground=c["accent"],
        font=fonts["subtitle"],
    )

    style.configure(
        "TSeparator",
        background=c["border"],
    )

    style.configure(
        "Treeview",
        background=c["surface"],
        fieldbackground=c["surface"],
        foreground=c["text"],
        bordercolor=c["border"],
        lightcolor=c["border"],
        darkcolor=c["border"],
        rowheight=28,
        font=fonts["ui"],
    )
    style.configure(
        "Treeview.Heading",
        background=c["surface_alt"],
        foreground=c["text_muted"],
        font=fonts["ui_bold"],
        relief="flat",
        borderwidth=0,
        padding=(8, 6),
    )
    style.map(
        "Treeview",
        background=[("selected", c["select_bg"])],
        foreground=[("selected", c["select_fg"])],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", c["accent_soft"])],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=c["border"],
        troughcolor=c["surface_alt"],
        bordercolor=c["surface_alt"],
        arrowcolor=c["text_muted"],
        lightcolor=c["border"],
        darkcolor=c["border_strong"],
    )
    style.configure(
        "Horizontal.TScrollbar",
        background=c["border"],
        troughcolor=c["surface_alt"],
        bordercolor=c["surface_alt"],
        arrowcolor=c["text_muted"],
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", c["border_strong"]), ("pressed", c["accent"])],
    )

    style.configure("TProgressbar", background=c["accent"], troughcolor=c["accent_soft"])

    return {"colors": c, "fonts": fonts}


def style_text(widget: tk.Text, *, mono: bool = False) -> None:
    c = COLORS
    f = FONTS["mono"] if mono else FONTS["ui"]
    widget.configure(
        bg=c["surface"],
        fg=c["text"],
        insertbackground=c["text"],
        selectbackground=c["select_bg"],
        selectforeground=c["select_fg"],
        relief="flat",
        borderwidth=0,
        highlightthickness=1,
        highlightbackground=c["border"],
        highlightcolor=c["accent"],
        padx=10,
        pady=8,
        font=f,
    )


def style_listbox(widget: tk.Listbox) -> None:
    c = COLORS
    widget.configure(
        bg=c["surface"],
        fg=c["text"],
        selectbackground=c["select_bg"],
        selectforeground=c["select_fg"],
        activestyle="dotbox",
        relief="flat",
        borderwidth=0,
        highlightthickness=1,
        highlightbackground=c["border"],
        highlightcolor=c["accent"],
        font=FONTS["ui"],
    )


def style_canvas(widget: tk.Canvas) -> None:
    widget.configure(
        bg=COLORS["surface"],
        highlightthickness=0,
        bd=0,
    )


def style_paned(widget: tk.PanedWindow) -> None:
    widget.configure(
        bg=COLORS["bg"],
        sashwidth=5,
        sashrelief=tk.FLAT,
        bd=0,
        opaqueresize=True,
    )


TREE_TAGS = {
    "unmapped": {"background": COLORS["danger_soft"], "foreground": COLORS["danger"]},
    "no_slug": {"background": COLORS["danger_soft"], "foreground": COLORS["danger"]},
    "missing_required": {
        "background": COLORS["warn_soft"],
        "foreground": COLORS["warn"],
    },
    "missing_optional": {
        "background": "#FFF7ED",
        "foreground": "#9A3412",
    },
    "ok": {"background": COLORS["ok_soft"], "foreground": COLORS["ok"]},
    "pending": {
        "background": COLORS["pending_soft"],
        "foreground": COLORS["pending"],
    },
}
