from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk


FONT_FAMILIES = (
    "Segoe UI",
    "Aptos",
    "Arial",
    "Inter",
    "Noto Sans",
    "DejaVu Sans",
)
MONO_FONT_FAMILIES = (
    "Cascadia Mono",
    "JetBrains Mono",
    "Consolas",
    "DejaVu Sans Mono",
    "Courier New",
)
TYPE_SCALE = {
    "display": 20,
    "title": 14,
    "section": 12,
    "body": 10,
    "small": 9,
}


def _pick_font(available: set[str], candidates: list[str], fallback: str) -> str:
    for name in candidates:
        if name in available:
            return name
    return fallback


def _build_fonts(root: tk.Tk) -> dict[str, tuple]:
    available = set(tkfont.families(root))
    default_font = tkfont.nametofont("TkDefaultFont", root=root).actual("family")
    ui_font = _pick_font(available, list(FONT_FAMILIES), default_font)
    mono_font = _pick_font(available, list(MONO_FONT_FAMILIES), default_font)

    return {
        "display": (ui_font, TYPE_SCALE["display"], "bold"),
        "title": (ui_font, TYPE_SCALE["title"], "bold"),
        "section": (ui_font, TYPE_SCALE["section"], "bold"),
        "body": (ui_font, TYPE_SCALE["body"]),
        "body_bold": (ui_font, TYPE_SCALE["body"], "bold"),
        "small": (ui_font, TYPE_SCALE["small"]),
        "small_bold": (ui_font, TYPE_SCALE["small"], "bold"),
        "mono": (mono_font, TYPE_SCALE["small"]),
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


def apply_theme(style: ttk.Style, root: tk.Tk, is_light_mode: bool = False) -> tuple[dict, dict]:
    fonts = _build_fonts(root)
    if is_light_mode:
        colors = {
            "bg": "#F1F5F9",
            "card": "#FFFFFF",
            "card_alt": "#E2E8F0",
            "surface_alt": "#E2E8F0",
            "card_hover": "#CBD5E1",
            "border": "#CBD5E1",
            "border_dark": "#94A3B8",
            "text": "#0F172A",
            "muted": "#475569",
            "brand_blue": "#2563EB",
            "brand_blue_light": "#3B82F6",
            "brand_orange": "#D97706",
            "accent": "#2563EB",
            "accent_dark": "#1D4ED8",
            "accent_soft": "#DBEAFE",
            "accent_tint": "#EFF6FF",
            "accent_glow": "#1D4ED8",
            "btn_primary": "#2563EB",
            "btn_secondary": "#FFFFFF",
            "btn_secondary_border": "#94A3B8",
            "btn_secondary_fg": "#0F172A",
            "emergency": "#DC2626",
            "emergency_dark": "#B91C1C",
            "emergency_soft": "#FEE2E2",
            "simulacro": "#7C3AED",
            "simulacro_dark": "#6D28D9",
            "simulacro_soft": "#F3E8FF",
            "operational": "#D97706",
            "operational_dark": "#B45309",
            "operational_soft": "#FEF3C7",
            "lan": "#DCFCE7",
            "lan_dark": "#15803D",
            "lan_soft": "#DCFCE7",
            "lan_text": "#15803D",
            "fcm": "#DBEAFE",
            "fcm_dark": "#1D4ED8",
            "fcm_soft": "#DBEAFE",
            "fcm_text": "#1D4ED8",
            "both": "#F3E8FF",
            "both_dark": "#6D28D9",
            "both_soft": "#F3E8FF",
            "sandbox": "#CFFAFE",
            "sandbox_dark": "#0E7490",
            "sandbox_soft": "#CFFAFE",
            "sandbox_text": "#0E7490",
            "personal": "#C2410C",
            "personal_light": "#FFEDD5",
            "estudiantes": "#2563EB",
            "estudiantes_light": "#DBEAFE",
            "familiar": "#15803D",
            "familiar_light": "#DCFCE7",
            "all": "#334155",
            "success": "#16A34A",
            "warning": "#D97706",
            "danger": "#DC2626",
            "danger_dark": "#B91C1C",
            "info": "#0284C7",
            "header_start": "#1E293B",
            "header_end": "#0F172A",
            "header_orb_1": "#334155",
            "header_orb_2": "#475569",
            "hero_start": "#1E293B",
            "hero_end": "#0F172A",
            "stat_badge_bg": "#EFF6FF",
            "pill_bg": "#E2E8F0",
            "nav_bg": "#0F172A",
            "nav_text": "#F8FAFC",
            "nav_muted": "#94A3B8",
            "nav_hover": "#1E293B",
            "nav_active_bg": "#2563EB",
            "nav_active_text": "#FFFFFF",
        }
    else:
        colors = {
            "bg": "#090E1A",
            "card": "#11192B",
            "card_alt": "#1B263B",
            "surface_alt": "#1B263B",
            "card_hover": "#20334D",
            "border": "#2A3950",
            "border_dark": "#3A4B66",
            "text": "#F8FAFC",
            "muted": "#94A3B8",
            "brand_blue": "#3B82F6",
            "brand_blue_light": "#60A5FA",
            "brand_orange": "#EA8A32",
            "accent": "#3B82F6",
            "accent_dark": "#2563EB",
            "accent_soft": "#142D52",
            "accent_tint": "#1D3A64",
            "accent_glow": "#60A5FA",
            "btn_primary": "#3B82F6",
            "btn_secondary": "#1E293B",
            "btn_secondary_border": "#475569",
            "btn_secondary_fg": "#F8FAFC",
            "emergency": "#DC2626",
            "emergency_dark": "#B91C1C",
            "emergency_soft": "#3A1D2A",
            "simulacro": "#7C3AED",
            "simulacro_dark": "#6D28D9",
            "simulacro_soft": "#2B2447",
            "operational": "#D97706",
            "operational_dark": "#B45309",
            "operational_soft": "#3A2D1D",
            "lan": "#064E3B",
            "lan_dark": "#047857",
            "lan_soft": "#064E3B",
            "lan_text": "#34D399",
            "fcm": "#1E3A8A",
            "fcm_dark": "#1D4ED8",
            "fcm_soft": "#1E3A8A",
            "fcm_text": "#60A5FA",
            "both": "#2B2447",
            "both_dark": "#7C3AED",
            "both_soft": "#2B2447",
            "sandbox": "#164E63",
            "sandbox_dark": "#0891B2",
            "sandbox_soft": "#164E63",
            "sandbox_text": "#22D3EE",
            "personal": "#D7A78A",
            "personal_light": "#2C2528",
            "estudiantes": "#60A5FA",
            "estudiantes_light": "#172943",
            "familiar": "#4ADE80",
            "familiar_light": "#183128",
            "all": "#E2E8F0",
            "success": "#16A34A",
            "warning": "#D97706",
            "danger": "#DC2626",
            "danger_dark": "#B91C1C",
            "info": "#0EA5E9",
            "neutral": "#64748B",
            "header_start": "#18253A",
            "header_end": "#263A55",
            "header_orb_1": "#3A4B66",
            "header_orb_2": "#405875",
            "header_subtext": "#E7EEF7",
            "nav_bg": "#0E1727",
            "nav_active": "#172943",
            "nav_active_fg": "#93C5FD",
            "nav_inactive": "#0E1727",
            "nav_inactive_fg": "#94A3B8",
            "input_bg": "#0D1728",
            "ok_soft": "#064E3B",
            "pending_soft": "#3A2D1D",
            "tooltip_bg": "#17243A",
            "tooltip_fg": "#F1F5F9",
            "tooltip_border": "#3B82F6",
            "log_bg": "#0D1728",
            "log_fg": "#D7E1EF",
        }

    style.theme_use("clam")
    root.option_add("*TCombobox*Listbox.background", colors["input_bg"])
    root.option_add("*TCombobox*Listbox.foreground", colors["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent_dark"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
    root.option_add("*Text.background", colors["log_bg"])
    root.option_add("*Text.foreground", colors["log_fg"])
    root.option_add("*Text.insertBackground", colors["accent_glow"])
    root.option_add("*Text.selectBackground", colors["accent_dark"])
    root.option_add("*Text.selectForeground", "#FFFFFF")
    root.option_add("*Listbox.background", colors["input_bg"])
    root.option_add("*Listbox.foreground", colors["text"])
    root.option_add("*Listbox.selectBackground", colors["accent_dark"])
    root.option_add("*Listbox.selectForeground", "#FFFFFF")
    root.option_add("*Toplevel.background", colors["bg"])
    root.option_add("*TCombobox*Listbox.background", colors["input_bg"])
    root.option_add("*TCombobox*Listbox.foreground", colors["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", colors["accent_dark"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

    style.configure(".", font=fonts["body"], background=colors["card"], foreground=colors["text"])
    style.configure("TFrame", background=colors["card"])
    style.configure("Main.TFrame", background=colors["bg"])
    _configure_panel_style(style, "Panel.TFrame", colors["card"], colors["border"])
    _configure_panel_style(style, "EmergencyCard.TFrame", colors["emergency_soft"], colors["emergency"])
    _configure_panel_style(style, "SimulacroCard.TFrame", colors["simulacro_soft"], colors["simulacro"])
    _configure_panel_style(style, "OperationalCard.TFrame", colors["operational_soft"], colors["operational"])
    _configure_panel_style(style, "AllClearCard.TFrame", colors["lan_soft"], colors["lan"])
    _configure_panel_style(style, "EstudianteCard.TFrame", colors["accent_soft"], colors["accent"])
    _configure_panel_style(style, "PersonalCard.TFrame", colors["operational_soft"], colors["operational"])
    _configure_panel_style(style, "FamiliarCard.TFrame", colors["lan_soft"], colors["lan"])
    style.configure("Card.TFrame", background=colors["card_alt"], relief="flat", borderwidth=0)
    style.configure("Toolbar.TFrame", background=colors["card"], relief="flat", borderwidth=0)
    style.configure("Subtle.TFrame", background=colors["card_alt"], relief="flat", borderwidth=0)
    style.configure("Row.TFrame", background=colors["card"], relief="flat", borderwidth=0)
    style.configure("Nav.TFrame", background=colors["nav_bg"])
    style.configure("Inset.TFrame", background=colors["card_alt"], relief="flat", borderwidth=0)
    style.configure(
        "NavSection.TLabel",
        background=colors["nav_bg"],
        foreground=colors["muted"],
        font=fonts["small_bold"],
        padding=(4, 3),
    )
    style.configure("Inset.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["small_bold"])
    style.configure("Status.TLabel", background=colors["bg"], foreground=colors["muted"], font=fonts["small"])
    style.configure(
        "DashboardConnected.TLabel",
        background=colors["card"],
        foreground=colors["success"],
        font=fonts["body_bold"],
    )
    style.configure(
        "DashboardWarning.TLabel",
        background=colors["card"],
        foreground=colors["operational"],
        font=fonts["body_bold"],
    )
    style.configure(
        "DashboardError.TLabel",
        background=colors["card"],
        foreground=colors["danger"],
        font=fonts["body_bold"],
    )
    style.configure(
        "DashboardUnknown.TLabel",
        background=colors["card"],
        foreground=colors["muted"],
        font=fonts["body_bold"],
    )

    style.configure(
        "Nav.TButton",
        background=colors["nav_bg"],
        foreground=colors["nav_inactive_fg"],
        font=fonts["body_bold"],
        padding=(10, 8),
        borderwidth=0,
        anchor="w",
    )
    style.map(
        "Nav.TButton",
        background=[("active", colors["card_hover"]), ("!active", colors["nav_bg"])],
        foreground=[("active", colors["text"]), ("!active", colors["nav_inactive_fg"])],
    )
    style.configure(
        "NavActive.TButton",
        background=colors["nav_active"],
        foreground=colors["nav_active_fg"],
        font=fonts["body_bold"],
        padding=(10, 8),
        borderwidth=0,
        anchor="w",
    )
    style.map(
        "NavActive.TButton",
        background=[("active", colors["nav_active"]), ("!active", colors["nav_active"])],
        foreground=[("active", colors["nav_active_fg"]), ("!active", colors["nav_active_fg"])],
    )

    _configure_panel_style(style, "HomeCard.TFrame", colors["card"], colors["border"])
    _configure_panel_style(style, "HomeCardHover.TFrame", colors["card_hover"], colors["accent"])
    style.configure("HomeTitle.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["title"])
    style.configure("HomeTitleHover.TLabel", background=colors["card_hover"], foreground=colors["text"], font=fonts["title"])
    style.configure("HomeBody.TLabel", background=colors["card"], foreground=colors["muted"], font=fonts["body"])
    style.configure("HomeBodyHover.TLabel", background=colors["card_hover"], foreground=colors["text"], font=fonts["body"])

    style.configure("Header.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["display"])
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
    style.configure("PageEyebrow.TLabel", background=colors["bg"], foreground=colors["accent_glow"], font=fonts["small_bold"])
    style.configure("Section.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["section"])
    style.configure("Muted.TLabel", background=colors["card"], foreground=colors["muted"], font=fonts["small"])
    style.configure("Subtle.TLabel", background=colors["card_alt"], foreground=colors["text"], font=fonts["body"])
    style.configure("SubtleMuted.TLabel", background=colors["bg"], foreground=colors["muted"], font=fonts["small"])
    style.configure("InsetMuted.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["small"])
    style.configure("Metric.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["display"])
    style.configure("TLabel", background=colors["card"], foreground=colors["text"], font=fonts["body"])
    style.configure(
        "TButton",
        background=colors["card_alt"],
        foreground=colors["text"],
        font=fonts["body_bold"],
        padding=(10, 7),
        borderwidth=1,
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        focusthickness=1,
        focuscolor=colors["accent"],
    )
    style.map(
        "TButton",
        background=[("disabled", colors["card_alt"]), ("pressed", colors["accent_dark"]), ("active", colors["card_hover"])],
        foreground=[("disabled", colors["muted"]), ("pressed", "#FFFFFF"), ("active", colors["text"])],
    )
    style.configure(
        "TCheckbutton",
        background=colors["card"],
        foreground=colors["text"],
        padding=(3, 4),
        indicatorcolor=colors["card_alt"],
        focuscolor=colors["accent"],
    )
    style.map(
        "TCheckbutton",
        background=[("active", colors["card"])],
        foreground=[("disabled", colors["muted"]), ("active", colors["text"])],
        indicatorcolor=[("selected", colors["accent"]), ("active", colors["card_hover"])],
    )
    style.configure(
        "TLabelframe",
        background=colors["card"],
        bordercolor=colors["border"],
        relief="solid",
        borderwidth=1,
    )
    style.configure("TLabelframe.Label", background=colors["card"], foreground=colors["accent_glow"], font=fonts["small_bold"])
    style.configure("TSeparator", background=colors["border"])

    style.configure(
        "TEntry",
        foreground=colors["text"],
        fieldbackground=colors["input_bg"],
        background=colors["input_bg"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        insertcolor=colors["text"],
        padding=(8, 7),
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
        padding=(7, 6),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors["input_bg"]), ("disabled", colors["card_alt"])],
        foreground=[("readonly", colors["text"]), ("disabled", colors["muted"])],
    )
    style.configure(
        "TRadiobutton",
        background=colors["card"],
        foreground=colors["text"],
        font=fonts["body"],
        padding=(3, 4),
        indicatorcolor=colors["card_alt"],
        focuscolor=colors["accent"],
    )
    style.map(
        "TRadiobutton",
        background=[("active", colors["card"])],
        foreground=[("disabled", colors["muted"])],
        indicatorcolor=[("selected", colors["accent"]), ("active", colors["card_hover"])],
    )
    style.configure("TNotebook", background=colors["bg"], borderwidth=0, tabmargins=(2, 4, 2, 0))
    style.configure(
        "TNotebook.Tab",
        background=colors["card_alt"],
        foreground=colors["muted"],
        padding=(12, 8),
        font=fonts["body_bold"],
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", colors["accent_soft"]), ("active", colors["card_hover"])],
        foreground=[("selected", colors["accent_glow"]), ("active", colors["text"])],
    )

    style.configure(
        "Accent.TButton",
        background=colors["accent_dark"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 8),
        borderwidth=0,
    )
    style.map(
        "Accent.TButton",
        background=[("disabled", colors["border_dark"]), ("pressed", colors["accent_dark"]), ("active", colors["accent_dark"]), ("!active", colors["accent_dark"])],
        foreground=[("disabled", colors["muted"]), ("active", "#FFFFFF"), ("!active", "#FFFFFF")],
    )
    style.configure(
        "Ghost.TButton",
        background=colors["card_alt"],
        foreground=colors["accent_glow"],
        font=fonts["body_bold"],
        padding=(10, 7),
        borderwidth=1,
        bordercolor=colors["border"],
    )
    style.map(
        "Ghost.TButton",
        background=[("disabled", colors["card_alt"]), ("pressed", colors["accent_dark"]), ("active", colors["card_hover"]), ("!active", colors["card_alt"])],
        foreground=[("disabled", colors["muted"]), ("pressed", "#FFFFFF"), ("active", colors["text"]), ("!active", colors["accent_glow"])],
    )

    style.configure(
        "Tertiary.TButton",
        background=colors["card"],
        foreground=colors["muted"],
        font=fonts["body_bold"],
        padding=(8, 6),
        borderwidth=0,
    )
    style.map(
        "Tertiary.TButton",
        background=[("disabled", colors["card"]), ("active", colors["card_hover"]), ("!active", colors["card"])],
        foreground=[("disabled", colors["neutral"]), ("active", colors["text"]), ("!active", colors["muted"])],
    )
    style.configure(
        "Danger.TButton",
        background=colors["danger_dark"],
        foreground="#FFFFFF",
        font=fonts["body_bold"],
        padding=(12, 8),
        borderwidth=0,
    )
    style.map(
        "Danger.TButton",
        background=[("disabled", colors["border_dark"]), ("pressed", colors["danger"]), ("active", colors["danger"])],
        foreground=[("disabled", colors["muted"]), ("pressed", "#FFFFFF"), ("active", "#FFFFFF")],
    )

    style.configure("Treeview", background=colors["input_bg"], fieldbackground=colors["input_bg"], foreground=colors["text"], rowheight=34, borderwidth=0, font=fonts["body"])
    style.configure("Treeview.Heading", background=colors["card_alt"], foreground=colors["muted"], font=fonts["small_bold"], relief="flat", padding=(8, 8))
    style.map("Treeview.Heading", background=[("active", colors["card_hover"])], foreground=[("active", colors["text"])])
    style.map("Treeview", background=[("selected", colors["accent_dark"])], foreground=[("selected", "#FFFFFF")])
    style.configure("Vertical.TScrollbar", background=colors["card_alt"], troughcolor=colors["bg"], bordercolor=colors["bg"], arrowcolor=colors["muted"], width=11)
    style.configure("Horizontal.TScrollbar", background=colors["card_alt"], troughcolor=colors["bg"], bordercolor=colors["bg"], arrowcolor=colors["muted"])
    style.configure("Horizontal.TProgressbar", background=colors["accent"], troughcolor=colors["card_alt"], bordercolor=colors["card_alt"], lightcolor=colors["accent"], darkcolor=colors["accent"])
    style.configure("Readings.Horizontal.TProgressbar", background=colors["success"], troughcolor=colors["card_alt"], bordercolor=colors["card_alt"], lightcolor=colors["success"], darkcolor=colors["success"], thickness=8)

    style.configure("PersonalCard.TFrame", background=colors["personal_light"], relief="solid", borderwidth=1, bordercolor="#6D5148")
    style.configure("EstudianteCard.TFrame", background=colors["estudiantes_light"], relief="solid", borderwidth=1, bordercolor="#31527D")
    style.configure("FamiliarCard.TFrame", background=colors["familiar_light"], relief="solid", borderwidth=1, bordercolor="#315D45")

    style.configure("PersonalCardInactive.TFrame", background=colors["card_alt"], relief="solid", borderwidth=1, bordercolor="#6D5148")
    style.configure("EstudianteCardInactive.TFrame", background=colors["card_alt"], relief="solid", borderwidth=1, bordercolor="#31527D")
    style.configure("FamiliarCardInactive.TFrame", background=colors["card_alt"], relief="solid", borderwidth=1, bordercolor="#315D45")

    style.configure("PersonalBody.TLabel", background=colors["personal_light"], foreground=colors["text"], font=fonts["body"])
    style.configure("EstudianteBody.TLabel", background=colors["estudiantes_light"], foreground=colors["text"], font=fonts["body"])
    style.configure("FamiliarBody.TLabel", background=colors["familiar_light"], foreground=colors["text"], font=fonts["body"])

    style.configure("PersonalBodyInactive.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["body"])
    style.configure("EstudianteBodyInactive.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["body"])
    style.configure("FamiliarBodyInactive.TLabel", background=colors["card_alt"], foreground=colors["muted"], font=fonts["body"])

    style.configure("PersonalHeader.TLabel", background=colors["personal"], foreground="#17120F", font=fonts["body_bold"], padding=5)
    style.configure("EstudianteHeader.TLabel", background=colors["estudiantes"], foreground="#0B1120", font=fonts["body_bold"], padding=5)
    style.configure("FamiliarHeader.TLabel", background=colors["familiar"], foreground="#0B1120", font=fonts["body_bold"], padding=5)

    style.configure("PersonalHeaderInactive.TLabel", background=colors["card_hover"], foreground=colors["muted"], font=fonts["body_bold"], padding=5)
    style.configure("EstudianteHeaderInactive.TLabel", background=colors["card_hover"], foreground=colors["muted"], font=fonts["body_bold"], padding=5)
    style.configure("FamiliarHeaderInactive.TLabel", background=colors["card_hover"], foreground=colors["muted"], font=fonts["body_bold"], padding=5)

    category_styles = {
        "Operational": (colors["operational_dark"], colors["operational_soft"], colors["operational"]),
        "Emergency": (colors["emergency_dark"], colors["emergency_soft"], colors["emergency"]),
        "Simulacro": (colors["simulacro_dark"], colors["simulacro_soft"], colors["simulacro"]),
    }
    for name, (active_color, inactive_bg, inactive_fg) in category_styles.items():
        style.configure(f"{name}Active.TButton", background=active_color, foreground="#FFFFFF", font=fonts["body_bold"], padding=(9, 8), borderwidth=0)
        style.map(f"{name}Active.TButton", background=[("active", active_color), ("!active", active_color)], foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")])
        style.configure(f"{name}Inactive.TButton", background=inactive_bg, foreground=inactive_fg, font=fonts["body_bold"], padding=(9, 8), borderwidth=1, bordercolor=colors["border"])
        style.map(f"{name}Inactive.TButton", background=[("active", colors["card_hover"]), ("!active", inactive_bg)], foreground=[("active", colors["text"]), ("!active", inactive_fg)])

    for name, foreground, background in (
        ("Estudiante", colors["estudiantes"], colors["estudiantes"]),
        ("Personal", colors["personal"], colors["personal"]),
        ("Familiar", colors["familiar"], colors["familiar"]),
    ):
        style.configure(
            f"{name}.TButton",
            background=colors["card_alt"],
            foreground=foreground,
            font=fonts["body_bold"],
        )
        style.configure(
            f"{name}Selected.TButton",
            background=background,
            foreground=colors["bg"],
            font=fonts["body_bold"],
            padding=(10, 8),
            borderwidth=1,
            bordercolor=background,
            focuscolor=colors["text"],
        )
        style.map(
            f"{name}Selected.TButton",
            background=[
                ("disabled", colors["border_dark"]),
                ("pressed", background),
                ("active", background),
                ("!active", background),
            ],
            foreground=[
                ("disabled", colors["muted"]),
                ("pressed", colors["bg"]),
                ("active", colors["bg"]),
                ("!active", colors["bg"]),
            ],
        )
    style.configure("All.TButton", background=colors["accent_dark"], foreground="#FFFFFF", font=fonts["body_bold"], padding=(12, 8), borderwidth=0)
    style.map("All.TButton", background=[("active", colors["accent_dark"]), ("!active", colors["accent_dark"])], foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")])
    style.configure("LanChannelActive.TButton", background=colors["lan_dark"], foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("FcmChannelActive.TButton", background=colors["fcm_dark"], foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("BothChannelActive.TButton", background=colors["both_dark"], foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("ChannelInactive.TButton", background=colors["card_alt"], foreground=colors["muted"], font=fonts["body_bold"], bordercolor=colors["border"])
    style.map("ChannelInactive.TButton", background=[("active", colors["card_hover"]), ("!active", colors["card_alt"])], foreground=[("active", colors["text"]), ("!active", colors["muted"])])

    return colors, fonts
