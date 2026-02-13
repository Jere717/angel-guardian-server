from __future__ import annotations

import logging
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from app.config import AppConfig, load_config, save_config
from app.dispatcher import dispatch_alert
from app.logging_utils import configure_logging
from app.models import AlertPayload, generate_event_id
from app.services.fcm import FcmSender

TITLE_LIMIT = 60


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
    def __init__(self, root: tk.Tk, config: AppConfig, config_path: str) -> None:
        self.root = root
        self.config = config
        self.config_path = config_path

        self._init_vars()
        self._build_styles()
        self._build_layout()
        self._populate_from_config()
        self._configure_logging()

    def _init_vars(self) -> None:
        self.event_id_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.topic_var = tk.StringVar()
        self.lan_port_var = tk.StringVar()
        self.broadcast_var = tk.StringVar()
        self.credentials_var = tk.StringVar()
        self.enable_lan_var = tk.BooleanVar(value=True)
        self.enable_fcm_var = tk.BooleanVar(value=True)
        self.use_default_title_var = tk.BooleanVar(value=True)
        self._title_updating = False
        self._event_id_auto = True
        self._event_id_updating = False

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

        self.root.configure(background=self.colors["bg"])

    def _build_layout(self) -> None:
        header = tk.Canvas(self.root, height=96, highlightthickness=0, bg=self.colors["bg"])
        header.pack(fill="x")
        header.bind("<Configure>", self._draw_header)
        self.header = header

        main = ttk.Frame(self.root, padding=18, style="Main.TFrame")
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

        log_frame = ttk.Frame(main, padding=18, style="Card.TFrame")
        log_frame.grid(row=1, column=0, columnspan=2, sticky="nsew")
        main.rowconfigure(1, weight=0)
        self._build_log(log_frame)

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
        ttk.Label(title_header, text=f"Titulo (max {TITLE_LIMIT} caracteres)").pack(side="left")
        self.title_count_label = ttk.Label(title_header, text=f"0/{TITLE_LIMIT}", style="Muted.TLabel")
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

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=0)
        frame.rowconfigure(8, weight=1)

        self.title_var.trace_add("write", self._on_title_change)
        self.event_id_var.trace_add("write", self._on_event_id_change)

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

    def _configure_logging(self) -> None:
        handler = TkLogHandler(self.log_text)
        configure_logging(handler=handler)
        logging.getLogger(__name__).info("Interfaz grafica lista.")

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
        self.topic_var.set(self.config.fcm_topic)
        self.lan_port_var.set(str(self.config.lan_port))
        self.broadcast_var.set(self.config.broadcast_address)
        self.credentials_var.set(self.config.firebase_credentials_path)
        self.enable_lan_var.set(self.config.enable_lan)
        self.enable_fcm_var.set(self.config.enable_fcm)
        self.use_default_title_var.set(True)

        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", self.config.default_message)
        self._toggle_lan()
        self._toggle_fcm()
        self._toggle_title()

    def _generate_event_id(self) -> None:
        self._set_event_id(generate_event_id(), auto=True)

    def _on_title_change(self, *_: object) -> None:
        if self._title_updating:
            return
        self._title_updating = True
        value = self.title_var.get()
        if len(value) > TITLE_LIMIT:
            value = value[:TITLE_LIMIT]
            self.title_var.set(value)
        self.title_count_label.configure(text=f"{len(value)}/{TITLE_LIMIT}")
        self._title_updating = False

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

    def _toggle_lan(self) -> None:
        state = "normal" if self.enable_lan_var.get() else "disabled"
        for widget in (self._lan_port_entry, self._broadcast_entry):
            widget.configure(state=state)

    def _toggle_fcm(self) -> None:
        enabled = self.enable_fcm_var.get()
        state = "normal" if enabled else "disabled"
        for widget in (self._topic_entry, self._credentials_entry, self._browse_button):
            widget.configure(state=state)

    def _update_fcm_availability(self) -> None:
        sender = FcmSender(self.config.firebase_credentials_path, self.config.fcm_topic)
        if not sender.is_available():
            self.enable_fcm_var.set(False)
            self.fcm_check.configure(state="disabled")
            self._topic_entry.configure(state="disabled")
            self._credentials_entry.configure(state="disabled")
            self._browse_button.configure(state="disabled")

    def _build_current_config(self) -> AppConfig:
        enable_lan = self.enable_lan_var.get()
        enable_fcm = self.enable_fcm_var.get()
        lan_port = self._resolve_port(enable_lan)
        message = self.message_text.get("1.0", "end").strip() or self.config.default_message
        if self.use_default_title_var.get():
            default_title = self.config.default_title
        else:
            default_title = self.title_var.get().strip() or self.config.default_title
        data = self.config.to_dict()
        data.update(
            {
                "fcm_topic": self.topic_var.get().strip() or self.config.fcm_topic,
                "lan_port": lan_port,
                "broadcast_address": self.broadcast_var.get().strip() or self.config.broadcast_address,
                "firebase_credentials_path": self.credentials_var.get().strip()
                or self.config.firebase_credentials_path,
                "default_event_id": self.event_id_var.get().strip() or self.config.default_event_id,
                "default_title": default_title,
                "default_message": message,
                "enable_lan": enable_lan,
                "enable_fcm": enable_fcm,
            }
        )
        return AppConfig.from_dict(data)

    def _resolve_port(self, enforce: bool) -> int:
        raw_port = self.lan_port_var.get().strip()
        if not raw_port:
            return self.config.lan_port
        if not raw_port.isdigit():
            if enforce:
                messagebox.showerror("Puerto invalido", "El puerto LAN debe ser numerico.")
                raise ValueError("Puerto LAN invalido")
            return self.config.lan_port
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

    def _send_alert(self) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError:
            return

        alert = self._build_alert()
        logging.getLogger(__name__).info("Iniciando envio de alertas...")
        results = dispatch_alert(
            alert,
            current_config,
            send_lan=current_config.enable_lan,
            send_fcm=current_config.enable_fcm,
        )
        logging.getLogger(__name__).info("Resultado de envio: %s", results)
        if self._event_id_auto:
            self._set_event_id(generate_event_id(), auto=True)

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
        self._topic_entry = None
        self._credentials_entry = None
        self._browse_button = None
        self._lan_port_entry = None
        self._broadcast_entry = None

        ttk.Label(frame, text="Canales y configuracion", style="Section.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frame, text="Controla LAN, FCM y credenciales.", style="Muted.TLabel").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(0, 12)
        )

        self.lan_check = ttk.Checkbutton(
            frame, text="Enviar por LAN", variable=self.enable_lan_var, command=self._toggle_lan
        )
        self.lan_check.grid(row=2, column=0, columnspan=3, sticky="w")

        ttk.Label(frame, text="Puerto LAN").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self._lan_port_entry = ttk.Entry(frame, textvariable=self.lan_port_var)
        self._lan_port_entry.grid(row=4, column=0, sticky="ew", padx=(0, 8))

        ttk.Label(frame, text="Broadcast").grid(row=3, column=1, sticky="w", pady=(8, 0))
        self._broadcast_entry = ttk.Entry(frame, textvariable=self.broadcast_var)
        self._broadcast_entry.grid(row=4, column=1, sticky="ew")

        self.fcm_check = ttk.Checkbutton(
            frame, text="Enviar por FCM", variable=self.enable_fcm_var, command=self._toggle_fcm
        )
        self.fcm_check.grid(row=5, column=0, columnspan=3, sticky="w", pady=(12, 0))

        ttk.Label(frame, text="Topic").grid(row=6, column=0, sticky="w", pady=(8, 0))
        self._topic_entry = ttk.Entry(frame, textvariable=self.topic_var)
        self._topic_entry.grid(row=7, column=0, sticky="ew", padx=(0, 8))

        ttk.Label(frame, text="Credenciales (JSON)").grid(row=6, column=1, sticky="w", pady=(8, 0))
        self._credentials_entry = ttk.Entry(frame, textvariable=self.credentials_var)
        self._credentials_entry.grid(row=7, column=1, sticky="ew")
        self._browse_button = ttk.Button(frame, text="Buscar", style="Ghost.TButton", command=self._browse_credentials)
        self._browse_button.grid(row=7, column=2, sticky="ew", padx=(8, 0))

        ttk.Button(frame, text="Enviar alerta", style="Accent.TButton", command=self._send_alert).grid(
            row=8, column=0, columnspan=3, sticky="ew", pady=(18, 8)
        )
        ttk.Button(frame, text="Guardar configuracion", style="Ghost.TButton", command=self._save_config).grid(
            row=9, column=0, columnspan=3, sticky="ew"
        )
        ttk.Button(frame, text="Cargar configuracion", style="Ghost.TButton", command=self._load_config).grid(
            row=10, column=0, columnspan=3, sticky="ew", pady=(6, 0)
        )

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        self._update_fcm_availability()
        self._toggle_lan()
        self._toggle_fcm()


def run_gui(config: AppConfig, config_path: str) -> None:
    root = tk.Tk()
    AlertGui(root, config, config_path)
    root.mainloop()
