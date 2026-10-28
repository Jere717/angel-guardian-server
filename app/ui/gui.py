from __future__ import annotations

import json
import logging
import queue
import shutil
import socket
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.config import AppConfig, load_config, save_config
from app.dispatcher import dispatch_alert
from app.logging_utils import configure_logging
from app.models import AlertPayload, generate_event_id
from app.services.fcm import FcmSender
from app.ui.theme import apply_theme
from app.utils import resolve_broadcast_address_with_source, get_ip_local

TITLE_LIMIT = 38
MESSAGE_BODY_LIMIT = 500
SCHEDULE_MAX_ITEMS = 30
SCHEDULE_AUTO_REFRESH_SECONDS = 20
READINGS_REFRESH_ACTIVE_SECONDS = 20
READINGS_REFRESH_IDLE_SECONDS = 300
OPERATIONAL_DAILY_LIMIT = 9
OPERATIONAL_LIMIT_MESSAGE = "Límite diario de avisos operativos alcanzado"
OPERATIONAL_LIMIT_PREFIX = "Límite alcanzado para"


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
        self._apply_initial_config()
        self._configure_logging()

    def _apply_initial_config(self) -> None:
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
        self.alert_category_var.set("OPERATIONAL")
        self.sender_name_var.set("Servidor Central")
        self.sender_role_var.set("Administración")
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
        self._sync_category_buttons()
        self._refresh_quick_messages_combo()
        self._set_schedule_in(5)
        for delay_ms in (250, 1500, 4000):
            self.root.after(delay_ms, self._refresh_operational_credits)
        self.root.after(200, lambda: self._refresh_schedules(silent=True))
        self._start_schedule_auto_refresh()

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
        self.alert_category_var = tk.StringVar(value="OPERATIONAL")
        self.sender_name_var = tk.StringVar(value="Servidor Central")
        self.sender_role_var = tk.StringVar(value="Administración")
        self.enable_lan_var = tk.BooleanVar(value=True)
        self.enable_fcm_var = tk.BooleanVar(value=True)
        self.target_personal_var = tk.BooleanVar(value=True)
        self.target_estudiantes_var = tk.BooleanVar(value=True)
        self.target_familiar_var = tk.BooleanVar(value=True)
        self.show_test_messages_var = tk.BooleanVar(value=False)
        self.low_resource_var = tk.BooleanVar(value=bool(getattr(self.config, "low_resource_mode", False)))
        self.use_default_title_var = tk.BooleanVar(value=True)
        self.cloud_schedule_var = tk.BooleanVar(value=True)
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
        self._category_buttons = {}
        self._operational_credits_label = None
        self._operational_credits_remaining: int | None = None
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
        self._role_card_status_labels: list[tuple[ttk.Label, ttk.Label]] = []
        self._fcm_available = True
        self._user_totals_cache: dict[str, int] | None = None
        self._user_totals_cache_at: float | None = None

    def _build_styles(self) -> None:
        self.root.title("Angel Guardian - Servidor de Alertas")
        try:
            self.root.minsize(420, 580)
        except Exception:
            pass
        style = ttk.Style()
        self.colors, self.fonts = apply_theme(style, self.root)
        self.root.configure(background=self.colors["bg"])

    def _build_layout(self) -> None:
        main_container = ttk.Frame(self.root, style="Main.TFrame")
        main_container.pack(fill="both", expand=True)

        header = tk.Canvas(main_container, height=70, highlightthickness=0, bg=self.colors["bg"])
        header.pack(fill="x")
        header.bind("<Configure>", self._draw_header)
        self.header = header

        # Contenedor para Sidebar + Contenido v8.2
        body_container = ttk.Frame(main_container, style="Main.TFrame")
        body_container.pack(fill="both", expand=True)

        self._views = {}
        self._view_canvases = {} # v8.2.1 Fix: Inicialización faltante
        self._nav_buttons = {}
        self._current_view = None

        # BARRA LATERAL (v8.2)
        nav = ttk.Frame(body_container, width=200, padding=(10, 20), style="Nav.TFrame")
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._build_navbar(nav)

        # ÁREA DE CONTENIDO
        view_stack = ttk.Frame(body_container, style="Main.TFrame")
        view_stack.pack(side="left", fill="both", expand=True)
        view_stack.rowconfigure(0, weight=1)
        view_stack.columnconfigure(0, weight=1)
        self._view_stack = view_stack

        # --- INICIALIZACIÓN DE VISTAS ---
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

        audit_view = self._create_view("audit", scrollable=True, padding=18)
        self._build_audit_view(audit_view)

        maps_view = self._create_view("maps", scrollable=False, padding=18)
        self._build_maps_view(maps_view)

        self._show_view("home")
        self._bind_mousewheel()

        # Barra de estado inferior
        status = ttk.Frame(main_container, padding=(18, 8), style="Main.TFrame")
        status.pack(fill="x")
        ttk.Label(status, text="SERVIDOR ÁNGEL: OPERATIVO", style="Status.TLabel").pack(side="left")
        ttk.Label(status, text=f"v{self.config.version or '8.2'}", style="Status.TLabel").pack(side="right")

    def _build_navbar(self, frame: ttk.Frame) -> None:
        nav_items = [
            ("home", "Inicio"),
            ("send", "Alertas"),
            ("schedule", "Programados"),
            ("readings", "Lecturas"),
            ("audit", "Peritaje"),
            ("maps", "Mapas"),
            ("config", "Configuración"),
            ("activity", "Actividad"),
        ]
        for idx, (key, label) in enumerate(nav_items):
            btn = ttk.Button(
                frame,
                text=label,
                style="Nav.TButton",
                command=lambda k=key: self._show_view(k),
            )
            btn.pack(side="top", fill="x", pady=2)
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
        elif key == "send":
            self.root.after(50, self._refresh_operational_credits)
            self._stop_readings_auto_refresh()
        else:
            self._stop_readings_auto_refresh()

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
        inst_title = getattr(self.config, "institution_name", "Escuela de Agrotécnica N° 717")
        inst_subtitle = getattr(self.config, "institution_subtitle", "Sistema Táctico de Respuesta Táctica")
        ttk.Label(frame, text=inst_title, style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text=inst_subtitle,
            style="PageMuted.TLabel",
        ).pack(anchor="w", pady=(0, 12))

        cards = ttk.Frame(frame, style="Main.TFrame")
        cards.pack(fill="x")
        for col in range(3):
            cards.columnconfigure(col, weight=1, uniform="home")

        card_defs = [
            ("Enviar alertas", "Crea y envia alertas LAN/FCM.", "send"),
            ("Programados", "Revisa y gestiona envios programados.", "schedule"),
            ("Lecturas", "Monitorea lecturas de alertas del dia.", "readings"),
            ("Mapas y Geofencing", "Edita el predio y mira el mapa en vivo.", "maps"),
            ("Configuracion", "Ajusta LAN, FCM y API interna.", "config"),
            ("Actividad", "Consulta el log reciente.", "activity"),
        ]
        for idx, (title, subtitle, key) in enumerate(card_defs):
            row = idx // 3
            col = idx % 3
            self._build_home_card(cards, row, col, title, subtitle, key)

        # --- BOTONERA DE PÁNICO TÁCTICO (1-CLIC) EN INICIO ---
        panic_card = ttk.Frame(frame, padding=16, style="Panel.TFrame")
        panic_card.pack(fill="x", pady=(16, 0))

        ttk.Label(panic_card, text="⚡ Botonera de Pánico Táctico (Disparo Rápido de 1-Clic)", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            panic_card,
            text="Acceso directo instantáneo para emitir avisos o emergencias a toda la institución sin cambiar de pantalla.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 10))

        panic_box = ttk.Frame(panic_card)
        panic_box.pack(fill="x")
        panic_box.columnconfigure(0, weight=1, uniform="panic")
        panic_box.columnconfigure(1, weight=1, uniform="panic")
        panic_box.columnconfigure(2, weight=1, uniform="panic")

        ttk.Button(
            panic_box,
            text="🔴 DISPARAR EMERGENCIA GLOBAL",
            style="EmergencyActive.TButton",
            command=lambda: self._trigger_quick_panic_alert("EMERGENCY")
        ).grid(row=0, column=0, sticky="ew", padx=(0, 6), ipady=8)

        ttk.Button(
            panic_box,
            text="🟣 INICIAR SIMULACRO INSTITUCIONAL",
            style="SimulacroActive.TButton",
            command=lambda: self._trigger_quick_panic_alert("SIMULACRO")
        ).grid(row=0, column=1, sticky="ew", padx=3, ipady=8)

        ttk.Button(
            panic_box,
            text="🟠 EMITIR AVISO URGENTE",
            style="OperationalActive.TButton",
            command=lambda: self._trigger_quick_panic_alert("OPERATIONAL")
        ).grid(row=0, column=2, sticky="ew", padx=(6, 0), ipady=8)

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
        main.columnconfigure(0, weight=1, uniform="send_cols")
        main.columnconfigure(1, weight=1, uniform="send_cols")

        details = ttk.Frame(main, padding=18, style="Panel.TFrame")
        details.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self._build_left(details)

        targets = ttk.Frame(main, padding=18, style="Panel.TFrame")
        targets.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        self._build_targets(targets)

    def _build_schedule_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="both", expand=True)
        self._build_schedule_list(card)

    def _build_readings_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="both", expand=True)
        self._build_readings_dashboard(card)

    def _build_audit_view(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Centro de Peritaje y Auditoría Táctica", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text="Línea de tiempo forense, rastreo de inconsistencias y auditoría de docentes.",
            style="PageMuted.TLabel",
        ).pack(anchor="w", pady=(0, 10))

        # --- BARRA DE FILTROS SUPERIOR ---
        toolbar = ttk.Frame(frame, padding=12, style="Panel.TFrame")
        toolbar.pack(fill="x", pady=(0, 10))

        ttk.Label(toolbar, text="Fecha (AAAA-MM-DD):", style="Muted.TLabel").pack(side="left")
        self.audit_date_var = tk.StringVar(value=datetime.now().strftime("%Y-%m-%d"))
        date_entry = ttk.Entry(toolbar, textvariable=self.audit_date_var, width=12)
        date_entry.pack(side="left", padx=(6, 6))

        ttk.Button(toolbar, text="◀ Día Ant.", style="Ghost.TButton", command=lambda: self._step_audit_date(-1)).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="Hoy", style="Ghost.TButton", command=lambda: [self.audit_date_var.set(datetime.now().strftime("%Y-%m-%d")), self._refresh_forensic_data()]).pack(side="left", padx=(0, 4))
        ttk.Button(toolbar, text="Día Sig. ▶", style="Ghost.TButton", command=lambda: self._step_audit_date(1)).pack(side="left", padx=(0, 12))

        ttk.Label(toolbar, text="Filtrar Rol:", style="Muted.TLabel").pack(side="left")
        self.audit_role_filter_var = tk.StringVar(value="todos")
        role_combo = ttk.Combobox(toolbar, textvariable=self.audit_role_filter_var, values=["todos", "personal", "estudiante", "familiar"], state="readonly", width=12)
        role_combo.pack(side="left", padx=(6, 12))
        role_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_forensic_data())

        ttk.Button(toolbar, text="📄 Reporte HTML", style="Ghost.TButton", command=self._export_forensic_html_report).pack(side="left", padx=(8, 0))
        ttk.Button(toolbar, text="📊 Exportar CSV", style="Ghost.TButton", command=self._export_forensic_csv_report).pack(side="left", padx=(4, 0))

        # --- MAIN GRID (2 COLUMNAS) ---
        grid = ttk.Frame(frame, style="Main.TFrame")
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=3, uniform="audit_cols")
        grid.columnconfigure(1, weight=2, uniform="audit_cols")

        # COLUMNA IZQUIERDA: TIMELINE CRONOLÓGICO
        left_card = ttk.Frame(grid, padding=14, style="Panel.TFrame")
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ttk.Label(left_card, text="Línea de Tiempo Táctica (Timeline Forense)", style="Section.TLabel").pack(anchor="w", pady=(0, 6))

        columns = ("timestamp", "type", "actor", "status", "students", "sector")
        self.audit_tree = ttk.Treeview(left_card, columns=columns, show="headings", selectmode="browse", height=14)

        self.audit_tree.heading("timestamp", text="Hora Exacta")
        self.audit_tree.heading("type", text="Evento")
        self.audit_tree.heading("actor", text="Usuario / Emisor")
        self.audit_tree.heading("status", text="Estado")
        self.audit_tree.heading("students", text="Alumnos")
        self.audit_tree.heading("sector", text="Sector / Aula")

        self.audit_tree.column("timestamp", width=110, anchor="center")
        self.audit_tree.column("type", width=100, anchor="center")
        self.audit_tree.column("actor", width=140, anchor="w")
        self.audit_tree.column("status", width=110, anchor="center")
        self.audit_tree.column("students", width=70, anchor="center")
        self.audit_tree.column("sector", width=110, anchor="w")

        self.audit_tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(left_card, orient="vertical", command=self.audit_tree.yview)
        self.audit_tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

        self.audit_tree.bind("<<TreeviewSelect>>", self._on_audit_event_select)

        # COLUMNA DERECHA: FICHA PERICIAL POR DOCENTE
        right_card = ttk.Frame(grid, padding=14, style="Panel.TFrame")
        right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ttk.Label(right_card, text="Ficha Pericial del Docente", style="Section.TLabel").pack(anchor="w", pady=(0, 8))

        self.lbl_audit_teacher_name = ttk.Label(right_card, text="Docente: -", font=self.fonts["title"])
        self.lbl_audit_teacher_name.pack(anchor="w", pady=(2, 0))

        self.lbl_audit_totals = ttk.Label(right_card, text="Conteo de Alumnos: -", style="Muted.TLabel")
        self.lbl_audit_totals.pack(anchor="w", pady=(2, 8))

        ttk.Label(right_card, text="Cadena de Cambios del Docente:", style="Muted.TLabel").pack(anchor="w", pady=(4, 2))

        self.txt_teacher_audit_chain = scrolledtext.ScrolledText(right_card, height=12, wrap="word", font=self.fonts["small"])
        self.txt_teacher_audit_chain.pack(fill="both", expand=True, pady=(2, 0))

        self._forensic_cache = {}

    def _refresh_forensic_data(self) -> None:
        date_val = getattr(self, "audit_date_var", tk.StringVar()).get().strip()
        try:
            res = self._api_request("GET", f"/api/v1/forensics?date={date_val}")
        except RuntimeError as exc:
            messagebox.showerror("Error Peritaje", str(exc))
            return

        if res.get("status") != "success":
            messagebox.showerror("Error", res.get("message", "Error obteniendo datos forenses"))
            return

        data = res.get("data", {})
        self._forensic_cache = data
        events = data.get("events", [])
        role_filter = self.audit_role_filter_var.get().strip().lower()

        for item in self.audit_tree.get_children():
            self.audit_tree.delete(item)

        for ev in events:
            if role_filter != "todos":
                ev_role = (ev.get("role") or "").lower()
                if ev.get("type") == "TACTICAL_REPORT" and ev_role != role_filter:
                    continue

            ts_display = self._format_timestamp_local(ev.get("timestamp"), only_time=True)
            ev_type = "DISPARO" if ev.get("type") == "ALERT_TRIGGER" else "REPORTE"
            actor = ev.get("user_name") or ev.get("actor") or "Mando Central"
            status = ev.get("status_text") or ("ALERTA" if ev.get("type") == "ALERT_TRIGGER" else "-")
            students = str(ev.get("students", "-")) if ev.get("type") == "TACTICAL_REPORT" else "-"
            sector = ev.get("sector") or "-"

            row_vals = (ts_display, ev_type, actor, status, students, sector)
            self.audit_tree.insert("", "end", values=row_vals)

        t_initial = data.get("total_students_initial", 0)
        t_final = data.get("total_students_final", 0)
        diff_str = f"({t_final - t_initial:+d})" if t_initial != t_final else "(Sin diferencias)"
        self.lbl_audit_totals.configure(text=f"Alumnos Total: Inicial = {t_initial}  ➔  Final = {t_final}  {diff_str}")

    def _trigger_quick_panic_alert(self, category: str) -> None:
        messages = self.config.quick_messages.get(category, [])
        if messages:
            default_title = messages[0].get("title", "")
            default_msg = messages[0].get("body", "")
        else:
            fallbacks = {
                "EMERGENCY": ("ALERTA DE EMERGENCIA ESCOLAR", "Se ha declarado una emergencia crítica en el establecimiento. Siga el protocolo de evacuación inmediatamente."),
                "SIMULACRO": ("INICIO DE SIMULACRO", "Atención: Comienza el simulacro de evacuación institucional. Actúe como si fuera una emergencia real."),
                "OPERATIONAL": ("AVISO OPERATIVO URGENTE", "Atención: Comunicado importante del establecimiento. Por favor revise la aplicación."),
            }
            default_title, default_msg = fallbacks.get(category, ("ALERTA GENERAL", "Alerta general"))

        category_headers = {
            "EMERGENCY": "🔴 EMERGENCIA ESCOLAR CRÍTICA",
            "SIMULACRO": "🟣 SIMULACRO INSTITUCIONAL",
            "OPERATIONAL": "🟠 AVISO URGENTE",
        }
        header = category_headers.get(category, "ALERTA")

        send_lan = self.enable_lan_var.get()
        send_fcm = self.enable_fcm_var.get()

        if category == "EMERGENCY":
            send_lan = True
            send_fcm = True
        elif not send_lan and not send_fcm:
            messagebox.showwarning(
                "Canales Desactivados",
                "⚠️ Tanto la red LAN como la Nube FCM están desactivadas en la configuración.\n\nActive al menos una vía de emisión en la pestaña 'Enviar' o 'Configuración'."
            )
            return

        channels_str = "LAN (Red Escolar) + NUBE (FCM)" if (send_lan and send_fcm) else ("Red Escolar (LAN)" if send_lan else "Nube (FCM)")

        confirm = messagebox.askyesno(
            f"Confirmar {header}",
            f"⚠️ ¿Está seguro de emitir inmediatamente esta señal de {category} a TODA la institución?\n\n"
            f"📌 Título: {default_title}\n"
            f"💬 Mensaje: {default_msg}\n"
            f"📡 Vías de Emisión: {channels_str}\n\n"
            f"¿Desea enviar la señal ahora?"
        )
        if not confirm:
            return

        self.alert_category_var.set(category)
        self.title_var.set(default_title)
        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", default_msg)
        self.use_default_title_var.set(False)

        if category == "EMERGENCY":
            self.enable_lan_var.set(True)
            self.enable_fcm_var.set(True)

        self._send_alert_to_role("todos")
        messagebox.showinfo("Señal Emitida", f"✅ Señal de {header} emitida correctamente por {channels_str}.")

    def _export_forensic_csv_report(self) -> None:
        import csv
        date_val = getattr(self, "audit_date_var", tk.StringVar()).get().strip() or datetime.now().strftime("%Y-%m-%d")
        events = getattr(self, "_forensic_cache", {}).get("events", [])
        if not events:
            messagebox.showwarning("Sin Datos", "No hay eventos cargados para exportar en la fecha seleccionada.")
            return

        default_file = f"peritaje_forense_{date_val}.csv"
        dest_path = filedialog.asksaveasfilename(
            title="Exportar Peritaje Forense a CSV",
            initialfile=default_file,
            defaultextension=".csv",
            filetypes=[("Archivo CSV", "*.csv"), ("Todos los archivos", "*.*")]
        )
        if not dest_path:
            return

        try:
            with open(dest_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(["Fecha y Hora", "Tipo Evento", "Usuario / Emisor", "Rol", "Estado", "Alumnos", "Sector / Ubicación", "Detalles / Título"])
                for ev in events:
                    writer.writerow([
                        ev.get("timestamp", ""),
                        ev.get("type", ""),
                        ev.get("user_name", "") or ev.get("actor", ""),
                        ev.get("role", ""),
                        ev.get("status_text", ""),
                        ev.get("students", "-"),
                        ev.get("sector", "-"),
                        ev.get("details", "") or ev.get("title", "")
                    ])
            messagebox.showinfo("Exportación Exitosa", f"Informe CSV de Peritaje exportado correctamente en:\n{dest_path}")
        except Exception as e:
            messagebox.showerror("Error de Exportación", f"No se pudo guardar el archivo CSV: {e}")

    def _export_forensic_html_report(self) -> None:
        import webbrowser
        date_val = getattr(self, "audit_date_var", tk.StringVar()).get().strip() or datetime.now().strftime("%Y-%m-%d")
        events = getattr(self, "_forensic_cache", {}).get("events", [])

        default_file = f"peritaje_forense_{date_val}.html"
        dest_path = filedialog.asksaveasfilename(
            title="Exportar Reporte Imprimible (HTML)",
            initialfile=default_file,
            defaultextension=".html",
            filetypes=[("Documento HTML", "*.html"), ("Todos los archivos", "*.*")]
        )
        if not dest_path:
            return

        rows_html = ""
        for ev in events:
            rows_html += f"""
            <tr>
                <td>{ev.get('timestamp', '')}</td>
                <td><b>{ev.get('type', '')}</b></td>
                <td>{ev.get('user_name', '') or ev.get('actor', '')} ({ev.get('role', '')})</td>
                <td>{ev.get('status_text', '')}</td>
                <td>{ev.get('students', '-')}</td>
                <td>{ev.get('sector', '-')}</td>
            </tr>
            """

        inst_title = getattr(self.config, "institution_name", "Escuela de Agrotécnica N° 717")
        inst_subtitle = getattr(self.config, "institution_subtitle", "Sistema Táctico de Respuesta Táctica")

        html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Informe Oficial de Peritaje Táctico - {date_val}</title>
    <style>
        body {{ font-family: Arial, sans-serif; margin: 30px; color: #1f2937; }}
        .header {{ text-align: center; border-bottom: 2px solid #16a34a; padding-bottom: 15px; margin-bottom: 20px; }}
        .header h1 {{ margin: 0; color: #16a34a; font-size: 24px; }}
        .header p {{ margin: 5px 0 0 0; color: #4b5563; font-size: 14px; }}
        .meta {{ background: #f3f4f6; padding: 12px; border-radius: 6px; margin-bottom: 20px; font-size: 13px; }}
        table {{ width: 100%; border-collapse: collapse; margin-top: 15px; font-size: 12px; }}
        th, td {{ border: 1px solid #d1d5db; padding: 8px 12px; text-align: left; }}
        th {{ background-color: #16a34a; color: white; }}
        tr:nth-child(even) {{ background-color: #f9fafb; }}
        .signatures {{ margin-top: 80px; display: flex; justify-content: space-between; }}
        .sig-box {{ width: 40%; text-align: center; border-top: 1px solid #000; padding-top: 5px; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="header">
        <h1>{inst_title.upper()} - PERITAJE Y AUDITORÍA TÁCTICA</h1>
        <p>{inst_subtitle}</p>
    </div>
    <div class="meta">
        <strong>Fecha de Consulta:</strong> {date_val} &nbsp;|&nbsp;
        <strong>Generado el:</strong> {datetime.now().strftime("%Y-%m-%d %H:%M:%S")} &nbsp;|&nbsp;
        <strong>Total de Registros:</strong> {len(events)}
    </div>
    <h3>1. Línea de Tiempo Cronológica de Eventos (Timeline Forense)</h3>
    <table>
        <thead>
            <tr>
                <th>Hora (ISO)</th>
                <th>Tipo Evento</th>
                <th>Usuario / Emisor</th>
                <th>Estado</th>
                <th>Alumnos</th>
                <th>Sector</th>
            </tr>
        </thead>
        <tbody>
            {rows_html if rows_html else '<tr><td colspan="6" style="text-align:center;">Sin registros en esta fecha</td></tr>'}
        </tbody>
    </table>
    <br><br>
    <div class="signatures">
        <div class="sig-box">Firma del Director / Mando Táctico</div>
        <div class="sig-box">Sello Institucional de Auditoría</div>
    </div>
</body>
</html>
"""
        try:
            with open(dest_path, "w", encoding="utf-8") as f:
                f.write(html_content)
            messagebox.showinfo("Reporte Generado", f"Informe HTML generado con éxito:\n{dest_path}")
            webbrowser.open(f"file://{dest_path}")
        except Exception as e:
            messagebox.showerror("Error al Generar", f"No se pudo crear el informe HTML: {e}")

    def _on_audit_event_select(self, _event=None) -> None:
        sel = self.audit_tree.selection()
        if not sel:
            return
        vals = self.audit_tree.item(sel[0], "values")
        if not vals:
            return
        actor_name = vals[2]
        teacher_audits = self._forensic_cache.get("teacher_audits", {})

        target_key = None
        for name in teacher_audits.keys():
            if name.lower() in actor_name.lower() or actor_name.lower() in name.lower():
                target_key = name
                break

        self.txt_teacher_audit_chain.configure(state="normal")
        self.txt_teacher_audit_chain.delete("1.0", "end")

        if not target_key:
            self.lbl_audit_teacher_name.configure(text=f"Evento: {actor_name}")
            self.txt_teacher_audit_chain.insert("1.0", f"Disparo/Evento General: {vals[1]} - {vals[3]}")
        else:
            self.lbl_audit_teacher_name.configure(text=f"Docente: {target_key}")
            reports = teacher_audits[target_key]
            out = []
            prev_students = None
            for idx, r in enumerate(reports, 1):
                ts = self._format_timestamp_local(r.get("timestamp"), only_time=True)
                st = r.get("status_text", "-")
                sec = r.get("sector", "No especificado")
                stud = r.get("students", 0)
                bat = r.get("battery", 0)
                rank = r.get("rank") or "Personal"

                mod_warn = ""
                if prev_students is not None and prev_students != stud:
                    diff = stud - prev_students
                    mod_warn = f"\n   ⚠️ ALERTA DE INCONSISTENCIA: Variación de alumnos ({diff:+d})"

                prev_students = stud
                out.append(
                    f"==================================================\n"
                    f"📌 REPORTE #{idx} ({ts} hs) - {st}\n"
                    f"--------------------------------------------------\n"
                    f"• Cargo / Rol: {rank}\n"
                    f"• Aula / Sector: {sec}\n"
                    f"• Alumnos a Cargo: {stud} alumnos{mod_warn}\n"
                    f"• Batería del Teléfono: {bat}%\n"
                )

            self.txt_teacher_audit_chain.insert("1.0", "\n".join(out))

        self.txt_teacher_audit_chain.configure(state="disabled")

    def _step_audit_date(self, delta_days: int) -> None:
        try:
            curr = datetime.strptime(self.audit_date_var.get().strip(), "%Y-%m-%d")
        except ValueError:
            curr = datetime.now()
        new_dt = curr + timedelta(days=delta_days)
        self.audit_date_var.set(new_dt.strftime("%Y-%m-%d"))
        self._refresh_forensic_data()

    def _build_maps_view(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Escudo Geográfico y Monitoreo", style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(
            frame,
            text="Herramientas web para la gestión de zonas y visualización táctica.",
            style="PageMuted.TLabel",
        ).pack(anchor="w", pady=(0, 20))

        content = ttk.Frame(frame, style="Main.TFrame")
        content.pack(fill="x")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)

        # Card 1: Editor
        editor_card = ttk.Frame(content, padding=20, style="Panel.TFrame")
        editor_card.grid(row=0, column=0, padx=(0, 10), sticky="nsew")
        ttk.Label(editor_card, text="Editor de Zonas", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            editor_card,
            text="Dibuja el perímetro de la escuela y define áreas internas (Patio, Comedor, etc.).",
            style="Muted.TLabel",
            wraplength=350,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))
        ttk.Button(
            editor_card,
            text="Abrir Editor de Mapa",
            style="Accent.TButton",
            command=self._open_map_editor,
        ).pack(fill="x")

        # Card 2: Live Map
        live_card = ttk.Frame(content, padding=20, style="Panel.TFrame")
        live_card.grid(row=0, column=1, padx=(10, 0), sticky="nsew")
        ttk.Label(live_card, text="Monitor Táctico", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            live_card,
            text="Visualiza a los usuarios en tiempo real sobre el mapa durante una emergencia.",
            style="Muted.TLabel",
            wraplength=350,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))
        ttk.Button(
            live_card,
            text="Ver Mapa en Vivo",
            style="Accent.TButton",
            command=self._open_live_map,
        ).pack(fill="x")

        ttk.Label(
            frame,
            text="Nota: Se requiere conexión a la red local del servidor para acceder a estas herramientas.",
            style="SubtleMuted.TLabel",
        ).pack(anchor="w", pady=(20, 0))

    def _open_map_editor(self) -> None:
        import webbrowser
        ip = get_ip_local() or "127.0.0.1"
        webbrowser.open(f"http://{ip}:8000/static/map_editor.html")

    def _open_live_map(self) -> None:
        import webbrowser
        ip = get_ip_local() or "127.0.0.1"
        webbrowser.open(f"http://{ip}:8000/static/live_map.html")

    def _build_config_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="x")
        self._build_right(card)

    def _build_activity_view(self, frame: ttk.Frame) -> None:
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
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

    def _is_descendant(self, widget: tk.Widget | str | None, ancestor: tk.Widget) -> bool:
        current = widget
        while current is not None:
            if isinstance(current, str):
                try:
                    current = self.root.nametowidget(current)
                except Exception:
                    return False
            if current == ancestor:
                return True
            current = getattr(current, "master", None)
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
        ttk.Label(frame, text="1. Redacción de Alerta", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Selecciona la categoría, carga o redacta el título y mensaje.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # --- SECCIÓN CATEGORÍA (AL INICIO / ARRIBA DE TODO) ---
        cat_card = ttk.Frame(frame, padding=10, style="Card.TFrame")
        cat_card.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        cat_card.columnconfigure(0, weight=1)

        cat_header = ttk.Frame(cat_card, style="Card.TFrame")
        cat_header.pack(fill="x")
        ttk.Label(cat_header, text="Categoría de Alerta", style="Muted.TLabel").pack(side="left")
        ttk.Button(
            cat_header,
            text="i",
            width=3,
            style="Ghost.TButton",
            command=self._show_category_info,
        ).pack(side="right")

        category_buttons = ttk.Frame(cat_card, style="Card.TFrame")
        category_buttons.pack(fill="x", pady=(6, 4))
        category_buttons.columnconfigure(0, weight=1)
        category_buttons.columnconfigure(1, weight=1)
        category_buttons.columnconfigure(2, weight=1)

        self._category_buttons = {
            "OPERATIONAL": ttk.Button(
                category_buttons,
                text="Aviso operativo 🟠",
                command=lambda: self._set_alert_category("OPERATIONAL"),
            ),
            "EMERGENCY": ttk.Button(
                category_buttons,
                text="Emergencia 🔴",
                command=lambda: self._set_alert_category("EMERGENCY"),
            ),
            "SIMULACRO": ttk.Button(
                category_buttons,
                text="Simulacro 🟣",
                command=lambda: self._set_alert_category("SIMULACRO"),
            ),
        }
        self._category_buttons["OPERATIONAL"].grid(row=0, column=0, sticky="ew", padx=(0, 2))
        self._category_buttons["EMERGENCY"].grid(row=0, column=1, sticky="ew", padx=(2, 2))
        self._category_buttons["SIMULACRO"].grid(row=0, column=2, sticky="ew", padx=(2, 0))

        self._operational_credits_label = ttk.Label(
            cat_card,
            text="Avisos operativos restantes hoy: -/9",
            style="Muted.TLabel",
        )
        self._operational_credits_label.pack(anchor="w", pady=(4, 0))

        # --- MENSAJES RÁPIDOS PREDEFINIDOS (JUSTO DEBAJO DE LA CATEGORÍA) ---
        qm_frame = ttk.Frame(frame, padding=10, style="Card.TFrame")
        qm_frame.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        qm_frame.columnconfigure(0, weight=1)

        qm_hdr = ttk.Frame(qm_frame)
        qm_hdr.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        ttk.Label(qm_hdr, text="Mensajes Rápidos Predefinidos", style="Muted.TLabel").pack(side="left")
        ttk.Checkbutton(
            qm_hdr,
            text="🧪 Modo Pruebas (Sandbox)",
            variable=self.show_test_messages_var,
            command=self._refresh_quick_messages_combo,
        ).pack(side="right")

        self.quick_message_var = tk.StringVar()
        self.quick_message_combo = ttk.Combobox(
            qm_frame,
            textvariable=self.quick_message_var,
            state="readonly",
            width=32,
        )
        self.quick_message_combo.grid(row=1, column=0, sticky="ew", padx=(0, 6))
        self.quick_message_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_quick_message())

        ttk.Button(qm_frame, text="⭐ Predeterminado", style="Ghost.TButton", command=self._set_quick_message_as_default).grid(
            row=1, column=1, padx=2
        )
        ttk.Button(qm_frame, text="⚙️ Gestionar Plantillas", style="Ghost.TButton", command=self._open_quick_messages_manager).grid(
            row=1, column=2, padx=(2, 0)
        )

        # --- TÍTULO DE LA ALERTA ---
        title_header = ttk.Frame(frame, style="Toolbar.TFrame")
        title_header.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        ttk.Label(title_header, text="Título de la Alerta").pack(side="left")
        self.title_count_label = ttk.Label(title_header, text=f"{0}/{TITLE_LIMIT}", style="Muted.TLabel")
        self.title_count_label.pack(side="right")

        self.title_entry = ttk.Entry(frame, textvariable=self.title_var)
        self.title_entry.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(4, 0))

        self.use_default_title_check = ttk.Checkbutton(
            frame,
            text="Usar título por defecto según categoría",
            variable=self.use_default_title_var,
            command=self._toggle_title,
        )
        self.use_default_title_check.grid(row=6, column=0, columnspan=3, sticky="w", pady=(4, 10))

        # --- CUERPO DEL MENSAJE ---
        message_header = ttk.Frame(frame, style="Toolbar.TFrame")
        message_header.grid(row=7, column=0, columnspan=3, sticky="ew")
        ttk.Label(message_header, text="Mensaje").pack(side="left")
        ttk.Button(
            message_header,
            text="Limpiar",
            style="Ghost.TButton",
            command=self._clear_message,
        ).pack(side="right")

        self.message_text = scrolledtext.ScrolledText(
            frame,
            height=7,
            wrap="word",
            font=self.fonts["body"],
            background=self.colors["input_bg"],
            foreground=self.colors["text"],
            insertbackground=self.colors["accent_dark"],
            relief="solid",
            borderwidth=1,
        )
        self.message_text.grid(row=8, column=0, columnspan=3, sticky="nsew", pady=(4, 6))
        self.message_text.bind("<<Modified>>", self._on_message_change)

        self._payload_bytes_label = ttk.Label(
            frame,
            text=f"Cuerpo del mensaje: 0/{MESSAGE_BODY_LIMIT} caracteres",
            style="Muted.TLabel",
        )
        self._payload_bytes_label.grid(row=9, column=0, columnspan=3, sticky="w")
        self._limit_hint_label = ttk.Label(frame, text="", style="Muted.TLabel")
        self._limit_hint_label.grid(row=10, column=0, columnspan=3, sticky="w")

        # --- OPCIONES AVANZADAS (COLLAPSIBLE / OCULTO POR DEFECTO) ---
        adv_card = ttk.Frame(frame, style="Card.TFrame", padding=6)
        adv_card.grid(row=11, column=0, columnspan=3, sticky="ew", pady=(10, 0))

        self._adv_open_var = tk.BooleanVar(value=False)

        adv_header = ttk.Frame(adv_card)
        adv_header.pack(fill="x")

        adv_body = ttk.Frame(adv_card)

        def _toggle_adv():
            if self._adv_open_var.get():
                adv_body.pack(fill="x", pady=(6, 0))
            else:
                adv_body.pack_forget()

        adv_chk = ttk.Checkbutton(
            adv_header,
            text="⚙️ Parámetros Avanzados (Event ID)",
            variable=self._adv_open_var,
            command=_toggle_adv,
        )
        adv_chk.pack(side="left")

        ttk.Label(adv_body, text="Event ID:").pack(side="left")
        event_entry = ttk.Entry(adv_body, textvariable=self.event_id_var, width=28)
        event_entry.pack(side="left", padx=(6, 6))
        ttk.Button(adv_body, text="Generar", style="Ghost.TButton", command=self._generate_event_id).pack(side="left")

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(8, weight=1)

        self.title_var.trace_add("write", self._on_title_change)
        self.event_id_var.trace_add("write", self._on_event_id_change)
        self.broadcast_var.trace_add("write", self._update_detected_broadcast)

    def _build_targets(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="2. Canales y Destinatarios", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Configura las vías de transmisión y selecciona los roles destinatarios.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        self._topic_entries = []
        self._lan_port_entries = []

        channel_controls = ttk.Frame(frame, padding=10, style="Card.TFrame")
        channel_controls.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        self._build_channel_controls(channel_controls)

        # --- SELECCIÓN MULTI-ROL DE DESTINATARIOS (CHECKLIST TÁCTICO) ---
        target_select_card = ttk.Frame(frame, padding=10, style="Card.TFrame")
        target_select_card.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        ts_hdr = ttk.Frame(target_select_card)
        ts_hdr.pack(fill="x", pady=(0, 4))
        ttk.Label(ts_hdr, text="Selección de Destinatarios para Botón Principal", style="Section.TLabel").pack(side="left")

        def _sel_all_targets():
            self.target_personal_var.set(True)
            self.target_estudiantes_var.set(True)
            self.target_familiar_var.set(True)
            self._update_smart_send_button()

        def _sel_none_targets():
            self.target_personal_var.set(False)
            self.target_estudiantes_var.set(False)
            self.target_familiar_var.set(False)
            self._update_smart_send_button()

        ttk.Button(ts_hdr, text="◻️ Limpiar", style="Ghost.TButton", command=_sel_none_targets).pack(side="right", padx=(2, 0))
        ttk.Button(ts_hdr, text="☑️ Todos", style="Ghost.TButton", command=_sel_all_targets).pack(side="right")

        chk_box = ttk.Frame(target_select_card)
        chk_box.pack(fill="x", pady=(2, 2))
        chk_box.columnconfigure(0, weight=1)
        chk_box.columnconfigure(1, weight=1)
        chk_box.columnconfigure(2, weight=1)

        def _toggle_target(role_key: str) -> None:
            if role_key == "personal":
                self.target_personal_var.set(not self.target_personal_var.get())
            elif role_key == "estudiantes":
                self.target_estudiantes_var.set(not self.target_estudiantes_var.get())
            elif role_key == "familiar":
                self.target_familiar_var.set(not self.target_familiar_var.get())
            self._update_smart_send_button()

        self._target_toggle_buttons = {}

        btn_personal = ttk.Button(
            chk_box,
            text="☑️ 💼 Personal",
            command=lambda: _toggle_target("personal"),
        )
        btn_personal.grid(row=0, column=0, sticky="ew", padx=3)
        self._target_toggle_buttons["personal"] = btn_personal

        btn_estudiantes = ttk.Button(
            chk_box,
            text="☑️ 🎓 Estudiantes",
            command=lambda: _toggle_target("estudiantes"),
        )
        btn_estudiantes.grid(row=0, column=1, sticky="ew", padx=3)
        self._target_toggle_buttons["estudiantes"] = btn_estudiantes

        btn_familiar = ttk.Button(
            chk_box,
            text="☑️ 👨‍👩‍👧 Familia",
            command=lambda: _toggle_target("familiar"),
        )
        btn_familiar.grid(row=0, column=2, sticky="ew", padx=3)
        self._target_toggle_buttons["familiar"] = btn_familiar

        # CARDS DE DETALLES POR ROL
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

        # BOTÓN PRINCIPAL INTELIGENTE DE DISPARO INMEDIATO
        self.smart_send_button = ttk.Button(
            frame,
            text="🚀 ENVIAR ALERTA A TODOS LOS ROLES (3/3)",
            style="All.TButton",
            command=self._send_smart_alert,
        )
        self.smart_send_button.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 8))
        self._register_action_button(self.smart_send_button)

        # PROGRAMACIÓN DIFERIDA (SECUNDARIA AL FINAL)
        schedule_controls = ttk.Frame(frame, padding=10, style="Card.TFrame")
        schedule_controls.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(0, 8))
        self._build_schedule_controls(schedule_controls)

        self.smart_schedule_button = ttk.Button(
            frame,
            text="Programar para Destinatarios Seleccionados",
            style="Ghost.TButton",
            command=self._guard_action(self._schedule_smart_alert),
        )
        self.smart_schedule_button.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(0, 4))
        self._register_action_button(self.smart_schedule_button)

        clear_all_button = ttk.Button(
            frame,
            text="Finalizar Crisis Global (Fin de Alerta)",
            style="Ghost.TButton",
            command=self._guard_action(self._send_global_all_clear),
        )
        clear_all_button.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        self._register_action_button(clear_all_button)

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)
        frame.columnconfigure(2, weight=1)

        self._update_smart_send_button()

    def _build_channel_controls(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="Canales de Envío", style="Section.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            frame,
            text="Define si el envío será por LAN (Red Escolar), FCM (Nube) o ambos.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(0, 6))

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

        metadata_frame = ttk.Frame(frame, style="Card.TFrame")
        metadata_frame.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        metadata_frame.columnconfigure(0, weight=1)
        metadata_frame.columnconfigure(1, weight=1)

        ttk.Label(metadata_frame, text="Nombre emisor:", style="Muted.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            metadata_frame,
            text="Servidor Central",
            style="Subtle.TLabel",
            anchor="center",
            padding=(6, 5),
        ).grid(
            row=1, column=0, sticky="ew", padx=(0, 4), pady=(2, 0)
        )

        ttk.Label(metadata_frame, text="Cargo:", style="Muted.TLabel").grid(
            row=0, column=1, sticky="w", padx=(4, 0)
        )
        ttk.Label(
            metadata_frame,
            text="Administración",
            style="Subtle.TLabel",
            anchor="center",
            padding=(6, 5),
        ).grid(
            row=1, column=1, sticky="ew", padx=(4, 0), pady=(2, 0)
        )

        frame.columnconfigure(0, weight=1)
        self._sync_category_buttons()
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

        chk_cloud = ttk.Checkbutton(
            quick,
            text="⚡ Despachar 100% Nube PHP (Funciona con la PC apagada)",
            variable=self.cloud_schedule_var
        )
        chk_cloud.pack(side="left", padx=(16, 0))

        ttk.Label(quick, text="Hora local del servidor", style="Muted.TLabel").pack(side="right")

        frame.columnconfigure(0, weight=1)

    def _build_target_card(self, frame: ttk.Frame, column: int, role: dict) -> None:
        card = ttk.Frame(frame, padding=10, style=role["card_style"])
        card.grid(row=0, column=column, sticky="nsew", padx=4)

        header = ttk.Label(card, text=f"📍 {role['label']}", style=role["header_style"], anchor="center")
        header.pack(fill="x")

        status_box = ttk.Frame(card, style=role["card_style"])
        status_box.pack(fill="x", pady=(6, 4))

        lan_lbl = ttk.Label(status_box, text="🟢 Vía LAN: ACTIVA", style=role["body_style"])
        lan_lbl.pack(anchor="w", pady=(1, 0))
        fcm_lbl = ttk.Label(status_box, text="☁️ Vía FCM: ACTIVA", style=role["body_style"])
        fcm_lbl.pack(anchor="w", pady=(1, 0))

        if not hasattr(self, "_role_card_status_labels"):
            self._role_card_status_labels = []
        self._role_card_status_labels.append((lan_lbl, fcm_lbl))

        send_button = ttk.Button(
            card,
            text=f"⚡ Solo {role['label']}",
            style=role["button_style"],
            command=lambda key=role["key"]: self._send_alert_to_role(key),
        )
        send_button.pack(fill="x", pady=(6, 2))
        self._register_action_button(send_button)

        ttk.Label(
            card,
            text="(Envío directo exclusivo)",
            style=role["body_style"],
            anchor="center",
        ).pack(fill="x")

    def _build_readings_dashboard(self, frame: ttk.Frame) -> None:
        """Panel para visualizar lecturas de alertas por fecha"""
        header = ttk.Frame(frame, style="Toolbar.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        ttk.Label(
            header,
            text="Lecturas de Alertas por Fecha",
            style="Section.TLabel"
        ).pack(side="left", padx=(0, 12))

        ttk.Label(header, text="Fecha:", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        self.readings_date_var = tk.StringVar(value=datetime.now().strftime("%Y-%m-%d"))
        date_entry = ttk.Entry(header, textvariable=self.readings_date_var, width=12)
        date_entry.pack(side="left", padx=(0, 6))

        ttk.Button(header, text="◀ Día Ant.", style="Ghost.TButton", command=lambda: self._step_readings_date(-1)).pack(side="left", padx=(0, 4))
        ttk.Button(header, text="Hoy", style="Ghost.TButton", command=lambda: [self.readings_date_var.set(datetime.now().strftime("%Y-%m-%d")), self._refresh_readings_data()]).pack(side="left", padx=(0, 4))
        ttk.Button(header, text="Día Sig. ▶", style="Ghost.TButton", command=lambda: self._step_readings_date(1)).pack(side="left", padx=(0, 12))

        ttk.Button(
            header,
            text="Consultar Fecha",
            style="Accent.TButton",
            command=self._refresh_readings_data
        ).pack(side="left")

        ttk.Button(
            header,
            text="Finalizar Crisis Global",
            style="Ghost.TButton",
            command=self._guard_action(self._send_global_all_clear),
        ).pack(side="right", padx=(0, 8))

        ttk.Button(
            header,
            text="Actualizar",
            style="Ghost.TButton",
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

    def _step_readings_date(self, delta_days: int) -> None:
        try:
            curr = datetime.strptime(self.readings_date_var.get().strip(), "%Y-%m-%d")
        except ValueError:
            curr = datetime.now()
        new_dt = curr + timedelta(days=delta_days)
        self.readings_date_var.set(new_dt.strftime("%Y-%m-%d"))
        self._refresh_readings_data()

    def _refresh_readings_data(self) -> None:
        """Obtiene datos del endpoint y actualiza la tabla para la fecha elegida"""
        next_refresh_seconds = READINGS_REFRESH_IDLE_SECONDS
        try:
            query_date = getattr(self, "readings_date_var", tk.StringVar()).get().strip() or datetime.now().strftime("%Y-%m-%d")
            data = self._api_request("GET", f"/api/v1/dashboard/today-readings?date={query_date}")

            if data.get("status") != "success":
                logging.error(f"Error Lecturas: {data.get('message', 'Desconocido')}")
                return

            alerts = data.get("data", {}).get("alerts", [])
            next_refresh_seconds = (
                READINGS_REFRESH_ACTIVE_SECONDS
                if alerts
                else READINGS_REFRESH_IDLE_SECONDS
            )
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

        except Exception as e:
            # v6.5.6: Reportar error en lugar de ignorar silenciosamente
            logging.error(f"Error Lecturas: {str(e)}")
        finally:
            if self._current_view == "readings":
                if self._readings_refresh_job:
                    self.root.after_cancel(self._readings_refresh_job)
                self._readings_refresh_job = self.root.after(
                    next_refresh_seconds * 1000,
                    self._refresh_readings_data,
                )

    def _stop_readings_auto_refresh(self) -> None:
        if self._readings_refresh_job:
            try:
                self.root.after_cancel(self._readings_refresh_job)
            except tk.TclError:
                pass
            self._readings_refresh_job = None

    def _format_timestamp_local(self, value: str | None, only_time: bool = False) -> str:
        """Convierte un timestamp ISO8601 UTC a hora local legible."""
        if not value or value == "-" or "Pendiente" in value:
            return value or "-"
        try:
            # Manejar formato Z o +00:00
            raw = value.strip()
            if raw.endswith("Z"):
                raw = raw[:-1] + "+00:00"
            dt_utc = datetime.fromisoformat(raw)
            if dt_utc.tzinfo is None:
                dt_utc = dt_utc.replace(tzinfo=timezone.utc)
            # Convertir explícitamente a local
            dt_local = dt_utc.astimezone()
            if only_time:
                return dt_local.strftime("%H:%M:%S")
            return dt_local.strftime("%d/%m/%y %H:%M:%S")
        except Exception:
            return value

    def _format_alert_label(self, alert: dict) -> str:
        title = (alert.get("title") or "Sin título").strip()
        message_id = (alert.get("message_id") or "").strip()
        sent_at = (alert.get("sent_at") or "").strip()

        # v6.5.6: Usar conversión a local
        time_label = self._format_timestamp_local(sent_at, only_time=True)
        if time_label and len(time_label) > 5:
            time_label = time_label[:5] # HH:MM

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

            # v6.5.6: Conversión a local
            hora = self._format_timestamp_local(user.get("read_at"), only_time=True)
            if hora and len(hora) > 5:
                hora = hora[:5]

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
            background=self.colors["log_bg"],
            foreground=self.colors["log_fg"],
            insertbackground=self.colors["log_fg"],
            relief="flat",
            borderwidth=0,
            state="disabled",
        )
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

    def _build_schedule_list(self, frame: ttk.Frame) -> None:
        header = ttk.Frame(frame, style="Toolbar.TFrame")
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Gestión y Planificación de Alertas Programadas", style="Section.TLabel").pack(side="left")
        ttk.Label(
            header,
            text=f"Auto refresco cada {SCHEDULE_AUTO_REFRESH_SECONDS}s",
            style="Muted.TLabel",
        ).pack(side="right")

        # MAIN GRID 2 COLUMNAS (Side-by-Side Dashboard)
        grid = ttk.Frame(frame, style="Main.TFrame")
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=3, uniform="sch_cols")
        grid.columnconfigure(1, weight=2, uniform="sch_cols")

        # ==========================================
        # COLUMNA IZQUIERDA: TABLA PRINCIPAL DE HISTORIAL
        # ==========================================
        left_card = ttk.Frame(grid, padding=12, style="Panel.TFrame")
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        filter_frame = ttk.Frame(left_card, style="Toolbar.TFrame")
        filter_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(filter_frame, text="Estado:").pack(side="left")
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

        action_frame = ttk.Frame(left_card, style="Toolbar.TFrame")
        action_frame.pack(fill="x", pady=(0, 8))

        cancel_selected = ttk.Button(
            action_frame,
            text="Cancelar Seleccionado",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_selected_schedule),
        )
        cancel_selected.pack(side="left")
        self._register_action_button(cancel_selected)

        cancel_all = ttk.Button(
            action_frame,
            text="Cancelar Todos los Pendientes",
            style="Ghost.TButton",
            command=self._guard_action(self._cancel_all_schedules),
        )
        cancel_all.pack(side="left", padx=(6, 0))
        self._register_action_button(cancel_all)

        columns = ("id", "status", "send_at", "targets", "title")
        tree = ttk.Treeview(left_card, columns=columns, show="headings", height=12)
        tree.heading("id", text="ID")
        tree.heading("status", text="Estado")
        tree.heading("send_at", text="Fecha/Hora")
        tree.heading("targets", text="Destinos")
        tree.heading("title", text="Título")
        tree.column("id", width=50, anchor="center")
        tree.column("status", width=80, anchor="center")
        tree.column("send_at", width=140, anchor="w")
        tree.column("targets", width=160, anchor="w")
        tree.column("title", width=180, anchor="w")

        tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(left_card, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")

        tree.tag_configure("error", foreground=self.colors["danger"])
        tree.tag_configure("expired", foreground=self.colors["muted"])
        tree.tag_configure("sent", foreground=self.colors["success"])
        tree.tag_configure("scheduled", foreground=self.colors["accent"])
        tree.tag_configure("cancelled", foreground=self.colors["muted"])

        self._schedule_tree = tree
        self._schedule_scrollbar = scrollbar

        # ==========================================
        # COLUMNA DERECHA: RADAR DE PROGRAMACIONES FUTURAS
        # ==========================================
        right_card = ttk.Frame(grid, padding=12, style="Panel.TFrame")
        right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ttk.Label(right_card, text="Radar de Envíos Futuros (Próximos)", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        ttk.Label(
            right_card,
            text="Próximas alertas agendadas ordenadas por cercanía en el tiempo.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 8))

        self.future_schedules_text = scrolledtext.ScrolledText(
            right_card, height=14, wrap="word", font=self.fonts["small"]
        )
        self.future_schedules_text.pack(fill="both", expand=True)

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

        canvas.create_oval(width - 190, -52, width + 28, 128, fill=self.colors["header_orb_1"], outline="")
        canvas.create_oval(width - 76, 8, width + 112, 192, fill=self.colors["header_orb_2"], outline="")

        canvas.create_text(
            24,
            25,
            text="Centro de Mando Táctico",
            anchor="w",
            fill="#FFFFFF",
            font=self.fonts["display"],
        )
        canvas.create_text(
            24,
            50,
            text="SISTEMA ÁNGEL GUARDIÁN - ESTADO: OPERATIVO",
            anchor="w",
            fill=self.colors["header_subtext"],
            font=self.fonts["mono"],
        )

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
        _title, message = self._current_payload()
        if len(message) <= MESSAGE_BODY_LIMIT:
            self._clear_limit_hint()
            return False

        self._suppress_text_events = True
        truncated = message[:MESSAGE_BODY_LIMIT]
        self._set_message_text(truncated)
        self._last_message = truncated
        self._suppress_text_events = False

        self._show_limit_hint(
            f"Limite de mensaje alcanzado ({MESSAGE_BODY_LIMIT} caracteres)."
        )
        return True

    def _update_payload_bytes(self) -> None:
        label = getattr(self, "_payload_bytes_label", None)
        if label is None:
            return
        title, message = self._current_payload()
        _used_bytes, _used_chars = self._payload_size(title, message)
        used_chars = len(message)
        text = (
            "Cuerpo del mensaje: "
            f"{used_chars}/{MESSAGE_BODY_LIMIT} caracteres"
        )
        color = self.colors["personal"] if used_chars >= MESSAGE_BODY_LIMIT else self.colors["muted"]
        label.configure(foreground=color, text=text)

    def _is_text_custom_edited(self) -> bool:
        current_title = self.title_var.get().strip()
        current_body = self._get_message_text().strip()

        if not current_title and not current_body:
            return False

        if hasattr(self.config, "quick_messages"):
            for cat_msgs in self.config.quick_messages.values():
                for m in cat_msgs:
                    if m.get("title", "").strip() == current_title and m.get("body", "").strip() == current_body:
                        return False
        return True

    def _set_alert_category(self, category: str) -> None:
        normalized = category.strip().upper()
        if normalized not in {"OPERATIONAL", "EMERGENCY", "SIMULACRO"}:
            normalized = "OPERATIONAL"

        has_custom_edits = self._is_text_custom_edited()

        self.alert_category_var.set(normalized)
        self._sync_category_buttons()
        self._refresh_quick_messages_combo()
        self._update_smart_send_button()

        if not has_custom_edits:
            self._apply_quick_message()

    def _get_current_category_key(self) -> str:
        cat = (self.alert_category_var.get() or "OPERATIONAL").strip().upper()
        if cat not in {"EMERGENCY", "SIMULACRO", "OPERATIONAL"}:
            cat = "OPERATIONAL"
        return cat

    def _refresh_quick_messages_combo(self) -> None:
        cat = self._get_current_category_key()
        if not hasattr(self.config, "quick_messages") or not self.config.quick_messages:
            from app.config import DEFAULT_QUICK_MESSAGES
            self.config.quick_messages = dict(DEFAULT_QUICK_MESSAGES)
        msgs = self.config.quick_messages.get(cat, [])
        sanitized = []
        for m in msgs:
            t = (m.get("title") or "")[:38]
            b = (m.get("body") or "")[:500]
            target = str(m.get("target", "TODOS")).strip().upper()
            if target in {"FAMILIAS", "FAMILIA"}:
                target = "FAMILIA"
            elif target not in {"TODOS", "ESTUDIANTES", "PERSONAL"}:
                target = "TODOS"
            sanitized.append({"title": t, "body": b, "target": target})
        self.config.quick_messages[cat] = sanitized

        target_groups = [
            ("TODOS", "🟦 ─── TODOS ───", "🔵"),
            ("PERSONAL", "🟫 ─── PERSONAL ───", "🟤"),
            ("ESTUDIANTES", "🟦 ─── ESTUDIANTES ───", "🔷"),
            ("FAMILIA", "🟩 ─── FAMILIAS ───", "🟢"),
        ]

        combobox_values = []
        self._item_template_map = {}
        first_valid_formatted = None

        for target_key, group_label, target_icon in target_groups:
            combobox_values.append(group_label)

            group_msgs = [m for m in sanitized if m.get("target", "TODOS") == target_key]
            if not group_msgs:
                empty_item = "      (sin plantillas para este destinatario)"
                combobox_values.append(empty_item)
            else:
                for m in group_msgs:
                    orig_idx = sanitized.index(m)
                    prefix = "   ⭐ " if orig_idx == 0 else f"   {orig_idx + 1}. "
                    formatted_item = f"{prefix}{m['title']}"
                    combobox_values.append(formatted_item)
                    self._item_template_map[formatted_item] = m
                    if first_valid_formatted is None:
                        first_valid_formatted = formatted_item

        # Si el interruptor de Modo Pruebas está activado, cargar e incorporar plantillas de ensayo
        if getattr(self, "show_test_messages_var", None) and self.show_test_messages_var.get():
            from app.config import load_test_quick_messages
            test_qm = load_test_quick_messages(Path(self.config_path).parent / "test_quick_messages.json")
            test_msgs = test_qm.get(cat, [])
            if test_msgs:
                combobox_values.append("🧪 ─── PLANTILLAS DE PRUEBA / ENSAYO ───")
                for tm in test_msgs:
                    formatted_item = f"   🧪 [{tm.get('target', 'TODOS')}] {tm.get('title', '')}"
                    combobox_values.append(formatted_item)
                    self._item_template_map[formatted_item] = tm

        if hasattr(self, "quick_message_combo"):
            self.quick_message_combo["values"] = combobox_values
            if first_valid_formatted:
                self.quick_message_var.set(first_valid_formatted)
                self._last_selected_qm_display = first_valid_formatted
            else:
                self.quick_message_var.set("")

    def _set_quick_message_as_default(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.get(cat, [])
        selected_raw = self.quick_message_var.get()

        if selected_raw.startswith("═") or "───" in selected_raw or "sin plantillas" in selected_raw:
            messagebox.showwarning("Selección Requerida", "Seleccione una plantilla válida para marcarla como predeterminada.")
            return

        target_msg = getattr(self, "_item_template_map", {}).get(selected_raw)
        if not target_msg:
            clean_title = selected_raw.replace("⭐ ", "").replace("• ", "").strip()
            for m in msgs:
                if m.get("title", "").strip() == clean_title:
                    target_msg = m
                    break

        if not target_msg or target_msg not in msgs:
            messagebox.showwarning("Selección Requerida", "Seleccione un mensaje rápido oficial válido de la lista para predeterminado.")
            return

        target_idx = msgs.index(target_msg)

        if target_idx == 0:
            messagebox.showinfo("Predeterminado", f"El mensaje '{target_msg.get('title')}' ya es el predeterminado para acceso rápido en {cat}.")
            return

        default_msg = msgs.pop(target_idx)
        msgs.insert(0, default_msg)
        self.config.quick_messages[cat] = msgs

        self._save_config()
        self._refresh_quick_messages_combo()
        self._apply_quick_message()

        messagebox.showinfo("Predeterminado Guardado", f"⭐ '{default_msg.get('title')}' guardado como predeterminado para acceso rápido en {cat}.")

    def _open_quick_messages_manager(self) -> None:
        cat = self._get_current_category_key()
        category_names = {
            "EMERGENCY": "🔴 EMERGENCIA ESCOLAR",
            "SIMULACRO": "🟣 SIMULACRO INSTITUCIONAL",
            "OPERATIONAL": "🟠 AVISO OPERATIVO",
        }
        cat_label = category_names.get(cat, cat)

        dialog = tk.Toplevel(self.root)
        dialog.title(f"Gestionar Plantillas Rápidas Oficiales - {cat_label}")
        dialog.geometry("780x520")
        dialog.transient(self.root)
        dialog.grab_set()

        header_frame = ttk.Frame(dialog, padding=14)
        header_frame.pack(fill="x")

        title_box = ttk.Frame(header_frame)
        title_box.pack(fill="x")
        ttk.Label(title_box, text=f"⚙️ Plantillas Predefinidas Oficiales: {cat_label}", style="Section.TLabel").pack(side="left")

        limit_badge_var = tk.StringVar()
        limit_label = ttk.Label(title_box, textvariable=limit_badge_var, style="Muted.TLabel", font=self.fonts["body_bold"])
        limit_label.pack(side="right")

        ttk.Label(header_frame, text="Administra las plantillas rápidas oficiales. La plantilla #1 marcada con ⭐ se utiliza como el Disparo Rápido de Pánico en la Portada.", style="Muted.TLabel", wraplength=720).pack(anchor="w", pady=(2, 0))

        content_grid = ttk.Frame(dialog, padding=(14, 0, 14, 10))
        content_grid.pack(fill="both", expand=True)
        content_grid.columnconfigure(0, weight=2, uniform="qm_cols")
        content_grid.columnconfigure(1, weight=3, uniform="qm_cols")

        # COLUMNA IZQUIERDA: LISTA DE PLANTILLAS
        left_frame = ttk.Frame(content_grid, style="Panel.TFrame")
        left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ttk.Label(left_frame, text="Plantillas Oficiales", style="Section.TLabel").pack(anchor="w", padx=8, pady=(8, 4))

        list_box = tk.Listbox(left_frame, font=self.fonts["body"], selectmode="browse", height=12, highlightthickness=0)
        list_box.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(0, 8))

        sb = ttk.Scrollbar(left_frame, orient="vertical", command=list_box.yview)
        list_box.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", pady=(0, 8))

        # COLUMNA DERECHA: VISTA PREVIA DETALLADA Y ACCIONES
        right_frame = ttk.Frame(content_grid, padding=12, style="Panel.TFrame")
        right_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ttk.Label(right_frame, text="Vista Previa de la Alerta Seleccionada", style="Section.TLabel").pack(anchor="w", pady=(0, 6))

        prev_title_var = tk.StringVar(value="[Seleccione una plantilla]")
        prev_status_var = tk.StringVar(value="")

        ttk.Label(right_frame, textvariable=prev_title_var, font=self.fonts["title"], foreground=self.colors["text"]).pack(anchor="w", pady=(2, 2))
        ttk.Label(right_frame, textvariable=prev_status_var, font=self.fonts["small_bold"], foreground=self.colors["accent"]).pack(anchor="w", pady=(0, 8))

        ttk.Label(right_frame, text="Cuerpo del mensaje:", style="Muted.TLabel").pack(anchor="w")

        prev_text_box = scrolledtext.ScrolledText(right_frame, height=7, wrap="word", font=self.fonts["body"], state="disabled")
        prev_text_box.pack(fill="both", expand=True, pady=(2, 10))

        btn_box = ttk.Frame(right_frame)
        btn_box.pack(fill="x", side="bottom")

        dialog_item_map = {}

        def _get_selected_msg_index():
            sel = list_box.curselection()
            if not sel:
                return None
            lb_idx = sel[0]
            return dialog_item_map.get(lb_idx)

        def _update_preview(event=None):
            orig_idx = _get_selected_msg_index()
            msgs = self.config.quick_messages.get(cat, [])
            limit_badge_var.set(f"📊 Capacidad: {len(msgs)} / 24 plantillas oficiales")

            if orig_idx is None or orig_idx >= len(msgs):
                prev_title_var.set("Seleccione una plantilla")
                prev_status_var.set("")
                prev_text_box.configure(state="normal")
                prev_text_box.delete("1.0", "end")
                prev_text_box.configure(state="disabled")
                return

            curr = msgs[orig_idx]
            target_badge = f"[{curr.get('target', 'TODOS')}]"
            prev_title_var.set(f"📌 {target_badge} {curr.get('title', '')}")
            if orig_idx == 0:
                prev_status_var.set(f"⭐ PREDETERMINADO | Destinatario: {curr.get('target', 'TODOS')}")
            else:
                prev_status_var.set(f"Plantilla #{orig_idx + 1} | Destinatario: {curr.get('target', 'TODOS')}")

            prev_text_box.configure(state="normal")
            prev_text_box.delete("1.0", "end")
            prev_text_box.insert("1.0", curr.get("body", ""))
            prev_text_box.configure(state="disabled")

        list_box.bind("<<ListboxSelect>>", _update_preview)

        def _refresh_dialog_list(select_index=0):
            list_box.delete(0, tk.END)
            dialog_item_map.clear()
            msgs = self.config.quick_messages.get(cat, [])

            target_groups = [
                ("TODOS", "🟦 ─── TODOS ───"),
                ("PERSONAL", "🟫 ─── PERSONAL ───"),
                ("ESTUDIANTES", "🟦 ─── ESTUDIANTES ───"),
                ("FAMILIA", "🟩 ─── FAMILIAS ───"),
            ]

            first_sel_listbox_idx = None
            target_sel_listbox_idx = None
            current_lb_idx = 0

            for target_key, group_label in target_groups:
                list_box.insert(tk.END, group_label)
                list_box.itemconfig(current_lb_idx, {'fg': self.colors["muted"]})
                current_lb_idx += 1

                group_items = [(i, m) for i, m in enumerate(msgs) if m.get("target", "TODOS") == target_key]
                if not group_items:
                    list_box.insert(tk.END, "      (sin plantillas)")
                    list_box.itemconfig(current_lb_idx, {'fg': self.colors["muted"]})
                    current_lb_idx += 1
                else:
                    for orig_idx, m in group_items:
                        prefix = "⭐ " if orig_idx == 0 else f"{orig_idx + 1}. "
                        display_text = f"   {prefix}{m.get('title', '')}"
                        list_box.insert(tk.END, display_text)
                        dialog_item_map[current_lb_idx] = orig_idx

                        if first_sel_listbox_idx is None:
                            first_sel_listbox_idx = current_lb_idx
                        if orig_idx == select_index:
                            target_sel_listbox_idx = current_lb_idx

                        current_lb_idx += 1

            limit_badge_var.set(f"📊 Capacidad: {len(msgs)} / 24 plantillas oficiales")
            final_sel = target_sel_listbox_idx if target_sel_listbox_idx is not None else first_sel_listbox_idx
            if final_sel is not None:
                list_box.selection_set(final_sel)
                list_box.see(final_sel)
                _update_preview()

        _refresh_dialog_list(0)

        def _dlg_add():
            msgs = self.config.quick_messages.get(cat, [])
            if len(msgs) >= 24:
                messagebox.showerror("Límite Alcanzado", "Se ha alcanzado el límite máximo de 24 plantillas oficiales por categoría.", parent=dialog)
                return
            def _save_new(t, b, target):
                msgs.append({"title": t, "body": b, "target": target})
                save_config(self.config, self.config_path)
                self._refresh_quick_messages_combo()
                _refresh_dialog_list(len(msgs) - 1)
            self._show_quick_message_dialog("Nueva Plantilla Oficial", "", "", "TODOS", _save_new)

        def _dlg_edit():
            orig_idx = _get_selected_msg_index()
            if orig_idx is None:
                messagebox.showwarning("Selección Requerida", "Selecciona una plantilla válida de la lista para editar.", parent=dialog)
                return
            msgs = self.config.quick_messages.get(cat, [])
            if orig_idx >= len(msgs):
                return
            curr = msgs[orig_idx]
            def _save_edit(t, b, target):
                msgs[orig_idx] = {"title": t, "body": b, "target": target}
                save_config(self.config, self.config_path)
                self._refresh_quick_messages_combo()
                _refresh_dialog_list(orig_idx)
            self._show_quick_message_dialog("Editar Plantilla Oficial", curr.get("title", ""), curr.get("body", ""), curr.get("target", "TODOS"), _save_edit)

        def _dlg_set_default():
            orig_idx = _get_selected_msg_index()
            if orig_idx is None:
                messagebox.showwarning("Selección Requerida", "Selecciona una plantilla válida para marcar como predeterminada.", parent=dialog)
                return
            msgs = self.config.quick_messages.get(cat, [])
            if orig_idx == 0 or orig_idx >= len(msgs):
                return
            item = msgs.pop(orig_idx)
            msgs.insert(0, item)
            self.config.quick_messages[cat] = msgs
            save_config(self.config, self.config_path)
            self._refresh_quick_messages_combo()
            _refresh_dialog_list(0)
            self._apply_quick_message()
            messagebox.showinfo("Predeterminado Guardado", f"⭐ '{item.get('title')}' guardado como predeterminado para {cat_label}.", parent=dialog)

        def _dlg_delete():
            orig_idx = _get_selected_msg_index()
            if orig_idx is None:
                messagebox.showwarning("Selección Requerida", "Selecciona una plantilla válida para eliminar.", parent=dialog)
                return
            msgs = self.config.quick_messages.get(cat, [])
            if len(msgs) <= 1:
                messagebox.showwarning("Aviso", "Debe conservar al menos 1 plantilla rápida por categoría.", parent=dialog)
                return
            if messagebox.askyesno("Eliminar", f"¿Eliminar la plantilla '{msgs[orig_idx].get('title')}'?", parent=dialog):
                msgs.pop(orig_idx)
                save_config(self.config, self.config_path)
                self._refresh_quick_messages_combo()
                _refresh_dialog_list(0)
                self._apply_quick_message()
            sel = list_box.curselection()
            if not sel:
                messagebox.showwarning("Selección Requerida", "Selecciona una plantilla para marcar como predeterminada.", parent=dialog)
                return
            idx = sel[0]
            msgs = self.config.quick_messages.get(cat, [])
            if idx == 0 or idx >= len(msgs):
                return
            item = msgs.pop(idx)
            msgs.insert(0, item)
            self.config.quick_messages[cat] = msgs
            save_config(self.config, self.config_path)
            self._refresh_quick_messages_combo()
            _refresh_dialog_list(0)
            self._apply_quick_message()
            messagebox.showinfo("Predeterminado Guardado", f"⭐ '{item.get('title')}' guardado como predeterminado para {cat_label}.", parent=dialog)

        def _dlg_delete():
            sel = list_box.curselection()
            if not sel:
                messagebox.showwarning("Selección Requerida", "Selecciona una plantilla para eliminar.", parent=dialog)
                return
            idx = sel[0]
            msgs = self.config.quick_messages.get(cat, [])
            if len(msgs) <= 1:
                messagebox.showwarning("Aviso", "Debe conservar al menos 1 plantilla rápida por categoría.", parent=dialog)
                return
            if messagebox.askyesno("Eliminar", f"¿Eliminar la plantilla '{msgs[idx].get('title')}'?", parent=dialog):
                msgs.pop(idx)
                save_config(self.config, self.config_path)
                self._refresh_quick_messages_combo()
                _refresh_dialog_list(0)
                self._apply_quick_message()

        ttk.Button(btn_box, text="➕ Nueva", style="Accent.TButton", command=_dlg_add).pack(side="left", padx=2)
        ttk.Button(btn_box, text="✏️ Editar", style="Ghost.TButton", command=_dlg_edit).pack(side="left", padx=2)
        ttk.Button(btn_box, text="⭐ Predeterminado", style="Ghost.TButton", command=_dlg_set_default).pack(side="left", padx=2)
        ttk.Button(btn_box, text="🗑️ Eliminar", style="Ghost.TButton", command=_dlg_delete).pack(side="left", padx=2)

        footer_frame = ttk.Frame(dialog, padding=12)
        footer_frame.pack(fill="x", side="bottom")
        ttk.Button(footer_frame, text="Cerrar", command=dialog.destroy).pack(side="right")

    def _apply_quick_message(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.get(cat, [])
        selected_raw = self.quick_message_var.get()

        if selected_raw.startswith("═") or "───" in selected_raw or "sin plantillas" in selected_raw:
            if hasattr(self, "_last_selected_qm_display") and self._last_selected_qm_display:
                self.quick_message_var.set(self._last_selected_qm_display)
            return

        target_msg = getattr(self, "_item_template_map", {}).get(selected_raw)
        if not target_msg:
            clean_title = selected_raw.replace("⭐ ", "").replace("• ", "").strip()
            for m in msgs:
                if m.get("title", "").strip() in clean_title or clean_title in m.get("title", ""):
                    target_msg = m
                    break

        if not target_msg and msgs:
            target_msg = msgs[0]

        if target_msg:
            self._last_selected_qm_display = selected_raw
            if self.use_default_title_var.get():
                self.use_default_title_var.set(False)
                self._toggle_title()
            self.title_var.set((target_msg.get("title") or "")[:38])
            self._set_message_text((target_msg.get("body") or "")[:500])
            self._last_message = (target_msg.get("body") or "")[:500]
            self._update_payload_bytes()

    def _show_quick_message_dialog(self, dialog_title: str, initial_title: str, initial_body: str, initial_target: str, on_save_cb) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title(dialog_title)
        dialog.geometry("540x440")
        dialog.transient(self.root)
        dialog.grab_set()

        title_header = ttk.Frame(dialog)
        title_header.pack(fill="x", padx=16, pady=(12, 2))
        ttk.Label(title_header, text="Título:").pack(side="left")
        title_count_lbl = ttk.Label(title_header, text=f"{len(initial_title[:38])}/38", style="Muted.TLabel")
        title_count_lbl.pack(side="right")

        title_var = tk.StringVar(value=initial_title[:38])
        title_entry = ttk.Entry(dialog, textvariable=title_var, width=58)
        title_entry.pack(fill="x", padx=16, pady=(0, 6))

        def _on_dlg_title_change(*_args):
            val = title_var.get()
            if len(val) > 38:
                title_var.set(val[:38])
                val = val[:38]
            title_count_lbl.configure(text=f"{len(val)}/38")

        title_var.trace_add("write", _on_dlg_title_change)

        # SELECTOR DE CATEGORÍA DE DESTINATARIO
        target_header = ttk.Frame(dialog)
        target_header.pack(fill="x", padx=16, pady=(4, 2))
        ttk.Label(target_header, text="Destinatario Preferido (Categoría):").pack(side="left")

        clean_target = initial_target.strip().upper() if initial_target in {"TODOS", "ESTUDIANTES", "PERSONAL", "FAMILIA"} else "TODOS"
        target_var = tk.StringVar(value=clean_target)
        target_combo = ttk.Combobox(dialog, textvariable=target_var, values=["TODOS", "ESTUDIANTES", "PERSONAL", "FAMILIA"], state="readonly", width=22)
        target_combo.pack(anchor="w", padx=16, pady=(0, 8))

        body_header = ttk.Frame(dialog)
        body_header.pack(fill="x", padx=16, pady=(4, 2))
        ttk.Label(body_header, text="Cuerpo del mensaje:").pack(side="left")
        body_count_lbl = ttk.Label(body_header, text=f"{len(initial_body[:500])}/500", style="Muted.TLabel")
        body_count_lbl.pack(side="right")

        body_text = scrolledtext.ScrolledText(dialog, height=6, wrap="word", font=self.fonts["body"])
        body_text.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        body_text.insert("1.0", initial_body[:500])

        def _on_dlg_body_change(_e=None):
            if body_text.edit_modified():
                body_text.edit_modified(False)
                txt = body_text.get("1.0", "end-1c")
                if len(txt) > 500:
                    body_text.delete("1.0", "end")
                    body_text.insert("1.0", txt[:500])
                    txt = txt[:500]
                body_count_lbl.configure(text=f"{len(txt)}/500")

        body_text.bind("<<Modified>>", _on_dlg_body_change)

        def save():
            t = title_var.get().strip()
            b = body_text.get("1.0", "end-1c").strip()
            tgt = target_var.get().strip().upper()
            if not t or not b:
                messagebox.showerror("Error", "El título y el cuerpo no pueden estar vacíos.", parent=dialog)
                return
            on_save_cb(t, b, tgt)
            dialog.destroy()

        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(fill="x", padx=16, pady=12)
        ttk.Button(btn_frame, text="Guardar", command=save).pack(side="right")
        ttk.Button(btn_frame, text="Cancelar", command=dialog.destroy).pack(side="right", padx=(0, 8))

    def _add_quick_message(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.setdefault(cat, [])
        if len(msgs) >= 40:
            messagebox.showerror("Límite alcanzado", "Se ha alcanzado el límite máximo de 40 mensajes rápidos para esta categoría.")
            return

        def _save_new(t, b, target):
            msgs.append({"title": t, "body": b, "target": target})
            save_config(self.config, self.config_path)
            self._refresh_quick_messages_combo()
            self.quick_message_var.set(f"[{target}] {t}")
            self._apply_quick_message()

        self._show_quick_message_dialog("Nuevo Mensaje Rápido", self.title_var.get(), self._get_message_text(), "TODOS", _save_new)

    def _edit_quick_message(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.get(cat, [])
        selected_raw = self.quick_message_var.get()
        target_idx = -1
        for i, m in enumerate(msgs):
            target_badge = f"[{m.get('target', 'TODOS')}]"
            formatted = f"{target_badge} {m.get('title')}"
            star_formatted = f"⭐ {formatted}"
            if selected_raw in (formatted, star_formatted) or m.get("title") in selected_raw:
                target_idx = i
                break
        if target_idx == -1:
            messagebox.showerror("Error", "Seleccione un mensaje rápido válido para editar.")
            return

        current_msg = msgs[target_idx]

        def _save_edit(t, b, target):
            msgs[target_idx] = {"title": t, "body": b, "target": target}
            save_config(self.config, self.config_path)
            self._refresh_quick_messages_combo()
            self.quick_message_var.set(f"[{target}] {t}")
            self._apply_quick_message()

        self._show_quick_message_dialog("Editar Mensaje Rápido", current_msg.get("title", ""), current_msg.get("body", ""), current_msg.get("target", "TODOS"), _save_edit)

    def _delete_quick_message(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.get(cat, [])
        if len(msgs) <= 1:
            messagebox.showerror("No permitido", "Debe mantener al menos 1 mensaje rápido predefinido por categoría.")
            return

        selected_raw = self.quick_message_var.get()
        target_idx = -1
        for i, m in enumerate(msgs):
            target_badge = f"[{m.get('target', 'TODOS')}]"
            formatted = f"{target_badge} {m.get('title')}"
            star_formatted = f"⭐ {formatted}"
            if selected_raw in (formatted, star_formatted) or m.get("title") in selected_raw:
                target_idx = i
                break
        if target_idx == -1:
            messagebox.showerror("Error", "Seleccione un mensaje rápido válido para eliminar.")
            return

        if messagebox.askyesno("Confirmar eliminación", f"¿Está seguro de eliminar el mensaje rápido '{msgs[target_idx].get('title')}'?"):
            msgs.pop(target_idx)
            save_config(self.config, self.config_path)
            self._refresh_quick_messages_combo()
            if msgs:
                self._apply_quick_message()

    def _sync_category_buttons(self) -> None:
        if not self._category_buttons:
            return
        active = (self.alert_category_var.get() or "OPERATIONAL").strip().upper()

        labels = {
            "OPERATIONAL": ("✅ 🟠 AVISO OPERATIVO", "⚪ 🟠 Aviso Operativo"),
            "EMERGENCY": ("✅ 🔴 EMERGENCIA", "⚪ 🔴 Emergencia"),
            "SIMULACRO": ("✅ 🟣 SIMULACRO", "⚪ 🟣 Simulacro"),
        }
        styles = {
            "OPERATIONAL": ("OperationalActive.TButton", "OperationalInactive.TButton"),
            "EMERGENCY": ("EmergencyActive.TButton", "EmergencyInactive.TButton"),
            "SIMULACRO": ("SimulacroActive.TButton", "SimulacroInactive.TButton"),
        }

        for key, button in self._category_buttons.items():
            is_active = (key == active)
            text_str = labels[key][0] if is_active else labels[key][1]
            style_str = styles[key][0] if is_active else styles[key][1]
            button.configure(text=text_str, style=style_str)

    def _show_category_info(self) -> None:
        messagebox.showinfo(
            "Categorías de alerta",
            "Aviso operativo: comunicaciones del día. Consume 1 de los 9 avisos operativos diarios.\n\n"
            "Emergencia: situaciones críticas. No tiene límite diario.\n\n"
            "Simulacro: entrenamiento preventivo. Posee audio y visuales diferenciados para no causar pánico.",
        )

    def _refresh_operational_credits(self) -> None:
        label = getattr(self, "_operational_credits_label", None)
        if label is None:
            return
        try:
            response = self._api_request("GET", "/api/v1/operational-credits")
            data = response.get("data", {})
            remaining = int(data.get("remaining", 0))
            limit = int(data.get("limit", OPERATIONAL_DAILY_LIMIT))
            used = int(data.get("used", 0))
            self._operational_credits_remaining = remaining
            color = self.colors["personal"] if remaining <= 0 else self.colors["muted"]
            label.configure(
                text=f"Avisos operativos restantes hoy: {remaining}/{limit} (usados {used})",
                foreground=color,
            )
        except Exception:
            self._operational_credits_remaining = None
            label.configure(
                text=f"Avisos operativos restantes hoy: -/{OPERATIONAL_DAILY_LIMIT}",
                foreground=self.colors["muted"],
            )

    def _ensure_operational_credit_available(self) -> bool:
        if (self.alert_category_var.get() or "").strip().upper() != "OPERATIONAL":
            return True
        self._refresh_operational_credits()
        if self._operational_credits_remaining == 0:
            messagebox.showerror("Límite diario", OPERATIONAL_LIMIT_MESSAGE)
            return False
        return True

    def _show_async_error(self, title: str, message: str) -> None:
        self.root.after(0, lambda: messagebox.showerror(title, message))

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
        self._enforce_payload_limit()
        self._update_payload_bytes()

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

        channel_meta = {
            "lan": ("☑️ 🌐 SOLO LAN", "◻️ Solo LAN", "LanChannelActive.TButton"),
            "fcm": ("☑️ ☁️ SOLO FCM", "◻️ Solo FCM", "FcmChannelActive.TButton"),
            "both": ("☑️ ⚡ LAN + FCM (HÍBRIDO)", "◻️ LAN + FCM", "BothChannelActive.TButton"),
        }

        for key, button in self._channel_buttons.items():
            active_text, inactive_text, active_style = channel_meta.get(key, ("", "", "ChannelInactive.TButton"))
            if key in {"fcm", "both"} and not fcm_allowed:
                button.configure(state="disabled", text=inactive_text, style="ChannelInactive.TButton")
                continue
            button.configure(state="normal")
            if key == active:
                button.configure(text=active_text, style=active_style)
            else:
                button.configure(text=inactive_text, style="ChannelInactive.TButton")

        # Actualizar dinámicamente el estado en las tarjetas de roles
        lan_card_str = "🟢 Vía LAN: ACTIVA" if enable_lan else "⚪ Vía LAN: Inactiva"
        fcm_card_str = "☁️ Vía FCM: ACTIVA" if (enable_fcm and fcm_allowed) else "⚪ Vía FCM: Inactiva"
        if getattr(self, "_role_card_status_labels", None):
            for lan_lbl, fcm_lbl in self._role_card_status_labels:
                lan_lbl.configure(text=lan_card_str)
                fcm_lbl.configure(text=fcm_card_str)

    def _sync_mode_toggles(self) -> None:
        if getattr(self, "lan_status_label", None):
            if self.enable_lan_var.get():
                text = "🟢 Red Local LAN: Activa"
                color = self.colors["success"]
            else:
                text = "⚪ Red Local LAN: Inactiva"
                color = self.colors["muted"]
            self.lan_status_label.configure(text=text, foreground=color)
        if getattr(self, "fcm_status_label", None):
            if not self._fcm_available:
                text = "⚠️ FCM NO DISPONIBLE (ver credenciales)"
                color = self.colors["warning"]
            elif self.enable_fcm_var.get():
                text = "☁️ Notificaciones Nube FCM: Activas"
                color = self.colors["accent"]
            else:
                text = "⚪ Notificaciones Nube FCM: Inactivas"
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
        for widget in getattr(self, "_lan_port_entries", []):
            if widget is not None:
                try:
                    widget.configure(state=state)
                except Exception:
                    pass
        if getattr(self, "_broadcast_entry", None) is not None:
            try:
                self._broadcast_entry.configure(state=state)
            except Exception:
                pass
        self._update_detected_broadcast()
        self._enforce_payload_limit()
        self._update_payload_bytes()
        self._sync_mode_toggles()
        self._sync_channel_buttons()

    def _toggle_fcm(self) -> None:
        enabled = self.enable_fcm_var.get()
        state = "normal" if enabled else "disabled"
        for widget in getattr(self, "_topic_entries", []):
            if widget is not None:
                try:
                    widget.configure(state=state)
                except Exception:
                    pass
        for widget in (getattr(self, "_credentials_entry", None), getattr(self, "_browse_button", None)):
            if widget is not None:
                try:
                    widget.configure(state=state)
                except Exception:
                    pass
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
            with urlopen(request, timeout=20) as response:
                body = response.read().decode("utf-8")
        except HTTPError as exc:
            raw = exc.read().decode("utf-8") if exc.fp else ""
            message = raw or str(exc)
            raise RuntimeError(message) from exc
        except URLError as exc:
            if isinstance(exc.reason, socket.timeout):
                raise RuntimeError("TIMEOUT_ERROR") from exc
            err_str = str(exc.reason)
            if "113" in err_str or "111" in err_str or "refused" in err_str.lower() or "unreachable" in err_str.lower():
                if "127.0.0.1" not in base_url and "localhost" not in base_url:
                    fallback_url = "http://127.0.0.1:8000"
                    self.api_base_url_var.set(fallback_url)
                    url = f"{fallback_url}{path}"
                    try:
                        req_retry = Request(url, data=data, method=method, headers=headers)
                        with urlopen(req_retry, timeout=5) as resp_retry:
                            body_retry = resp_retry.read().decode("utf-8")
                            return json.loads(body_retry) if body_retry else {}
                    except Exception:
                        pass
            raise RuntimeError(f"No se pudo conectar a la API: {exc.reason}") from exc
        except socket.timeout:
            raise RuntimeError("TIMEOUT_ERROR")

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
        payload.update(self._build_alert_metadata())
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

        # Sincronización autónoma con Nube PHP si la casilla está marcada
        if hasattr(self, "cloud_schedule_var") and self.cloud_schedule_var.get():
            try:
                target_role = "estudiante" if role_key == "estudiantes" else ("personal" if role_key == "personal" else "familia")
                cloud_url = f"{self._get_api_base_url()}/api/angel_guardian_v2/schedules/cloud"
                cloud_payload = {
                    "title": self.title_var.get().strip(),
                    "message": self._get_message_text().strip(),
                    "category": self._get_current_category_key(),
                    "targets": [target_role],
                    "send_at": self._parse_schedule_datetime().strftime("%Y-%m-%d %H:%M:%S")
                }
                req = Request(cloud_url, data=json.dumps(cloud_payload).encode('utf-8'), headers={"Content-Type": "application/json"}, method="POST")
                with urlopen(req, timeout=10) as resp:
                    res_json = json.loads(resp.read().decode('utf-8'))
                    if res_json.get("status") == "success":
                        messagebox.showinfo("Programación Nube", f"✅ Alerta programada para [{label}] exitosamente en la Nube PHP.\n\nSe enviará automáticamente a las HH:MM hs aunque apagues esta PC.")
            except Exception as e:
                logging.warning("Error enviando alerta programada a la Nube PHP: %s", e)

        logging.getLogger(__name__).info("Envio programado para %s.", label)
        self._refresh_schedules(silent=True)
        self._refresh_operational_credits()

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

        # Sincronización autónoma con Nube PHP si la casilla está marcada
        if hasattr(self, "cloud_schedule_var") and self.cloud_schedule_var.get():
            try:
                cloud_url = f"{self._get_api_base_url()}/api/angel_guardian_v2/schedules/cloud"
                cloud_payload = {
                    "title": self.title_var.get().strip(),
                    "message": self._get_message_text().strip(),
                    "category": self._get_current_category_key(),
                    "targets": ["estudiante", "personal", "familia"],
                    "send_at": self._parse_schedule_datetime().strftime("%Y-%m-%d %H:%M:%S")
                }
                req = Request(cloud_url, data=json.dumps(cloud_payload).encode('utf-8'), headers={"Content-Type": "application/json"}, method="POST")
                with urlopen(req, timeout=10) as resp:
                    res_json = json.loads(resp.read().decode('utf-8'))
                    if res_json.get("status") == "success":
                        messagebox.showinfo("Programación 100% Nube", f"✅ Alerta programada exitosamente en la Nube PHP.\n\nSe enviará automáticamente el {cloud_payload['send_at']} a los celulares aunque apagues esta PC.")
            except Exception as e:
                logging.warning("Error enviando alerta programada a la Nube PHP: %s", e)

        logging.getLogger(__name__).info("Envio programado para todos los roles.")
        self._refresh_schedules(silent=True)
        self._refresh_operational_credits()

    def _send_global_all_clear(self) -> None:
        confirm = messagebox.askyesno(
            "Finalizar Crisis Global",
            "¿Está seguro de enviar la señal de FIN DE CRISIS a todas las Apps móviles de la institución?\n\nEsto apagará las sirenas y cerrará el panel táctico en todos los dispositivos.",
        )
        if not confirm:
            return

        try:
            response = self._api_request("POST", "/api/v1/trigger_global_all_clear", {})
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return

        if response.get("status") == "success":
            messagebox.showinfo("Crisis Finalizada", "Se ha enviado la señal de Fin de Crisis a toda la institución.")
        else:
            messagebox.showerror("Error", response.get("message", "No se pudo finalizar la crisis"))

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

        future_items = []

        for schedule in items:
            schedule_id = schedule.get("schedule_id")
            status = schedule.get("status", "")

            send_at = self._format_timestamp_local(schedule.get("send_at", ""))
            title = schedule.get("title", "")
            targets = self._format_schedule_targets(schedule)
            tag = ""
            if status in {"expired", "failed"}:
                tag = "error"
            elif status == "sent":
                tag = "sent"
            elif status == "scheduled":
                tag = "scheduled"

            if tag:
                tree.insert("", "end", values=(schedule_id, status, send_at, targets, title), tags=(tag,))
            else:
                tree.insert("", "end", values=(schedule_id, status, send_at, targets, title))

            if status == "scheduled":
                future_items.append(schedule)

        # Ordenar envíos futuros por fecha cronológica más cercana
        future_items.sort(key=lambda x: x.get("send_at", ""))

        # Actualizar Panel Lateral (Radar de Programaciones Futuras)
        if hasattr(self, "future_schedules_text") and self.future_schedules_text is not None:
            self.future_schedules_text.configure(state="normal")
            self.future_schedules_text.delete("1.0", "end")

            if not future_items:
                self.future_schedules_text.insert("1.0", "No hay envíos futuros pendientes de ejecución.")
            else:
                out = []
                for idx, item in enumerate(future_items, 1):
                    s_id = item.get("schedule_id")
                    t_title = item.get("title", "Sin título")
                    s_at_local = self._format_timestamp_local(item.get("send_at", ""))
                    t_targets = self._format_schedule_targets(item)

                    out.append(
                        f"========================================\n"
                        f"📌 PRÓXIMO ENVIÓ #{idx} (ID: #{s_id})\n"
                        f"----------------------------------------\n"
                        f"• Fecha/Hora: {s_at_local}\n"
                        f"• Título: {t_title}\n"
                        f"• Canales/Destinos: {t_targets}\n"
                    )
                self.future_schedules_text.insert("1.0", "\n".join(out))

            self.future_schedules_text.configure(state="disabled")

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
        self._refresh_operational_credits()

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
        self._refresh_operational_credits()

    def _build_current_config(self) -> AppConfig:
        enable_lan = self.config.enable_lan
        enable_fcm = self.config.enable_fcm
        message = self.message_text.get("1.0", "end").strip() or self.config.default_message
        if self.use_default_title_var.get():
            default_title = self.config.default_title
        else:
            default_title = self.title_var.get().strip() or self.config.default_title
        data = self.config.to_dict()
        data.update(
            {
                "fcm_topic_students": self.config.fcm_topic_students,
                "fcm_topic_staff": self.config.fcm_topic_staff,
                "fcm_topic_families": self.config.fcm_topic_families,
                "lan_port_estudiante": self.config.lan_port_estudiante,
                "lan_port_personal": self.config.lan_port_personal,
                "lan_port_familiar": self.config.lan_port_familiar,
                "broadcast_address": self.broadcast_var.get().strip() or self.config.broadcast_address,
                "firebase_credentials_path": self.credentials_var.get().strip()
                or self.config.firebase_credentials_path,
                "api_base_url": self.api_base_url_var.get().strip() or self.config.api_base_url,
                "default_event_id": self.event_id_var.get().strip() or self.config.default_event_id,
                "default_title": default_title,
                "default_message": message,
                "enable_lan": enable_lan,
                "enable_fcm": enable_fcm,
                "low_resource_mode": self.low_resource_var.get(),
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

    def _build_alert_metadata(self) -> dict:
        category = (self.alert_category_var.get() or "OPERATIONAL").strip().upper()
        if category not in {"EMERGENCY", "OPERATIONAL", "SIMULACRO"}:
            category = "OPERATIONAL"
            self.alert_category_var.set(category)
        sender_name = "Servidor Central"
        sender_role = "Administración"
        return {
            "category": category,
            "sender_name": sender_name,
            "senderName": sender_name,
            "sender_role": sender_role,
            "senderRole": sender_role,
        }

    def _after_send(self) -> None:
        if self._event_id_auto:
            self._set_event_id(generate_event_id(), auto=True)
        self._refresh_operational_credits()

    def _build_send_payload(
        self,
        title: str,
        message: str,
        topics: list[str],
        lan_ports: list[int],
        send_lan: bool,
        send_fcm: bool,
        message_id: str | None = None,
    ) -> dict:
        payload = {
            "title": title,
            "body": message,
            "message": message,
            "message_id": message_id,
            "sendLAN": bool(send_lan),
            "sendFCM": bool(send_fcm),
        }
        payload.update(self._build_alert_metadata())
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
        if not self._ensure_operational_credit_available():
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
                message_id=alert.event_id,
            )
            try:
                results = self._send_alert_via_api(payload)
                logging.getLogger(__name__).info("Resultado de envio (%s) [API]: %s", label, results)
            except Exception as exc:
                if "TIMEOUT_ERROR" in str(exc):
                    self._show_async_error(
                        "Servidor saturado",
                        "El servidor esta tardando demasiado en responder debido a la red. "
                        "Es muy probable que la alerta ya haya sido enviada exitosamente.\n\n"
                        "Por seguridad, no se realizara un reintento automatico para evitar duplicados. "
                        "Verifique la pestaña de Actividad."
                    )
                    logging.getLogger(__name__).warning("Envio (%s): Timeout de API detectado. Se cancela fallback para evitar duplicados.", label)
                    return

                if OPERATIONAL_LIMIT_MESSAGE in str(exc) or OPERATIONAL_LIMIT_PREFIX in str(exc):
                    self._show_async_error("Límite diario", str(exc))
                    logging.getLogger(__name__).warning("Envio cancelado: %s", exc)
                    return
                if (self.alert_category_var.get() or "").strip().upper() == "OPERATIONAL":
                    self._show_async_error(
                        "API requerida",
                        "Los avisos operativos deben pasar por la API para validar el límite diario.",
                    )
                    logging.getLogger(__name__).warning(
                        "Envio operativo cancelado: API no disponible para validar creditos (%s).",
                        exc,
                    )
                    return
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
                    alert_metadata=self._build_alert_metadata(),
                )
                logging.getLogger(__name__).info("Resultado de envio (%s) [LOCAL]: %s", label, results)

        self._run_action_in_background(f"Envio {label}", worker, on_done=self._after_send)

    def _update_smart_send_button(self) -> None:
        p = self.target_personal_var.get()
        e = self.target_estudiantes_var.get()
        f = self.target_familiar_var.get()

        # Actualizar aspecto táctil y colores de las tarjetas de selección
        if getattr(self, "_target_toggle_buttons", None):
            btn_p = self._target_toggle_buttons.get("personal")
            if btn_p:
                btn_p.configure(
                    text="☑️ 💼 PERSONAL" if p else "◻️ 💼 Personal",
                    style="Personal.TButton" if p else "ChannelInactive.TButton"
                )
            btn_e = self._target_toggle_buttons.get("estudiantes")
            if btn_e:
                btn_e.configure(
                    text="☑️ 🎓 ESTUDIANTES" if e else "◻️ 🎓 Estudiantes",
                    style="Estudiante.TButton" if e else "ChannelInactive.TButton"
                )
            btn_f = self._target_toggle_buttons.get("familiar")
            if btn_f:
                btn_f.configure(
                    text="☑️ 👨‍👩‍👧 FAMILIA" if f else "◻️ 👨‍👩‍👧 Familia",
                    style="Familiar.TButton" if f else "ChannelInactive.TButton"
                )

        active_cat = (self.alert_category_var.get() or "OPERATIONAL").strip().upper()
        if active_cat == "EMERGENCY":
            verb = "🔴 DISPARAR EMERGENCIA A"
            btn_style = "EmergencyActive.TButton"
        elif active_cat == "SIMULACRO":
            verb = "🟣 INICIAR SIMULACRO EN"
            btn_style = "SimulacroActive.TButton"
        else:
            verb = "🟠 EMITIR AVISO OPERATIVO A"
            btn_style = "OperationalActive.TButton"

        count = sum([p, e, f])
        if count == 3:
            label = f"{verb} TODOS LOS ROLES (3/3)"
            sched_label = "Programar Envío para Todos los Roles (3/3)"
        elif count == 2:
            names = []
            if p: names.append("Personal")
            if e: names.append("Estudiantes")
            if f: names.append("Familia")
            label = f"{verb} {' Y '.join(names).upper()} (2/3)"
            sched_label = f"Programar Envío a {' y '.join(names)} (2/3)"
        elif count == 1:
            if p: name = "PERSONAL"
            elif e: name = "ESTUDIANTES"
            else: name = "FAMILIAS Y TUTORES"
            label = f"{verb} {name} (1/3)"
            sched_label = f"Programar Envío a {name.title()} (1/3)"
        else:
            label = "⚠️ SELECCIONE AL MENOS 1 DESTINATARIO"
            sched_label = "⚠️ Seleccione destinatarios para programar"

        if hasattr(self, "smart_send_button"):
            self.smart_send_button.configure(text=label, style=btn_style if count > 0 else "Ghost.TButton")
            if count == 0:
                self.smart_send_button.configure(state="disabled")
            elif not getattr(self, "_action_in_progress", False):
                self.smart_send_button.configure(state="normal")

        if hasattr(self, "smart_schedule_button"):
            self.smart_schedule_button.configure(text=sched_label)
            if count == 0:
                self.smart_schedule_button.configure(state="disabled")
            elif not getattr(self, "_action_in_progress", False):
                self.smart_schedule_button.configure(state="normal")

    def _send_smart_alert(self) -> None:
        if self._action_in_progress:
            return
        try:
            current_config = self._build_current_config()
        except ValueError:
            return
        if not self._ensure_operational_credit_available():
            return

        p = self.target_personal_var.get()
        e = self.target_estudiantes_var.get()
        f = self.target_familiar_var.get()

        if not any([p, e, f]):
            messagebox.showwarning("Selección Requerida", "Seleccione al menos un rol destinatario para enviar la alerta.")
            return

        alert = self._build_alert()
        send_lan = self.enable_lan_var.get()
        send_fcm = self.enable_fcm_var.get()

        topics = []
        ports = []
        selected_names = []

        if p:
            topics.append(current_config.fcm_topic_staff)
            ports.append(current_config.lan_port_personal)
            selected_names.append("Personal")
        if e:
            topics.append(current_config.fcm_topic_students)
            ports.append(current_config.lan_port_estudiante)
            selected_names.append("Estudiantes")
        if f:
            topics.append(current_config.fcm_topic_families)
            ports.append(current_config.lan_port_familiar)
            selected_names.append("Familia")

        label_str = ", ".join(selected_names)

        def worker() -> None:
            logging.getLogger(__name__).info("Iniciando envío de alertas para: %s...", label_str)
            payload = self._build_send_payload(
                title=alert.title,
                message=alert.message,
                topics=topics,
                lan_ports=ports,
                send_lan=send_lan,
                send_fcm=send_fcm,
                message_id=alert.event_id,
            )
            try:
                results = self._send_alert_via_api(payload)
                logging.getLogger(__name__).info("Resultado de envío (%s) [API]: %s", label_str, results)
            except Exception as exc:
                if "TIMEOUT_ERROR" in str(exc):
                    self._show_async_error(
                        "Servidor saturado",
                        "El servidor está tardando demasiado en responder debido a la red. "
                        "Es muy probable que la alerta ya haya sido enviada exitosamente.\n\n"
                        "Por seguridad, no se realizará un reintento automático para evitar duplicados. "
                        "Verifique la pestaña de Actividad."
                    )
                    logging.getLogger(__name__).warning("Envío (%s): Timeout de API detectado.", label_str)
                    return

                if OPERATIONAL_LIMIT_MESSAGE in str(exc) or OPERATIONAL_LIMIT_PREFIX in str(exc):
                    self._show_async_error("Límite diario", str(exc))
                    logging.getLogger(__name__).warning("Envío cancelado: %s", exc)
                    return
                if (self.alert_category_var.get() or "").strip().upper() == "OPERATIONAL":
                    self._show_async_error(
                        "API requerida",
                        "Los avisos operativos deben pasar por la API para validar el límite diario.",
                    )
                    logging.getLogger(__name__).warning(
                        "Envío operativo cancelado: API no disponible para validar créditos (%s).", exc
                    )
                    return
                logging.getLogger(__name__).warning("API no disponible, fallback a envío local (%s).", exc)
                results = dispatch_alert(
                    alert,
                    current_config,
                    send_lan=send_lan,
                    send_fcm=send_fcm,
                    topics=topics,
                    lan_ports=ports,
                    alert_metadata=self._build_alert_metadata(),
                )
                logging.getLogger(__name__).info("Resultado de envío (%s) [LOCAL]: %s", label_str, results)

        def on_done():
            self._after_send()
            channel_str = "LAN + FCM" if (send_lan and send_fcm) else ("LAN" if send_lan else ("FCM" if send_fcm else "Ninguno"))
            messagebox.showinfo(
                "✅ Transmisión Enviada",
                f"🚀 Alerta enviada con éxito en vivo.\n\n"
                f"📌 Título: {alert.title}\n"
                f"📡 Canal: {channel_str}\n"
                f"👥 Destinatarios: {label_str}\n\n"
                f"ID Evento: {alert.event_id}",
                parent=self.root,
            )

        self._run_action_in_background(f"Envío {label_str}", worker, on_done=on_done)

    def _schedule_smart_alert(self) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        p = self.target_personal_var.get()
        e = self.target_estudiantes_var.get()
        f = self.target_familiar_var.get()

        if not any([p, e, f]):
            messagebox.showwarning("Selección Requerida", "Seleccione al menos un rol destinatario para programar la alerta.")
            return

        alert = self._build_alert()
        topics = []
        ports = []
        selected_names = []

        if p:
            topics.append(current_config.fcm_topic_staff)
            ports.append(current_config.lan_port_personal)
            selected_names.append("Personal")
        if e:
            topics.append(current_config.fcm_topic_students)
            ports.append(current_config.lan_port_estudiante)
            selected_names.append("Estudiantes")
        if f:
            topics.append(current_config.fcm_topic_families)
            ports.append(current_config.lan_port_familiar)
            selected_names.append("Familia")

        label_str = ", ".join(selected_names)
        send_all = (len(topics) == 3)

        try:
            payload = self._build_schedule_payload(topics, ports, send_all=send_all)
        except ValueError as exc:
            messagebox.showerror("Programación inválida", str(exc))
            return

        try:
            response = self._api_request("POST", "/api/schedules", payload)
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return

        if response.get("status") != "success":
            messagebox.showerror("API", response.get("message", "No se pudo programar el envío"))
            return

        logging.getLogger(__name__).info("Envío programado para %s.", label_str)
        self._refresh_schedules(silent=True)
        self._refresh_operational_credits()
        messagebox.showinfo(
            "⏰ Envío Programado Exitoso",
            f"La alerta se ha programado correctamente.\n\n"
            f"📌 Título: {alert.title}\n"
            f"👥 Destinatarios: {label_str}\n"
            f"📅 Fecha/Hora: {self.schedule_date_var.get()} {self.schedule_time_var.get()}",
            parent=self.root,
        )

    def _send_alert_all(self) -> None:
        if self._action_in_progress:
            return
        try:
            current_config = self._build_current_config()
        except ValueError:
            return
        if not self._ensure_operational_credit_available():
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
                message_id=alert.event_id,
            )
            try:
                results = self._send_alert_via_api(payload)
                logging.getLogger(__name__).info("Resultado de envio (todos) [API]: %s", results)
            except Exception as exc:
                if "TIMEOUT_ERROR" in str(exc):
                    self._show_async_error(
                        "Servidor saturado",
                        "El servidor esta tardando demasiado en responder debido a la red. "
                        "Es muy probable que la alerta ya haya sido enviada exitosamente.\n\n"
                        "Por seguridad, no se realizara un reintento automatico para evitar duplicados. "
                        "Verifique la pestaña de Actividad."
                    )
                    logging.getLogger(__name__).warning("Envio (todos): Timeout de API detectado. Se cancela fallback para evitar duplicados.")
                    return

                if OPERATIONAL_LIMIT_MESSAGE in str(exc) or OPERATIONAL_LIMIT_PREFIX in str(exc):
                    self._show_async_error("Límite diario", str(exc))
                    logging.getLogger(__name__).warning("Envio cancelado: %s", exc)
                    return
                if (self.alert_category_var.get() or "").strip().upper() == "OPERATIONAL":
                    self._show_async_error(
                        "API requerida",
                        "Los avisos operativos deben pasar por la API para validar el límite diario.",
                    )
                    logging.getLogger(__name__).warning(
                        "Envio operativo cancelado: API no disponible para validar creditos (%s).",
                        exc,
                    )
                    return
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
                    alert_metadata=self._build_alert_metadata(),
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
        ttk.Label(api_frame, text="URL usada para programar envíos y consultar estado.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 6)
        )
        ttk.Label(api_frame, text="API URL").grid(row=2, column=0, sticky="w")
        self._api_url_entry = ttk.Entry(api_frame, textvariable=self.api_base_url_var)
        self._api_url_entry.grid(row=3, column=0, columnspan=2, sticky="ew")

        btn_detect_local = ttk.Button(api_frame, text="📡 Usar Localhost (127.0.0.1)", style="Ghost.TButton", command=self._fill_local_ip_api)
        btn_detect_local.grid(row=3, column=2, sticky="w", padx=(8, 0))
        api_frame.columnconfigure(0, weight=1)

    def _fill_local_ip_api(self) -> None:
        self.api_base_url_var.set("http://127.0.0.1:8000")
        if hasattr(self, "config") and self.config:
            self.config.api_base_url = "http://127.0.0.1:8000"
            try:
                save_config(self.config, Path(self.config_path))
            except Exception:
                pass
        self._set_status("URL de API interna configurada automáticamente a http://127.0.0.1:8000")
        messagebox.showinfo("API Local Configurada", "Se ha establecido la URL de API interna en http://127.0.0.1:8000 exitosamente.")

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

        low_res_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        low_res_frame.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        ttk.Label(low_res_frame, text="⚡ Modo de Bajos Recursos (Rendimiento)", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            low_res_frame,
            text="Optimiza el servidor para Netbooks del Gobierno / PCs con 4GB de RAM.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))

        ttk.Checkbutton(
            low_res_frame,
            text="Activar Modo Bajos Recursos (Reduce uso de CPU, RAM y socket)",
            variable=self.low_resource_var,
        ).grid(row=2, column=0, columnspan=3, sticky="w")
        low_res_frame.columnconfigure(0, weight=1)

        actions_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        actions_frame.grid(row=6, column=0, columnspan=3, sticky="ew")
        ttk.Button(actions_frame, text="Guardar configuracion", style="Accent.TButton", command=self._save_config).pack(
            side="left", fill="x", expand=True
        )
        ttk.Button(actions_frame, text="Cargar configuracion", style="Ghost.TButton", command=self._load_config).pack(
            side="left", fill="x", expand=True, padx=(10, 0)
        )

        backup_frame = ttk.Frame(frame, padding=12, style="Card.TFrame")
        backup_frame.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        ttk.Label(backup_frame, text="Respaldo de Base de Datos Local", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(
            backup_frame,
            text="Exporta e importa copias de seguridad de la base de datos (app.db).",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))

        btn_box = ttk.Frame(backup_frame)
        btn_box.grid(row=2, column=0, columnspan=3, sticky="ew")
        ttk.Button(btn_box, text="📥 Exportar Respaldo (.db)", style="Ghost.TButton", command=self._export_db_backup).pack(side="left", fill="x", expand=True, padx=(0, 5))
        ttk.Button(btn_box, text="📤 Importar / Restaurar (.db)", style="Ghost.TButton", command=self._import_db_backup).pack(side="left", fill="x", expand=True, padx=(5, 0))
        backup_frame.columnconfigure(0, weight=1)

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        self._update_fcm_availability()
        self._toggle_lan()
        self._toggle_fcm()
        self._update_detected_broadcast()

    def _export_db_backup(self) -> None:
        from pathlib import Path
        db_path = Path("app.db")
        if not db_path.exists():
            messagebox.showerror("Error", "No se encontró el archivo de la base de datos 'app.db'.")
            return
        default_name = f"respaldo_angel_guardian_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        dest_path = filedialog.asksaveasfilename(
            title="Exportar Respaldo de Base de Datos",
            initialfile=default_name,
            defaultextension=".db",
            filetypes=[("Base de datos SQLite", "*.db"), ("Todos los archivos", "*.*")]
        )
        if dest_path:
            try:
                shutil.copy2(db_path, dest_path)
                messagebox.showinfo("Respaldo Guardado", f"Copia de seguridad guardada exitosamente en:\n{dest_path}")
            except Exception as e:
                messagebox.showerror("Error de Exportación", f"No se pudo guardar el respaldo: {e}")

    def _import_db_backup(self) -> None:
        from pathlib import Path
        src_path = filedialog.askopenfilename(
            title="Importar / Restaurar Base de Datos",
            filetypes=[("Base de datos SQLite", "*.db"), ("Todos los archivos", "*.*")]
        )
        if not src_path:
            return
        confirm = messagebox.askyesno(
            "Confirmar Restauración",
            "⚠️ ¿Está seguro de restaurar este respaldo?\n\nEsto sobrescribirá la base de datos local actual con los datos del respaldo seleccionado.\n\n¿Desea continuar?"
        )
        if confirm:
            try:
                db_path = Path("app.db")
                shutil.copy2(src_path, db_path)
                messagebox.showinfo("Restauración Completada", "La base de datos fue restaurada exitosamente.\n\nSe recomienda reiniciar el servidor para aplicar los cambios.")
            except Exception as e:
                messagebox.showerror("Error de Restauración", f"No se pudo restaurar la base de datos: {e}")


def run_gui(config: AppConfig, config_path: str, api_base_url: str | None = None) -> None:
    root = tk.Tk()
    AlertGui(root, config, config_path, api_base_url=api_base_url)
    root.mainloop()
