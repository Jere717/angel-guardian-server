from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk


def _pick_font(available: set[str], candidates: list[str], fallback: str) -> str:
    for name in candidates:
        if name in available:
            return name
    return fallback


def _build_fonts(root: tk.Tk) -> dict[str, tuple]:
    available = set(tkfont.families(root))
    display_font = _pick_font(
        available,
        ["Montserrat", "Fira Sans", "Source Sans 3", "Avenir Next", "Avenir", "Ubuntu", "Noto Sans"],
        "Segoe UI",
    )
    body_font = _pick_font(
        available,
        ["Fira Sans", "Source Sans 3", "Montserrat", "Avenir Next", "Avenir", "Ubuntu", "Noto Sans"],
        "Segoe UI",
    )
    mono_font = _pick_font(
        available,
        ["JetBrains Mono", "Fira Code", "Cascadia Mono", "Consolas", "Courier New"],
        "Consolas",
    )

    return {
        "display": (display_font, 20, "bold"),
        "title": (display_font, 14, "bold"),
        "section": (display_font, 12, "bold"),
        "body": (body_font, 10),
        "body_bold": (body_font, 10, "bold"),
        "small": (body_font, 9),
        "mono": (mono_font, 9),
    }


def _configure_panel_style(style: ttk.Style, name: str, background: str, border: str) -> None:
    style.configure(
        name,
        background=background,
        relief="solid",
        borderwidth=1,
        bordercolor=border,
        lightcolor=border,
        darkcolor=border,
    )


