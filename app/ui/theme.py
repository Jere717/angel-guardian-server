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
        "small_bold": (body_font, 9, "bold"),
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
    # --- PALETA TÁCTICA EXPANDIDA "AZUL COMANDO" v8.3.5 (Identidad Servidor) ---
    colors = {
        # --- SUPERFICIES SLATE PREMIUN ---
        "bg": "#F8FAFC",          # Slate 50
        "card": "#FFFFFF",        # Blanco puro
        "card_alt": "#F1F5F9",    # Slate 100
        "card_hover": "#E2E8F0",  # Slate 200
        "border": "#CBD5E1",      # Slate 300
        "border_dark": "#94A3B8", # Slate 400
        "text": "#0F172A",        # Slate 900
        "muted": "#64748B",       # Slate 500

        # --- IDENTIDAD COMANDO (AZUL TÁCTICO) ---
        "accent": "#2563EB",      # Blue 600
        "accent_dark": "#1E40AF", # Blue 800
        "accent_soft": "#EFF6FF", # Blue 50
        "accent_tint": "#DBEAFE", # Blue 100
        "accent_glow": "#3B82F6", # Blue 500

        # --- SEVERIDADES Y NIVELES DE ALERTA ---
        "emergency": "#DC2626",       # Red 600
        "emergency_dark": "#991B1B",  # Red 800
        "emergency_soft": "#FEE2E2",  # Red 100
        "simulacro": "#9C27B0",       # Purple 600
        "simulacro_dark": "#6A1B9A",  # Purple 800
        "simulacro_soft": "#F3E5F5",  # Purple 100
        "operational": "#D97706",     # Amber 600
        "operational_dark": "#92400E",# Amber 800
        "operational_soft": "#FEF3C7",# Amber 100

        # --- CANALES DE TRANSMISIÓN ---
        "lan": "#059669",             # Emerald 600
        "lan_dark": "#065F46",        # Emerald 800
        "lan_soft": "#ECFDF5",        # Emerald 50
        "fcm": "#2563EB",             # Blue 600
        "fcm_dark": "#1E40AF",        # Blue 800
        "fcm_soft": "#EFF6FF",        # Blue 50
        "both": "#7C3AED",            # Violet 600
        "both_dark": "#5B21B6",       # Violet 800
        "both_soft": "#F5F3FF",       # Violet 50
        "sandbox": "#0891B2",         # Cyan 600
        "sandbox_dark": "#155E75",    # Cyan 800
        "sandbox_soft": "#ECFEFF",    # Cyan 50

        # --- ROLES TÁCTICOS ---
        "personal": "#9D553B",        # Marrón Tierra
        "personal_light": "#FFF7F5",
        "estudiantes": "#2563EB",     # Azul Eléctrico
        "estudiantes_light": "#EFF6FF",
        "familiar": "#16A34A",        # Verde Esmeralda
        "familiar_light": "#F0FDF4",
        "all": "#0F172A",

        # --- ESTADOS GENERALES Y CONTROLES ---
        "success": "#16A34A",
        "warning": "#D97706",
        "danger": "#DC2626",
        "header_start": "#2563EB",
        "header_end": "#1E40AF",
        "header_orb_1": "#3B82F6",
        "header_orb_2": "#DBEAFE",
        "header_subtext": "#DBEAFE",
        "nav_bg": "#F1F5F9",
        "nav_active": "#FFFFFF",
        "nav_active_fg": "#2563EB",
        "nav_inactive": "transparent",
        "nav_inactive_fg": "#64748B",
        "input_bg": "#FFFFFF",
        "ok_soft": "#DCFCE7",
        "pending_soft": "#FEF3C7",
        "tooltip_bg": "#0F172A",
        "tooltip_fg": "#FFFFFF",
        "tooltip_border": "#2563EB",
        "log_bg": "#FFFFFF",
        "log_fg": "#0F172A",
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
        background=colors["nav_bg"],
        foreground=colors["nav_inactive_fg"],
        font=fonts["body_bold"],
        padding=(16, 12),
        borderwidth=0,
    )
    style.map(
        "Nav.TButton",
        background=[("active", colors["accent_tint"]), ("!active", colors["nav_bg"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["nav_inactive_fg"])],
    )
    style.configure(
        "NavActive.TButton",
        background=colors["nav_active"],
        foreground=colors["nav_active_fg"],
        font=fonts["body_bold"],
        padding=(16, 12),
        borderwidth=0,
    )
    style.map(
        "NavActive.TButton",
        background=[("active", colors["nav_active"]), ("!active", colors["nav_active"])],
        foreground=[("active", colors["nav_active_fg"]), ("!active", colors["nav_active_fg"])],
    )

    _configure_panel_style(style, "HomeCard.TFrame", colors["card"], colors["border"])
    style.configure("HomeTitle.TLabel", background=colors["card"], foreground=colors["text"], font=fonts["title"])
    style.configure("HomeBody.TLabel", background=colors["card"], foreground=colors["muted"], font=fonts["body"])

    style.configure("Header.TLabel", background=colors["accent"], foreground="#FFFFFF", font=fonts["display"])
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
    style.configure("TLabel", background=colors["card"], foreground=colors["text"], font=fonts["body"])

    style.configure(
        "TEntry",
        foreground=colors["text"],
        fieldbackground=colors["input_bg"],
        background=colors["input_bg"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        insertcolor=colors["text"]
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
        background=colors["card"],
        foreground=colors["accent"],
        font=fonts["body_bold"],
        padding=(11, 6),
        borderwidth=1,
    )
    style.map(
        "Ghost.TButton",
        background=[("active", colors["accent_soft"]), ("!active", colors["card"])],
        foreground=[("active", colors["accent_dark"]), ("!active", colors["accent"])],
    )

    style.configure("Treeview.Heading", background=colors["card_alt"], foreground=colors["text"], font=fonts["body_bold"], relief="flat", padding=(8, 10))
    style.map("Treeview", background=[("selected", colors["accent"])], foreground=[("selected", "#FFFFFF")])

    # --- DISEÑO DE TARJETAS POR ROL v8.3.2 (Simetría de Color) ---
    style.configure("PersonalCard.TFrame", background=colors["personal_light"], relief="solid", borderwidth=1, bordercolor=colors["personal"])
    style.configure("EstudianteCard.TFrame", background=colors["estudiantes_light"], relief="solid", borderwidth=1, bordercolor=colors["estudiantes"])
    style.configure("FamiliarCard.TFrame", background=colors["familiar_light"], relief="solid", borderwidth=1, bordercolor=colors["familiar"])

    style.configure("PersonalBody.TLabel", background=colors["personal_light"], foreground=colors["text"], font=fonts["body"])
    style.configure("EstudianteBody.TLabel", background=colors["estudiantes_light"], foreground=colors["text"], font=fonts["body"])
    style.configure("FamiliarBody.TLabel", background=colors["familiar_light"], foreground=colors["text"], font=fonts["body"])

    style.configure("PersonalHeader.TLabel", background=colors["personal"], foreground="#FFFFFF", font=fonts["body_bold"], padding=5)
    style.configure("EstudianteHeader.TLabel", background=colors["estudiantes"], foreground="#FFFFFF", font=fonts["body_bold"], padding=5)
    style.configure("FamiliarHeader.TLabel", background=colors["familiar"], foreground="#FFFFFF", font=fonts["body_bold"], padding=5)

    # --- ESTILOS DE BOTONES TÁCTICOS v8.3 ---

    # 1. Categorías de Alerta
    style.configure("OperationalActive.TButton", background="#D97706", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("OperationalInactive.TButton", background="#FEF3C7", foreground="#D97706", font=fonts["body_bold"])

    style.configure("EmergencyActive.TButton", background="#DC2626", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("EmergencyInactive.TButton", background="#FEE2E2", foreground="#DC2626", font=fonts["body_bold"])

    style.configure("SimulacroActive.TButton", background="#9C27B0", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("SimulacroInactive.TButton", background="#F3E5F5", foreground="#9C27B0", font=fonts["body_bold"])

    # 2. Roles (Topics)
    style.configure("Estudiante.TButton", background="#2563EB", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("Personal.TButton", background="#9D553B", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("Familiar.TButton", background="#16A34A", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("All.TButton", background="#1E293B", foreground="#FFFFFF", font=fonts["body_bold"])

    # 3. Canales de Envío (LAN / FCM) v8.3.1 - Colores Diferenciados Tácticos
    style.configure("LanChannelActive.TButton", background="#059669", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("FcmChannelActive.TButton", background="#2563EB", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("BothChannelActive.TButton", background="#7C3AED", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("ChannelInactive.TButton", background="#F1F5F9", foreground="#64748B", font=fonts["body_bold"])

    return colors, fonts

