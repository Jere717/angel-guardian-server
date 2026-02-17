from __future__ import annotations

import json
import logging
import tkinter as tk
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


class TkLogHandler(logging.Handler):
    def __init__(self, text_widget: tk.Text) -> None:
        super().__init__()
        self.text_widget = text_widget

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        self.text_widget.after(0, self._append, msg)

    def _append(self, msg: str) -> None:
        self.text_widget.configure(state="normal")
        self.text_widget.insert("end", msg + "\n")
        self.text_widget.configure(state="disabled")
        self.text_widget.see("end")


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
        self.lan_port_students_var = tk.StringVar()
        self.lan_port_staff_var = tk.StringVar()
        self.lan_port_families_var = tk.StringVar()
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
        self._action_buttons: list[ttk.Button] = []
        self._action_in_progress = False
        self._mouse_down = False
        self._enable_on_release = False

    def _build_styles(self) -> None:
        self.root.title("Sistema de Alertas Escolares")
        self.root.minsize(980, 700)

        self.colors = {
            "bg": "#F5F1EA",
            "card": "#FFFFFF",
            "accent": "#0F4C5C",
            "accent_dark": "#0B3B45",
            "text": "#1B1B1B",
            "muted": "#5B6472",
            "border": "#E3E1DC",
            "staff": "#C62828",
            "staff_dark": "#8E1B1B",
            "staff_light": "#FDECEA",
            "students": "#2E7D32",
            "students_dark": "#1B5E20",
            "students_light": "#E8F5E9",
            "families": "#1E88E5",
            "families_dark": "#1565C0",
            "families_light": "#E3F2FD",
            "all": "#5B6472",
            "all_dark": "#434A56",
        }

        style = ttk.Style()
        style.theme_use("clam")

        style.configure("Main.TFrame", background=self.colors["bg"])
        style.configure("Card.TFrame", background=self.colors["card"])
        style.configure("Section.TLabel", background=self.colors["card"], foreground=self.colors["text"], font=("Segoe UI Semibold", 12))
        style.configure("Muted.TLabel", background=self.colors["card"], foreground=self.colors["muted"], font=("Segoe UI", 9))
        style.configure("TLabel", background=self.colors["card"], foreground=self.colors["text"], font=("Segoe UI", 10))
        style.configure("TEntry", fieldbackground="#FFFFFF")
        style.configure("TCheckbutton", background=self.colors["card"], foreground=self.colors["text"], font=("Segoe UI", 10))
        style.configure("Accent.TButton", background=self.colors["accent"], foreground="#FFFFFF", font=("Segoe UI Semibold", 10))
        style.map(
            "Accent.TButton",
            background=[("active", self.colors["accent_dark"]), ("!active", self.colors["accent"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure("Ghost.TButton", background=self.colors["card"], foreground=self.colors["accent"], font=("Segoe UI Semibold", 10))
        style.configure("StaffCard.TFrame", background=self.colors["staff_light"])
        style.configure("StudentCard.TFrame", background=self.colors["students_light"])
        style.configure("FamilyCard.TFrame", background=self.colors["families_light"])
        style.configure(
            "StaffBody.TLabel",
            background=self.colors["staff_light"],
            foreground=self.colors["text"],
            font=("Segoe UI", 10),
        )
        style.configure(
            "StudentBody.TLabel",
            background=self.colors["students_light"],
            foreground=self.colors["text"],
            font=("Segoe UI", 10),
        )
        style.configure(
            "FamilyBody.TLabel",
            background=self.colors["families_light"],
            foreground=self.colors["text"],
            font=("Segoe UI", 10),
        )
        style.configure(
            "StaffHeader.TLabel",
            background=self.colors["staff"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.configure(
            "StudentHeader.TLabel",
            background=self.colors["students"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.configure(
            "FamilyHeader.TLabel",
            background=self.colors["families"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.configure(
            "Staff.TButton",
            background=self.colors["staff"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.map(
            "Staff.TButton",
            background=[("active", self.colors["staff_dark"]), ("!active", self.colors["staff"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "Student.TButton",
            background=self.colors["students"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.map(
            "Student.TButton",
            background=[("active", self.colors["students_dark"]), ("!active", self.colors["students"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "Family.TButton",
            background=self.colors["families"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.map(
            "Family.TButton",
            background=[("active", self.colors["families_dark"]), ("!active", self.colors["families"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )
        style.configure(
            "All.TButton",
            background=self.colors["all"],
            foreground="#FFFFFF",
            font=("Segoe UI Semibold", 10),
        )
        style.map(
            "All.TButton",
            background=[("active", self.colors["all_dark"]), ("!active", self.colors["all"])],
            foreground=[("active", "#FFFFFF"), ("!active", "#FFFFFF")],
        )

        self.root.configure(background=self.colors["bg"])

    def _build_layout(self) -> None:
        container = ttk.Frame(self.root, style="Main.TFrame")
        container.pack(fill="both", expand=True)

        canvas = tk.Canvas(container, highlightthickness=0, bg=self.colors["bg"])
        scrollbar = ttk.Scrollbar(container, orient="vertical", command=canvas.yview)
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
        self._scroll_canvas = canvas

        self._bind_mousewheel()

        header = tk.Canvas(content, height=96, highlightthickness=0, bg=self.colors["bg"])
        header.pack(fill="x")
        header.bind("<Configure>", self._draw_header)
        self.header = header

        main = ttk.Frame(content, padding=18, style="Main.TFrame")
        main.pack(fill="both", expand=True)
        main.columnconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)

        left = ttk.Frame(main, padding=18, style="Card.TFrame")
        right = ttk.Frame(main, padding=18, style="Card.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        right.grid(row=0, column=1, sticky="nsew", padx=(12, 0), pady=(0, 12))
        main.rowconfigure(0, weight=1)

        self._build_left(left)
        self._build_right(right)

        targets = ttk.Frame(main, padding=18, style="Card.TFrame")
        targets.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(0, 12))
        self._build_targets(targets)

        schedule_frame = ttk.Frame(main, padding=18, style="Card.TFrame")
        schedule_frame.grid(row=2, column=0, columnspan=2, sticky="nsew", pady=(0, 12))
        self._build_schedule_list(schedule_frame)

        log_frame = ttk.Frame(main, padding=18, style="Card.TFrame")
        log_frame.grid(row=3, column=0, columnspan=2, sticky="nsew")
        main.rowconfigure(3, weight=0)
        self._build_log(log_frame)

    def _bind_mousewheel(self) -> None:
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)
        self.root.bind_all("<ButtonPress-1>", self._on_global_mouse_press, add="+")
        self.root.bind_all("<ButtonRelease-1>", self._on_global_mouse_release, add="+")

    def _on_mousewheel(self, event: tk.Event) -> None:
        canvas = getattr(self, "_scroll_canvas", None)
        if canvas is None:
            return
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
        ttk.Label(frame, text="Detalles de la alerta", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="Define el evento y el mensaje que se enviara.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 12)
        )

        ttk.Label(frame, text="Event ID").grid(row=2, column=0, sticky="w")
        event_entry = ttk.Entry(frame, textvariable=self.event_id_var)
        event_entry.grid(row=3, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(frame, text="Generar", style="Ghost.TButton", command=self._generate_event_id).grid(
            row=3, column=1, sticky="ew"
        )

        title_header = ttk.Frame(frame, style="Card.TFrame")
        title_header.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        ttk.Label(title_header, text="Titulo").pack(side="left")
        self.title_count_label = ttk.Label(title_header, text=f"{0}/{TITLE_LIMIT}", style="Muted.TLabel")
        self.title_count_label.pack(side="right")

        self.use_default_title_check = ttk.Checkbutton(
            frame,
            text="Usar titulo por defecto",
            variable=self.use_default_title_var,
            command=self._toggle_title,
        )
        self.use_default_title_check.grid(row=5, column=0, columnspan=2, sticky="w")

        self.title_entry = ttk.Entry(frame, textvariable=self.title_var)
        self.title_entry.grid(row=6, column=0, columnspan=2, sticky="ew")

        ttk.Label(frame, text="Mensaje").grid(row=7, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.message_text = scrolledtext.ScrolledText(
            frame,
            height=8,
            wrap="word",
            font=("Segoe UI", 10),
            relief="solid",
            borderwidth=1,
        )
        self.message_text.grid(row=8, column=0, columnspan=2, sticky="nsew", pady=(0, 8))
        self.message_text.bind("<<Modified>>", self._on_message_change)

        ttk.Button(
            frame,
            text="Limpiar mensaje",
            style="Ghost.TButton",
            command=self._clear_message,
        ).grid(row=9, column=0, sticky="w", pady=(0, 6))

        self._payload_bytes_label = ttk.Label(
            frame,
            text="Total FCM (incluye '(FCM)'): 0/2048 bytes · 0 caracteres",
            style="Muted.TLabel",
        )
        self._payload_bytes_label.grid(row=10, column=0, columnspan=2, sticky="w")
        self._limit_hint_label = ttk.Label(frame, text="", style="Muted.TLabel")
        self._limit_hint_label.grid(row=11, column=0, columnspan=2, sticky="w")

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=0)
        frame.rowconfigure(8, weight=1)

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

        schedule_controls = ttk.Frame(frame, padding=10, style="Card.TFrame")
        schedule_controls.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        self._build_schedule_controls(schedule_controls)

        cards = ttk.Frame(frame, style="Card.TFrame")
        cards.grid(row=3, column=0, columnspan=3, sticky="ew")
        for col in range(3):
            cards.columnconfigure(col, weight=1, uniform="roles")

        role_defs = [
            {
                "key": "staff",
                "label": "Staff",
                "topic_var": self.topic_staff_var,
                "port_var": self.lan_port_staff_var,
                "card_style": "StaffCard.TFrame",
                "header_style": "StaffHeader.TLabel",
                "body_style": "StaffBody.TLabel",
                "button_style": "Staff.TButton",
            },
            {
                "key": "students",
                "label": "Estudiantes",
                "topic_var": self.topic_students_var,
                "port_var": self.lan_port_students_var,
                "card_style": "StudentCard.TFrame",
                "header_style": "StudentHeader.TLabel",
                "body_style": "StudentBody.TLabel",
                "button_style": "Student.TButton",
            },
            {
                "key": "families",
                "label": "Familias",
                "topic_var": self.topic_families_var,
                "port_var": self.lan_port_families_var,
                "card_style": "FamilyCard.TFrame",
                "header_style": "FamilyHeader.TLabel",
                "body_style": "FamilyBody.TLabel",
                "button_style": "Family.TButton",
            },
        ]

        for idx, role in enumerate(role_defs):
            self._build_target_card(cards, idx, role)

        send_all_button = ttk.Button(
            frame,
            text="Enviar a todos",
            style="All.TButton",
            command=self._guard_action(self._send_alert_all),
        )
        send_all_button.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(12, 4))
        self._register_action_button(send_all_button)

        schedule_all_button = ttk.Button(
            frame,
            text="Programar para todos",
            style="All.TButton",
            command=self._guard_action(self._schedule_alert_all),
        )
        schedule_all_button.grid(row=5, column=0, columnspan=3, sticky="ew")
        self._register_action_button(schedule_all_button)

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(2, weight=1)

    def _build_schedule_controls(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Programar envio", style="Section.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w"
        )

        ttk.Label(frame, text="Fecha (YYYY-MM-DD)").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(frame, textvariable=self.schedule_date_var, width=14).grid(
            row=1, column=1, sticky="w", padx=(6, 12), pady=(6, 0)
        )
        ttk.Label(frame, text="Hora (HH:MM)").grid(row=1, column=2, sticky="w", pady=(6, 0))
        ttk.Entry(frame, textvariable=self.schedule_time_var, width=10).grid(
            row=1, column=3, sticky="w", padx=(6, 0), pady=(6, 0)
        )

        ttk.Button(
            frame,
            text="Ahora +5m",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(5),
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Button(
            frame,
            text="Ahora +15m",
            style="Ghost.TButton",
            command=lambda: self._set_schedule_in(15),
        ).grid(row=2, column=2, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(frame, text="Hora local del servidor", style="Muted.TLabel").grid(
            row=2, column=2, columnspan=2, sticky="e", pady=(6, 0)
        )

        for col in range(4):
            frame.columnconfigure(col, weight=0)
        frame.columnconfigure(3, weight=1)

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
            command=self._guard_action(lambda key=role["key"]: self._send_alert_to_role(key)),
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

    def _build_log(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Actividad reciente", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.log_text = scrolledtext.ScrolledText(
            frame,
            height=8,
            wrap="word",
            font=("Consolas", 9),
            relief="solid",
            borderwidth=1,
            state="disabled",
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

    def _build_schedule_list(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Envios programados", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        control_frame = ttk.Frame(frame, style="Card.TFrame")
        control_frame.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        ttk.Label(control_frame, text="Estado").pack(side="left")
        status_values = ["todos", "scheduled", "sending", "sent", "expired", "failed", "cancelled"]
        status_combo = ttk.Combobox(
            control_frame,
            textvariable=self.schedule_filter_var,
            values=status_values,
            state="readonly",
            width=12,
        )
        status_combo.pack(side="left", padx=(6, 12))
        status_combo.bind("<<ComboboxSelected>>", lambda _event: self._refresh_schedules())
        ttk.Button(
            control_frame,
            text="Refrescar",
            style="Ghost.TButton",
            command=self._refresh_schedules,
        ).pack(side="left")

        cancel_selected = ttk.Button(
            control_frame,
            text="Cancelar seleccionado",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_selected_schedule),
        )
        cancel_selected.pack(side="left", padx=(12, 0))
        self._register_action_button(cancel_selected)

        cancel_all = ttk.Button(
            control_frame,
            text="Cancelar todos",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_all_schedules),
        )
        cancel_all.pack(side="left", padx=(6, 0))
        self._register_action_button(cancel_all)

        columns = ("id", "status", "send_at", "targets", "title")
        tree = ttk.Treeview(frame, columns=columns, show="headings", height=6)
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
        tree.grid(row=2, column=0, sticky="nsew", pady=(8, 0))

        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.grid(row=2, column=1, sticky="ns", pady=(8, 0))

        tree.tag_configure("error", foreground=self.colors["staff"])
        tree.tag_configure("expired", foreground=self.colors["staff_dark"])
        tree.tag_configure("sent", foreground=self.colors["students_dark"])

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        self._schedule_tree = tree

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

    def _draw_header(self, event: tk.Event) -> None:
        canvas = self.header
        canvas.delete("all")
        width = event.width
        height = event.height

        start_color = (232, 248, 248)
        end_color = (245, 241, 234)
        for i in range(height):
            ratio = i / max(height - 1, 1)
            r = int(start_color[0] + (end_color[0] - start_color[0]) * ratio)
            g = int(start_color[1] + (end_color[1] - start_color[1]) * ratio)
            b = int(start_color[2] + (end_color[2] - start_color[2]) * ratio)
            color = f"#{r:02x}{g:02x}{b:02x}"
            canvas.create_line(0, i, width, i, fill=color)

        canvas.create_text(
            24,
            40,
            text="Sistema de Alertas Escolares",
            anchor="w",
            fill=self.colors["accent"],
            font=("Segoe UI Semibold", 18),
        )
        canvas.create_text(
            24,
            68,
            text="Envios LAN y FCM con control centralizado",
            anchor="w",
            fill=self.colors["muted"],
            font=("Segoe UI", 10),
        )

    def _populate_from_config(self) -> None:
        self._set_event_id(generate_event_id(), auto=True)
        self.title_var.set(self.config.default_title)
        self.topic_students_var.set(self.config.fcm_topic_students)
        self.topic_staff_var.set(self.config.fcm_topic_staff)
        self.topic_families_var.set(self.config.fcm_topic_families)
        self.lan_port_students_var.set(str(self.config.lan_port_students))
        self.lan_port_staff_var.set(str(self.config.lan_port_staff))
        self.lan_port_families_var.set(str(self.config.lan_port_families))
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
        self._refresh_schedules(silent=True)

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
        color = self.colors["staff"] if len(value) >= TITLE_LIMIT else self.colors["muted"]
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
        self._limit_hint_label.configure(text=text, foreground=self.colors["staff"])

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
                self.colors["staff"] if len(self._last_title) >= TITLE_LIMIT else self.colors["muted"]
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
        color = self.colors["staff"] if used_bytes > FCM_TOPIC_MAX_BYTES else self.colors["muted"]
        label.configure(foreground=color, text=text)

    def _toggle_lan(self) -> None:
        state = "normal" if self.enable_lan_var.get() else "disabled"
        for widget in self._lan_port_entries:
            widget.configure(state=state)
        self._broadcast_entry.configure(state=state)
        self._update_detected_broadcast()

    def _toggle_fcm(self) -> None:
        enabled = self.enable_fcm_var.get()
        state = "normal" if enabled else "disabled"
        for widget in self._topic_entries:
            widget.configure(state=state)
        for widget in (self._credentials_entry, self._browse_button):
            widget.configure(state=state)
        self._enforce_payload_limit()
        self._update_payload_bytes()

    def _update_fcm_availability(self) -> None:
        sender = FcmSender(self.config.firebase_credentials_path, self.config.fcm_topic_students)
        if not sender.is_available():
            self.enable_fcm_var.set(False)
            self.fcm_check.configure(state="disabled")
            for widget in self._topic_entries:
                widget.configure(state="disabled")
            self._credentials_entry.configure(state="disabled")
            self._browse_button.configure(state="disabled")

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
            "students": (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_students,
            ),
            "staff": (
                "Staff",
                current_config.fcm_topic_staff,
                current_config.lan_port_staff,
            ),
            "families": (
                "Familias",
                current_config.fcm_topic_families,
                current_config.lan_port_families,
            ),
        }
        label, topic, port = role_map.get(
            role_key,
            (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_students,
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

    def _refresh_schedules(self, silent: bool = False) -> None:
        tree = self._schedule_tree
        if tree is None:
            return

        status_value = self.schedule_filter_var.get().strip().lower()
        query = ""
        if status_value and status_value != "todos":
            query = f"?status={status_value}"
        else:
            query = "?limit=100"
        if "limit=" not in query:
            query = f"{query}&limit=100"

        try:
            response = self._api_request("GET", f"/api/schedules{query}")
        except RuntimeError as exc:
            logging.getLogger(__name__).warning("API: %s", exc)
            if not silent:
                messagebox.showerror("API", str(exc))
            return

        if response.get("status") != "success":
            if not silent:
                messagebox.showerror("API", response.get("message", "No se pudo obtener la lista"))
            return

        items = response.get("data", {}).get("items", [])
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
        enable_lan = self.enable_lan_var.get()
        enable_fcm = self.enable_fcm_var.get()
        lan_port_students = self._resolve_port(
            self.lan_port_students_var.get(),
            self.config.lan_port_students,
            enable_lan,
            "estudiantes",
        )
        lan_port_staff = self._resolve_port(
            self.lan_port_staff_var.get(),
            self.config.lan_port_staff,
            enable_lan,
            "staff",
        )
        lan_port_families = self._resolve_port(
            self.lan_port_families_var.get(),
            self.config.lan_port_families,
            enable_lan,
            "familias",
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
                "lan_port_students": lan_port_students,
                "lan_port_staff": lan_port_staff,
                "lan_port_families": lan_port_families,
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

    def _send_alert_to_role(self, role_key: str) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        alert = self._build_alert()
        role_map = {
            "students": (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_students,
            ),
            "staff": (
                "Staff",
                current_config.fcm_topic_staff,
                current_config.lan_port_staff,
            ),
            "families": (
                "Familias",
                current_config.fcm_topic_families,
                current_config.lan_port_families,
            ),
        }
        label, topic, port = role_map.get(
            role_key,
            (
                "Estudiantes",
                current_config.fcm_topic_students,
                current_config.lan_port_students,
            ),
        )
        logging.getLogger(__name__).info("Iniciando envio de alertas para %s...", label)
        results = dispatch_alert(
            alert,
            current_config,
            send_lan=current_config.enable_lan,
            send_fcm=current_config.enable_fcm,
            topics=[topic],
            lan_ports=[port],
        )
        logging.getLogger(__name__).info("Resultado de envio (%s): %s", label, results)
        self._after_send()

    def _send_alert_all(self) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        alert = self._build_alert()
        topics = [
            current_config.fcm_topic_students,
            current_config.fcm_topic_staff,
            current_config.fcm_topic_families,
        ]
        ports = [
            current_config.lan_port_students,
            current_config.lan_port_staff,
            current_config.lan_port_families,
        ]
        logging.getLogger(__name__).info("Iniciando envio de alertas para todos los roles...")
        results = dispatch_alert(
            alert,
            current_config,
            send_lan=current_config.enable_lan,
            send_fcm=current_config.enable_fcm,
            topics=topics,
            lan_ports=ports,
        )
        logging.getLogger(__name__).info("Resultado de envio (todos): %s", results)
        self._after_send()

    def _send_alert(self) -> None:
        self._send_alert_to_role("students")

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

        ttk.Label(frame, text="Canales y configuracion", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="Controla LAN, FCM y credenciales.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 12)
        )

        self.lan_check = ttk.Checkbutton(
            frame, text="Enviar por LAN", variable=self.enable_lan_var, command=self._toggle_lan
        )
        self.lan_check.grid(row=2, column=0, columnspan=3, sticky="w")

        ttk.Label(frame, text="Broadcast").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self._broadcast_entry = ttk.Entry(frame, textvariable=self.broadcast_var)
        self._broadcast_entry.grid(row=4, column=0, columnspan=3, sticky="ew")
        ttk.Label(frame, textvariable=self.broadcast_detected_var, style="Muted.TLabel").grid(
            row=5, column=0, columnspan=3, sticky="w", pady=(4, 0)
        )

        ttk.Label(frame, text="API URL (programados)").grid(row=6, column=0, sticky="w", pady=(8, 0))
        self._api_url_entry = ttk.Entry(frame, textvariable=self.api_base_url_var)
        self._api_url_entry.grid(row=7, column=0, columnspan=3, sticky="ew")

        self.fcm_check = ttk.Checkbutton(
            frame, text="Enviar por FCM", variable=self.enable_fcm_var, command=self._toggle_fcm
        )
        self.fcm_check.grid(row=8, column=0, columnspan=3, sticky="w", pady=(12, 0))

        ttk.Label(frame, text="Credenciales (JSON)").grid(row=9, column=0, sticky="w", pady=(8, 0))
        self._credentials_entry = ttk.Entry(frame, textvariable=self.credentials_var)
        self._credentials_entry.grid(row=10, column=0, columnspan=2, sticky="ew")
        self._browse_button = ttk.Button(frame, text="Buscar", style="Ghost.TButton", command=self._browse_credentials)
        self._browse_button.grid(row=10, column=2, sticky="ew", padx=(8, 0))
        ttk.Button(frame, text="Guardar configuracion", style="Ghost.TButton", command=self._save_config).grid(
            row=11, column=0, columnspan=3, sticky="ew", pady=(18, 6)
        )
        ttk.Button(frame, text="Cargar configuracion", style="Ghost.TButton", command=self._load_config).grid(
            row=12, column=0, columnspan=3, sticky="ew"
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