def apply_theme(style: ttk.Style, root: tk.Tk) -> tuple[dict, dict]:
    fonts = _build_fonts(root)
    colors = {
        "bg": "#F3F5F8",
        "card": "#FFFFFF",
        "card_alt": "#F7FAFC",
        "accent": "#2563EB",
        "accent_dark": "#1D4ED8",
        "accent_soft": "#DBEAFE",
        "accent_tint": "#EFF6FF",
        "text": "#17212B",
        "muted": "#667085",
        "border": "#D9E2EC",
        "input_bg": "#FBFCFE",
        "header": "#173B70",
        "header_start": "#102A4C",
        "header_end": "#1E5AA8",
        "header_orb_1": "#2B63AC",
        "header_orb_2": "#91B6E5",
        "header_subtext": "#D8E7FB",
        "nav_bg": "#EDF2F7",
        "nav_active": "#2563EB",
        "nav_active_fg": "#FFFFFF",
        "nav_inactive": "#FFFFFF",
        "nav_inactive_fg": "#23405F",
        "personal": "#B65A3D",
        "personal_dark": "#95492F",
        "personal_light": "#F7FAFC",
        "estudiantes": "#2F855A",
        "estudiantes_dark": "#276749",
        "estudiantes_light": "#F7FAFC",
        "familiar": "#4C6FAF",
        "familiar_dark": "#3B5B95",
        "familiar_light": "#F7FAFC",
        "all": "#334155",
        "all_dark": "#1F2937",
        "all_light": "#F7FAFC",
        "ok_soft": "#ECFDF3",
        "pending_soft": "#FFF7E5",
        "operational": "#D97706",
        "operational_dark": "#B45309",
        "operational_soft": "#FEF3C7",
        "emergency": "#DC2626",
        "emergency_dark": "#B91C1C",
        "emergency_soft": "#FEE2E2",
        "simulacro": "#9C27B0",
        "simulacro_dark": "#7B1FA2",
        "simulacro_soft": "#F3E5F5",
        "log_bg": "#0F172A",
        "log_fg": "#E5EDF7",
        "tooltip_bg": "#FFFFFF",
        "tooltip_fg": "#243444",
        "tooltip_border": "#D8E1EA",
    }

    style.theme_use("clam")

    style.configure("Main.TFrame", background=colors["bg"])
    _configure_panel_style(style, "Panel.TFrame", colors["card"], colors["border"])
    style.configure("Card.TFrame", background=colors["card"], relief="flat", borderwidth=0)
    style.configure("Toolbar.TFrame", background=colors["card"], relief="flat", borderwidth=0)
    style.configure("Subtle.TFrame", background=colors["card_alt"], relief="flat", borderwidth=0)
    style.configure("Row.TFrame", background=colors["card"], relief="flat", borderwidth=0)
    style.configure("Nav.TFrame", background=colors["nav_bg"])

    style.configure(
        "Nav.TButton",
        background=colors["nav_inactive"],
        foreground=colors["nav_inactive_fg"],
        font=fonts["body_bold"],
        padding=(16, 8),
        borderwidth=0,
    )
    style.map(
        "Nav.TButton",
        background=[("active", colors["accent_tint"]), ("!active", colors["nav_inactive"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["nav_inactive_fg"])],
    )
    style.configure(
        "NavActive.TButton",
        background=colors["nav_active"],
        foreground=colors["nav_active_fg"],
        font=fonts["body_bold"],
        padding=(16, 8),
        borderwidth=0,
    )
    style.map(
        "NavActive.TButton",
        background=[("active", colors["accent_dark"]), ("!active", colors["nav_active"])],
        foreground=[("active", colors["nav_active_fg"]), ("!active", colors["nav_active_fg"])],
    )

    _configure_panel_style(style, "HomeCard.TFrame", colors["card"], colors["border"])
    style.configure("HomeTitle.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["title"])
    style.configure("HomeBody.TLabel", background=colors["card"], foreground=colors["muted"], font=fonts["body"])

    style.configure("Header.TLabel", background=colors["header"], foreground="#FFFFFF", font=fonts["display"])
    style.configure(
        "HeaderSub.TLabel",
        background=colors["header"],
        foreground=colors["header_subtext"],
        font=fonts["small"],
    )
    style.configure(
        "PageTitle.TLabel",
        background=colors["bg"],
        foreground=colors["text"],
        font=fonts["display"],
    )
    style.configure(
        "PageMuted.TLabel",
        background=colors["bg"],
        foreground=colors["muted"],
        font=fonts["small"],
    )
    style.configure(
        "PageSection.TLabel",
        background=colors["bg"],
        foreground=colors["text"],
        font=fonts["section"],
    )
    style.configure("Section.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["section"])
    style.configure("Muted.TLabel", background=colors["card"], foreground=colors["muted"], font=fonts["small"])
    style.configure("Subtle.TLabel", background=colors["card_alt"], foreground=colors["text"], font=fonts["body"])
    style.configure(
        "SubtleMuted.TLabel",
        background=colors["card_alt"],
        foreground=colors["muted"],
        font=fonts["small"],
    )
    style.configure("Toolbar.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["body"])
    style.configure(
        "ToolbarMuted.TLabel",
        background=colors["card"],
        foreground=colors["muted"],
        font=fonts["small"],
    )
    style.configure("Status.TLabel", background=colors["bg"], foreground=colors["muted"], font=fonts["small"])
    style.configure("TLabel", background=colors["card"], foreground=colors["text"], font=fonts["body"])

    style.configure(
        "TEntry",
        foreground=colors["text"],
        fieldbackground=colors["input_bg"],
        background=colors["input_bg"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
    )
    style.configure(
        "TCombobox",
        foreground=colors["text"],
        fieldbackground=colors["input_bg"],
        background=colors["input_bg"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        arrowsize=14,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors["input_bg"])],
        foreground=[("readonly", colors["text"])],
    )
    style.configure("TCheckbutton", background=colors["card"], foreground=colors["text"], font=fonts["body"])
    style.map(
        "TCheckbutton",
        background=[("active", colors["card"])],
        foreground=[("active", colors["text"])],
    )

    style.configure(
        "Accent.TButton",
        background=colors["accent"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 7),
        borderwidth=0,
    )
    style.map(
        "Accent.TButton",
        background=[("active", colors["accent_dark"]), ("!active", colors["accent"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "Ghost.TButton",
        background=colors["card_alt"],
        foreground=colors["accent_dark"],
        font=fonts["body_bold"],
        padding=(11, 6),
        borderwidth=0,
    )
    style.map(
        "Ghost.TButton",
        background=[("active", colors["accent_soft"]), ("!active", colors["card_alt"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["accent_dark"])],
    )

    style.configure("PersonalCard.TFrame", background=colors["personal_light"], relief="flat", borderwidth=0)
    style.configure("EstudianteCard.TFrame", background=colors["estudiantes_light"], relief="flat", borderwidth=0)
    style.configure("FamiliarCard.TFrame", background=colors["familiar_light"], relief="flat", borderwidth=0)
    style.configure("PersonalBody.TLabel", background=colors["personal_light"], foreground=colors["text"], font=fonts["body"])
    style.configure(
        "EstudianteBody.TLabel",
        background=colors["estudiantes_light"],
        foreground=colors["text"],
        font=fonts["body"],
    )
    style.configure("FamiliarBody.TLabel", background=colors["familiar_light"], foreground=colors["text"], font=fonts["body"])
    style.configure("PersonalHeader.TLabel", background=colors["personal"], foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure(
        "EstudianteHeader.TLabel",
        background=colors["estudiantes"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
    )
    style.configure("FamiliarHeader.TLabel", background=colors["familiar"], foreground="#FFFFFF", font=fonts["body_bold"])

    style.configure(
        "Personal.TButton",
        background=colors["personal"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(10, 6),
        borderwidth=0,
    )
    style.map(
        "Personal.TButton",
        background=[("active", colors["personal_dark"]), ("!active", colors["personal"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "Estudiante.TButton",
        background=colors["estudiantes"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(10, 6),
        borderwidth=0,
    )
    style.map(
        "Estudiante.TButton",
        background=[("active", colors["estudiantes_dark"]), ("!active", colors["estudiantes"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "Familiar.TButton",
        background=colors["familiar"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(10, 6),
        borderwidth=0,
    )
    style.map(
        "Familiar.TButton",
        background=[("active", colors["familiar_dark"]), ("!active", colors["familiar"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "All.TButton",
        background=colors["all"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 7),
        borderwidth=0,
    )
    style.map(
        "All.TButton",
        background=[("active", colors["all_dark"]), ("!active", colors["all"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )

    style.configure(
        "ModeOn.TButton",
        background=colors["accent_tint"],
        foreground=colors["accent_dark"],
        font=fonts["body_bold"],
        padding=(10, 6),
        borderwidth=0,
    )
    style.map(
        "ModeOn.TButton",
        background=[("active", colors["accent_soft"]), ("!active", colors["accent_tint"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["accent_dark"])],
    )
    style.configure(
        "ModeOff.TButton",
        background=colors["card_alt"],
        foreground=colors["muted"],
        font=fonts["body_bold"],
        padding=(10, 6),
        borderwidth=0,
    )
    style.map(
        "ModeOff.TButton",
        background=[("active", colors["accent_tint"]), ("!active", colors["card_alt"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["muted"])],
    )
    style.configure(
        "ChannelActive.TButton",
        background=colors["accent"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 7),
        borderwidth=0,
    )
    style.map(
        "ChannelActive.TButton",
        background=[("active", colors["accent_dark"]), ("!active", colors["accent"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "ChannelInactive.TButton",
        background=colors["card_alt"],
        foreground=colors["accent_dark"],
        font=fonts["body_bold"],
        padding=(12, 7),
        borderwidth=0,
    )
    style.map(
        "ChannelInactive.TButton",
        background=[("active", colors["accent_soft"]), ("!active", colors["card_alt"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["accent_dark"])],
    )

    style.configure(
        "OperationalActive.TButton",
        background=colors["operational"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "OperationalActive.TButton",
        background=[("active", colors["operational_dark"]), ("!active", colors["operational"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "OperationalInactive.TButton",
        background=colors["operational_soft"],
        foreground=colors["operational_dark"],
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "OperationalInactive.TButton",
        background=[("active", "#FDE68A"), ("!active", colors["operational_soft"])],
        foreground=[("active", colors["operational_dark"]), ("!active", colors["operational_dark"])],
    )
    style.configure(
        "EmergencyActive.TButton",
        background=colors["emergency"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "EmergencyActive.TButton",
        background=[("active", colors["emergency_dark"]), ("!active", colors["emergency"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "EmergencyInactive.TButton",
        background=colors["emergency_soft"],
        foreground=colors["emergency_dark"],
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "EmergencyInactive.TButton",
        background=[("active", "#FECACA"), ("!active", colors["emergency_soft"])],
        foreground=[("active", colors["emergency_dark"]), ("!active", colors["emergency_dark"])],
    )

    style.configure(
        "SimulacroActive.TButton",
        background=colors["simulacro"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "SimulacroActive.TButton",
        background=[("active", colors["simulacro_dark"]), ("!active", colors["simulacro"])],
        foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "SimulacroInactive.TButton",
        background=colors["simulacro_soft"],
        foreground=colors["simulacro_dark"],
        font=fonts["body_bold"],
        padding=(12, 10),
        borderwidth=0,
    )
    style.map(
        "SimulacroInactive.TButton",
        background=[("active", "#E1BEE7"), ("!active", colors["simulacro_soft"])],
        foreground=[("active", colors["simulacro_dark"]), ("!active", colors["simulacro_dark"])],
    )

    style.configure("Inset.TFrame", background=colors["card_alt"], relief="flat", borderwidth=0)
    style.configure("Inset.TLabel", background=colors["card_alt"], foreground=colors["text"], font=fonts["body"])
    style.configure("InsetMuted.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["small"])

    style.configure(
        "Treeview",
        background=colors["card"],
        fieldbackground=colors["card"],
        foreground=colors["text"],
        rowheight=32,
        font=fonts["small"],
        borderwidth=0,
    )
    style.configure(
        "Treeview.Heading",
        background=colors["card_alt"],
        foreground=colors["text"],
        font=fonts["body_bold"],
        relief="flat",
        padding=(8, 8),
    )
    style.map(
        "Treeview",
        background=[("selected", colors["accent"])],
        foreground=[("selected", "#FFFFFF")],
    )
    style.map(
        "Treeview.Heading",
        background=[("active", colors["accent_tint"]), ("!active", colors["card_alt"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["text"])],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=colors["card_alt"],
        troughcolor=colors["bg"],
        arrowcolor=colors["accent_dark"],
        bordercolor=colors["border"],
        lightcolor=colors["card_alt"],
        darkcolor=colors["card_alt"],
    )
    style.configure(
        "Horizontal.TScrollbar",
        background=colors["card_alt"],
        troughcolor=colors["bg"],
        arrowcolor=colors["accent_dark"],
        bordercolor=colors["border"],
        lightcolor=colors["card_alt"],
        darkcolor=colors["card_alt"],
    )

    return colors, fonts
