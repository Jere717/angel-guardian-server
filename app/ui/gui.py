from __future__ import annotations

import json
import logging
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime, timedelta
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import AppConfig, load_config, save_config
from app.dispatcher import dispatch_alert
from app.logging_utils import configure_logging
from app.models import AlertPayload, generate_event_id
from app.services.fcm import FcmSender
from app.utils import resolve_broadcast_address_with_source

TITLE_LIMIT = 38
FCM_TOPIC_MAX_BYTES = 2048
SCHEDULE_MAX_ITEMS = 30
SCHEDULE_AUTO_REFRESH_SECONDS = 20


class TkLogHandler(logging.Handler):
    def __init__(self, text_widget: tk.Text) -> None:
        super().__init__()
        self.text_widget = text_widget
        self._queue: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._closed = False
        self._poll_ms = 100
        self._schedule_drain()

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        if self._closed:
            return
        self._queue.put(msg)

    def _append(self, msg: str) -> None:
        try:
            if not self.text_widget.winfo_exists():
                return
            self.text_widget.configure(state="normal")
            self.text_widget.insert("end", msg + "\n")
            self.text_widget.configure(state="disabled")
            self.text_widget.see("end")
        except tk.TclError:
            return

    def _schedule_drain(self) -> None:
        if self._closed:
            return
        try:
            self.text_widget.after(self._poll_ms, self._drain)
        except (tk.TclError, RuntimeError):
            self._closed = True

    def _drain(self) -> None:
        if self._closed:
            return
        try:
            if not self.text_widget.winfo_exists():
                self._closed = True
                return
        except tk.TclError:
            self._closed = True
            return
        while True:
            try:
                msg = self._queue.get_nowait()
            except queue.Empty:
                break
            self._append(msg)
        self._schedule_drain()


