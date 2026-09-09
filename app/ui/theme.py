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
    # --- PALETA "MODERN LIGHT - BLUE" v8.2 (Identidad Servidor) ---
    colors = {
        "bg": "#F8FAFC",          # Fondo Slate muy claro
        "card": "#FFFFFF",        # Tarjetas Blanco Puro
        "card_alt": "#F1F5F9",    # Gris suave para secciones
        "accent": "#2563EB",      # AZUL COMANDO
        "accent_dark": "#1E40AF", # Azul Profundo
        "accent_soft": "#EFF6FF", # Azul pastel para hover
        "accent_tint": "#DBEAFE", # Tinte azul suave
        "text": "#1E293B",        # Slate Oscuro
        "muted": "#64748B",       # Gris medio
        "success": "#16A34A",     # Verde éxito
        "warning": "#D97706",     # Ámbar
        "danger": "#DC2626",      # Rojo
        "header_start": "#2563EB",# Degradado Azul
        "header_end": "#1E40AF",
        "header_orb_1": "#3B82F6",
        "header_orb_2": "#DBEAFE",
        "header_subtext": "#DBEAFE",
        "border": "#E2E8F0",
        "nav_bg": "#F1F5F9",      # Barra Lateral
        "nav_active": "#FFFFFF",  # Fondo botón activo
        "nav_active_fg": "#2563EB",# Texto azul activo
        "nav_inactive": "transparent",
        "nav_inactive_fg": "#64748B",
        "input_bg": "#FFFFFF",
        "ok_soft": "#DCFCE7",
        "pending_soft": "#FEF3C7",
        "tooltip_bg": "#1E293B",
        "tooltip_fg": "#FFFFFF",
        "tooltip_border": "#2563EB",
        "log_bg": "#FFFFFF",
        "log_fg": "#1E293B",
        # Compatibilidad con estilos viejos (v6.0)
        "personal": "#B65A3D",
        "estudiantes": "#2F855A",
        "familiar": "#4C6FAF",
        "all": "#334155",
        "operational": "#D97706",
        "operational_soft": "#FEF3C7",
        "emergency": "#DC2626",
        "emergency_soft": "#FEE2E2",
        "simulacro": "#9C27B0",
        "simulacro_soft": "#F3E5F5",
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

    style.configure(
        "Treeview",
        background=colors["card"],
        fieldbackground=colors["card"],
        foreground=colors["text"],
        font=fonts["small"],
        rowheight=35,
        borderwidth=0,
    )
    style.configure(
        "Treeview.Heading",
        background=colors["card_alt"],
        foreground=colors["text"],
        font=fonts["body_bold"],
        relief="flat",
        padding=(8, 10),
    )
    style.map(
        "Treeview",
        background=[("selected", colors["accent"])],
        foreground=[("selected", "#FFFFFF")],
    )

    # --- ESTILOS DE BOTONES TÁCTICOS v8.3 (Colores Distintivos) ---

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

    # 3. Canales de Envío (LAN / FCM) v8.3.1
    style.configure("ChannelActive.TButton", background="#2563EB", foreground="#FFFFFF", font=fonts["body_bold"])
    style.configure("ChannelInactive.TButton", background="#F1F5F9", foreground="#64748B", font=fonts["body_bold"])

    return colors, fonts