class AlertGui:
    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        config_path: str,
        api_base_url: str | None = None,
    ) -> None:
        self.root = root
        self.config = config
        self.config_path = config_path
        self.api_base_url_default = api_base_url or "http://127.0.0.1:8000"

        self._init_vars()
        self._build_styles()
        self._build_layout()
        self._populate_from_config()
        self._configure_logging()

    def _init_vars(self) -> None:
        self.event_id_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.topic_students_var = tk.StringVar()
        self.topic_staff_var = tk.StringVar()
        self.topic_families_var = tk.StringVar()
        self.lan_port_estudiante_var = tk.StringVar()
        self.lan_port_personal_var = tk.StringVar()
        self.lan_port_familiar_var = tk.StringVar()
        self.broadcast_var = tk.StringVar()
        self.broadcast_detected_var = tk.StringVar()
        self.credentials_var = tk.StringVar()
        self.api_base_url_var = tk.StringVar()
        self.enable_lan_var = tk.BooleanVar(value=True)
        self.enable_fcm_var = tk.BooleanVar(value=True)
        self.use_default_title_var = tk.BooleanVar(value=True)
        self.schedule_date_var = tk.StringVar()
        self.schedule_time_var = tk.StringVar()
        self.schedule_filter_var = tk.StringVar(value="todos")
        self._title_updating = False
        self._event_id_auto = True
        self._event_id_updating = False
        self._topic_entries = []
        self._lan_port_entries = []
        self._payload_bytes_label = None
        self._limit_hint_label = None
        self._suppress_text_events = False
        self._last_title = ""
        self._last_message = ""
        self._schedule_tree = None
        self._schedule_scrollbar = None
        self._schedule_refresh_job = None
        self._action_buttons: list[ttk.Button] = []
        self._action_in_progress = False
        self._mouse_down = False
        self._enable_on_release = False
        self._readings_tree = None
        self._readings_refresh_job = None
        self._readings_role_views: dict[str, dict] = {}
        self._readings_alert_label_map: dict[str, dict] = {}
        self._readings_alert_label_by_id: dict[str, str] = {}
        self._readings_alert_label_map_by_role: dict[str, dict] = {}
        self._readings_alert_label_by_id_by_role: dict[str, dict] = {}
        self._readings_role_totals = {"estudiante": 0, "personal": 0, "familiar": 0}
        self._channel_buttons: dict[str, ttk.Button] = {}
        self._fcm_available = True
        self._user_totals_cache: dict[str, int] | None = None
        self._user_totals_cache_at: float | None = None

    def _build_styles(self) -> None:
        self.root.title("Angel Guardian - Servidor de Alertas")
        self.root.minsize(980, 700)

        available_fonts = set(tkfont.families(self.root))

        def pick_font(candidates: list[str], fallback: str) -> str:
            for name in candidates:
                if name in available_fonts:
                    return name
            return fallback

        display_font = pick_font(
            ["Montserrat", "Fira Sans", "Source Sans 3", "Avenir Next", "Avenir", "Ubuntu", "Noto Sans"],
            "Segoe UI",
        )
        body_font = pick_font(
            ["Fira Sans", "Source Sans 3", "Montserrat", "Avenir Next", "Avenir", "Ubuntu", "Noto Sans"],
            "Segoe UI",
        )
        mono_font = pick_font(
            ["JetBrains Mono", "Fira Code", "Cascadia Mono", "Consolas", "Courier New"],
            "Consolas",
        )

        self.fonts = {
            "display": (display_font, 20, "bold"),
            "title": (display_font, 14, "bold"),
            "section": (display_font, 12, "bold"),
            "body": (body_font, 10),
            "body_bold": (body_font, 10, "bold"),
            "small": (body_font, 9),
            "mono": (mono_font, 9),
        }

        self.colors = {
            "bg": "#F2EFEA",
            "card": "#FFFFFF",
            "accent": "#1E2A5A",
            "accent_dark": "#162047",
            "text": "#0E1116",
            "muted": "#5B6472",
            "border": "#E2DDD3",
            "header_start": "#122034",
            "header_end": "#135754",
            "header_orb_1": "#1B3D63",
            "header_orb_2": "#1F4C5A",
            "nav_bg": "#EDE9E1",
            "nav_active": "#1E2A5A",
            "nav_active_fg": "#FFFFFF",
            "nav_inactive": "#FFFFFF",
            "nav_inactive_fg": "#1E2A5A",
            "personal": "#C73E1D",
            "personal_dark": "#9F2F16",
            "personal_light": "#FFF2EC",
            "estudiantes": "#1D6F42",
            "estudiantes_dark": "#145231",
            "estudiantes_light": "#ECF8F1",
            "familiar": "#1A67B0",
            "familiar_dark": "#144F86",
            "familiar_light": "#EAF2FB",
            "all": "#3A3F4B",
            "all_dark": "#2B2F38",
        }

        style = ttk.Style()
        style.theme_use("clam")

        style.configure("Main.TFrame", background=self.colors["bg"])
        style.configure("Card.TFrame", background=self.colors["card"])
        style.configure("Nav.TFrame", background=self.colors["nav_bg"])
        style.configure(
            "Nav.TButton",
            background=self.colors["nav_inactive"],
            foreground=self.colors["nav_inactive_fg"],
            font=self.fonts["body_bold"],
            padding=(14, 6),
            borderwidth=0,
        )
        style.map(
            "Nav.TButton",
            background=[("active", self.colors["accent_dark"]), ("!active", self.colors["nav_inactive"])],
            foreground=[("active", "#FFFFFF"), ("!active", self.colors["nav_inactive_fg"])],
        )
        style.configure(
            "NavActive.TButton",
            background=self.colors["nav_active"],
            foreground=self.colors["nav_active_fg"],
            font=self.fonts["body_bold"],
            padding=(14, 6),
            borderwidth=0,
        )
        style.map(
            "NavActive.TButton",
            background=[("active", self.colors["accent_dark"]), ("!active", self.colors["nav_active"])],
            foreground=[("active", "#FFFFFF"), ("!active", self.colors["nav_active_fg"])],
        )
        style.configure(
            "HomeCard.TFrame",
            background=self.colors["card"],
            relief="raised",
            borderwidth=1,
        )
        style.configure(
            "HomeTitle.TLabel",
            background=self.colors["card"],
            foreground=self.colors["accent"],
            font=self.fonts["title"],
        )
        style.configure(
            "HomeBody.TLabel",
            background=self.colors["card"],
            foreground=self.colors["muted"],
            font=self.fonts["body"],
        )
        style.configure(
            "Section.TLabel",
            background=self.colors["card"],
            foreground=self.colors["text"],
            font=self.fonts["section"],
        )
        style.configure(
            "Muted.TLabel",
            background=self.colors["card"],
            foreground=self.colors["muted"],
            font=self.fonts["small"],
        )
        style.configure("TLabel", background=self.colors["card"], foreground=self.colors["text"], font=self.fonts["body"])
        style.configure("TEntry", fieldbackground="#FFFFFF", foreground=self.colors["text"])
        style.configure("TCheckbutton", background=self.colors["card"], foreground=self.colors["text"], font=self.fonts["body"])
        style.configure(
            "Accent.TButton",
            background=self.colors["accent"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(12, 6),
        )
        style.map(
            "Accent.TButton",
            background=[("active", self.colors["accent_dark"]), ("!active", self.colors["accent"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "Ghost.TButton",
            background=self.colors["card"],
            foreground=self.colors["accent"],
            font=self.fonts["body_bold"],
            padding=(10, 5),
        )
        style.configure("PersonalCard.TFrame", background=self.colors["personal_light"])
        style.configure("EstudianteCard.TFrame", background=self.colors["estudiantes_light"])
        style.configure("FamiliarCard.TFrame", background=self.colors["familiar_light"])
        style.configure(
            "PersonalBody.TLabel",
            background=self.colors["personal_light"],
            foreground=self.colors["text"],
            font=self.fonts["body"],
        )
        style.configure(
            "EstudianteBody.TLabel",
            background=self.colors["estudiantes_light"],
            foreground=self.colors["text"],
            font=self.fonts["body"],
        )
        style.configure(
            "FamiliarBody.TLabel",
            background=self.colors["familiar_light"],
            foreground=self.colors["text"],
            font=self.fonts["body"],
        )
        style.configure(
            "PersonalHeader.TLabel",
            background=self.colors["personal"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
        )
        style.configure(
            "EstudianteHeader.TLabel",
            background=self.colors["estudiantes"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
        )
        style.configure(
            "FamiliarHeader.TLabel",
            background=self.colors["familiar"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
        )
        style.configure(
            "Personal.TButton",
            background=self.colors["personal"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(10, 5),
        )
        style.map(
            "Personal.TButton",
            background=[("active", self.colors["personal_dark"]), ("!active", self.colors["personal"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "Estudiante.TButton",
            background=self.colors["estudiantes"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(10, 5),
        )
        style.map(
            "Estudiante.TButton",
            background=[("active", self.colors["estudiantes_dark"]), ("!active", self.colors["estudiantes"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "Familiar.TButton",
            background=self.colors["familiar"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(10, 5),
        )
        style.map(
            "Familiar.TButton",
            background=[("active", self.colors["familiar_dark"]), ("!active", self.colors["familiar"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "All.TButton",
            background=self.colors["all"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(12, 6),
        )
        style.map(
            "All.TButton",
            background=[("active", self.colors["all_dark"]), ("!active", self.colors["all"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "ModeOn.TButton",
            background=self.colors["estudiantes_light"],
            foreground=self.colors["estudiantes_dark"],
            font=self.fonts["body_bold"],
            padding=(10, 6),
        )
        style.map(
            "ModeOn.TButton",
            background=[("active", self.colors["estudiantes_light"]), ("!active", self.colors["estudiantes_light"])],
            foreground=[("active", self.colors["estudiantes_dark"]), ("!active", self.colors["estudiantes_dark"])],
        )
        style.configure(
            "ModeOff.TButton",
            background="#ECEFF3",
            foreground="#7A8699",
            font=self.fonts["body_bold"],
            padding=(10, 6),
        )
        style.map(
            "ModeOff.TButton",
            background=[("active", "#E1E6ED"), ("!active", "#ECEFF3")],
            foreground=[("active", "#6B7687"), ("!active", "#7A8699")],
        )
        style.configure(
            "ChannelActive.TButton",
            background=self.colors["accent"],
            foreground="#FFFFFF",
            font=self.fonts["body_bold"],
            padding=(12, 6),
        )
        style.map(
            "ChannelActive.TButton",
            background=[("active", self.colors["accent_dark"]), ("!active", self.colors["accent"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "ChannelInactive.TButton",
            background="#F7F4EE",
            foreground=self.colors["accent"],
            font=self.fonts["body_bold"],
            padding=(12, 6),
        )
        style.map(
            "ChannelInactive.TButton",
            background=[("active", "#EFEAE1"), ("!active", "#F7F4EE")],
            foreground=[("active", self.colors["accent_dark"]), ("!active", self.colors["accent"])],
        )
        style.configure("Inset.TFrame", background="#F7F4EE")
        style.configure(
            "Inset.TLabel",
            background="#F7F4EE",
            foreground=self.colors["text"],
            font=self.fonts["body"],
        )
        style.configure(
            "InsetMuted.TLabel",
            background="#F7F4EE",
            foreground=self.colors["muted"],
            font=self.fonts["small"],
        )
        style.configure(
            "Treeview",
            background="#FFFFFF",
            fieldbackground="#FFFFFF",
            foreground=self.colors["text"],
            rowheight=26,
            font=self.fonts["small"],
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background=self.colors["bg"],
            foreground=self.colors["accent"],
            font=self.fonts["body_bold"],
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", self.colors["accent"])],
            foreground=[("selected", "#FFFFFF")],
        )

        self.root.configure(background=self.colors["bg"])

    def _build_layout(self) -> None:
        container = ttk.Frame(self.root, style="Main.TFrame")
        container.pack(fill="both", expand=True)

        header = tk.Canvas(container, height=96, highlightthickness=0, bg=self.colors["bg"])
        header.pack(fill="x")
        header.bind("<Configure>", self._draw_header)
        self.header = header

        self._views = {}
        self._view_canvases = {}
        self._nav_buttons = {}
        self._current_view = None

        nav = ttk.Frame(container, padding=(18, 8), style="Nav.TFrame")
        nav.pack(fill="x")
        self._build_navbar(nav)

        view_stack = ttk.Frame(container, style="Main.TFrame")
        view_stack.pack(fill="both", expand=True)
        view_stack.rowconfigure(0, weight=1)
        view_stack.columnconfigure(0, weight=1)
        self._view_stack = view_stack

        home_view = self._create_view("home", scrollable=False, padding=18)
        self._build_home_view(home_view)

        send_view = self._create_view("send", scrollable=True, padding=18)
        self._build_send_view(send_view)

        schedule_view = self._create_view("schedule", scrollable=True, padding=18)
        self._build_schedule_view(schedule_view)

        readings_view = self._create_view("readings", scrollable=True, padding=18)
        self._build_readings_view(readings_view)

        config_view = self._create_view("config", scrollable=True, padding=18)
        self._build_config_view(config_view)

        activity_view = self._create_view("activity", scrollable=False, padding=18)
        self._build_activity_view(activity_view)

        self._show_view("home")
        self._bind_mousewheel()

    def _build_navbar(self, frame: ttk.Frame) -> None:
        nav_items = [
            ("home", "Inicio"),
            ("send", "Enviar"),
            ("schedule", "Programados"),
            ("readings", "Lecturas"),
            ("config", "Configuracion"),
            ("activity", "Actividad"),
        ]
        for idx, (key, label) in enumerate(nav_items):
            btn = ttk.Button(
                frame,
                text=label,
                style="Nav.TButton",
                command=lambda k=key: self._show_view(k),
            )
            btn.pack(side="left", padx=(0 if idx == 0 else 8, 0))
            self._nav_buttons[key] = btn

    def _show_view(self, key: str) -> None:
        view = self._views.get(key)
        if not view:
            return
        view.tkraise()
        self._current_view = key
        self._scroll_canvas = self._view_canvases.get(key)
        for view_key, button in self._nav_buttons.items():
            style = "NavActive.TButton" if view_key == key else "Nav.TButton"
            button.configure(style=style)
        if key == "schedule":
            self._refresh_schedules(silent=True)
        elif key == "readings":
            self._refresh_readings_data()

    def _create_scrollable_view(
        self, parent: ttk.Frame
    ) -> tuple[ttk.Frame, ttk.Frame, tk.Canvas]:
        wrapper = ttk.Frame(parent, style="Main.TFrame")
        canvas = tk.Canvas(wrapper, highlightthickness=0, bg=self.colors["bg"])
        scrollbar = ttk.Scrollbar(wrapper, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        content = ttk.Frame(canvas, style="Main.TFrame")
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind(
            "<Configure>",
            lambda _event: canvas.configure(scrollregion=canvas.bbox("all")),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(window_id, width=event.width),
        )
        return wrapper, content, canvas

    def _create_view(self, key: str, scrollable: bool, padding: int) -> ttk.Frame:
        if scrollable:
            wrapper, content, canvas = self._create_scrollable_view(self._view_stack)
            wrapper.grid(row=0, column=0, sticky="nsew")
            inner = ttk.Frame(content, padding=padding, style="Main.TFrame")
            inner.pack(fill="both", expand=True)
            self._views[key] = wrapper
            self._view_canvases[key] = canvas
            return inner

        frame = ttk.Frame(self._view_stack, padding=padding, style="Main.TFrame")
        frame.grid(row=0, column=0, sticky="nsew")
        self._views[key] = frame
        return frame

    def _build_home_view(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Inicio", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text="Accesos rapidos a las funciones principales.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 12))

        cards = ttk.Frame(frame, style="Main.TFrame")
        cards.pack(fill="x")
        for col in range(3):
            cards.columnconfigure(col, weight=1, uniform="home")

        card_defs = [
            ("Enviar alertas", "Crea y envia alertas LAN/FCM.", "send"),
            ("Programados", "Revisa y gestiona envios programados.", "schedule"),
            ("Lecturas", "Monitorea lecturas de alertas del dia.", "readings"),
            ("Configuracion", "Ajusta LAN, FCM y API interna.", "config"),
            ("Actividad", "Consulta el log reciente.", "activity"),
        ]
        for idx, (title, subtitle, key) in enumerate(card_defs):
            row = idx // 3
            col = idx % 3
            self._build_home_card(cards, row, col, title, subtitle, key)

    def _build_home_card(
        self,
        parent: ttk.Frame,
        row: int,
        column: int,
        title: str,
        subtitle: str,
        key: str,
    ) -> None:
        card = ttk.Frame(parent, padding=14, style="HomeCard.TFrame")
        card.grid(row=row, column=column, sticky="nsew", padx=6, pady=6)
        title_label = ttk.Label(card, text=title, style="HomeTitle.TLabel")
        title_label.pack(anchor="w")
        body_label = ttk.Label(
            card,
            text=subtitle,
            style="HomeBody.TLabel",
            wraplength=260,
            justify="left",
        )
        body_label.pack(anchor="w", pady=(6, 0))

        def _on_click(_event=None) -> None:
            self._show_view(key)

        for widget in (card, title_label, body_label):
            widget.bind("<Button-1>", _on_click)
            widget.configure(cursor="hand2")

    def _build_send_view(self, frame: ttk.Frame) -> None:
        main = ttk.Frame(frame, style="Main.TFrame")
        main.pack(fill="both", expand=True)

        details = ttk.Frame(main, padding=18, style="Card.TFrame")
        details.pack(fill="x", pady=(0, 12))
        self._build_left(details)

        targets = ttk.Frame(main, padding=18, style="Card.TFrame")
        targets.pack(fill="x")
        self._build_targets(targets)

    def _build_schedule_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Card.TFrame")
        card.pack(fill="both", expand=True)
        self._build_schedule_list(card)

    def _build_readings_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Card.TFrame")
        card.pack(fill="both", expand=True)
        self._build_readings_dashboard(card)

    def _build_config_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Card.TFrame")
        card.pack(fill="x")
        self._build_right(card)

    def _build_activity_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Card.TFrame")
        card.pack(fill="both", expand=True)
        self._build_log(card)

    def _bind_mousewheel(self) -> None:
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)
        self.root.bind_all("<ButtonPress-1>", self._on_global_mouse_press, add="+")
        self.root.bind_all("<ButtonRelease-1>", self._on_global_mouse_release, add="+")

    def _widget_under_pointer(self, event: tk.Event) -> tk.Widget | None:
        x_root = getattr(event, "x_root", None)
        y_root = getattr(event, "y_root", None)
        if x_root is None or y_root is None:
            return getattr(event, "widget", None)
        try:
            return self.root.winfo_containing(x_root, y_root)
        except (tk.TclError, KeyError):
            # Tk can surface stale widget names (e.g. combobox popdown) that
            # fail _nametowidget lookups; fall back to the event widget.
            return getattr(event, "widget", None)

    def _is_descendant(self, widget: tk.Widget | None, ancestor: tk.Widget) -> bool:
        current = widget
        while current is not None:
            if current == ancestor:
                return True
            current = current.master
        return False

    def _scroll_treeview(self, tree: ttk.Treeview, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4:
            tree.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            tree.yview_scroll(1, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if event.delta else 0
            if delta:
                tree.yview_scroll(delta, "units")

    def _on_mousewheel(self, event: tk.Event) -> None:
        canvas = getattr(self, "_scroll_canvas", None)
        if canvas is None:
            return
        target = self._widget_under_pointer(event)
        schedule_tree = self._schedule_tree
        if schedule_tree is not None:
            if target and self._is_descendant(target, schedule_tree):
                if not self._is_descendant(getattr(event, "widget", None), schedule_tree):
                    self._scroll_treeview(schedule_tree, event)
                return "break"
            schedule_scrollbar = self._schedule_scrollbar
            if schedule_scrollbar is not None and target and self._is_descendant(target, schedule_scrollbar):
                if not self._is_descendant(getattr(event, "widget", None), schedule_tree):
                    self._scroll_treeview(schedule_tree, event)
                return "break"
        if getattr(event, "num", None) == 4:
            canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            canvas.yview_scroll(1, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if event.delta else 0
            if delta:
                canvas.yview_scroll(delta, "units")

    def _on_global_mouse_press(self, _event: tk.Event) -> None:
        self._mouse_down = True

    def _on_global_mouse_release(self, _event: tk.Event) -> None:
        self._mouse_down = False
        if self._enable_on_release and not self._action_in_progress:
            self._enable_on_release = False
            self._set_action_buttons_state("normal")

    def _build_left(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Detalles de la alerta", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Define el evento y el mensaje que se enviara.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))

        event_row = ttk.Frame(frame, style="Card.TFrame")
        event_row.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Label(event_row, text="Event ID").grid(row=0, column=0, sticky="w")
        event_entry = ttk.Entry(event_row, textvariable=self.event_id_var)
        event_entry.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(event_row, text="Generar", style="Ghost.TButton", command=self._generate_event_id).grid(
            row=1, column=1, sticky="ew"
        )
        ttk.Label(
            event_row,
            text="Se usa para correlacionar el envio. Si queda vacio se genera automaticamente.",
            style="Muted.TLabel",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))
        event_row.columnconfigure(0, weight=1)

        ttk.Separator(frame, orient="horizontal").grid(
            row=3, column=0, columnspan=3, sticky="ew", pady=(0, 12)
        )

        title_header = ttk.Frame(frame, style="Card.TFrame")
        title_header.grid(row=4, column=0, columnspan=3, sticky="ew")
        ttk.Label(title_header, text="Titulo").pack(side="left")
        self.title_count_label = ttk.Label(title_header, text=f"{0}/{TITLE_LIMIT}", style="Muted.TLabel")
        self.title_count_label.pack(side="right")

        self.title_entry = ttk.Entry(frame, textvariable=self.title_var)
        self.title_entry.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(6, 0))

        self.use_default_title_check = ttk.Checkbutton(
            frame,
            text="Usar titulo por defecto",
            variable=self.use_default_title_var,
            command=self._toggle_title,
        )
        self.use_default_title_check.grid(row=6, column=0, columnspan=3, sticky="w", pady=(6, 0))

        ttk.Separator(frame, orient="horizontal").grid(
            row=7, column=0, columnspan=3, sticky="ew", pady=(12, 12)
        )

        message_header = ttk.Frame(frame, style="Card.TFrame")
        message_header.grid(row=8, column=0, columnspan=3, sticky="ew")
        ttk.Label(message_header, text="Mensaje").pack(side="left")
        ttk.Button(
            message_header,
            text="Limpiar",
            style="Ghost.TButton",
            command=self._clear_message,
        ).pack(side="right")

        self.message_text = scrolledtext.ScrolledText(
            frame,
            height=9,
            wrap="word",
            font=self.fonts["body"],
            relief="solid",
            borderwidth=1,
        )
        self.message_text.grid(row=9, column=0, columnspan=3, sticky="nsew", pady=(6, 8))
        self.message_text.bind("<<Modified>>", self._on_message_change)

        self._payload_bytes_label = ttk.Label(
            frame,
            text="Total FCM (incluye '(FCM)'): 0/2048 bytes · 0 caracteres",
            style="Muted.TLabel",
        )
        self._payload_bytes_label.grid(row=10, column=0, columnspan=3, sticky="w")
        self._limit_hint_label = ttk.Label(frame, text="", style="Muted.TLabel")
        self._limit_hint_label.grid(row=11, column=0, columnspan=3, sticky="w")

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=0)
        frame.columnconfigure(2, weight=0)
        frame.rowconfigure(9, weight=1)

        self.title_var.trace_add("write", self._on_title_change)
        self.event_id_var.trace_add("write", self._on_event_id_change)
        self.broadcast_var.trace_add("write", self._update_detected_broadcast)

    def _build_targets(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Destinos de notificacion", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Selecciona a quien enviar la alerta. Cada rol usa su topic y puerto LAN.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self._topic_entries = []
        self._lan_port_entries = []

        channel_controls = ttk.Frame(frame, padding=12, style="Card.TFrame")
        channel_controls.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        self._build_channel_controls(channel_controls)

        schedule_controls = ttk.Frame(frame, padding=12, style="Card.TFrame")
        schedule_controls.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        self._build_schedule_controls(schedule_controls)

        cards = ttk.Frame(frame, style="Card.TFrame")
        cards.grid(row=4, column=0, columnspan=3, sticky="ew")
        for col in range(3):
            cards.columnconfigure(col, weight=1, uniform="roles")

        role_defs = [
            {
                "key": "personal",
                "label": "Personal",
                "topic_var": self.topic_staff_var,
                "port_var": self.lan_port_personal_var,
                "card_style": "PersonalCard.TFrame",
                "header_style": "PersonalHeader.TLabel",
                "body_style": "PersonalBody.TLabel",
                "button_style": "Personal.TButton",
            },
            {
                "key": "estudiantes",
                "label": "Estudiantes",
                "topic_var": self.topic_students_var,
                "port_var": self.lan_port_estudiante_var,
                "card_style": "EstudianteCard.TFrame",
                "header_style": "EstudianteHeader.TLabel",
                "body_style": "EstudianteBody.TLabel",
                "button_style": "Estudiante.TButton",
            },
            {
                "key": "familiar",
                "label": "Familiar",
                "topic_var": self.topic_families_var,
                "port_var": self.lan_port_familiar_var,
                "card_style": "FamiliarCard.TFrame",
                "header_style": "FamiliarHeader.TLabel",
                "body_style": "FamiliarBody.TLabel",
                "button_style": "Familiar.TButton",
            },
        ]

        for idx, role in enumerate(role_defs):
            self._build_target_card(cards, idx, role)

        send_all_button = ttk.Button(
            frame,
            text="Enviar a todos",
            style="All.TButton",
            command=self._send_alert_all,
        )
        send_all_button.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        self._register_action_button(send_all_button)

        schedule_all_button = ttk.Button(
            frame,
            text="Programar para todos",
            style="All.TButton",
            command=self._guard_action(self._schedule_alert_all),
        )
        schedule_all_button.grid(row=6, column=0, columnspan=3, sticky="ew")
        self._register_action_button(schedule_all_button)

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(2, weight=1)

    def _build_channel_controls(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Canales de envio", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            frame,
            text="Define si el envio sera por LAN, por FCM o por ambos.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(0, 8))

        buttons_frame = ttk.Frame(frame, style="Card.TFrame")
        buttons_frame.grid(row=2, column=0, sticky="ew")
        for col in range(3):
            buttons_frame.columnconfigure(col, weight=1, uniform="channels")

        self._channel_buttons = {}

        def add_button(col: int, key: str, label: str) -> None:
            btn = ttk.Button(
                buttons_frame,
                text=label,
                style="ChannelInactive.TButton",
                command=lambda k=key: self._set_channel_mode(k),
            )
            btn.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 6, 0))
            self._channel_buttons[key] = btn

        add_button(0, "lan", "Solo LAN")
        add_button(1, "fcm", "Solo FCM")
        add_button(2, "both", "LAN + FCM")

        ttk.Label(
            frame,
            text="LAN = red local · FCM = remoto (Firebase).",
            style="Muted.TLabel",
        ).grid(row=3, column=0, sticky="w", pady=(6, 0))

        frame.columnconfigure(0, weight=1)
        self._sync_channel_buttons()

    def _build_schedule_controls(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Programar envio", style="Section.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w"
        )
        ttk.Label(
            frame,
            text="Selecciona fecha y hora local para programar el envio.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=6, sticky="w", pady=(0, 8))

        fields = ttk.Frame(frame, style="Card.TFrame")
        fields.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(0, 8))
        fields.columnconfigure(0, weight=1)
        fields.columnconfigure(1, weight=1)

        date_box = ttk.Frame(fields, padding=8, style="Inset.TFrame")
        date_box.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ttk.Label(date_box, text="Fecha", style="Inset.TLabel").pack(anchor="w")
        ttk.Entry(date_box, textvariable=self.schedule_date_var, width=14).pack(fill="x", pady=(4, 0))
        ttk.Label(date_box, text="Formato: AAAA-MM-DD", style="InsetMuted.TLabel").pack(
            anchor="w", pady=(4, 0)
        )

        time_box = ttk.Frame(fields, padding=8, style="Inset.TFrame")
        time_box.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ttk.Label(time_box, text="Hora", style="Inset.TLabel").pack(anchor="w")
        ttk.Entry(time_box, textvariable=self.schedule_time_var, width=10).pack(fill="x", pady=(4, 0))
        ttk.Label(time_box, text="Formato: HH:MM (24h)", style="InsetMuted.TLabel").pack(
            anchor="w", pady=(4, 0)
        )

        quick = ttk.Frame(frame, padding=8, style="Card.TFrame")
        quick.grid(row=3, column=0, columnspan=6, sticky="ew")
        ttk.Label(quick, text="Atajos", style="Muted.TLabel").pack(side="left")
        ttk.Button(
            quick,
            text="Ahora",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(0),
        ).pack(side="left", padx=(8, 6))
        ttk.Button(
            quick,
            text="+5m",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(5),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            quick,
            text="+15m",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(15),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            quick,
            text="+30m",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(30),
        ).pack(side="left")
        ttk.Label(quick, text="Hora local del servidor", style="Muted.TLabel").pack(side="right")

        frame.columnconfigure(0, weight=1)

    def _build_target_card(self, frame: ttk.Frame, column: int, role: dict) -> None:
        card = ttk.Frame(frame, padding=12, style=role["card_style"])
        card.grid(row=0, column=column, sticky="nsew", padx=6)

        header = ttk.Label(card, text=role["label"], style=role["header_style"], anchor="center")
        header.pack(fill="x")

        ttk.Label(card, text="Topic", style=role["body_style"]).pack(anchor="w", pady=(8, 0))
        topic_entry = ttk.Entry(card, textvariable=role["topic_var"])
        topic_entry.pack(fill="x")
        self._topic_entries.append(topic_entry)

        ttk.Label(card, text="Puerto LAN", style=role["body_style"]).pack(anchor="w", pady=(8, 0))
        port_entry = ttk.Entry(card, textvariable=role["port_var"])
        port_entry.pack(fill="x")
        self._lan_port_entries.append(port_entry)

        send_button = ttk.Button(
            card,
            text="Enviar",
            style=role["button_style"],
            command=lambda key=role["key"]: self._send_alert_to_role(key),
        )
        send_button.pack(fill="x", pady=(10, 4))
        self._register_action_button(send_button)

        schedule_button = ttk.Button(
            card,
            text="Programar",
            style=role["button_style"],
            command=self._guard_action(lambda key=role["key"]: self._schedule_alert_to_role(key)),
        )
        schedule_button.pack(fill="x")
        self._register_action_button(schedule_button)

    def _build_readings_dashboard(self, frame: ttk.Frame) -> None:
        """Panel para visualizar lecturas de alertas del día"""
        header = ttk.Frame(frame, style="Card.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(
            header,
            text="📖 Lecturas de Alertas - Hoy",
            style="Section.TLabel"
        ).pack(side="left", fill="x", expand=True)

        ttk.Button(
            header,
            text="🔄 Actualizar",
            command=self._refresh_readings_data
        ).pack(side="right")

        self._readings_role_views = {}
        self._readings_alert_label_map = {}
        self._readings_alert_label_by_id = {}
        self._readings_alert_label_map_by_role = {}
        self._readings_alert_label_by_id_by_role = {}

        content = ttk.Frame(frame, style="Card.TFrame")
        content.grid(row=1, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        role_defs = [
            {
                "key": "estudiante",
                "label": "Estudiantes",
                "card_style": "EstudianteCard.TFrame",
                "header_style": "EstudianteHeader.TLabel",
                "body_style": "EstudianteBody.TLabel",
            },
            {
                "key": "personal",
                "label": "Personal",
                "card_style": "PersonalCard.TFrame",
                "header_style": "PersonalHeader.TLabel",
                "body_style": "PersonalBody.TLabel",
            },
            {
                "key": "familiar",
                "label": "Familiar",
                "card_style": "FamiliarCard.TFrame",
                "header_style": "FamiliarHeader.TLabel",
                "body_style": "FamiliarBody.TLabel",
            },
        ]

        for col, role in enumerate(role_defs):
            content.columnconfigure(col, weight=1, uniform="readings")
            card = ttk.Frame(content, padding=10, style=role["card_style"])
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0))

            ttk.Label(card, text=role["label"], style=role["header_style"], anchor="center").grid(
                row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8)
            )

            count_var = tk.StringVar(value="Leídos: 0 / 0")
            ttk.Label(card, textvariable=count_var, style=role["body_style"]).grid(
                row=1, column=0, columnspan=2, sticky="w", pady=(0, 8)
            )

            ttk.Label(card, text="Alerta del día", style=role["body_style"]).grid(
                row=2, column=0, sticky="w"
            )
            alert_var = tk.StringVar(value="Sin alertas")
            alert_combo = ttk.Combobox(card, textvariable=alert_var, state="readonly", width=30)
            alert_combo.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(0, 8))
            alert_combo.bind(
                "<<ComboboxSelected>>",
                lambda _event, key=role["key"]: self._update_role_readings(key),
            )

            title_var = tk.StringVar(value="-")
            body_var = tk.StringVar(value="-")

            ttk.Label(card, text="Título", style=role["body_style"]).grid(row=4, column=0, sticky="w")
            ttk.Label(
                card,
                textvariable=title_var,
                style=role["body_style"],
                wraplength=260,
                justify="left",
            ).grid(row=5, column=0, columnspan=2, sticky="w")

            ttk.Label(card, text="Mensaje", style=role["body_style"]).grid(row=6, column=0, sticky="w", pady=(6, 0))
            ttk.Label(
                card,
                textvariable=body_var,
                style=role["body_style"],
                wraplength=260,
                justify="left",
            ).grid(row=7, column=0, columnspan=2, sticky="w")

            columns = ("DNI", "Nombre", "Curso", "Hora")
            tree = ttk.Treeview(card, columns=columns, show="headings", height=8)
            tree.column("DNI", anchor="center", width=80)
            tree.column("Nombre", anchor="w", width=140)
            tree.column("Curso", anchor="center", width=60)
            tree.column("Hora", anchor="center", width=60)
            for col_name in columns:
                tree.heading(col_name, text=col_name)

            scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
            tree.configure(yscroll=scrollbar.set)
            tree.grid(row=8, column=0, sticky="nsew", pady=(8, 0))
            scrollbar.grid(row=8, column=1, sticky="ns", pady=(8, 0))
            card.columnconfigure(0, weight=1)
            card.rowconfigure(8, weight=1)

            self._readings_role_views[role["key"]] = {
                "alert_var": alert_var,
                "alert_combo": alert_combo,
                "count_var": count_var,
                "title_var": title_var,
                "body_var": body_var,
                "tree": tree,
                "selected_id": None,
            }

        # Auto-refresh cada 20 segundos
        self._refresh_readings_data()

    def _refresh_readings_data(self) -> None:
        """Obtiene datos del endpoint y actualiza la tabla"""
        try:
            data = self._api_request("GET", "/api/v1/dashboard/today-readings")
            if data.get("status") != "success":
                return

            alerts = data.get("data", {}).get("alerts", [])
            totals_by_role = data.get("data", {}).get("totals_by_role") or {}
            role_totals = {
                "estudiante": int(totals_by_role.get("estudiante", 0) or 0),
                "personal": int(totals_by_role.get("personal", 0) or 0),
                "familiar": int(totals_by_role.get("familiar", 0) or 0),
            }
            should_fetch_fallback = not any(role_totals.values())
            if not should_fetch_fallback:
                for alert in alerts:
                    for user in alert.get("users", []):
                        role_key = self._normalize_role_key(user.get("role"))
                        if role_key and role_totals.get(role_key, 0) == 0:
                            should_fetch_fallback = True
                            break
                    if should_fetch_fallback:
                        break
            if should_fetch_fallback:
                fallback_totals = self._fetch_role_totals_from_users()
                if fallback_totals:
                    for role_key in role_totals:
                        role_totals[role_key] = max(role_totals[role_key], fallback_totals.get(role_key, 0))
            self._readings_role_totals = role_totals
            self._readings_alert_label_map = {}
            self._readings_alert_label_by_id = {}
            self._readings_alert_label_map_by_role = {
                "estudiante": {},
                "personal": {},
                "familiar": {},
            }
            self._readings_alert_label_by_id_by_role = {
                "estudiante": {},
                "personal": {},
                "familiar": {},
            }
            alert_labels_by_role = {
                "estudiante": [],
                "personal": [],
                "familiar": [],
            }

            for alert in alerts:
                label = self._format_alert_label(alert)
                self._readings_alert_label_map[label] = alert
                message_id = alert.get("message_id")
                if message_id:
                    self._readings_alert_label_by_id[message_id] = label

                targets = [self._normalize_role_key(role) for role in alert.get("targets", []) if role]
                targets = [role for role in targets if role]
                if not targets:
                    targets = ["estudiante", "personal", "familiar"]

                for role in targets:
                    role_map = self._readings_alert_label_map_by_role.get(role)
                    role_ids = self._readings_alert_label_by_id_by_role.get(role)
                    if role_map is None or role_ids is None:
                        continue
                    if label not in role_map:
                        alert_labels_by_role[role].append(label)
                    role_map[label] = alert
                    if message_id:
                        role_ids[message_id] = label

            for role_key, view in self._readings_role_views.items():
                combo = view["alert_combo"]
                alert_var = view["alert_var"]
                current_id = view.get("selected_id")

                role_labels = alert_labels_by_role.get(role_key, [])
                role_ids = self._readings_alert_label_by_id_by_role.get(role_key, {})
                role_map = self._readings_alert_label_map_by_role.get(role_key, {})

                if role_labels:
                    combo["values"] = role_labels
                    if current_id and current_id in role_ids:
                        alert_var.set(role_ids[current_id])
                    elif alert_var.get() not in role_map:
                        alert_var.set(role_labels[0])
                else:
                    combo["values"] = []
                    alert_var.set("Sin alertas")
                    view["selected_id"] = None

                self._update_role_readings(role_key)

        except (URLError, Exception):
            # Si hay error (servidor no disponible), simplemente ignorar
            pass
        finally:
            # Re-schedule en 20 segundos
            if self._readings_refresh_job:
                self.root.after_cancel(self._readings_refresh_job)
            self._readings_refresh_job = self.root.after(20000, self._refresh_readings_data)

    def _format_alert_label(self, alert: dict) -> str:
        title = (alert.get("title") or "Sin título").strip()
        message_id = (alert.get("message_id") or "").strip()
        sent_at = (alert.get("sent_at") or "").strip()
        time_label = "-"
        if "T" in sent_at:
            try:
                time_label = sent_at.split("T")[1][:5]
            except Exception:
                time_label = "-"
        trimmed_title = title if len(title) <= 28 else f"{title[:28]}…"
        if message_id:
            return f"{time_label} · {trimmed_title} [{message_id}]"
        return f"{time_label} · {trimmed_title}"

    @staticmethod
    def _normalize_role_key(value: str | None) -> str | None:
        normalized = (value or "").strip().lower()
        aliases = {
            "estudiante": "estudiante",
            "estudiantes": "estudiante",
            "alumno": "estudiante",
            "alumnos": "estudiante",
            "personal": "personal",
            "staff": "personal",
            "docente": "personal",
            "docentes": "personal",
            "familiar": "familiar",
            "familia": "familiar",
            "familias": "familiar",
        }
        return aliases.get(normalized)

    def _fetch_role_totals_from_users(self) -> dict[str, int]:
        now_ts = datetime.now().timestamp()
        if self._user_totals_cache and self._user_totals_cache_at is not None:
            if now_ts - self._user_totals_cache_at < 300:
                return dict(self._user_totals_cache)

        try:
            response = self._api_request("GET", "/api/users?include_inactive=true")
        except RuntimeError:
            return {}
        if response.get("status") != "success":
            return {}

        items = response.get("data", {}).get("items", [])
        counts = {"estudiante": 0, "personal": 0, "familiar": 0}
        for user in items:
            role_key = self._normalize_role_key(user.get("role"))
            if not role_key:
                continue
            activated = user.get("activated")
            if activated is False:
                continue
            counts[role_key] += 1

        self._user_totals_cache = counts
        self._user_totals_cache_at = now_ts
        return dict(counts)

    def _update_role_readings(self, role_key: str) -> None:
        view = self._readings_role_views.get(role_key)
        if not view:
            return
        alert_label = view["alert_var"].get()
        role_map = self._readings_alert_label_map_by_role.get(role_key, {})
        alert = role_map.get(alert_label)

        tree = view["tree"]
        for item in tree.get_children():
            tree.delete(item)

        if not alert:
            view["title_var"].set("-")
            view["body_var"].set("-")
            view["selected_id"] = None
            total_users = self._readings_role_totals.get(role_key, 0)
            count_var = view.get("count_var")
            if count_var:
                count_var.set(f"Leídos: 0 / {total_users}")
            return

        view["selected_id"] = alert.get("message_id")
        view["title_var"].set(alert.get("title", "-"))
        view["body_var"].set(alert.get("body", "-"))

        readers = []
        for user in alert.get("users", []):
            role = self._normalize_role_key(user.get("role"))
            if role != role_key:
                continue
            if not user.get("read_at"):
                continue
            readers.append(user)

        readers.sort(key=lambda u: u.get("read_at") or "")
        for user in readers:
            dni = user.get("dni", "N/A")
            name = f"{user.get('first_name', '')} {user.get('last_name', '')}".strip() or user.get("name", "N/A")
            grade_value = user.get("grade")
            grade = "-" if grade_value in (None, "") else str(grade_value)
            hora = user.get("read_at", "-")
            if hora and "T" in hora:
                hora = hora.split("T")[1][:5]
            tree.insert("", "end", values=(dni, name, grade, hora))

        total_users = self._readings_role_totals.get(role_key, 0)
        count_var = view.get("count_var")
        if count_var:
            count_var.set(f"Leídos: {len(readers)} / {total_users}")

    def _build_log(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Actividad reciente", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.log_text = scrolledtext.ScrolledText(
            frame,
            height=8,
            wrap="word",
            font=self.fonts["mono"],
            background="#0E1116",
            foreground="#E6EDF7",
            insertbackground="#E6EDF7",
            relief="solid",
            borderwidth=1,
            state="disabled",
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

    def _build_schedule_list(self, frame: ttk.Frame) -> None:
        header = ttk.Frame(frame, style="Card.TFrame")
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(header, text="Envios programados", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            header,
            text=f"Ultimos {SCHEDULE_MAX_ITEMS} envios · Auto refresco cada {SCHEDULE_AUTO_REFRESH_SECONDS}s",
            style="Muted.TLabel",
        ).grid(row=0, column=1, sticky="e")
        header.columnconfigure(0, weight=1)

        filter_frame = ttk.Frame(frame, padding=8, style="Card.TFrame")
        filter_frame.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Label(filter_frame, text="Estado").pack(side="left")
        status_values = ["todos", "scheduled", "sending", "sent", "expired", "failed", "cancelled"]
        status_combo = ttk.Combobox(
            filter_frame,
            textvariable=self.schedule_filter_var,
            values=status_values,
            state="readonly",
            width=12,
        )
        status_combo.pack(side="left", padx=(6, 12))
        status_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_schedules())
        ttk.Button(
            filter_frame,
            text="Refrescar",
            style="Ghost.TButton",
            command=self._refresh_schedules,
        ).pack(side="left")

        action_frame = ttk.Frame(frame, padding=8, style="Card.TFrame")
        action_frame.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        cancel_selected = ttk.Button(
            action_frame,
            text="Cancelar seleccionado",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_selected_schedule),
        )
        cancel_selected.pack(side="left")
        self._register_action_button(cancel_selected)

        cancel_all = ttk.Button(
            action_frame,
            text="Cancelar todos",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_all_schedules),
        )
        cancel_all.pack(side="left", padx=(6, 0))
        self._register_action_button(cancel_all)

        ttk.Separator(frame, orient="horizontal").grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 0))

        columns = ("id", "status", "send_at", "targets", "title")
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=8)
        tree.heading("id", text="ID")
        tree.heading("status", text="Estado")
        tree.heading("send_at", text="Enviar")
        tree.heading("targets", text="Destinos")
        tree.heading("title", text="Titulo")
        tree.column("id", width=60, anchor="center")
        tree.column("status", width=90, anchor="center")
        tree.column("send_at", width=160, anchor="w")
        tree.column("targets", width=260, anchor="w")
        tree.column("title", width=240, anchor="w")
        tree.grid(row=4, column=0, sticky="nsew", pady=(8, 0))

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.grid(row=4, column=1, sticky="ns", pady=(8, 0))

        tree.tag_configure("error", foreground=self.colors["personal"])
        tree.tag_configure("expired", foreground=self.colors["personal_dark"])
        tree.tag_configure("sent", foreground=self.colors["estudiantes_dark"])

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(4, weight=1)

        self._schedule_tree = tree
        self._schedule_scrollbar = scrollbar

    def _configure_logging(self) -> None:
        handler = TkLogHandler(self.log_text)
        configure_logging(handler=handler)
        logging.getLogger(__name__).info("Interfaz grafica lista.")

    def _register_action_button(self, button: ttk.Button) -> None:
        self._action_buttons.append(button)

    def _set_action_buttons_state(self, state: str) -> None:
        for button in self._action_buttons:
            try:
                button.configure(state=state)
            except tk.TclError:
                continue

    def _set_action_busy(self, busy: bool) -> None:
        self._action_in_progress = busy
        if busy:
            self._set_action_buttons_state("disabled")
            return
        if self._mouse_down:
            self._enable_on_release = True
            return
        self._set_action_buttons_state("normal")

    def _guard_action(self, fn):
        def _wrapped() -> None:
            if self._action_in_progress:
                return
            self._set_action_busy(True)
            try:
                fn()
            finally:
                self._set_action_busy(False)

        return _wrapped

    def _run_action_in_background(
        self,
        label: str,
        worker,
        on_done=None,
    ) -> None:
        if self._action_in_progress:
            return
        self._set_action_busy(True)

        def task() -> None:
            try:
                worker()
            except Exception:
                logging.getLogger(__name__).exception("Error en %s", label)
            finally:
                if on_done:
                    self.root.after(0, on_done)
                self.root.after(0, lambda: self._set_action_busy(False))

        threading.Thread(target=task, daemon=True).start()

    @staticmethod
    def _hex_to_rgb(value: str) -> tuple[int, int, int]:
        value = value.lstrip("#")
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))

    def _draw_header(self, event: tk.Event) -> None:
        canvas = self.header
        canvas.delete("all")
        width = event.width
        height = event.height

        start_color = self._hex_to_rgb(self.colors["header_start"])
        end_color = self._hex_to_rgb(self.colors["header_end"])
        for i in range(height):
            ratio = i / max(height - 1, 1)
            r = int(start_color[0] + (end_color[0] - start_color[0]) * ratio)
            g = int(start_color[1] + (end_color[1] - start_color[1]) * ratio)
            b = int(start_color[2] + (end_color[2] - start_color[2]) * ratio)
            color = f"#{r:02x}{g:02x}{b:02x}"
            canvas.create_line(0, i, width, i, fill=color)

        canvas.create_oval(width - 220, -80, width + 80, 160, fill=self.colors["header_orb_1"], outline="")
        canvas.create_oval(width - 140, 10, width + 140, 280, fill=self.colors["header_orb_2"], outline="")

        canvas.create_text(
            24,
            40,
            text="Servidor de Alertas",
            anchor="w",
            fill="#FFFFFF",
            font=self.fonts["display"],
        )
        canvas.create_text(
            24,
            68,
            text="Envios LAN y FCM",
            anchor="w",
            fill="#D6E2F0",
            font=self.fonts["small"],
        )

    def _populate_from_config(self) -> None:
        self._set_event_id(generate_event_id(), auto=True)
        self.title_var.set(self.config.default_title)
        self.topic_students_var.set(self.config.fcm_topic_students)
        self.topic_staff_var.set(self.config.fcm_topic_staff)
        self.topic_families_var.set(self.config.fcm_topic_families)
        self.lan_port_estudiante_var.set(str(self.config.lan_port_estudiante))
        self.lan_port_personal_var.set(str(self.config.lan_port_personal))
        self.lan_port_familiar_var.set(str(self.config.lan_port_familiar))
        self.broadcast_var.set(self.config.broadcast_address)
        self.credentials_var.set(self.config.firebase_credentials_path)
        self.api_base_url_var.set(self.config.api_base_url or self.api_base_url_default)
        self.enable_lan_var.set(self.config.enable_lan)
        self.enable_fcm_var.set(self.config.enable_fcm)
        self.use_default_title_var.set(True)

        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", self.config.default_message)
        self._last_title = self.title_var.get()
        self._last_message = self._get_message_text()
        self._update_payload_bytes()
        self._toggle_lan()
        self._toggle_fcm()
        self._toggle_title()
        self._set_schedule_in(5)
        self.root.after(200, lambda: self._refresh_schedules(silent=True))
        self._start_schedule_auto_refresh()

    def _generate_event_id(self) -> None:
        self._set_event_id(generate_event_id(), auto=True)

    def _on_title_change(self, *_: object) -> None:
        if self._title_updating:
            return
        if self._suppress_text_events:
            return
        self._title_updating = True
        value = self.title_var.get()
        if len(value) > TITLE_LIMIT:
            value = value[:TITLE_LIMIT]
            self.title_var.set(value)
        color = self.colors["personal"] if len(value) >= TITLE_LIMIT else self.colors["muted"]
        self.title_count_label.configure(text=f"{len(value)}/{TITLE_LIMIT}", foreground=color)
        self._title_updating = False
        if not self._enforce_payload_limit():
            self._last_title = self.title_var.get()
        self._update_payload_bytes()

    def _set_event_id(self, value: str, auto: bool) -> None:
        self._event_id_updating = True
        self._event_id_auto = auto
        self.event_id_var.set(value)
        self._event_id_updating = False

    def _on_event_id_change(self, *_: object) -> None:
        if self._event_id_updating:
            return
        self._event_id_auto = False

    def _browse_credentials(self) -> None:
        filename = filedialog.askopenfilename(
            title="Selecciona el archivo de credenciales",
            filetypes=[("JSON", "*.json"), ("Todos los archivos", "*.*")],
        )
        if filename:
            self.credentials_var.set(filename)

    def _toggle_title(self) -> None:
        use_default = self.use_default_title_var.get()
        if use_default:
            self.title_var.set(self.config.default_title)
            self.title_entry.configure(state="disabled")
        else:
            self.title_entry.configure(state="normal")
        self._on_title_change()

    def _on_message_change(self, event: tk.Event) -> None:
        if getattr(self, "message_text", None) is None:
            return
        if self._suppress_text_events:
            self.message_text.edit_modified(False)
            return
        if self.message_text.edit_modified():
            self.message_text.edit_modified(False)
            if not self._enforce_payload_limit():
                self._last_message = self._get_message_text()
            self._update_payload_bytes()

    def _get_message_text(self) -> str:
        if getattr(self, "message_text", None) is None:
            return ""
        return self.message_text.get("1.0", "end-1c")

    def _resolve_title_for_payload(self) -> str:
        if self.use_default_title_var.get():
            base = self.config.default_title or "Alerta Escolar"
        else:
            base = self.title_var.get().strip() or self.config.default_title or "Alerta Escolar"
        return base

    def _title_with_channel(self, title: str, channel: str) -> str:
        tag = f"({channel})"
        base = title.strip() if title else "Alerta Escolar"
        if tag not in base:
            base = f"{base} {tag}".strip()
        return base

    def _set_message_text(self, value: str) -> None:
        if getattr(self, "message_text", None) is None:
            return
        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", value)
        self.message_text.edit_modified(False)

    def _clear_message(self) -> None:
        self._set_message_text("")
        self._last_message = ""
        self._update_payload_bytes()

    def _current_payload(self) -> tuple[str, str]:
        title = self._resolve_title_for_payload()
        message = self._get_message_text()
        if self.enable_fcm_var.get():
            title = self._title_with_channel(title, "FCM")
        elif self.enable_lan_var.get():
            title = self._title_with_channel(title, "LAN")
        return title, message

    def _payload_size(self, title: str, message: str) -> tuple[int, int]:
        combined = f"{title}{message}"
        return len(combined.encode("utf-8")), len(combined)

    def _show_limit_hint(self, text: str) -> None:
        if self._limit_hint_label is None:
            return
        self._limit_hint_label.configure(text=text, foreground=self.colors["personal"])

    def _clear_limit_hint(self) -> None:
        if self._limit_hint_label is None:
            return
        self._limit_hint_label.configure(text="", foreground=self.colors["muted"])

    def _enforce_payload_limit(self) -> bool:
        if not self.enable_fcm_var.get():
            self._clear_limit_hint()
            return False
        title, message = self._current_payload()
        used_bytes, _used_chars = self._payload_size(title, message)
        if used_bytes <= FCM_TOPIC_MAX_BYTES:
            self._clear_limit_hint()
            return False

        self._suppress_text_events = True
        if title != self._last_title:
            self.title_var.set(self._last_title)
            count_color = (
                self.colors["personal"] if len(self._last_title) >= TITLE_LIMIT else self.colors["muted"]
            )
            self.title_count_label.configure(
                text=f"{len(self._last_title)}/{TITLE_LIMIT}",
                foreground=count_color,
            )
        if message != self._last_message:
            self._set_message_text(self._last_message)
        self._suppress_text_events = False

        self._show_limit_hint(
            "Limite FCM alcanzado (2048 bytes). Reduce titulo o mensaje."
        )
        return True

    def _update_payload_bytes(self) -> None:
        label = getattr(self, "_payload_bytes_label", None)
        if label is None:
            return
        title, message = self._current_payload()
        used_bytes, used_chars = self._payload_size(title, message)
        if not self.enable_fcm_var.get():
            label.configure(
                foreground=self.colors["muted"],
                text="Total FCM (titulo + mensaje): FCM desactivado",
            )
            return
        text = (
            "Total FCM (incluye '(FCM)'): "
            f"{used_bytes}/{FCM_TOPIC_MAX_BYTES} bytes · {used_chars} caracteres"
        )
        color = self.colors["personal"] if used_bytes > FCM_TOPIC_MAX_BYTES else self.colors["muted"]
        label.configure(foreground=color, text=text)

    def _set_channel_mode(self, mode: str) -> None:
        if mode == "lan":
            self.enable_lan_var.set(True)
            self.enable_fcm_var.set(False)
        elif mode == "fcm":
            self.enable_lan_var.set(False)
            self.enable_fcm_var.set(True)
        elif mode == "both":
            self.enable_lan_var.set(True)
            self.enable_fcm_var.set(True)
        self._toggle_lan()
        self._toggle_fcm()
        self._sync_channel_buttons()

    def _sync_channel_buttons(self) -> None:
        if not self._channel_buttons:
            return
        enable_lan = self.enable_lan_var.get()
        enable_fcm = self.enable_fcm_var.get()
        if enable_lan and enable_fcm:
            active = "both"
        elif enable_lan:
            active = "lan"
        elif enable_fcm:
            active = "fcm"
        else:
            active = None

        fcm_allowed = self._fcm_available

        for key, button in self._channel_buttons.items():
            if key in {"fcm", "both"} and not fcm_allowed:
                button.configure(state="disabled", style="ChannelInactive.TButton")
                continue
            button.configure(state="normal")
            style = "ChannelActive.TButton" if key == active else "ChannelInactive.TButton"
            button.configure(style=style)

    def _sync_mode_toggles(self) -> None:
        if getattr(self, "lan_status_label", None):
            if self.enable_lan_var.get():
                text = "LAN ACTIVO (se controla en Enviar)"
                color = self.colors["accent"]
            else:
                text = "LAN DESACTIVADO (se controla en Enviar)"
                color = self.colors["muted"]
            self.lan_status_label.configure(text=text, foreground=color)
        if getattr(self, "fcm_status_label", None):
            if not self._fcm_available:
                text = "FCM NO DISPONIBLE (ver credenciales/SDK)"
                color = self.colors["muted"]
            elif self.enable_fcm_var.get():
                text = "FCM ACTIVO (se controla en Enviar)"
                color = self.colors["accent"]
            else:
                text = "FCM DESACTIVADO (se controla en Enviar)"
                color = self.colors["muted"]
            self.fcm_status_label.configure(text=text, foreground=color)

    def _toggle_lan_mode(self) -> None:
        self.enable_lan_var.set(not self.enable_lan_var.get())
        self._toggle_lan()

    def _toggle_fcm_mode(self) -> None:
        self.enable_fcm_var.set(not self.enable_fcm_var.get())
        self._toggle_fcm()

    def _toggle_lan(self) -> None:
        state = "normal" if self.enable_lan_var.get() else "disabled"
        for widget in self._lan_port_entries:
            widget.configure(state=state)
        self._broadcast_entry.configure(state=state)
        self._update_detected_broadcast()
        self._sync_mode_toggles()
        self._sync_channel_buttons()

    def _toggle_fcm(self) -> None:
        enabled = self.enable_fcm_var.get()
        state = "normal" if enabled else "disabled"
        for widget in self._topic_entries:
            widget.configure(state=state)
        for widget in (self._credentials_entry, self._browse_button):
            widget.configure(state=state)
        self._enforce_payload_limit()
        self._update_payload_bytes()
        self._sync_mode_toggles()
        self._sync_channel_buttons()

    def _update_fcm_availability(self) -> None:
        sender = FcmSender(self.config.firebase_credentials_path, self.config.fcm_topic_students)
        self._fcm_available = sender.is_available()
        if not self._fcm_available:
            self.enable_fcm_var.set(False)
            for widget in self._topic_entries:
                widget.configure(state="disabled")
            if self._credentials_entry is not None:
                self._credentials_entry.configure(state="disabled")
            if self._browse_button is not None:
                self._browse_button.configure(state="disabled")
            self._sync_mode_toggles()
        self._sync_channel_buttons()

    def _update_detected_broadcast(self, *_: object) -> None:
        if not self.enable_lan_var.get():
            self.broadcast_detected_var.set("LAN desactivado")
            return
        raw = self.broadcast_var.get().strip()
        resolved, source = resolve_broadcast_address_with_source(raw)
        if source == "manual":
            label = f"Broadcast manual: {resolved}"
        elif source == "auto":
            label = f"Broadcast detectado: {resolved}"
        else:
            label = f"Broadcast fallback: {resolved}"
        self.broadcast_detected_var.set(label)

    def _set_schedule_in(self, minutes: int) -> None:
        target = datetime.now().astimezone() + timedelta(minutes=minutes)
        self.schedule_date_var.set(target.strftime("%Y-%m-%d"))
        self.schedule_time_var.set(target.strftime("%H:%M"))

    def _parse_schedule_datetime(self) -> datetime:
        date_raw = self.schedule_date_var.get().strip()
        time_raw = self.schedule_time_var.get().strip()
        if not date_raw:
            raise ValueError("La fecha es obligatoria (YYYY-MM-DD).")
        if not time_raw:
            raise ValueError("La hora es obligatoria (HH:MM).")

        if "T" in date_raw:
            combined = date_raw
        else:
            combined = f"{date_raw}T{time_raw}"

        if combined.endswith("Z"):
            combined = combined[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(combined)
        except ValueError as exc:
            raise ValueError("Formato de fecha u hora invalido.") from exc

        if parsed.tzinfo is None:
            local_tz = datetime.now().astimezone().tzinfo
            parsed = parsed.replace(tzinfo=local_tz)
        return parsed

    def _get_api_base_url(self) -> str:
        value = self.api_base_url_var.get().strip()
        if value:
            return value.rstrip("/")
        if self.config.api_base_url:
            return self.config.api_base_url.rstrip("/")
        return self.api_base_url_default.rstrip("/")

    def _api_request(self, method: str, path: str, payload: dict | None = None) -> dict:
        base_url = self._get_api_base_url()
        url = f"{base_url}{path}"
        data = None
        headers = {"Accept": "application/json"}
        auth_token = (self.config.trigger_auth_token or "").strip()
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(url, data=data, method=method, headers=headers)
        try:
            with urlopen(request, timeout=6) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raw = exc.read().decode("utf-8") if exc.fp else ""
            message = raw or str(exc)
            raise RuntimeError(message) from exc
        except URLError as exc:
            raise RuntimeError(f"No se pudo conectar a la API: {exc.reason}") from exc

        try:
            payload_json = json.loads(body) if body else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError("Respuesta invalida de la API") from exc
        return payload_json

    def _build_schedule_payload(
        self, topics: list[str], lan_ports: list[int], send_all: bool
    ) -> dict:
        send_at = self._parse_schedule_datetime()
        now = datetime.now().astimezone()
        if send_at < now:
            proceed = messagebox.askyesno(
                "Hora pasada",
                "La fecha/hora ya paso. Se enviara apenas la API procese el envio.\n"
                "Deseas continuar?",
            )
            if not proceed:
                raise ValueError("Envio programado cancelado por el usuario.")
        send_lan = self.enable_lan_var.get()
        send_fcm = self.enable_fcm_var.get()
        if not send_lan and not send_fcm:
            raise ValueError("Debes habilitar LAN, FCM o ambos antes de programar.")

        title = self._resolve_title_for_payload()
        message = self._get_message_text().strip()
        if not message:
            messagebox.showwarning(
                "Mensaje vacio",
                "El mensaje esta vacio. Se programara igual.",
            )

        payload = {
            "title": title,
            "body": message,
            "sendAt": send_at.isoformat(),
            "sendLAN": send_lan,
            "sendFCM": send_fcm,
            "sendAll": send_all,
        }
        if not send_all:
            payload["topics"] = topics
            payload["lanPorts"] = lan_ports
        return payload

    def _schedule_alert_to_role(self, role_key: str) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        role_map = {
            "estudiantes": (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_estudiante,
            ),
            "personal": (
                "Personal",
                current_config.fcm_topic_staff,
                current_config.lan_port_personal,
            ),
            "familiar": (
                "Familiar",
                current_config.fcm_topic_families,
                current_config.lan_port_familiar,
            ),
        }
        label, topic, port = role_map.get(
            role_key,
            (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_estudiante,
            ),
        )
        try:
            payload = self._build_schedule_payload([topic], [port], send_all=False)
        except ValueError as exc:
            messagebox.showerror("Programacion invalida", str(exc))
            return

        try:
            response = self._api_request("POST", "/api/schedules", payload)
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return

        if response.get("status") != "success":
            messagebox.showerror("API", response.get("message", "No se pudo programar el envio"))
            return

        logging.getLogger(__name__).info("Envio programado para %s.", label)
        self._refresh_schedules(silent=True)

    def _schedule_alert_all(self) -> None:
        try:
            _current_config = self._build_current_config()
        except ValueError:
            return

        try:
            payload = self._build_schedule_payload([], [], send_all=True)
        except ValueError as exc:
            messagebox.showerror("Programacion invalida", str(exc))
            return

        try:
            response = self._api_request("POST", "/api/schedules", payload)
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return

        if response.get("status") != "success":
            messagebox.showerror("API", response.get("message", "No se pudo programar el envio"))
            return

        logging.getLogger(__name__).info("Envio programado para todos los roles.")
        self._refresh_schedules(silent=True)

    def _format_schedule_targets(self, schedule: dict) -> str:
        parts = []
        if schedule.get("send_fcm"):
            topics = schedule.get("topics") or []
            text = ", ".join(topics) if topics else "default"
            parts.append(f"FCM: {text}")
        if schedule.get("send_lan"):
            ports = schedule.get("lan_ports") or []
            text = ", ".join(str(p) for p in ports) if ports else "auto"
            parts.append(f"LAN: {text}")
        return " | ".join(parts) if parts else "Sin canales"

    def _build_schedule_query(self) -> str:
        status_value = self.schedule_filter_var.get().strip().lower()
        if status_value and status_value != "todos":
            return f"?status={status_value}&limit={SCHEDULE_MAX_ITEMS}"
        return f"?limit={SCHEDULE_MAX_ITEMS}"

    def _render_schedule_items(self, items: list[dict]) -> None:
        tree = self._schedule_tree
        if tree is None:
            return
        for row in tree.get_children():
            tree.delete(row)

        for schedule in items:
            schedule_id = schedule.get("schedule_id")
            status = schedule.get("status", "")
            send_at = schedule.get("send_at", "")
            title = schedule.get("title", "")
            targets = self._format_schedule_targets(schedule)
            tag = ""
            if status in {"expired", "failed"}:
                tag = "error"
            elif status == "sent":
                tag = "sent"
            if tag:
                tree.insert("", "end", values=(schedule_id, status, send_at, targets, title), tags=(tag,))
            else:
                tree.insert("", "end", values=(schedule_id, status, send_at, targets, title))

    def _refresh_schedules(self, silent: bool = False) -> None:
        query = self._build_schedule_query()

        def task() -> None:
            try:
                response = self._api_request("GET", f"/api/schedules{query}")
            except RuntimeError as exc:
                logging.getLogger(__name__).warning("API: %s", exc)
                if not silent:
                    self.root.after(0, lambda: messagebox.showerror("API", str(exc)))
                return

            if response.get("status") != "success":
                if not silent:
                    message = response.get("message", "No se pudo obtener la lista")
                    self.root.after(0, lambda: messagebox.showerror("API", message))
                return

            items = response.get("data", {}).get("items", [])
            self.root.after(0, lambda: self._render_schedule_items(items))

        threading.Thread(target=task, daemon=True).start()

    def _start_schedule_auto_refresh(self) -> None:
        self._stop_schedule_auto_refresh()

        def tick() -> None:
            self._refresh_schedules(silent=True)
            self._schedule_refresh_job = self.root.after(
                SCHEDULE_AUTO_REFRESH_SECONDS * 1000,
                tick,
            )

        self._schedule_refresh_job = self.root.after(400, tick)

    def _stop_schedule_auto_refresh(self) -> None:
        if self._schedule_refresh_job:
            try:
                self.root.after_cancel(self._schedule_refresh_job)
            except tk.TclError:
                pass
            self._schedule_refresh_job = None

    def _cancel_selected_schedule(self) -> None:
        tree = self._schedule_tree
        if tree is None:
            return
        selected = tree.selection()
        if not selected:
            messagebox.showinfo("Cancelar envio", "Selecciona un envio para cancelar.")
            return
        values = tree.item(selected[0], "values")
        if not values:
            return
        schedule_id = values[0]
        proceed = messagebox.askyesno(
            "Cancelar envio",
            f"Cancelar envio programado ID {schedule_id}?",
        )
        if not proceed:
            return
        try:
            response = self._api_request("DELETE", f"/api/schedules/{schedule_id}")
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return
        if response.get("status") != "success":
            messagebox.showerror("API", response.get("message", "No se pudo cancelar"))
            return
        logging.getLogger(__name__).info("Envio programado %s cancelado.", schedule_id)
        self._refresh_schedules(silent=True)

    def _cancel_all_schedules(self) -> None:
        proceed = messagebox.askyesno(
            "Cancelar envios",
            "Cancelar TODOS los envios programados pendientes (scheduled)?",
        )
        if not proceed:
            return
        try:
            response = self._api_request("POST", "/api/schedules/cancel?status=scheduled")
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return
        if response.get("status") != "success":
            messagebox.showerror("API", response.get("message", "No se pudo cancelar"))
            return
        count = response.get("data", {}).get("count", 0)
        logging.getLogger(__name__).info("Envios cancelados: %s", count)
        self._refresh_schedules(silent=True)

    def _build_current_config(self) -> AppConfig:
        send_lan = self.enable_lan_var.get()
        enable_lan = self.config.enable_lan
        enable_fcm = self.config.enable_fcm
        lan_port_estudiante = self._resolve_port(
            self.lan_port_estudiante_var.get(),
            self.config.lan_port_estudiante,
            send_lan,
            "estudiantes",
        )
        lan_port_personal = self._resolve_port(
            self.lan_port_personal_var.get(),
            self.config.lan_port_personal,
            send_lan,
            "personal",
        )
        lan_port_familiar = self._resolve_port(
            self.lan_port_familiar_var.get(),
            self.config.lan_port_familiar,
            send_lan,
            "familiar",
        )
        message = self.message_text.get("1.0", "end").strip() or self.config.default_message
        if self.use_default_title_var.get():
            default_title = self.config.default_title
        else:
            default_title = self.title_var.get().strip() or self.config.default_title
        data = self.config.to_dict()
        data.update(
            {
                "fcm_topic_students": self.topic_students_var.get().strip()
                or self.config.fcm_topic_students,
                "fcm_topic_staff": self.topic_staff_var.get().strip()
                or self.config.fcm_topic_staff,
                "fcm_topic_families": self.topic_families_var.get().strip()
                or self.config.fcm_topic_families,
                "lan_port_estudiante": lan_port_estudiante,
                "lan_port_personal": lan_port_personal,
                "lan_port_familiar": lan_port_familiar,
                "broadcast_address": self.broadcast_var.get().strip() or self.config.broadcast_address,
                "firebase_credentials_path": self.credentials_var.get().strip()
                or self.config.firebase_credentials_path,
                "api_base_url": self.api_base_url_var.get().strip() or self.config.api_base_url,
                "default_event_id": self.event_id_var.get().strip() or self.config.default_event_id,
                "default_title": default_title,
                "default_message": message,
                "enable_lan": enable_lan,
                "enable_fcm": enable_fcm,
            }
        )
        return AppConfig.from_dict(data)

    def _resolve_port(self, raw_port: str, fallback: int, enforce: bool, label: str) -> int:
        raw_port = raw_port.strip()
        if not raw_port:
            return fallback
        if not raw_port.isdigit():
            if enforce:
                messagebox.showerror(
                    "Puerto invalido",
                    f"El puerto LAN de {label} debe ser numerico.",
                )
                raise ValueError("Puerto LAN invalido")
            return fallback
        return int(raw_port)

    def _build_alert(self) -> AlertPayload:
        event_id = self.event_id_var.get().strip()
        if not event_id:
            event_id = generate_event_id()
            self._set_event_id(event_id, auto=True)
        if self.use_default_title_var.get():
            title = self.config.default_title or "Alerta Escolar"
        else:
            title = self.title_var.get().strip() or self.config.default_title or "Alerta Escolar"
        message = self.message_text.get("1.0", "end").strip()
        if not message:
            messagebox.showwarning("Mensaje vacio", "El mensaje esta vacio. Se enviara igual.")
        return AlertPayload(event_id=event_id, title=title, message=message)

    def _after_send(self) -> None:
        if self._event_id_auto:
            self._set_event_id(generate_event_id(), auto=True)

    def _build_send_payload(
        self,
        title: str,
        message: str,
        topics: list[str],
        lan_ports: list[int],
        send_lan: bool,
        send_fcm: bool,
    ) -> dict:
        payload = {
            "title": title,
            "body": message,
            "sendLAN": bool(send_lan),
            "sendFCM": bool(send_fcm),
        }
        if send_fcm:
            payload["topics"] = topics
        if send_lan:
            payload["lanPorts"] = lan_ports
        return payload

    def _send_alert_via_api(self, payload: dict) -> dict:
        return self._api_request("POST", "/api/send", payload)

    def _send_alert_to_role(self, role_key: str) -> None:
        if self._action_in_progress:
            return
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        alert = self._build_alert()
        send_lan = self.enable_lan_var.get()
        send_fcm = self.enable_fcm_var.get()
        role_map = {
            "estudiantes": (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_estudiante,
            ),
            "personal": (
                "Personal",
                current_config.fcm_topic_staff,
                current_config.lan_port_personal,
            ),
            "familiar": (
                "Familiar",
                current_config.fcm_topic_families,
                current_config.lan_port_familiar,
            ),
        }
        label, topic, port = role_map.get(
            role_key,
            (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_estudiante,
            ),
        )

        def worker() -> None:
            logging.getLogger(__name__).info("Iniciando envio de alertas para %s...", label)
            payload = self._build_send_payload(
                title=alert.title,
                message=alert.message,
                topics=[topic],
                lan_ports=[port],
                send_lan=send_lan,
                send_fcm=send_fcm,
            )
            try:
                results = self._send_alert_via_api(payload)
                logging.getLogger(__name__).info("Resultado de envio (%s) [API]: %s", label, results)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "API no disponible, fallback a envio local (%s).", exc
                )
                results = dispatch_alert(
                    alert,
                    current_config,
                    send_lan=send_lan,
                    send_fcm=send_fcm,
                    topics=[topic],
                    lan_ports=[port],
                )
                logging.getLogger(__name__).info("Resultado de envio (%s) [LOCAL]: %s", label, results)

        self._run_action_in_background(f"Envio {label}", worker, on_done=self._after_send)

    def _send_alert_all(self) -> None:
        if self._action_in_progress:
            return
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        alert = self._build_alert()
        send_lan = self.enable_lan_var.get()
        send_fcm = self.enable_fcm_var.get()
        topics = [
            current_config.fcm_topic_students,
            current_config.fcm_topic_staff,
            current_config.fcm_topic_families,
        ]
        ports = [
            current_config.lan_port_estudiante,
            current_config.lan_port_personal,
            current_config.lan_port_familiar,
        ]
        def worker() -> None:
            logging.getLogger(__name__).info("Iniciando envio de alertas para todos los roles...")
            payload = self._build_send_payload(
                title=alert.title,
                message=alert.message,
                topics=topics,
                lan_ports=ports,
                send_lan=send_lan,
                send_fcm=send_fcm,
            )
            try:
                results = self._send_alert_via_api(payload)
                logging.getLogger(__name__).info("Resultado de envio (todos) [API]: %s", results)
            except Exception as exc:
                logging.getLogger(__name__).warning(
                    "API no disponible, fallback a envio local (%s).", exc
                )
                results = dispatch_alert(
                    alert,
                    current_config,
                    send_lan=send_lan,
                    send_fcm=send_fcm,
                    topics=topics,
                    lan_ports=ports,
                )
                logging.getLogger(__name__).info("Resultado de envio (todos) [LOCAL]: %s", results)

        self._run_action_in_background("Envio todos", worker, on_done=self._after_send)

    def _send_alert(self) -> None:
        self._send_alert_to_role("estudiantes")

    def _save_config(self) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return
        save_config(current_config, self.config_path)
        self.config = current_config
        logging.getLogger(__name__).info("Configuracion guardada en %s", self.config_path)

    def _load_config(self) -> None:
        filename = filedialog.askopenfilename(
            title="Selecciona configuracion",
            filetypes=[("JSON", "*.json"), ("Todos los archivos", "*.*")],
        )
        if not filename:
            return
        self.config_path = filename
        self.config = load_config(filename)
        self._populate_from_config()
        logging.getLogger(__name__).info("Configuracion cargada desde %s", self.config_path)

    def _build_right(self, frame: ttk.Frame) -> None:
        self._credentials_entry = None
        self._browse_button = None
        self._broadcast_entry = None
        self._api_url_entry = None
        self.lan_toggle = None
        self.fcm_toggle = None
        self.lan_status_label = None
        self.fcm_status_label = None

        ttk.Label(frame, text="Canales y configuracion", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Configura LAN, FCM y credenciales. El canal se controla en Enviar.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 12))

        lan_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        lan_frame.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Label(lan_frame, text="LAN", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            lan_frame,
            text="Envio local por broadcast. El canal se controla en Enviar.",
            style="Muted.TLabel",
        ).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        self.lan_status_label = ttk.Label(
            lan_frame,
            text="LAN DESACTIVADO (se controla en Enviar)",
            style="Muted.TLabel",
        )
        self.lan_status_label.grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(lan_frame, text="Broadcast").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self._broadcast_entry = ttk.Entry(lan_frame, textvariable=self.broadcast_var)
        self._broadcast_entry.grid(row=4, column=0, columnspan=3, sticky="ew")
        ttk.Label(lan_frame, textvariable=self.broadcast_detected_var, style="Muted.TLabel").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(4, 0)
        )
        lan_frame.columnconfigure(0, weight=1)

        api_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        api_frame.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Label(api_frame, text="API interna", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(api_frame, text="URL usada para programar envios.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        ttk.Label(api_frame, text="API URL").grid(row=2, column=0, sticky="w")
        self._api_url_entry = ttk.Entry(api_frame, textvariable=self.api_base_url_var)
        self._api_url_entry.grid(row=3, column=0, columnspan=3, sticky="ew")
        api_frame.columnconfigure(0, weight=1)

        fcm_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        fcm_frame.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Label(fcm_frame, text="FCM", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            fcm_frame,
            text="Envio remoto via Firebase. El canal se controla en Enviar.",
            style="Muted.TLabel",
        ).grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        self.fcm_status_label = ttk.Label(
            fcm_frame,
            text="FCM DESACTIVADO (se controla en Enviar)",
            style="Muted.TLabel",
        )
        self.fcm_status_label.grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Label(fcm_frame, text="Credenciales (JSON)").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self._credentials_entry = ttk.Entry(fcm_frame, textvariable=self.credentials_var)
        self._credentials_entry.grid(row=4, column=0, columnspan=2, sticky="ew")
        self._browse_button = ttk.Button(
            fcm_frame, text="Buscar", style="Ghost.TButton", command=self._browse_credentials
        )
        self._browse_button.grid(row=4, column=2, sticky="ew", padx=(8, 0))
        fcm_frame.columnconfigure(0, weight=1)
        fcm_frame.columnconfigure(1, weight=1)

        actions_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        actions_frame.grid(row=5, column=0, columnspan=3, sticky="ew")
        ttk.Button(actions_frame, text="Guardar configuracion", style="Accent.TButton", command=self._save_config).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(actions_frame, text="Cargar configuracion", style="Ghost.TButton", command=self._load_config).pack(
            side="left", fill="x", expand=True, padx=(10, 0)
        )

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        self._update_fcm_availability()
        self._toggle_lan()
        self._toggle_fcm()
        self._update_detected_broadcast()


def run_gui(config: AppConfig, config_path: str, api_base_url: str | None = None) -> None:
    root = tk.Tk()
    AlertGui(root, config, config_path, api_base_url=api_base_url)
    root.mainloop()
