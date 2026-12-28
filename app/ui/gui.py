from __future__ import annotations

import json
import logging
import queue
import socket
import sys
import threading
import tkinter as tk
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any, Callable
from zoneinfo import ZoneInfo
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Asegurar que el directorio raíz esté en sys.path para ejecuciones directas
project_root = Path(__file__).resolve().parent.parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from app.config import AppConfig, load_config, load_test_quick_messages, save_config
from app.dispatcher import dispatch_alert
from app.logging_utils import configure_logging
from app.models import AlertPayload, generate_event_id
from app.services.config_backup import export_config_bundle, import_config_bundle
from app.services.database_backup import export_database, import_database
from app.services.system_backup import export_full_system_backup, import_full_system_backup
from app.services.fcm import FcmSender
from app.ui.icons import create_icon, set_icon_color
from app.ui.system_tray import SystemTray
from app.ui.theme import apply_theme
from app.utils import (
    get_user_data_dir,
    load_settings,
    mark_full_system_backup,
    parse_flexible_date,
    read_full_system_backup_at,
    resolve_broadcast_address_with_source,
    get_ip_local,
)

TITLE_LIMIT = 38
MESSAGE_BODY_LIMIT = 500
SCHEDULE_MAX_ITEMS = 30
SCHEDULE_AUTO_REFRESH_SECONDS = 10
READINGS_REFRESH_ACTIVE_SECONDS = 20
READINGS_REFRESH_IDLE_SECONDS = 300
OPERATIONAL_DAILY_LIMIT = 20
OPERATIONAL_LIMIT_MESSAGE = "Límite diario de avisos operativos alcanzado"
OPERATIONAL_LIMIT_PREFIX = "Límite alcanzado para"
ARGENTINA_TIMEZONE = ZoneInfo("America/Argentina/Buenos_Aires")

logger = logging.getLogger(__name__)


def _normalize_dispatch_outcome(
    result: object, *, send_lan: bool, send_fcm: bool
) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {
            "status": "error",
            "channels": {},
            "detail": "La respuesta del despacho no tiene un formato válido.",
        }

    data = result.get("data")
    if not isinstance(data, dict):
        data = result

    channel_results: dict[str, object] = {}
    if send_lan:
        channel_results["LAN"] = data.get("lan")
    if send_fcm:
        channel_results["FCM"] = data.get("fcm")

    channels: dict[str, dict[str, str]] = {}
    for channel, channel_result in channel_results.items():
        if isinstance(channel_result, dict):
            raw_status = str(channel_result.get("status") or "").lower()
            detail = str(channel_result.get("detail") or "")
        elif isinstance(channel_result, str):
            normalized = channel_result.strip().lower()
            raw_status = (
                "success"
                if normalized == "success"
                else "error"
                if normalized.startswith("error") or normalized == "no disponible"
                else "skipped"
            )
            detail = channel_result
        else:
            raw_status = "error"
            detail = "El canal no devolvió un resultado."

        if raw_status not in {"success", "partial", "error"}:
            raw_status = "error"
            detail = detail or "El canal solicitado no confirmó el despacho."
        channels[channel] = {"status": raw_status, "detail": detail}

    api_status = str(result.get("status") or "").lower()
    statuses = [channel["status"] for channel in channels.values()]
    has_success = any(status in {"success", "partial"} for status in statuses)
    has_error = any(status in {"error", "partial"} for status in statuses)
    if api_status == "error" or not statuses or not has_success:
        status = "error"
    elif api_status == "partial" or has_error:
        status = "partial"
    else:
        status = "success"

    detail = str(result.get("message") or result.get("detail") or "")
    return {
        "status": status,
        "channels": channels,
        "message_id": data.get("message_id") or result.get("message_id"),
        "detail": detail,
    }


def _dashboard_error_action(resource: str, error_type: str) -> str:
    if error_type in {"ConnectionRefusedError", "NewConnectionError"}:
        return (
            f"{resource}: conexión rechazada. Confirma que la API esté iniciada, "
            "que host/puerto configurados coincidan y que el Firewall permita el acceso."
        )
    if error_type in {"TimeoutError", "ConnectTimeout", "ReadTimeout", "Timeout"}:
        return (
            f"{resource}: tiempo de espera agotado. Comprueba red, carga del servidor "
            "y reglas de Firewall; vuelve a consultar antes de repetir una escritura."
        )
    if error_type in {"HTTPError", "HTTPException"}:
        return (
            f"{resource}: la API rechazó la consulta. Revisa credenciales, permisos "
            "y compatibilidad de rutas entre versiones."
        )
    if error_type in {"URLError", "ConnectionError", "NameResolutionError"}:
        return (
            f"{resource}: no se pudo resolver o alcanzar el servidor. Revisa URL, DNS, "
            "conectividad y Firewall."
        )
    if "Formato" in error_type or "respuesta" in error_type.lower():
        return (
            f"{resource}: respuesta inesperada. Confirma que la URL apunta a la API Ángel "
            "Guardián y que cliente y servidor sean compatibles."
        )
    return (
        f"{resource}: consulta no disponible ({error_type}). Revisa el registro del servidor "
        "y vuelve a comprobar el estado."
    )


def _hosting_sync_action(health: dict) -> str:
    state = health.get("state")
    status_code = health.get("last_error_code")
    category = health.get("last_error_category")
    if state == "configuration_error" or status_code in {401, 403, 404}:
        return (
            "Solución: verificar HOSTING_BASE_URL, la ruta /api/angel_guardian_v2 "
            "y que HOSTING_API_KEY coincida con la clave del hosting."
        )
    if state == "rate_limited" or status_code == 429:
        return (
            "Solución: no fuerces reintentos; respeta la espera indicada y revisa "
            "los límites del hosting."
        )
    if state == "degraded":
        return (
            "Solución: comprobar Internet, DNS, certificado HTTPS y Firewall. "
            "Las tareas no confirmadas se conservan para reintento automático."
        )
    if state == "response_error" or category == "invalid_response":
        return (
            "Solución: comprobar que la URL responda JSON con el contrato esperado "
            "y que la API PHP esté actualizada."
        )
    if state == "local_error" or category == "local_processing":
        return (
            "Solución: revisar el registro local y PostgreSQL. Los elementos no "
            "procesados no deben marcarse como confirmados."
        )
    if state in {"worker_stopped", "stopped"}:
        return "Solución: revisar el registro de inicio y reiniciar el servidor de forma controlada."
    if state == "disabled":
        return "La sincronización está desactivada en configuración; habilítala si es necesaria."
    return ""


class TkLogHandler(logging.Handler):
    def __init__(self, text_widget: tk.Text) -> None:
        super().__init__()
        self.text_widget = text_widget
        self._queue: queue.Queue[str] = queue.Queue(maxsize=5000)
        self._closed = False
        self._poll_ms = 100
        self._after_id: str | None = None
        self._dropped_count = 0
        self._drop_lock = threading.Lock()
        self._schedule_drain()

    def emit(self, record: logging.LogRecord) -> None:
        if self._closed:
            return
        try:
            self._queue.put_nowait(self.format(record))
        except queue.Full:
            with self._drop_lock:
                self._dropped_count += 1

    def _append_batch(self, messages: list[str]) -> None:
        try:
            if not self.text_widget.winfo_exists():
                return
            self.text_widget.configure(state="normal")
            self.text_widget.insert("end", "\n".join(messages) + "\n")
            line_count = int(self.text_widget.index("end-1c").split(".")[0])
            if line_count > 5000:
                self.text_widget.delete("1.0", f"{line_count - 5000}.0")
            self.text_widget.configure(state="disabled")
            self.text_widget.see("end")
        except tk.TclError:
            return

    def _schedule_drain(self) -> None:
        if self._closed:
            return
        try:
            self._after_id = self.text_widget.after(self._poll_ms, self._drain)
        except (tk.TclError, RuntimeError):
            self._closed = True

    def _drain(self) -> None:
        self._after_id = None
        if self._closed:
            return
        try:
            if not self.text_widget.winfo_exists():
                self._closed = True
                return
        except tk.TclError:
            self._closed = True
            return
        messages = []
        for _ in range(300):
            try:
                messages.append(self._queue.get_nowait())
            except queue.Empty:
                break
        with self._drop_lock:
            dropped = self._dropped_count
            self._dropped_count = 0
        if dropped:
            messages.insert(0, f"[WARNING] Se descartaron {dropped} registros por saturación de la cola de interfaz.")
        if messages:
            self._append_batch(messages)
        self._schedule_drain()

    def close(self) -> None:
        self._closed = True
        if self._after_id:
            try:
                self.text_widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None
        super().close()


class TooltipManager:
    """Reusable tooltip manager that keeps a single Toplevel alive."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.tipwindow: tk.Toplevel | None = None
        self.label: tk.Label | None = None
        self._bindings: dict[tk.Widget, list[tuple[str, str]]] = {}
        self._tooltips: dict[tk.Widget, dict[str, object]] = {}
        self._after_id: str | None = None
        self._scheduled_widget: tk.Widget | None = None
        self._active_widget: tk.Widget | None = None
        self._palette = {
            "tooltip_bg": "#1E293B",
            "tooltip_fg": "#F8FAFC",
            "tooltip_border": "#3B82F6",
        }
        self._font: tuple = ("Segoe UI", 9)

        try:
            self.root.bind_all("<Button-1>", lambda _e: self._hide(), add="+")
        except Exception:
            pass

    def bind(self, widget: tk.Widget, text: str, delay: int = 400) -> None:
        if not text:
            return

        self._tooltips[widget] = {"text": text, "delay": max(0, int(delay))}
        bindings = [
            ("<Enter>", widget.bind("<Enter>", lambda _event, w=widget: self._on_enter(w), add="+")),
            ("<Leave>", widget.bind("<Leave>", lambda _event, w=widget: self._on_leave(w), add="+")),
            ("<Motion>", widget.bind("<Motion>", lambda event, w=widget: self._on_motion(w, event), add="+")),
            ("<Button-1>", widget.bind("<Button-1>", lambda _event, w=widget: self._on_click(w), add="+")),
            ("<ButtonRelease-1>", widget.bind("<ButtonRelease-1>", lambda _event, w=widget: self._on_click(w), add="+")),
            ("<Unmap>", widget.bind("<Unmap>", lambda _event, w=widget: self._on_leave(w), add="+")),
            ("<Destroy>", widget.bind("<Destroy>", lambda _event, w=widget: self._on_destroy(w), add="+")),
        ]
        self._bindings[widget] = [(sequence, bind_id) for sequence, bind_id in bindings if bind_id]

    def _on_click(self, widget: tk.Widget) -> None:
        self._cancel_pending_show()
        if self._scheduled_widget is widget:
            self._scheduled_widget = None
        self._hide()

    def destroy(self) -> None:
        self._cancel_pending_show()
        self._hide()
        for widget, bindings in list(self._bindings.items()):
            for sequence, bind_id in bindings:
                try:
                    widget.unbind(sequence, bind_id)
                except tk.TclError:
                    continue
        self._bindings.clear()
        self._tooltips.clear()

    def set_palette(self, palette: dict[str, str], font: tuple | None = None) -> None:
        self._palette = {
            "tooltip_bg": palette.get("tooltip_bg", self._palette["tooltip_bg"]),
            "tooltip_fg": palette.get("tooltip_fg", self._palette["tooltip_fg"]),
            "tooltip_border": palette.get("tooltip_border", self._palette["tooltip_border"]),
        }
        if font is not None:
            self._font = font
        if self.label is not None:
            try:
                self.label.configure(
                    background=self._palette["tooltip_bg"],
                    foreground=self._palette["tooltip_fg"],
                    highlightbackground=self._palette["tooltip_border"],
                    highlightcolor=self._palette["tooltip_border"],
                    font=self._font,
                )
            except tk.TclError:
                return

    def _on_enter(self, widget: tk.Widget) -> None:
        tooltip = self._tooltips.get(widget)
        if not tooltip:
            return
        self._cancel_pending_show()
        self._active_widget = None
        self._scheduled_widget = widget
        try:
            self._after_id = self.root.after(int(tooltip["delay"]), lambda w=widget: self._show(w))
        except (tk.TclError, RuntimeError):
            self._after_id = None
            self._scheduled_widget = None

    def _on_leave(self, widget: tk.Widget) -> None:
        if self._scheduled_widget is widget:
            self._scheduled_widget = None
        self._cancel_pending_show()
        if self._active_widget is widget:
            self._hide()

    def _on_motion(self, widget: tk.Widget, event: tk.Event) -> None:
        if self._active_widget is not widget or self.tipwindow is None:
            return
        try:
            self.tipwindow.geometry(f"+{event.x_root + 10}+{event.y_root + 10}")
        except tk.TclError:
            self._hide()

    def _on_destroy(self, widget: tk.Widget) -> None:
        self._tooltips.pop(widget, None)
        self._bindings.pop(widget, None)
        if self._scheduled_widget is widget:
            self._scheduled_widget = None

    def _cancel_pending_show(self) -> None:
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def _show(self, widget: tk.Widget) -> None:
        if self._scheduled_widget is not widget:
            return
        tooltip = self._tooltips.get(widget)
        if not tooltip:
            return

        self._active_widget = widget
        self._scheduled_widget = None

        if self.tipwindow is None:
            tw = tk.Toplevel(self.root)
            tw.wm_overrideredirect(True)
            tw.attributes("-topmost", True)

            lbl = tk.Label(
                tw,
                text=str(tooltip["text"]),
                justify="left",
                background=self._palette["tooltip_bg"],
                foreground=self._palette["tooltip_fg"],
                relief="solid",
                borderwidth=1,
                highlightbackground=self._palette["tooltip_border"],
                highlightcolor=self._palette["tooltip_border"],
                font=self._font,
                padx=8,
                pady=5,
            )
            lbl.pack(ipadx=1)
            self.tipwindow = tw
            self.label = lbl
        else:
            try:
                self.label.configure(text=str(tooltip["text"]))
                self.tipwindow.deiconify()
                self.tipwindow.attributes("-topmost", True)
            except tk.TclError:
                self.tipwindow = None
                self.label = None
                return self._show(widget)

        try:
            x = self.root.winfo_pointerx() + 10
            y = self.root.winfo_pointery() + 10
            self.tipwindow.geometry(f"+{x}+{y}")
        except tk.TclError:
            self._hide()

    def _hide(self) -> None:
        self._active_widget = None
        tw = self.tipwindow
        self.tipwindow = None
        self.label = None
        if tw is not None:
            try:
                tw.destroy()
            except tk.TclError:
                pass


class AlertGui:
    def _handle_tkinter_exception(self, exc_type, exc_value, exc_traceback) -> None:
        """Capturador global defensivo para la GUI del Servidor."""
        logger.error("Excepción no controlada en la GUI del Servidor:", exc_info=(exc_type, exc_value, exc_traceback))
        try:
            messagebox.showwarning(
                "Aviso del Sistema",
                "Ocurrió un inconveniente temporal en la interfaz. El servidor continúa operando normalmente."
            )
        except Exception:
            pass

    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        config_path: str,
        api_base_url: str | None = None,
    ) -> None:
        self.root = root
        self._tooltip_manager = TooltipManager(self.root)
        self.root.report_callback_exception = self._handle_tkinter_exception
        self.config = config
        self.config_path = config_path
        self.api_base_url_default = api_base_url or "http://127.0.0.1:8717"

        self._init_vars()
        self._build_styles()
        self._build_layout()
        self._bind_tactical_hotkeys()
        self._start_ui_result_pump()
        self._apply_initial_config()
        self._configure_logging()
        self._dashboard_ready = True
        self._system_tray = SystemTray(
            self.root,
            on_open=self._restore_from_tray,
            on_compose_alert=self._open_alert_composer_from_tray,
            on_open_map=lambda: self._open_view_from_tray("maps"),
            on_open_readings=lambda: self._open_view_from_tray("readings"),
            on_exit=self._confirm_exit_from_tray,
        )
        self.root.protocol("WM_DELETE_WINDOW", self._hide_to_tray)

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
        use_def = getattr(self.config, "use_default_title", True)
        self.use_default_title_var.set(use_def)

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
        self._start_schedule_auto_refresh()

    def _populate_from_config(self) -> None:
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
        self.low_resource_var.set(self.config.low_resource_mode)
        self.use_default_title_var.set(self.config.use_default_title)
        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", self.config.default_message)
        self.message_text.edit_modified(False)
        self._last_title = self.title_var.get()
        self._last_message = self._get_message_text()
        self._update_payload_bytes()
        self._toggle_lan()
        self._toggle_fcm()
        self._toggle_title()
        self._sync_category_buttons()
        self._refresh_quick_messages_combo()
        self._active_gui_draft_role = "todos"
        self._save_current_gui_draft("todos")
        self._update_gui_draft_buttons()

    def _init_vars(self) -> None:
        self._active_gui_draft_role = "todos"
        self._gui_topic_drafts = {}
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
        self.schedule_dispatch_mode_var = tk.StringVar(value="local")
        self.schedule_date_var = tk.StringVar()
        self.schedule_time_var = tk.StringVar()
        self.schedule_summary_var = tk.StringVar(value="")
        self.schedule_filter_var = tk.StringVar(value="Todos los Estados")
        self._title_updating = False
        self._event_id_auto = True
        self._event_id_updating = False
        self._topic_entries = []
        self._lan_port_entries = []
        self._role_send_controls = []
        self._payload_bytes_label = None
        self._limit_hint_label = None
        self._suppress_text_events = False
        self._last_title = ""
        self._last_message = ""
        self._schedule_tree = None
        self._schedule_scrollbar = None
        self._schedule_trees: list[ttk.Treeview] = []
        self._schedule_scrollbars: list[ttk.Scrollbar] = []
        self._schedule_summary_vars: list[tk.StringVar] = []
        self._schedule_future_texts: list[tk.Text] = []
        self._schedule_refresh_job = None
        self._dashboard_refresh_job = None
        self._dashboard_request_in_flight = False
        self._dashboard_ready = False
        self._category_buttons = {}
        self._operational_credits_label = None
        self._operational_credits_remaining: int | None = None
        self._operational_credits_limit = OPERATIONAL_DAILY_LIMIT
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
        self._ui_result_queue: queue.Queue[tuple[str, Any, Exception | None, Callable[[Any], None] | None, Callable[[Exception], None] | None]] = queue.Queue()
        self._ui_result_job: str | None = None
        self._closing = False
        self._database_operation_lock = threading.Lock()
        self._readings_request_in_flight = False
        self._readings_request_generation = 0
        self._forensic_request_in_flight = False
        self._forensic_request_generation = 0
        self._schedules_request_in_flight = False
        self._schedules_refresh_pending = False
        self._credits_request_in_flight = False
        self._credits_request_generation = 0
        self._log_handler: TkLogHandler | None = None

    def _start_ui_result_pump(self) -> None:
        self._schedule_ui_result_drain()

    def _schedule_ui_result_drain(self) -> None:
        if self._closing:
            return
        try:
            self._ui_result_job = self.root.after(50, self._drain_ui_results)
        except tk.TclError:
            self._ui_result_job = None

    def _drain_ui_results(self) -> None:
        self._ui_result_job = None
        if self._closing:
            return

        for _ in range(100):
            try:
                label, result, error, on_success, on_error = self._ui_result_queue.get_nowait()
            except queue.Empty:
                break

            try:
                if error is not None:
                    if on_error is not None:
                        on_error(error)
                    else:
                        logging.getLogger(__name__).error(
                            "%s fallo (%s)", label, type(error).__name__
                        )
                elif on_success is not None:
                    on_success(result)
            except Exception:
                logging.getLogger(__name__).exception(
                    "Error aplicando resultado de tarea: %s", label
                )

        self._schedule_ui_result_drain()

    def _submit_ui_task(
        self,
        label: str,
        worker: Callable[[], Any],
        *,
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> bool:
        if self._closing:
            return False

        def run() -> None:
            try:
                result = worker()
            except Exception as exc:
                error = exc
                result = None
            else:
                error = None
            if not self._closing:
                self._ui_result_queue.put((label, result, error, on_success, on_error))

        threading.Thread(target=run, name=f"gui-{label[:24]}", daemon=True).start()
        return True

    def _on_close(self) -> None:
        self._closing = True
        self._system_tray.stop()
        self._stop_schedule_auto_refresh()
        self._stop_dashboard_auto_refresh()
        self._stop_readings_auto_refresh()
        if self._ui_result_job:
            try:
                self.root.after_cancel(self._ui_result_job)
            except tk.TclError:
                pass
            self._ui_result_job = None
        if self._log_handler is not None:
            logging.getLogger().removeHandler(self._log_handler)
            self._log_handler.close()
            self._log_handler = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def restore_window_to_foreground(self) -> None:
        """Restaura la ventana del Servidor trayéndola al frente (Windows 11 Win32 Native Focus)."""
        if getattr(self, "_closing", False):
            return
        def _do_restore() -> None:
            try:
                self.root.deiconify()
                self.root.state("normal")
                self.root.lift()
                self.root.focus_force()
                self.root.attributes("-topmost", True)
                if sys.platform == "win32":
                    try:
                        import ctypes
                        hwnd = self.root.winfo_id()
                        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                        ctypes.windll.user32.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
                self.root.after(150, lambda: self.root.attributes("-topmost", False))
            except tk.TclError:
                pass
        try:
            self.root.after(0, _do_restore)
        except (tk.TclError, RuntimeError):
            pass

    def _restore_from_tray(self) -> None:
        if self._closing:
            return
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            logger.debug("No se pudo restaurar la ventana desde la bandeja.")

    def _hide_to_tray(self) -> None:
        if self._system_tray.available:
            try:
                self.root.withdraw()
            except tk.TclError:
                self._on_close()
            return
        self._on_close()

    def _open_alert_composer_from_tray(self) -> None:
        self._restore_from_tray()
        if not self._closing:
            self.root.after(100, lambda: self._show_view("send"))

    def _open_view_from_tray(self, view_name: str) -> None:
        self._restore_from_tray()
        if not self._closing:
            self.root.after(100, lambda: self._show_view(view_name))

    def _confirm_exit_from_tray(self) -> None:
        if self._closing:
            return
        confirmed = messagebox.askyesno(
            "Cerrar servidor",
            "¿Salir y detener la API y sus tareas programadas?\n\n"
            "No se enviarán alertas después de cerrar el servidor.",
            parent=self.root,
        )
        if confirmed:
            self._on_close()

    def _build_styles(self) -> None:
        self.root.title("Ángel Guardián · Centro de Operaciones")
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        available_width = max(1, screen_width - 40)
        available_height = max(1, screen_height - 80)
        window_width = min(
            available_width,
            max(min(1180, available_width), int(screen_width * 0.92)),
        )
        window_height = min(
            available_height,
            max(min(760, available_height), int(screen_height * 0.88)),
        )
        x = max(0, (screen_width - window_width) // 2)
        y = max(0, (screen_height - window_height) // 2)
        self.root.minsize(min(900, window_width), min(650, window_height))
        self.root.geometry(f"{window_width}x{window_height}+{x}+{y}")

        try:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("angelguardian.server.gui.v8")
            from PIL import ImageTk
            from app.ui.system_tray import SystemTray
            icon_img = SystemTray._create_image()
            photo_icon = ImageTk.PhotoImage(icon_img)
            self.root.iconphoto(True, photo_icon)
            self.root._app_window_icon = photo_icon
        except Exception as icon_err:
            logger.debug("No se pudo establecer el icono de ventana: %s", icon_err)

        style = ttk.Style()
        self.colors, self.fonts = apply_theme(style, self.root)
        self.root.configure(background=self.colors["bg"])
        self._tooltip_manager.set_palette(self.colors, self.fonts["small"])

        is_light = getattr(self, "is_light_mode", False)
        if is_light:
            ok_bg, ok_fg = "#DCFCE7", "#15803D"
            help_bg, help_fg = "#FEF3C7", "#B45309"
            risk_bg, risk_fg = "#FEE2E2", "#B91C1C"
            all_bg, all_fg = "#DBEAFE", "#1D4ED8"
        else:
            ok_bg, ok_fg = "#064E3B", "#34D399"
            help_bg, help_fg = "#3A2D1D", "#FBBF24"
            risk_bg, risk_fg = "#3A1D2A", "#F87171"
            all_bg, all_fg = "#1E3A8A", "#60A5FA"

        style.configure("StatusOk.TButton", background=ok_bg, foreground=ok_fg, font=self.fonts["small_bold"])
        style.map("StatusOk.TButton", background=[("active", ok_bg), ("!active", ok_bg)], foreground=[("active", ok_fg), ("!active", ok_fg)])

        style.configure("StatusHelp.TButton", background=help_bg, foreground=help_fg, font=self.fonts["small_bold"])
        style.map("StatusHelp.TButton", background=[("active", help_bg), ("!active", help_bg)], foreground=[("active", help_fg), ("!active", help_fg)])

        style.configure("StatusRisk.TButton", background=risk_bg, foreground=risk_fg, font=self.fonts["small_bold"])
        style.map("StatusRisk.TButton", background=[("active", risk_bg), ("!active", risk_bg)], foreground=[("active", risk_fg), ("!active", risk_fg)])

        style.configure("StatusAll.TButton", background=all_bg, foreground=all_fg, font=self.fonts["small_bold"])
        style.map("StatusAll.TButton", background=[("active", all_bg), ("!active", all_bg)], foreground=[("active", all_fg), ("!active", all_fg)])

        style.configure("AllClearButton.TButton", background="#065F46", foreground="#34D399", font=self.fonts["small_bold"])
        style.map("AllClearButton.TButton", background=[("active", "#047857"), ("disabled", "#1F2937")], foreground=[("active", "#FFFFFF"), ("disabled", "#6B7280")])

    def _latest_backup_iso(self) -> str:
        def _parse(raw: str):
            if not raw:
                return None
            try:
                raw = raw.strip()
                if raw.endswith("Z"):
                    raw = raw[:-1] + "+00:00"
                dt = datetime.fromisoformat(raw)
                return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                return None

        fechas = [
            _parse(read_full_system_backup_at()),
            _parse(getattr(self.config, "last_backup_at", "") or ""),
        ]
        validas = [f for f in fechas if f is not None]
        return max(validas).isoformat() if validas else ""

    def _check_and_render_backup_banner(self) -> None:
        last_str = self._latest_backup_iso()
        days = 999
        if last_str:
            try:
                raw = last_str.strip()
                if raw.endswith("Z"):
                    raw = raw[:-1] + "+00:00"
                dt = datetime.fromisoformat(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                days = (datetime.now(timezone.utc) - dt).days
            except Exception:
                days = 999

        if days < 30:
            if hasattr(self, "_backup_banner_frame"):
                self._backup_banner_frame.pack_forget()
            return

        if not hasattr(self, "_backup_banner_frame"):
            return

        for w in self._backup_banner_frame.winfo_children():
            w.destroy()

        days_text = "nunca se ha realizado" if days >= 999 else f"hace {days} días"
        msg = f"⚠️ AVISO DE RESPALDO COMPLETO: {days_text.capitalize()} un respaldo completo del sistema (.AGBACKUP). Te sugerimos exportar una copia de seguridad a un pendrive o disco externo."

        ttk.Label(
            self._backup_banner_frame,
            text=msg,
            style="Muted.TLabel",
            font=self.fonts["small_bold"],
            foreground=self.colors.get("operational", "#D97706"),
            wraplength=700,
            justify="left",
        ).pack(side="left", padx=(0, 10))

        btn_do_backup = ttk.Button(
            self._backup_banner_frame,
            text="📦 Crear Respaldo Completo (.AGBACKUP)",
            style="Accent.TButton",
            command=self._export_full_system_backup_action,
        )
        btn_do_backup.pack(side="right")
        self._tooltip_manager.bind(
            btn_do_backup,
            "Exporta de inmediato un respaldo completo e integral (.AGBACKUP) con la Base de Datos PostgreSQL, Configuración, Plantillas y Mapas al pendrive o disco elegido"
        )

        self._backup_banner_frame.pack(fill="x", side="top")

    def _build_layout(self) -> None:
        main_container = ttk.Frame(self.root, style="Main.TFrame")
        main_container.pack(fill="both", expand=True)

        header = tk.Canvas(
            main_container,
            height=82,
            highlightthickness=0,
            bg=self.colors["header_start"],
            bd=0,
        )
        header.pack(fill="x")
        header.bind("<Configure>", self._draw_header)
        self.header = header

        # Contenedor para Sidebar + Contenido v8.2
        body_container = ttk.Frame(main_container, style="Main.TFrame")
        body_container.pack(fill="both", expand=True)

        # Banner Preventivo de Copia de Seguridad (> 30 días)
        self._backup_banner_frame = ttk.Frame(main_container, padding=(12, 6), style="Card.TFrame")
        self._check_and_render_backup_banner()

        self._views = {}
        self._view_canvases = {} # v8.2.1 Fix: Inicialización faltante
        self._nav_buttons = {}
        self._nav_icons = {}
        self._current_view = None

        nav = ttk.Frame(body_container, width=218, padding=(8, 12), style="Nav.TFrame")
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._nav_frame = nav
        self._build_navbar(nav)

        # ÁREA DE CONTENIDO
        view_stack = ttk.Frame(body_container, style="Main.TFrame")
        view_stack.pack(side="left", fill="both", expand=True)
        view_stack.rowconfigure(0, weight=1)
        view_stack.columnconfigure(0, weight=1)
        self._view_stack = view_stack

        # --- INICIALIZACIÓN DE VISTAS ---
        home_view = self._create_view("home", scrollable=True, padding=18)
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
        status = ttk.Frame(main_container, padding=(18, 7), style="Main.TFrame")
        status.pack(fill="x")
        ttk.Label(status, text="ÁNGEL GUARDIÁN · CENTRO DE OPERACIONES", style="Status.TLabel").pack(side="left")
        ttk.Label(status, text=f"v{self.config.version or '8.2'}", style="Status.TLabel").pack(side="right")
        self._draw_header()

    def _build_page_heading(
        self, frame: ttk.Frame, eyebrow: str, title: str, subtitle: str
    ) -> None:
        heading = ttk.Frame(frame, style="Main.TFrame")
        heading.pack(fill="x", pady=(0, 14))
        ttk.Label(heading, text=eyebrow.upper(), style="PageEyebrow.TLabel").pack(anchor="w")
        ttk.Label(heading, text=title, style="PageTitle.TLabel").pack(anchor="w", pady=(2, 1))
        ttk.Label(heading, text=subtitle, style="PageMuted.TLabel").pack(anchor="w")

    def _build_navbar(self, frame: ttk.Frame) -> None:
        nav_groups = [
            (
                "OPERACIONES",
                [
                    ("home", "home", "Centro de operaciones"),
                    ("send", "alert", "Centro de despacho"),
                    ("schedule", "schedule", "Programaciones y seguimiento"),
                ],
            ),
            (
                "SUPERVISIÓN",
                [
                    ("readings", "check", "Confirmaciones"),
                    ("audit", "audit", "Auditoría"),
                    ("maps", "map", "Situación geográfica"),
                ],
            ),
            (
                "ADMINISTRACIÓN",
                [
                    ("config", "settings", "Configuración"),
                    ("activity", "activity", "Actividad e incidencias"),
                    ("help", "help", "Ayuda / Manual"),
                ],
            ),
        ]
        for group, items in nav_groups:
            ttk.Label(frame, text=group, style="NavSection.TLabel").pack(
                side="top", anchor="w", fill="x", padx=8, pady=(10, 4)
            )
            for key, icon_name, label in items:
                row = ttk.Frame(frame, style="Nav.TFrame")
                row.pack(side="top", fill="x", pady=2)
                icon = create_icon(
                    row,
                    icon_name,
                    self.colors["nav_inactive_fg"],
                    size=18,
                    background=self.colors["nav_bg"],
                )
                icon.pack(side="left", padx=(8, 3))
                btn = ttk.Button(
                    row,
                    text=label,
                    style="Nav.TButton",
                    command=lambda k=key: self._show_view(k),
                )
                btn.pack(side="left", fill="x", expand=True)
                icon.bind("<Button-1>", lambda _event, k=key: self._show_view(k))
                self._nav_buttons[key] = btn
                self._nav_icons[key] = icon

    def _open_help_manual(self) -> None:
        """Abre el centro de ayuda y manual de administración táctico exclusivamente en el navegador web (Edge/Chrome)."""
        import webbrowser
        import os
        try:
            port = self._extract_configured_port()
            url_http = f"http://127.0.0.1:{port}/static/help/index.html"
            if sys.platform == "win32":
                res = os.system(f'start msedge "{url_http}" 2>nul')
                if res != 0:
                    res = os.system(f'start chrome "{url_http}" 2>nul')
                if res != 0:
                    os.system(f'start "" "{url_http}" 2>nul')
            else:
                webbrowser.open(url_http)
        except Exception as e:
            logger.warning("Error abriendo el manual de ayuda: %s", e)

    def _show_view(self, key: str) -> None:
        if key == "help":
            self._open_help_manual()
            return
        view = self._views.get(key)
        if not view:
            return
        view.tkraise()
        self._current_view = key
        self._active_nav_key = key
        self._scroll_canvas = self._view_canvases.get(key)
        for nav_key, button in self._nav_buttons.items():
            style = "NavActive.TButton" if nav_key == key else "Nav.TButton"
            button.configure(style=style)
            icon_color = self.colors["nav_active_fg"] if nav_key == key else self.colors["nav_inactive_fg"]
            set_icon_color(self._nav_icons[nav_key], icon_color)
        if key == "send":
            if self._dashboard_ready:
                self.root.after(50, self._refresh_operational_credits)
            self._stop_readings_auto_refresh()
        elif key == "schedule":
            self._refresh_schedules(silent=True)
            self._stop_readings_auto_refresh()
        elif key == "readings":
            if self._dashboard_ready:
                self._refresh_readings_data()
        elif key == "audit":
            self._stop_readings_auto_refresh()
            self._refresh_forensic_data()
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

        def _update_scrollregion(_event=None) -> None:
            canvas.update_idletasks()
            c_w = canvas.winfo_width()
            c_h = canvas.winfo_height()
            if c_w > 1:
                canvas.itemconfigure(window_id, width=c_w)
            bbox = canvas.bbox("all")
            if bbox:
                req_h = bbox[3] - bbox[1]
                max_h = max(req_h, c_h)
                canvas.configure(scrollregion=(0, 0, max(bbox[2], c_w), max_h))
                if req_h <= c_h:
                    canvas.yview_moveto(0)

        content.bind("<Configure>", _update_scrollregion)
        canvas.bind("<Configure>", _update_scrollregion)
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
        inst_title = getattr(self.config, "institution_name", "Escuela de Agrotécnica Nro. 717")
        inst_subtitle = getattr(self.config, "institution_subtitle", "Centro de operaciones institucional")

        header = ttk.Frame(frame, style="Main.TFrame")
        header.pack(fill="x", pady=(0, 12))
        heading = ttk.Frame(header, style="Main.TFrame")
        heading.pack(side="left", fill="x", expand=True)
        ttk.Label(heading, text="SITUACIÓN OPERATIVA", style="PageEyebrow.TLabel").pack(anchor="w")
        ttk.Label(heading, text=inst_title, style="PageTitle.TLabel").pack(anchor="w")
        ttk.Label(heading, text=inst_subtitle, style="PageMuted.TLabel").pack(anchor="w")

        quick_panel = ttk.Frame(frame, padding=14, style="Panel.TFrame")
        quick_panel.pack(fill="x")
        ttk.Label(quick_panel, text="ACCIONES RÁPIDAS", style="PageSection.TLabel").pack(anchor="w")
        ttk.Label(
            quick_panel,
            text="Acciones inmediatas predefinidas. Para redactar o programar un aviso, abre el Centro de despacho.",
            style="Muted.TLabel",
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(3, 10))
        quick_actions = ttk.Frame(quick_panel, style="Panel.TFrame")
        quick_actions.pack(fill="x", pady=(0, 10))
        quick_action_defs = (
            ("EMITIR EMERGENCIA", "EmergencyActive.TButton", "EMERGENCY"),
            ("INICIAR SIMULACRO", "SimulacroActive.TButton", "SIMULACRO"),
            ("AVISO URGENTE", "OperationalActive.TButton", "OPERATIONAL"),
        )
        quick_action_buttons = []
        for label, style, category in quick_action_defs:
            button = ttk.Button(
                quick_actions,
                text=label,
                style=style,
                command=lambda value=category: self._trigger_quick_panic_alert(value),
            )
            quick_action_buttons.append(button)

        quick_action_layout = {"columns": None}

        def reflow_quick_actions(event: tk.Event) -> None:
            columns = 1 if event.width < 520 else 3
            if quick_action_layout["columns"] == columns:
                return
            quick_action_layout["columns"] = columns
            for column in range(3):
                quick_actions.columnconfigure(column, weight=1 if column < columns else 0)
            for index, button in enumerate(quick_action_buttons):
                button.grid(
                    row=index // columns,
                    column=index % columns,
                    sticky="ew",
                    padx=3,
                    pady=3,
                )

        quick_actions.bind("<Configure>", reflow_quick_actions)

        # --- TARJETA DE CIERRE DE CRISIS GLOBAL ("ALL CLEAR") ---
        all_clear_card = ttk.Frame(frame, padding=14, style="AllClearCard.TFrame")
        all_clear_card.pack(fill="x", pady=(12, 0))

        ac_hdr = ttk.Frame(all_clear_card, style="AllClearCard.TFrame")
        ac_hdr.pack(fill="x")
        ttk.Label(ac_hdr, text="🟢 CIERRE Y FINALIZACIÓN DE EMERGENCIA", style="PageSection.TLabel", foreground=self.colors["lan"]).pack(side="left")

        ttk.Label(
            all_clear_card,
            text="Emite el comunicado oficial de 'Todo Despejado / Fin de Alerta' a toda la institución.",
            style="Muted.TLabel",
            wraplength=520,
            justify="left",
        ).pack(anchor="w", pady=(3, 10))

        ttk.Button(
            all_clear_card,
            text="🟢 FINALIZAR CRISIS GLOBAL (TODO DESPEJADO)",
            style="AllClearButton.TButton",
            command=lambda: self._send_global_all_clear(),
        ).pack(anchor="w")

    def _start_dashboard_auto_refresh(self) -> None:
        self._stop_dashboard_auto_refresh()
        if self._closing or self._current_view != "home":
            return
        try:
            self._dashboard_refresh_job = self.root.after(60_000, self._dashboard_auto_refresh)
        except tk.TclError:
            self._dashboard_refresh_job = None

    def _stop_dashboard_auto_refresh(self) -> None:
        if self._dashboard_refresh_job is None:
            return
        try:
            self.root.after_cancel(self._dashboard_refresh_job)
        except tk.TclError:
            pass
        self._dashboard_refresh_job = None

    def _dashboard_auto_refresh(self) -> None:
        self._dashboard_refresh_job = None
        if self._current_view == "home" and not self._closing:
            self._refresh_operational_dashboard()
            self._start_dashboard_auto_refresh()

    def _refresh_operational_dashboard(self) -> None:
        if self._closing or self._dashboard_request_in_flight:
            return
        self._dashboard_request_in_flight = True
        base_url = self._get_api_base_url()
        local_status = {
            "lan_enabled": bool(self.config.enable_lan),
            "fcm_enabled": bool(self.config.enable_fcm),
            "firebase_configured": bool((self.config.firebase_credentials_path or "").strip()),
        }
        credential_path = Path(self.config.firebase_credentials_path or "")
        if not credential_path.is_absolute():
            credential_path = Path(self.config_path).resolve().parent / credential_path
        local_status["firebase_credentials_exists"] = credential_path.is_file()
        log_text = ""
        if self._log_handler is not None:
            try:
                log_text = self._log_handler.text_widget.get("1.0", "end-1c")
            except tk.TclError:
                log_text = ""

        def worker() -> dict:
            errors = {}

            def get_resource(name: str, path: str) -> dict | None:
                try:
                    response = self._api_request(
                        "GET",
                        path,
                        base_url=base_url,
                        update_base_url=False,
                    )
                    if not isinstance(response, dict) or response.get("status") != "success":
                        raise RuntimeError("Respuesta no satisfactoria")
                    result = response.get("data")
                    if not isinstance(result, dict):
                        raise RuntimeError("Formato de respuesta inesperado")
                    return result
                except Exception as exc:
                    errors[name] = type(exc).__name__
                    logging.getLogger(__name__).warning(
                        "Dashboard: consulta %s no disponible (%s)", name, type(exc).__name__
                    )
                    return None

            status_data = get_resource("servidor", "/api/v1/status")
            readings_data = get_resource("lecturas", "/api/v1/dashboard/today-readings")
            schedules_data = get_resource("programaciones", "/api/schedules?limit=100")

            if status_data is not None and not status_data:
                status_data = None
                errors["servidor"] = "Respuesta incompleta"
            if readings_data is not None and not isinstance(readings_data.get("alerts"), list):
                readings_data = None
                errors["lecturas"] = "Formato inesperado"
            if schedules_data is not None and not isinstance(schedules_data.get("items"), list):
                schedules_data = None
                errors["programaciones"] = "Formato inesperado"

            alerts = readings_data.get("alerts", []) if readings_data else []

            recent_alerts = []
            alert_count = 0
            geolocated_confirmations = 0
            geolocated_alerts = 0
            total_reads = 0
            for alert in alerts:
                if not isinstance(alert, dict):
                    continue
                alert_count += 1
                statistics = alert.get("statistics")
                statistics = statistics if isinstance(statistics, dict) else {}
                read_count = statistics.get("read_count", 0)
                if isinstance(read_count, int) and not isinstance(read_count, bool):
                    read_count = max(0, read_count)
                    total_reads += read_count
                else:
                    read_count = 0

                alert_locations = 0
                users = alert.get("users", [])
                if isinstance(users, list):
                    for user in users:
                        if not isinstance(user, dict):
                            continue
                        location = user.get("location")
                        if isinstance(location, str) and self._is_valid_dashboard_location(location):
                            alert_locations += 1
                geolocated_confirmations += alert_locations
                geolocated_alerts += int(alert_locations > 0)

                title = " ".join(str(alert.get("title") or "Alerta").split())[:100]
                category = " ".join(str(alert.get("category") or "Sin categoría").split())[:40]
                recent_alerts.append(
                    {
                        "title": title,
                        "category": category,
                        "sent_at": self._format_dashboard_timestamp(alert.get("sent_at")),
                        "read_count": read_count,
                    }
                )

            schedule_items = schedules_data.get("items", []) if schedules_data else []
            if not isinstance(schedule_items, list):
                schedule_items = []
                errors["programaciones"] = "Formato inesperado"
            schedules = [
                item for item in schedule_items if isinstance(item, dict)
            ]
            now = datetime.now().astimezone()
            upcoming = []
            status_counts = {
                "scheduled": 0,
                "sending": 0,
                "sent": 0,
                "partial": 0,
                "processed": 0,
                "failed": 0,
                "cancelled": 0,
                "expired": 0,
            }
            for item in schedules:
                schedule_status = str(item.get("status") or "").strip().lower()
                if schedule_status in status_counts:
                    status_counts[schedule_status] += 1
                send_at = self._parse_dashboard_datetime(item.get("send_at"))
                if schedule_status == "scheduled" and send_at is not None and send_at >= now:
                    upcoming.append(
                        {
                            "title": " ".join(
                                str(item.get("title") or "Alerta programada").split()
                            )[:100],
                            "send_at": send_at,
                        }
                    )
            upcoming.sort(key=lambda item: item["send_at"])

            return {
                "status": status_data,
                "readings_available": readings_data is not None,
                "alerts": recent_alerts[:5],
                "alert_count": alert_count,
                "crisis_active": readings_data.get("crisis_active") if readings_data else None,
                "total_reads": total_reads,
                "geolocated_confirmations": geolocated_confirmations,
                "geolocated_alerts": geolocated_alerts,
                "schedules_available": schedules_data is not None,
                "schedule_count": len(schedules),
                "schedule_status_counts": status_counts,
                "upcoming_count": len(upcoming),
                "upcoming": upcoming[:5],
                "errors": errors,
                "local_status": local_status,
                "local_log_counts": self._count_dashboard_log_levels(log_text),
                "checked_at": datetime.now().astimezone(),
            }

        def on_success(result: dict) -> None:
            self._dashboard_request_in_flight = False
            self._apply_operational_dashboard(result)

        def on_error(exc: Exception) -> None:
            self._dashboard_request_in_flight = False
            logging.getLogger(__name__).warning(
                "No se pudo actualizar el panel operativo (%s)", type(exc).__name__
            )
            self._dashboard_last_checked_var.set("Última comprobación: error al actualizar")

        if not self._submit_ui_task(
            "operational-dashboard",
            worker,
            on_success=on_success,
            on_error=on_error,
        ):
            self._dashboard_request_in_flight = False

    @staticmethod
    def _ar_to_iso_date(ar_str: str) -> str:
        clean = (ar_str or "").strip()
        if "/" in clean:
            parts = clean.split("/")
            if len(parts) == 3:
                return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
        return clean

    @staticmethod
    def _iso_to_ar_date(iso_str: str) -> str:
        clean = (iso_str or "").strip()
        if "T" in clean:
            clean = clean.split("T")[0]
        if "-" in clean:
            parts = clean.split("-")
            if len(parts) == 3:
                return f"{parts[2].zfill(2)}/{parts[1].zfill(2)}/{parts[0]}"
        return clean

    @staticmethod
    def _parse_any_date(date_str: str) -> datetime:
        clean = (date_str or "").strip()
        if "/" in clean:
            parts = clean.split("/")
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
                return datetime(int(parts[2]), int(parts[1]), int(parts[0]))
        elif "-" in clean:
            parts = clean.split("-")
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
                return datetime(int(parts[0]), int(parts[1]), int(parts[2]))
        return datetime.now()

    def _bind_mousewheel_date_stepper(self, widget: tk.Widget, step_callback: callable) -> None:
        def _on_mousewheel(event: tk.Event) -> str:
            if getattr(event, "num", None) == 4 or (getattr(event, "delta", 0) > 0):
                step_callback(1)
            elif getattr(event, "num", None) == 5 or (getattr(event, "delta", 0) < 0):
                step_callback(-1)
            return "break"

        widget.bind("<MouseWheel>", _on_mousewheel)
        widget.bind("<Button-4>", _on_mousewheel)
        widget.bind("<Button-5>", _on_mousewheel)

    @staticmethod
    def _parse_dashboard_datetime(value: object) -> datetime | None:
        if not isinstance(value, str) or not value.strip():
            return None
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=datetime.now().astimezone().tzinfo)
            return parsed.astimezone()
        except ValueError:
            return None

    @classmethod
    def _format_dashboard_timestamp(cls, value: object) -> str:
        parsed = cls._parse_dashboard_datetime(value)
        return parsed.strftime("%d/%m %H:%M") if parsed else "Hora no disponible"

    @staticmethod
    def _is_valid_dashboard_location(value: str) -> bool:
        try:
            latitude, longitude = (float(part.strip()) for part in value.split(",", 1))
        except (ValueError, TypeError):
            return False
        return -90 <= latitude <= 90 and -180 <= longitude <= 180

    @staticmethod
    def _count_dashboard_log_levels(log_text: str) -> dict[str, int]:
        warnings = 0
        errors = 0
        recent_events = []
        for line in reversed(log_text.splitlines()):
            upper = line.upper()
            is_error = "[ERROR]" in upper or " ERROR " in upper or "[CRITICAL]" in upper
            is_warning = "[WARNING]" in upper or " WARNING " in upper
            errors += int(is_error)
            warnings += int(is_warning)
            if not (is_error or is_warning) or len(recent_events) >= 3:
                continue
            message = line.lower()
            level = "Error" if is_error else "Advertencia"
            if any(word in message for word in ("connection", "conex", "timeout", "lan", "firebase", "fcm", "api")):
                category = "incidencia de comunicación"
            elif any(word in message for word in ("schedul", "program")):
                category = "incidencia de programación"
            elif any(word in message for word in ("alert", "despach", "envío", "envio")):
                category = "incidencia de alertas"
            else:
                category = "evento registrado"
            recent_events.append(f"{level}: {category}")
        return {"warnings": warnings, "errors": errors, "recent_events": recent_events}

    def _apply_operational_dashboard(self, data: dict) -> None:
        status_data = data.get("status")
        if status_data is None:
            server_error = data.get("errors", {}).get("servidor", "sin respuesta")
            self._set_dashboard_service(
                "API",
                "No responde",
                _dashboard_error_action("API", str(server_error)),
                "DashboardError.TLabel",
            )
        else:
            version = status_data.get("version")
            server_detail = f"API respondió correctamente · versión {version}" if version else "API respondió correctamente"
            self._set_dashboard_service(
                "API",
                "Responde",
                server_detail,
                "DashboardConnected.TLabel",
            )
        self._set_dashboard_service(
            "Servidor",
            "Activo" if status_data is not None else "No disponible",
            (
                "La API respondió; esto confirma el proceso, no la salud de todos los servicios."
                if status_data is not None
                else "No se pudo verificar el proceso. Revisa el detalle de API y el registro de inicio."
            ),
            "DashboardConnected.TLabel" if status_data is not None else "DashboardError.TLabel",
        )

        local_status = data.get("local_status", {})
        self._set_dashboard_service(
            "LAN",
            "Habilitada" if local_status.get("lan_enabled") else "Deshabilitada",
            "Configuración local; conectividad no comprobada desde este panel.",
            "DashboardWarning.TLabel" if local_status.get("lan_enabled") else "DashboardUnknown.TLabel",
        )
        self._set_dashboard_service(
            "Firebase",
            (
                "Archivo disponible"
                if local_status.get("firebase_credentials_exists")
                else "Credencial faltante"
                if local_status.get("firebase_configured")
                else "Sin configurar"
            ),
            (
                "No se leyó la credencial ni se comprobó conexión con Firebase."
                if local_status.get("firebase_credentials_exists")
                else "Solución: configura una cuenta de servicio válida en la ruta indicada en config.json."
                if local_status.get("firebase_configured")
                else "Solución: configura credenciales Firebase si se requiere FCM."
            ),
            (
                "DashboardWarning.TLabel"
                if local_status.get("firebase_credentials_exists")
                else "DashboardError.TLabel"
                if local_status.get("fcm_enabled")
                else "DashboardUnknown.TLabel"
            ),
        )
        self._set_dashboard_service(
            "FCM",
            "Habilitado" if local_status.get("fcm_enabled") else "Deshabilitado",
            "Configuración local; despacho y entrega no comprobados.",
            "DashboardWarning.TLabel" if local_status.get("fcm_enabled") else "DashboardUnknown.TLabel",
        )
        hosting_sync = status_data.get("hosting_sync") if isinstance(status_data, dict) else None
        if not isinstance(hosting_sync, dict):
            self._set_dashboard_service(
                "Nube PHP (cPanel)",
                "Sin estado",
                "La API no informó el estado de la Nube. (La API LAN local la aloja este Servidor Central en :8717)",
                "DashboardUnknown.TLabel",
            )
        else:
            hosting_state = hosting_sync.get("state")
            health_display = {
                "connected": ("En línea", "DashboardConnected.TLabel"),
                "checking": ("Verificando", "DashboardWarning.TLabel"),
                "starting": ("Iniciando", "DashboardWarning.TLabel"),
                "degraded": ("🛡️ Mando Local Autónomo", "DashboardWarning.TLabel"),
                "rate_limited": ("Espera solicitada", "DashboardWarning.TLabel"),
                "configuration_error": ("Revisar configuración", "DashboardError.TLabel"),
                "response_error": ("Respuesta inválida", "DashboardError.TLabel"),
                "local_error": ("Error local", "DashboardError.TLabel"),
                "disabled": ("Deshabilitada", "DashboardUnknown.TLabel"),
                "stopped": ("Detenida", "DashboardWarning.TLabel"),
                "worker_stopped": ("Proceso detenido", "DashboardError.TLabel"),
            }
            display, style = health_display.get(
                hosting_state,
                ("Sin comprobar", "DashboardUnknown.TLabel"),
            )
            retry_seconds = hosting_sync.get("retry_in_seconds")
            detail_parts = []
            if hosting_state == "connected" and hosting_sync.get("last_success_at"):
                last_success = self._format_timestamp_local(
                    hosting_sync["last_success_at"],
                    only_time=True,
                )
                detail_parts.append(f"Última sync: {last_success[:5]} hs")
            if isinstance(retry_seconds, int) and retry_seconds > 0:
                detail_parts.append(f"Próximo intento en {retry_seconds}s")
            if hosting_sync.get("consecutive_failures"):
                detail_parts.append(
                    f"{hosting_sync['consecutive_failures']} fallos de Nube"
                )
            if hosting_sync.get("last_error_code"):
                detail_parts.append(f"HTTP {hosting_sync['last_error_code']}")
            if hosting_sync.get("last_error_category"):
                detail_parts.append(
                    f"Motivo: {hosting_sync['last_error_category']}"
                )
            if not detail_parts:
                state_details = {
                    "starting": "El sondeo de Nube cPanel todavía no inició.",
                    "checking": "Consulta de Nube PHP en curso.",
                    "disabled": "Sincronización con Nube PHP deshabilitada.",
                    "stopped": "El servicio de sincronización con la Nube está detenido.",
                    "worker_stopped": "El proceso de sincronización terminó.",
                    "connected": "Enlace con Nube cPanel funcionando sin errores.",
                }
                detail_parts.append(
                    state_details.get(hosting_state, "No hay detalles disponibles.")
                )
            recommendation = _hosting_sync_action(hosting_sync)
            if recommendation:
                detail_parts.append(recommendation)

            detail_parts.append("(API LAN local alojada por este Servidor en :8717)")

            self._set_dashboard_service(
                "Nube PHP (cPanel)",
                display,
                " · ".join(detail_parts),
                style,
            )

        if data.get("readings_available"):
            crisis_active = data.get("crisis_active")
            if isinstance(crisis_active, bool):
                alert_state = "Emergencia activa" if crisis_active else "Sin emergencia activa"
                alert_style = "DashboardError.TLabel" if crisis_active else "DashboardConnected.TLabel"
            else:
                alert_state = "Estado de emergencia desconocido"
                alert_style = "DashboardUnknown.TLabel"
            self._dashboard_alert_state_var.set(alert_state)
            self._dashboard_alert_state_label.configure(style=alert_style)
            self._dashboard_alert_summary_var.set(
                f"{data.get('alert_count', 0)} alertas registradas hoy · "
                f"{data.get('total_reads', 0)} confirmaciones de lectura"
            )
            recent = data.get("alerts", [])
            if recent:
                self._dashboard_recent_alerts_var.set(
                    "\n".join(
                        f"{item['sent_at']} · {item['category']} · {item['title']} "
                        f"({item['read_count']} lecturas)"
                        for item in recent
                    )
                )
            else:
                self._dashboard_recent_alerts_var.set("No hay alertas registradas hoy.")
        else:
            self._dashboard_alert_state_var.set("Datos de alertas no disponibles")
            self._dashboard_alert_state_label.configure(style="DashboardUnknown.TLabel")
            self._dashboard_alert_summary_var.set("No se pudieron consultar las lecturas del día.")
            self._dashboard_recent_alerts_var.set("No se puede determinar la actividad reciente.")

        if data.get("schedules_available"):
            counts = data.get("schedule_status_counts", {})
            self._dashboard_schedule_summary_var.set(
                f"En la consulta: {data.get('schedule_count', 0)} registros · "
                f"{counts.get('scheduled', 0)} pendientes · {data.get('upcoming_count', 0)} próximas · "
                f"{counts.get('sending', 0)} en despacho · "
                f"{counts.get('sent', 0) + counts.get('processed', 0)} enviadas · "
                f"{counts.get('partial', 0)} parciales · "
                f"{counts.get('failed', 0)} fallidas · "
                f"{counts.get('cancelled', 0)} canceladas · {counts.get('expired', 0)} vencidas."
            )
            upcoming = data.get("upcoming", [])
            if upcoming:
                self._dashboard_upcoming_var.set(
                    "Próximas:\n"
                    + "\n".join(
                        f"{item['send_at'].strftime('%d/%m %H:%M')} · {item['title']}"
                        for item in upcoming
                    )
                )
            else:
                self._dashboard_upcoming_var.set("No hay próximas programaciones pendientes en los registros consultados.")
        else:
            self._dashboard_schedule_summary_var.set("No se pudieron consultar las programaciones.")
            self._dashboard_upcoming_var.set("Estado de las programaciones no disponible.")

        if data.get("readings_available"):
            self._dashboard_reading_summary_var.set(
                f"{data.get('total_reads', 0)} confirmaciones registradas hoy. "
                "El total de destinatarios, las entregas y las lecturas pendientes no están disponibles en esta consulta."
            )
            self._dashboard_geo_summary_var.set(
                f"{data.get('geolocated_confirmations', 0)} confirmaciones incluyen ubicación válida, "
                f"distribuidas en {data.get('geolocated_alerts', 0)} alertas. "
                "La consulta no identifica incidentes geográficos."
            )
        else:
            self._dashboard_reading_summary_var.set("Confirmaciones de lectura no disponibles.")
            self._dashboard_geo_summary_var.set("No hay datos geográficos verificables para mostrar.")

        log_counts = data.get("local_log_counts", {})
        failed_schedules = data.get("schedule_status_counts", {}).get("failed", 0)
        failed_schedule_label = str(failed_schedules) if data.get("schedules_available") else "no disponible"
        failed_queries = len(data.get("errors", {}))
        self._dashboard_incident_summary_var.set(
            f"Registro local visible: {log_counts.get('errors', 0)} errores y "
            f"{log_counts.get('warnings', 0)} advertencias · "
            f"{failed_schedule_label} programaciones fallidas en la consulta · "
            f"{failed_queries} consultas de datos no disponibles."
        )
        recent_events = log_counts.get("recent_events", [])
        error_actions = [
            _dashboard_error_action(resource, str(error_type))
            for resource, error_type in data.get("errors", {}).items()
        ]
        if error_actions:
            recent_events = [
                "Atención del administrador:",
                *error_actions[:3],
                *recent_events,
            ]
        self._dashboard_recent_activity_var.set(
            "Eventos recientes:\n" + "\n".join(recent_events)
            if recent_events
            else "No hay advertencias o errores recientes en el registro visible."
        )
        checked_at = data.get("checked_at")
        if isinstance(checked_at, datetime):
            self._dashboard_last_checked_var.set(
                f"Última comprobación: {checked_at.strftime('%d/%m/%Y %H:%M:%S')}"
            )
        else:
            self._dashboard_last_checked_var.set("Última comprobación: hora no disponible")

    def _set_dashboard_service(
        self,
        name: str,
        state: str,
        detail: str,
        style: str,
    ) -> None:
        state_var = getattr(self, "_dashboard_status_vars", {}).get(name)
        detail_var = getattr(self, "_dashboard_status_detail_vars", {}).get(name)
        if state_var is not None:
            state_var.set(state)
        if detail_var is not None:
            detail_var.set(detail)
        status_label = getattr(self, "_dashboard_status_labels", {}).get(name)
        if status_label is not None:
            status_label.configure(style=style)

    def _build_send_view(self, frame: ttk.Frame) -> None:
        heading = ttk.Frame(frame, style="Main.TFrame")
        heading.pack(fill="x", pady=(0, 14))
        ttk.Label(heading, text="OPERACIONES · ALERTAS", style="PageEyebrow.TLabel").pack(anchor="w")
        ttk.Label(heading, text="Centro de despacho", style="PageTitle.TLabel").pack(
            anchor="w", pady=(2, 1)
        )
        ttk.Label(
            heading,
            text="Redacta, revisa el alcance y emite una alerta en el momento.",
            style="PageMuted.TLabel",
        ).pack(anchor="w")
        main = ttk.Frame(frame, style="Main.TFrame")
        main.pack(fill="both", expand=True)

        details = ttk.Frame(main, padding=18, style="Panel.TFrame")
        self._build_left(details)

        targets = ttk.Frame(main, padding=18, style="Panel.TFrame")
        self._build_targets(targets, include_schedule_controls=False)

        def _on_send_resize(event: tk.Event) -> None:
            width = event.width
            if width < 800:
                main.columnconfigure(0, weight=1, uniform="")
                main.columnconfigure(1, weight=0, uniform="")
                details.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, 10))
                targets.grid(row=1, column=0, sticky="nsew", padx=0, pady=(10, 0))
            else:
                main.columnconfigure(0, weight=1, uniform="send_cols")
                main.columnconfigure(1, weight=1, uniform="send_cols")
                details.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=0)
                targets.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=0)

        main.bind("<Configure>", _on_send_resize)

        schedule_panel = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        schedule_panel.pack(fill="x", pady=(12, 0))
        ttk.Label(schedule_panel, text="PROGRAMAR ENVÍO", style="PageSection.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            schedule_panel,
            text="Usa el mismo mensaje y destinatarios configurados arriba; selecciona cuándo y dónde despacharlo.",
            style="Muted.TLabel",
            wraplength=900,
            justify="left",
        ).pack(anchor="w", pady=(3, 10))
        self.schedule_controls_frame = ttk.Frame(schedule_panel, padding=10, style="Card.TFrame")
        self.schedule_controls_frame.pack(fill="x", pady=(0, 10))
        self._build_schedule_controls(self.schedule_controls_frame)
        self.schedule_submit_button = ttk.Button(
            schedule_panel,
            text="PROGRAMAR ALERTA",
            style="Accent.TButton",
            command=self._schedule_smart_alert,
        )
        self.schedule_submit_button.pack(anchor="w")
        self._register_action_button(self.schedule_submit_button)

    def _build_schedule_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Operaciones · Seguimiento",
            "Programaciones y seguimiento",
            "Consulta estados, próximos despachos, filtros y acciones disponibles.",
        )
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="both", expand=True)
        self._build_schedule_list(card)

    def _build_readings_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Supervisión · 01",
            "Confirmaciones de lectura",
            "Compara la recepción por rol y revisa quién confirmó cada alerta.",
        )
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="both", expand=True)
        self._build_readings_dashboard(card)

    def _build_audit_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Supervisión · 02",
            "Peritaje y auditoría",
            "Línea de tiempo, eventos y trazabilidad de reportes institucionales.",
        )

        # --- BARRA DE FILTROS SUPERIOR ---
        toolbar = ttk.Frame(frame, padding=10, style="Panel.TFrame")
        toolbar.pack(fill="x", pady=(0, 10))
        date_controls = ttk.Frame(toolbar, style="Toolbar.TFrame")
        role_controls = ttk.Frame(toolbar, style="Toolbar.TFrame")
        export_controls = ttk.Frame(toolbar, style="Toolbar.TFrame")
        date_controls.grid(row=0, column=0, sticky="w")
        role_controls.grid(row=0, column=1, sticky="w", padx=(12, 0))
        export_controls.grid(row=0, column=2, sticky="e")
        toolbar.columnconfigure(0, weight=1)

        ttk.Label(date_controls, text="Fecha", style="Muted.TLabel").pack(side="left")
        self.audit_date_var = tk.StringVar(value=datetime.now().strftime("%d/%m/%Y"))
        date_entry = ttk.Entry(date_controls, textvariable=self.audit_date_var, width=12)
        date_entry.pack(side="left", padx=(6, 4))

        btn_cal = ttk.Button(date_controls, text="📅", width=3, style="Ghost.TButton", command=lambda: self._open_calendar_picker(self.audit_date_var, on_select=self._refresh_forensic_data))
        btn_cal.pack(side="left", padx=(0, 6))

        date_entry.bind("<Return>", lambda _e: self._refresh_forensic_data())
        date_entry.bind("<FocusOut>", lambda _e: self._refresh_forensic_data())

        self._bind_mousewheel_date_stepper(date_entry, self._step_audit_date)
        self._bind_mousewheel_date_stepper(date_controls, self._step_audit_date)
        self._bind_mousewheel_date_stepper(btn_cal, self._step_audit_date)
        self._tooltip_manager.bind(date_entry, "Desliza la rueda del ratón para avanzar o retroceder de día al instante")
        self._tooltip_manager.bind(btn_cal, "Seleccionar fecha o deslizar rueda del ratón para cambiar de día")

        ttk.Button(date_controls, text="< Ant.", width=6, style="Ghost.TButton", command=lambda: self._step_audit_date(-1)).pack(side="left", padx=(0, 4))
        ttk.Button(date_controls, text="Hoy", style="Ghost.TButton", command=lambda: [self.audit_date_var.set(datetime.now().strftime("%d/%m/%Y")), self._refresh_forensic_data()]).pack(side="left", padx=(0, 4))
        ttk.Button(date_controls, text="Sig. >", width=6, style="Ghost.TButton", command=lambda: self._step_audit_date(1)).pack(side="left")

        ttk.Label(role_controls, text="Rol", style="Muted.TLabel").pack(side="left")
        self.audit_role_filter_var = tk.StringVar(value="todos")
        role_combo = ttk.Combobox(role_controls, textvariable=self.audit_role_filter_var, values=["todos", "personal", "estudiante", "familiar"], state="readonly", width=12)
        role_combo.pack(side="left", padx=(6, 0))
        role_combo.bind("<<ComboboxSelected>>", lambda _e: self._refresh_forensic_data())

        ttk.Button(export_controls, text="Reporte HTML", style="Ghost.TButton", command=self._export_forensic_html_report).pack(side="left", padx=(4, 0))
        ttk.Button(export_controls, text="Exportar CSV", style="Ghost.TButton", command=self._export_forensic_csv_report).pack(side="left", padx=(4, 0))

        def _reflow_audit_toolbar(event: tk.Event) -> None:
            compact = event.width < 760
            if compact:
                date_controls.grid_configure(row=0, column=0, columnspan=2, sticky="w", padx=0, pady=(0, 6))
                role_controls.grid_configure(row=1, column=0, sticky="w", padx=0, pady=0)
                export_controls.grid_configure(row=1, column=1, sticky="e", padx=0, pady=0)
                toolbar.columnconfigure(0, weight=1)
                toolbar.columnconfigure(1, weight=1)
            else:
                date_controls.grid_configure(row=0, column=0, columnspan=1, sticky="w", padx=0, pady=0)
                role_controls.grid_configure(row=0, column=1, sticky="w", padx=(12, 0), pady=0)
                export_controls.grid_configure(row=0, column=2, sticky="e", padx=0, pady=0)
                toolbar.columnconfigure(1, weight=0)
                toolbar.columnconfigure(2, weight=0)

        toolbar.bind("<Configure>", _reflow_audit_toolbar)

        # --- MAIN GRID ---
        grid = ttk.Frame(frame, style="Main.TFrame")
        grid.pack(fill="both", expand=True)

        # COLUMNA IZQUIERDA: TIMELINE CRONOLÓGICO
        left_card = ttk.Frame(grid, padding=14, style="Panel.TFrame")

        ttk.Label(left_card, text="Línea de Tiempo Táctica (Timeline Forense)", style="Section.TLabel").pack(anchor="w", pady=(0, 6))

        tree_frame = ttk.Frame(left_card, style="Panel.TFrame")
        tree_frame.pack(fill="both", expand=True)
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)
        columns = ("timestamp", "type", "actor", "status", "students", "sector")
        self.audit_tree = ttk.Treeview(tree_frame, columns=columns, show="headings", selectmode="browse", height=14)

        for col, text in [
            ("timestamp", "Hora Exacta ⇅"),
            ("type", "Evento ⇅"),
            ("actor", "Usuario / Emisor ⇅"),
            ("status", "Estado ⇅"),
            ("students", "Alumnos ⇅"),
            ("sector", "Sector / Aula ⇅")
        ]:
            self.audit_tree.heading(col, text=text, command=lambda _c=col: self._sort_tree_column(self.audit_tree, _c, False))

        self.audit_tree.column("timestamp", width=110, anchor="center")
        self.audit_tree.column("type", width=100, anchor="center")
        self.audit_tree.column("actor", width=140, anchor="w")
        self.audit_tree.column("status", width=110, anchor="center")
        self.audit_tree.column("students", width=70, anchor="center")
        self.audit_tree.column("sector", width=110, anchor="w")

        self.audit_tree.tag_configure("alert", foreground=self.colors["emergency"])
        self.audit_tree.tag_configure("report", foreground=self.colors["accent_glow"])
        self.audit_tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.audit_tree.yview)
        self.audit_tree.configure(yscrollcommand=sb.set)
        sb.grid(row=0, column=1, sticky="ns")
        audit_xscroll = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.audit_tree.xview)
        self.audit_tree.configure(xscrollcommand=audit_xscroll.set)
        audit_xscroll.grid(row=1, column=0, sticky="ew")

        self.audit_tree.bind("<<TreeviewSelect>>", self._on_audit_event_select)

        # COLUMNA DERECHA: FICHA PERICIAL POR USUARIO
        right_card = ttk.Frame(grid, padding=14, style="Panel.TFrame")

        def _on_audit_resize(event: tk.Event) -> None:
            width = event.width
            if width < 800:
                grid.columnconfigure(0, weight=1, uniform="")
                grid.columnconfigure(1, weight=0, uniform="")
                left_card.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, 10))
                right_card.grid(row=1, column=0, sticky="nsew", padx=0, pady=(10, 0))
            else:
                grid.columnconfigure(0, weight=3, uniform="audit_cols")
                grid.columnconfigure(1, weight=2, uniform="audit_cols")
                left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=0)
                right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=0)

        grid.bind("<Configure>", _on_audit_resize)

        ttk.Label(right_card, text="Ficha Pericial del Docente", style="Section.TLabel").pack(anchor="w", pady=(0, 8))

        self.lbl_audit_teacher_name = ttk.Label(right_card, text="Docente: -", font=self.fonts["title"])
        self.lbl_audit_teacher_name.pack(anchor="w", pady=(2, 0))

        self.lbl_audit_totals = ttk.Label(right_card, text="Conteo de Alumnos: -", style="Muted.TLabel")
        self.lbl_audit_totals.pack(anchor="w", pady=(2, 8))

        ttk.Label(right_card, text="Cadena de Cambios del Docente:", style="Muted.TLabel").pack(anchor="w", pady=(4, 2))

        self.txt_teacher_audit_chain = scrolledtext.ScrolledText(
            right_card,
            height=12,
            wrap="word",
            font=self.fonts["mono"],
            background=self.colors["log_bg"],
            foreground=self.colors["log_fg"],
            insertbackground=self.colors["accent_glow"],
            relief="flat",
            borderwidth=0,
        )
        self._style_text_surface(self.txt_teacher_audit_chain)
        self.txt_teacher_audit_chain.pack(fill="both", expand=True, pady=(2, 0))

        self._forensic_cache = {}

    def _refresh_forensic_data(self) -> None:
        date_val = getattr(self, "audit_date_var", tk.StringVar()).get().strip()
        if self._forensic_request_in_flight:
            return
        self._forensic_request_in_flight = True
        self._forensic_request_generation += 1
        generation = self._forensic_request_generation
        base_url = self._get_api_base_url()

        def worker() -> dict:
            response = self._api_request(
                "GET",
                f"/api/v1/forensics?date={date_val}",
                base_url=base_url,
                update_base_url=False,
            )
            if response.get("status") != "success":
                raise RuntimeError(response.get("message", "Error obteniendo datos forenses"))
            return response.get("data", {})

        def on_success(data: dict) -> None:
            self._forensic_request_in_flight = False
            if (
                generation != self._forensic_request_generation
                or date_val != self.audit_date_var.get().strip()
            ):
                if self._current_view == "audit":
                    self._refresh_forensic_data()
                return
            self._render_forensic_data(data)

        def on_error(exc: Exception) -> None:
            self._forensic_request_in_flight = False
            if generation != self._forensic_request_generation:
                return
            logging.getLogger(__name__).warning(
                "Consulta de peritaje falló (%s)", type(exc).__name__
            )
            messagebox.showerror("Error Peritaje", str(exc))

        self._submit_ui_task(
            "Consulta de peritaje",
            worker,
            on_success=on_success,
            on_error=on_error,
        )

    def _render_forensic_data(self, data: dict, reset_page: bool = True) -> None:
        self._forensic_cache = data
        events = data.get("events", [])
        role_filter = self.audit_role_filter_var.get().strip().lower()

        for item in self.audit_tree.get_children():
            self.audit_tree.delete(item)

        filtered_events = []
        for ev in events:
            if role_filter != "todos":
                ev_role = (ev.get("role") or "").lower()
                if ev.get("type") == "TACTICAL_REPORT" and ev_role != role_filter:
                    continue
            filtered_events.append(ev)

        import math
        page_size = 100
        total_events = len(filtered_events)
        total_pages = max(1, math.ceil(total_events / page_size))

        if reset_page or not hasattr(self, "_forensic_page"):
            self._forensic_page = 1
        if self._forensic_page > total_pages:
            self._forensic_page = total_pages
        if self._forensic_page < 1:
            self._forensic_page = 1

        start_idx = (self._forensic_page - 1) * page_size
        end_idx = min(start_idx + page_size, total_events)
        page_events = filtered_events[start_idx:end_idx]

        for ev in page_events:
            ts_display = self._format_timestamp_local(ev.get("timestamp"), only_time=True)
            ev_type = "DISPARO" if ev.get("type") == "ALERT_TRIGGER" else "REPORTE"
            actor = ev.get("user_name") or ev.get("actor") or "Mando Central"
            status = ev.get("status_text") or ("ALERTA" if ev.get("type") == "ALERT_TRIGGER" else "-")
            students = str(ev.get("students", "-")) if ev.get("type") == "TACTICAL_REPORT" else "-"
            sector = ev.get("sector") or "-"

            row_vals = (ts_display, ev_type, actor, status, students, sector)
            event_tag = "alert" if ev.get("type") == "ALERT_TRIGGER" else "report"
            self.audit_tree.insert("", "end", values=row_vals, tags=(event_tag,))

        self._reapply_sort_state(self.audit_tree)

        t_initial = data.get("total_students_initial", 0)
        t_final = data.get("total_students_final", 0)
        diff_str = f"({t_final - t_initial:+d})" if t_initial != t_final else "(Sin diferencias)"
        page_info = f"    [Pág. {self._forensic_page}/{total_pages} - Mostrando {start_idx + (1 if total_events > 0 else 0)}-{end_idx} de {total_events}]" if total_events > 0 else ""
        self.lbl_audit_totals.configure(text=f"Alumnos Total: Inicial = {t_initial}    Final = {t_final}  {diff_str}{page_info}")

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

        if category != "EMERGENCY" and not self.enable_lan_var.get() and not self.enable_fcm_var.get():
            messagebox.showwarning(
                "Canales Desactivados",
                "Tanto la red LAN como la Nube FCM están desactivadas en la configuración.\n\nActive al menos una vía de emisión en la pestaña 'Enviar' o 'Configuración'."
            )
            return

        self._show_panic_confirmation_modal(category, default_title, default_msg)

    def _show_panic_confirmation_modal(self, category: str, default_title: str, default_msg: str) -> None:
        modal = tk.Toplevel(self.root)
        modal.title("⚠️ ESCUDO DE CONFIRMACIÓN TÁCTICA")
        modal.geometry("480x280")
        modal.resizable(False, False)
        modal.transient(self.root)
        modal.grab_set()

        category_colors = {
            "EMERGENCY": "#DC2626",
            "SIMULACRO": "#7C3AED",
            "OPERATIONAL": "#D97706"
        }
        accent_color = category_colors.get(category, "#DC2626")

        frame = ttk.Frame(modal, padding=20, style="Panel.TFrame")
        frame.pack(fill="both", expand=True)

        category_titles = {
            "EMERGENCY": "🚨 DISPARO DE EMERGENCIA GENERAL",
            "SIMULACRO": "🟣 DISPARO DE SIMULACRO INSTITUCIONAL",
            "OPERATIONAL": "🔵 AVISO URGENTE"
        }

        ttk.Label(
            frame,
            text=category_titles.get(category, "DISPARO DE ALERTA"),
            style="PageTitle.TLabel",
            foreground=accent_color,
            font=("JetBrains Mono", 11, "bold")
        ).pack(anchor="w", pady=(0, 6))

        ttk.Label(
            frame,
            text=f"Título: {default_title}\n\n¿Confirma la emisión inmediata a TODA la institución?",
            style="PageMuted.TLabel",
            wraplength=440,
            justify="left"
        ).pack(anchor="w", pady=(0, 10))

        ttk.Label(
            frame,
            text="⚠️ ATENCIÓN: El disparo afectará a todos los receptores de la institución.",
            style="PageSection.TLabel",
            font=("JetBrains Mono", 9, "bold"),
            foreground=accent_color
        ).pack(anchor="center", pady=(0, 15))

        def cancel_panic(_event=None):
            modal.destroy()

        def confirm_panic():
            modal.destroy()
            self._execute_panic_dispatch(category, default_title, default_msg)

        btn_frame = ttk.Frame(frame, style="Panel.TFrame")
        btn_frame.pack(fill="x")
        btn_frame.columnconfigure(0, weight=1, uniform="panic_btn")
        btn_frame.columnconfigure(1, weight=1, uniform="panic_btn")

        btn_cancel = ttk.Button(btn_frame, text="🛑 CANCELAR DISPARO", style="Ghost.TButton", command=cancel_panic)
        btn_cancel.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        dispatch_btn_style = (
            "EmergencyActive.TButton" if category == "EMERGENCY"
            else "SimulacroActive.TButton" if category == "SIMULACRO"
            else "OperationalActive.TButton"
        )
        btn_now = ttk.Button(btn_frame, text="⚡ DISPARAR AHORA", style=dispatch_btn_style, command=confirm_panic)
        btn_now.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # Cerrojo de Seguridad: El botón Cancelar tiene el foco por defecto
        btn_cancel.focus_set()
        modal.bind("<Escape>", cancel_panic)

    def _execute_panic_dispatch(self, category: str, default_title: str, default_msg: str) -> None:
        if category == "EMERGENCY":
            self.enable_lan_var.set(True)
            self.enable_fcm_var.set(True)

        self.alert_category_var.set(category)
        self.title_var.set(default_title)
        self.message_text.delete("1.0", "end")
        self.message_text.insert("1.0", default_msg)
        self.use_default_title_var.set(False)
        self._send_alert_to_role("todos")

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

        inst_title = getattr(self.config, "institution_name", "Escuela de Agrotécnica Nro. 717")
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
        <strong>Generado el:</strong> {datetime.now().strftime("%d/%m/%Y %H:%M:%S")} &nbsp;|&nbsp;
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
            self.lbl_audit_teacher_name.configure(text=f"Agente / Evento: {actor_name}")
            self.txt_teacher_audit_chain.insert("1.0", f"Disparo/Evento General: {vals[1]} - {vals[3]}")
        else:
            reports = teacher_audits[target_key]
            first_rep = reports[0] if reports else {}
            r_raw = (first_rep.get("role") or first_rep.get("user_role") or "").lower()

            if "estudiante" in r_raw or "student" in r_raw:
                label_prefix = "Estudiante"
            elif "familiar" in r_raw or "familia" in r_raw or "family" in r_raw:
                label_prefix = "Familiar"
            else:
                label_prefix = "Personal / Agente"

            self.lbl_audit_teacher_name.configure(text=f"{label_prefix}: {target_key}")
            out = []
            prev_students = None
            for idx, r in enumerate(reports, 1):
                ts = self._format_timestamp_local(r.get("timestamp"), only_time=True)
                st = r.get("status_text", "-")
                sec = r.get("sector", "No especificado")
                stud = r.get("students", 0)
                bat = r.get("battery", 0)
                role_raw = (r.get("role") or r.get("user_role") or "").lower()
                rank_raw = r.get("rank")

                if "estudiante" in role_raw or "student" in role_raw:
                    role_badge = "Estudiante / Alumno"
                    rank_display = f"Estudiante ({r.get('grade') or 'Curso N/A'})"
                    is_staff = False
                elif "familiar" in role_raw or "familia" in role_raw or "family" in role_raw:
                    role_badge = "Familiar / Tutor"
                    rank_display = "Familiar / Tutor"
                    is_staff = False
                else:
                    role_badge = "Personal / Docente"
                    rank_display = rank_raw or "Personal Docente"
                    is_staff = True

                if not is_staff:
                    out.append(
                        f"==================================================\n"
                        f" REGISTRO #{idx} ({ts} hs) - {st}\n"
                        f"--------------------------------------------------\n"
                        f"• Perfil: {role_badge}\n"
                        f"• Ubicación / Sector: {sec}\n"
                        f"• Batería del Teléfono: {bat}%\n"
                    )
                else:
                    mod_warn = ""
                    if prev_students is not None and prev_students != stud:
                        diff = stud - prev_students
                        mod_warn = f"\n    ALERTA DE INCONSISTENCIA: Variación de alumnos ({diff:+d})"

                    prev_students = stud
                    out.append(
                        f"==================================================\n"
                        f" REPORTE #{idx} ({ts} hs) - {st}\n"
                        f"--------------------------------------------------\n"
                        f"• Cargo / Rol: {rank_display}\n"
                        f"• Aula / Sector: {sec}\n"
                        f"• Alumnos a Cargo: {stud} alumnos{mod_warn}\n"
                        f"• Batería del Teléfono: {bat}%\n"
                    )

            self.txt_teacher_audit_chain.insert("1.0", "\n".join(out))

        self.txt_teacher_audit_chain.configure(state="disabled")

    def _step_audit_date(self, delta_days: int) -> None:
        try:
            curr = parse_flexible_date(self.audit_date_var.get().strip())
        except ValueError:
            curr = datetime.now()
        new_dt = curr + timedelta(days=delta_days)
        self.audit_date_var.set(new_dt.strftime("%d/%m/%Y"))
        self._refresh_forensic_data()

    def _step_schedule_date(self, delta_days: int) -> None:
        try:
            curr = parse_flexible_date(self.schedule_date_var.get().strip())
        except ValueError:
            curr = datetime.now()
        new_dt = curr + timedelta(days=delta_days)
        self.schedule_date_var.set(new_dt.strftime("%d/%m/%Y"))
        self._update_schedule_summary()

    def _build_maps_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Supervisión · 03",
            "Situación geográfica",
            "El editor administra datos geográficos; el mapa táctico los representa para supervisión.",
        )

        content = ttk.Frame(frame, style="Main.TFrame")
        content.pack(fill="x")
        content.columnconfigure(0, weight=1)
        content.columnconfigure(1, weight=1)

        # Editor de información geográfica
        editor_card = ttk.Frame(content, padding=20, style="Panel.TFrame")
        editor_card.grid(row=0, column=0, padx=(0, 10), sticky="nsew")
        ttk.Label(editor_card, text="Editor de mapas", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            editor_card,
            text="Administra marcadores, establecimientos, ubicaciones y zonas con las herramientas existentes.",
            style="Muted.TLabel",
            wraplength=350,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))
        ttk.Button(
            editor_card,
            text="Abrir editor de mapas",
            style="Accent.TButton",
            command=self._open_map_editor,
        ).pack(fill="x")

        # Mapa táctico de solo supervisión
        live_card = ttk.Frame(content, padding=20, style="Panel.TFrame")
        live_card.grid(row=0, column=1, padx=(10, 0), sticky="nsew")
        ttk.Label(live_card, text="Mapa táctico", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            live_card,
            text="Supervisa en el mapa los datos geográficos disponibles sin modificar su administración.",
            style="Muted.TLabel",
            wraplength=350,
            justify="left",
        ).pack(anchor="w", pady=(8, 16))
        ttk.Button(
            live_card,
            text="Abrir mapa táctico",
            style="Accent.TButton",
            command=self._open_live_map,
        ).pack(fill="x")

        def _reflow_map_cards(event: tk.Event) -> None:
            compact = event.width < 720
            content.columnconfigure(0, weight=1 if compact else 1, uniform="" if compact else "maps")
            content.columnconfigure(1, weight=0 if compact else 1, uniform="" if compact else "maps")
            editor_card.grid_configure(row=0, column=0, padx=0 if compact else (0, 8), pady=(0, 10) if compact else 0)
            live_card.grid_configure(row=1 if compact else 0, column=0 if compact else 1, padx=0 if compact else (8, 0), pady=0)

        content.bind("<Configure>", _reflow_map_cards)

        map_backup_card = ttk.Frame(frame, padding=20, style="Panel.TFrame")
        map_backup_card.pack(fill="x", pady=(14, 0))
        ttk.Label(
            map_backup_card,
            text="Respaldo de mapas tácticos",
            style="Section.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            map_backup_card,
            text=(
                "Desde el editor puedes exportar el perfil seleccionado a un archivo "
                ".agmap.json e importar una copia como un perfil nuevo. Los mapas "
                "existentes se conservan."
            ),
            style="Muted.TLabel",
            wraplength=760,
            justify="left",
        ).pack(anchor="w", pady=(8, 12))
        ttk.Button(
            map_backup_card,
            text="Abrir editor para exportar o importar mapas",
            style="Ghost.TButton",
            command=self._open_map_editor,
        ).pack(anchor="w", fill="x")

        ttk.Label(
            frame,
            text="Nota: Se requiere conexión a la red local del servidor para acceder a estas herramientas.",
            style="SubtleMuted.TLabel",
        ).pack(anchor="w", pady=(20, 0))

    def _open_map_editor(self) -> None:
        import webbrowser
        base_url = self._get_api_base_url()
        webbrowser.open(f"{base_url}/static/map_editor.html")

    def _open_live_map(self) -> None:
        import webbrowser
        base_url = self._get_api_base_url()
        webbrowser.open(f"{base_url}/static/live_map.html")

    def _build_config_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Sistema · 01",
            "Configuración del servidor",
            "Ajusta los canales y servicios. Los cambios se guardan desde esta vista.",
        )
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="x")
        self._build_right(card)

    def _build_activity_view(self, frame: ttk.Frame) -> None:
        self._build_page_heading(
            frame,
            "Sistema · 02",
            "Actividad del sistema",
            "Registro cronológico de eventos y diagnósticos de la operación.",
        )
        card = ttk.Frame(frame, padding=18, style="Panel.TFrame")
        card.pack(fill="both", expand=True)
        self._build_log(card)

    def _bind_mousewheel(self) -> None:
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)
        self.root.bind_all("<ButtonPress-1>", self._on_global_mouse_press, add="+")
        self.root.bind_all("<ButtonRelease-1>", self._on_global_mouse_release, add="+")

    def _bind_tactical_hotkeys(self) -> None:
        self.root.bind("<Control-Shift-E>", lambda e: self._show_view("send"))
        self.root.bind("<Control-Shift-e>", lambda e: self._show_view("send"))
        self.root.bind("<Control-Shift-S>", lambda e: self._show_view("schedule"))
        self.root.bind("<Control-Shift-s>", lambda e: self._show_view("schedule"))
        self.root.bind("<Control-m>", lambda e: self._show_view("maps"))
        self.root.bind("<Control-M>", lambda e: self._show_view("maps"))
        self.root.bind("<F5>", lambda e: self._refresh_current_view())

    def _refresh_current_view(self) -> None:
        if self._current_view == "readings":
            self._fetch_readings()
        elif self._current_view == "activity":
            self._refresh_activity_log()
        elif self._current_view == "audit":
            self._refresh_forensic_data()
        elif self._current_view == "home":
            self._refresh_operational_dashboard()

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

    def _sort_tree_column(self, tree: ttk.Treeview, col: str, reverse: bool = False) -> None:
        if not hasattr(self, "_tree_sort_states"):
            self._tree_sort_states = {}
        self._tree_sort_states[tree] = {"column": col, "reverse": reverse}

        l = [(tree.set(k, col), k) for k in tree.get_children('')]
        try:
            l.sort(key=lambda t: float(t[0].replace("%", "").strip()), reverse=reverse)
        except ValueError:
            l.sort(key=lambda t: t[0].lower(), reverse=reverse)

        for index, (val, k) in enumerate(l):
            tree.move(k, '', index)

        tree.heading(col, command=lambda _c=col: self._sort_tree_column(tree, _c, not reverse))

    def _reapply_sort_state(self, tree: ttk.Treeview) -> None:
        if not hasattr(self, "_tree_sort_states"):
            return
        state = self._tree_sort_states.get(tree)
        if state:
            self._sort_tree_column(tree, state["column"], state["reverse"])

    def _scroll_treeview(self, tree: ttk.Treeview, event: tk.Event) -> None:
        if getattr(event, "num", None) == 4:
            tree.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            tree.yview_scroll(1, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if event.delta else 0
            if delta:
                tree.yview_scroll(delta, "units")

    def _on_mousewheel(self, event: tk.Event) -> str | None:
        canvas = getattr(self, "_scroll_canvas", None)
        if canvas is None:
            return None

        # Si todo el contenido del canvas cabe holgadamente en pantalla, fijar en top y no hacer scroll
        try:
            canvas.update_idletasks()
            c_h = canvas.winfo_height()
            bbox = canvas.bbox("all")
            if bbox:
                content_h = bbox[3] - bbox[1]
                if content_h <= c_h:
                    canvas.yview_moveto(0)
                    return "break"
        except Exception:
            pass

        target = self._widget_under_pointer(event)
        if target:
            for schedule_tree in getattr(self, "_schedule_trees", []):
                if self._is_descendant(target, schedule_tree):
                    self._scroll_treeview(schedule_tree, event)
                    return "break"
            for schedule_tree, schedule_scrollbar in zip(
                getattr(self, "_schedule_trees", []),
                getattr(self, "_schedule_scrollbars", []),
            ):
                if self._is_descendant(target, schedule_scrollbar):
                    self._scroll_treeview(schedule_tree, event)
                    return "break"

            # Prevenir que la ventana haga scroll si el puntero está sobre Combobox, Spinbox, Listbox o Steppers
            current = target
            while current is not None:
                if getattr(current, "_is_stepper", False):
                    return "break"
                c_class = ""
                try:
                    c_class = current.winfo_class().lower()
                except Exception:
                    pass
                if "combobox" in c_class or "spinbox" in c_class or "listbox" in c_class:
                    return "break"
                current = getattr(current, "master", None)

        if getattr(event, "num", None) == 4:
            canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            canvas.yview_scroll(1, "units")
        else:
            delta = int(-1 * (event.delta / 120)) if event.delta else 0
            if delta:
                canvas.yview_scroll(delta, "units")
        return None

    def _on_global_mouse_press(self, _event: tk.Event) -> None:
        self._mouse_down = True

    def _on_global_mouse_release(self, _event: tk.Event) -> None:
        self._mouse_down = False
        if self._enable_on_release and not self._action_in_progress:
            self._enable_on_release = False
            self._set_action_buttons_state("normal")

    def _clear_all_editor_inputs(self) -> None:
        self._clear_title_input()
        self._clear_message_input()

    def _build_left(self, frame: ttk.Frame) -> None:
        ttk.Label(frame, text="1. Redacción de Alerta", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Configura el canal, categoría y redacta el mensaje de transmisión.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # --- 1. SECCIÓN CATEGORÍA DE ALERTA (FILA ANCHA COMPLETA) ---
        cat_card = ttk.Frame(frame, padding=12, style="Card.TFrame")
        cat_card.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        cat_card.columnconfigure(0, weight=1)

        cat_header = ttk.Frame(cat_card, style="Card.TFrame")
        cat_header.pack(fill="x")
        ttk.Label(cat_header, text="✦ Categoría de Alerta", style="Section.TLabel").pack(side="left")
        ttk.Button(
            cat_header,
            text="ℹ",
            width=3,
            style="Ghost.TButton",
            command=self._show_category_info,
        ).pack(side="left", padx=(6, 0))

        self._operational_credits_label = ttk.Label(
            cat_header,
            text="Avisos operativos restantes hoy: -/9",
            style="Muted.TLabel",
        )
        self._operational_credits_label.pack(side="right")

        category_buttons = ttk.Frame(cat_card, style="Card.TFrame")
        category_buttons.pack(fill="x", pady=(8, 2))
        category_buttons.columnconfigure(0, weight=1)
        category_buttons.columnconfigure(1, weight=1)
        category_buttons.columnconfigure(2, weight=1)

        self._category_buttons = {
            "OPERATIONAL": ttk.Button(
                category_buttons,
                text="Aviso operativo",
                command=lambda: self._set_alert_category("OPERATIONAL"),
            ),
            "EMERGENCY": ttk.Button(
                category_buttons,
                text="Emergencia",
                command=lambda: self._set_alert_category("EMERGENCY"),
            ),
            "SIMULACRO": ttk.Button(
                category_buttons,
                text="Simulacro",
                command=lambda: self._set_alert_category("SIMULACRO"),
            ),
        }
        self._category_buttons["OPERATIONAL"].grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self._category_buttons["EMERGENCY"].grid(row=0, column=1, sticky="ew", padx=(3, 3))
        self._category_buttons["SIMULACRO"].grid(row=0, column=2, sticky="ew", padx=(3, 0))

        # --- 2. HERRAMIENTAS DE REDACCIÓN (MENSAJES PREDEFINIDOS Y BORRADORES EN 2 COLUMNAS RESPONSIVAS) ---
        tools_grid = ttk.Frame(frame, style="Main.TFrame")
        tools_grid.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        # CARD A: MENSAJES RÁPIDOS PREDEFINIDOS
        qm_card = ttk.Frame(tools_grid, padding=12, style="Card.TFrame")
        qm_card.columnconfigure(0, weight=1)

        qm_hdr = ttk.Frame(qm_card, style="Card.TFrame")
        qm_hdr.pack(fill="x", pady=(0, 6))
        ttk.Label(qm_hdr, text="★ Mensajes Predefinidos", style="Section.TLabel").pack(side="left")

        ttk.Checkbutton(
            qm_hdr,
            text="Modo Pruebas",
            variable=self.show_test_messages_var,
            command=self._refresh_quick_messages_combo,
        ).pack(side="right")

        qm_controls = ttk.Frame(qm_card, style="Card.TFrame")
        qm_controls.pack(fill="x")
        qm_controls.columnconfigure(0, weight=1)

        self.quick_message_var = tk.StringVar()
        self.quick_message_combo = ttk.Combobox(
            qm_controls,
            textvariable=self.quick_message_var,
            state="readonly",
        )
        self.quick_message_combo.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.quick_message_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_quick_message())

        ttk.Button(qm_controls, text="⚙ Plantillas", style="Ghost.TButton", command=self._open_quick_messages_manager).grid(
            row=0, column=1, padx=(4, 0)
        )

        # CARD B: AUDIENCIA & BORRADOR POR TÓPICO
        draft_card = ttk.Frame(tools_grid, padding=12, style="Card.TFrame")
        draft_card.columnconfigure(0, weight=1)

        draft_bar_top = ttk.Frame(draft_card, style="Card.TFrame")
        draft_bar_top.pack(fill="x", pady=(0, 6))

        lbl_draft_title = ttk.Label(draft_bar_top, text="✦ Borrador por Tópico", style="Section.TLabel")
        lbl_draft_title.pack(anchor="w")

        draft_btns_frame = ttk.Frame(draft_card, style="Card.TFrame")
        draft_btns_frame.pack(fill="x")

        self._gui_draft_buttons = {}
        draft_roles = [
            ("todos", "👥 Todos"),
            ("estudiante", "👤 Estudiantes"),
            ("personal", "🏢 Personal"),
            ("familiar", "👥 Familias"),
        ]

        for index, (r_key, r_label) in enumerate(draft_roles):
            btn = ttk.Button(
                draft_btns_frame,
                text=r_label,
                style="Accent.TButton" if r_key == "todos" else "Ghost.TButton",
                command=lambda r=r_key: self._switch_gui_draft_context(r)
            )
            btn.grid(row=0, column=index, sticky="ew", padx=2, pady=2)
            draft_btns_frame.columnconfigure(index, weight=1)
            self._gui_draft_buttons[r_key] = btn

        self._draft_status_lbl = ttk.Label(
            draft_card,
            text="Borrador activo: 👥 Todos (Toda la comunidad)",
            style="Muted.TLabel",
            font=self.fonts["small"],
        )
        self._draft_status_lbl.pack(anchor="w", pady=(6, 0))

        self._active_gui_draft_role = "todos"
        self._update_gui_draft_buttons()

        def _reflow_draft_buttons(event: tk.Event) -> None:
            width = event.width
            if width < 300:
                cols = 1
            else:
                cols = 2

            for i in range(4):
                draft_btns_frame.columnconfigure(i, weight=1 if i < cols else 0)

            for idx, (r_key, _) in enumerate(draft_roles):
                btn = self._gui_draft_buttons[r_key]
                r = idx // cols
                c = idx % cols
                btn.grid_configure(row=r, column=c, sticky="ew", padx=2, pady=2)

        draft_card.bind("<Configure>", _reflow_draft_buttons)

        def _reflow_tools_grid(event: tk.Event) -> None:
            width = event.width
            if width < 540:
                tools_grid.columnconfigure(0, weight=1, uniform="")
                tools_grid.columnconfigure(1, weight=0, uniform="")
                qm_card.grid_configure(row=0, column=0, columnspan=2, sticky="ew", padx=0, pady=(0, 8))
                draft_card.grid_configure(row=1, column=0, columnspan=2, sticky="ew", padx=0, pady=0)
            else:
                tools_grid.columnconfigure(0, weight=1, uniform="tools_cols")
                tools_grid.columnconfigure(1, weight=1, uniform="tools_cols")
                qm_card.grid_configure(row=0, column=0, columnspan=1, sticky="nsew", padx=(0, 4), pady=0)
                draft_card.grid_configure(row=0, column=1, columnspan=1, sticky="nsew", padx=(4, 0), pady=0)

        tools_grid.bind("<Configure>", _reflow_tools_grid)

        # --- 3. EDITOR PRINCIPAL DE ALERTA (UNIFICADO) ---
        editor_card = ttk.Frame(frame, padding=12, style="Card.TFrame")
        editor_card.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(0, 10))
        editor_card.columnconfigure(0, weight=1)
        editor_card.rowconfigure(4, weight=1)

        # Header del Editor con Toolbar de Acciones Simétricas y Responsivas
        editor_hdr = ttk.Frame(editor_card, style="Card.TFrame")
        editor_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        editor_hdr.columnconfigure(0, weight=1)

        editor_title_bar = ttk.Frame(editor_hdr, style="Card.TFrame")
        editor_title_bar.pack(fill="x", pady=(0, 6))

        ttk.Label(editor_title_bar, text="📄 Redacción del Mensaje", style="Section.TLabel").pack(side="left")

        # Grilla de Acciones del Editor con Ancho Uniforme
        editor_actions_grid = ttk.Frame(editor_hdr, style="Card.TFrame")
        editor_actions_grid.pack(fill="x")
        editor_actions_grid.columnconfigure(0, weight=1)
        editor_actions_grid.columnconfigure(1, weight=1)

        btn_save_tpl = ttk.Button(
            editor_actions_grid,
            text="★ Guardar como Plantilla",
            style="Ghost.TButton",
            command=self._save_current_draft_as_quick_message,
        )
        btn_save_tpl.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._tooltip_manager.bind(btn_save_tpl, "Guarda el título y mensaje actual en la lista de plantillas predefinidas")

        btn_clear_all = ttk.Button(
            editor_actions_grid,
            text="🧹 Limpiar Campos",
            style="Ghost.TButton",
            command=self._clear_all_editor_inputs,
        )
        btn_clear_all.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self._tooltip_manager.bind(btn_clear_all, "Vacía el título y cuerpo del mensaje del editor actual")

        # Título de la Alerta
        title_header = ttk.Frame(editor_card, style="Card.TFrame")
        title_header.grid(row=1, column=0, sticky="ew", pady=(4, 2))
        ttk.Label(title_header, text="Título de la Alerta", style="Muted.TLabel", font=self.fonts["small_bold"]).pack(side="left")

        self.title_count_label = ttk.Label(title_header, text=f"{0}/{TITLE_LIMIT}", style="Muted.TLabel")
        self.title_count_label.pack(side="right")

        self.title_entry = ttk.Entry(editor_card, textvariable=self.title_var)
        self.title_entry.grid(row=2, column=0, sticky="ew", pady=(0, 4))

        self.use_default_title_check = ttk.Checkbutton(
            editor_card,
            text="Usar título por defecto según categoría",
            variable=self.use_default_title_var,
            command=self._toggle_title,
        )
        self.use_default_title_check.grid(row=3, column=0, sticky="w", pady=(0, 8))

        # Cuerpo del Mensaje
        message_header = ttk.Frame(editor_card, style="Card.TFrame")
        message_header.grid(row=4, column=0, sticky="ew", pady=(0, 2))
        ttk.Label(message_header, text="Cuerpo del Mensaje", style="Muted.TLabel", font=self.fonts["small_bold"]).pack(side="left")

        self._payload_bytes_label = ttk.Label(
            message_header,
            text=f"Cuerpo del mensaje: 0/{MESSAGE_BODY_LIMIT} caracteres",
            style="Muted.TLabel",
        )
        self._payload_bytes_label.pack(side="right")

        self.message_text = scrolledtext.ScrolledText(
            editor_card,
            height=6,
            wrap="word",
            font=self.fonts["body"],
            background=self.colors["input_bg"],
            foreground=self.colors["text"],
            insertbackground=self.colors["accent_dark"],
            relief="solid",
            borderwidth=1,
        )
        self._style_text_surface(self.message_text)
        self.message_text.grid(row=5, column=0, sticky="nsew", pady=(0, 4))
        self.message_text.bind("<<Modified>>", self._on_message_change)

        self._limit_hint_label = ttk.Label(editor_card, text="", style="Muted.TLabel")
        self._limit_hint_label.grid_remove()

        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(4, weight=1)

        self.title_var.trace_add("write", self._on_title_change)
        self.event_id_var.trace_add("write", self._on_event_id_change)
        self.broadcast_var.trace_add("write", self._update_detected_broadcast)

    def _build_targets(
        self, frame: ttk.Frame, *, include_schedule_controls: bool = True
    ) -> None:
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
        self._role_send_controls = []

        channel_controls = ttk.Frame(frame, padding=10, style="Card.TFrame")
        channel_controls.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 10))
        self._build_channel_controls(channel_controls)

        # UNIFICACIÓN: TARJETA ÚNICA INTEGRADA DE DESTINATARIOS
        target_card = ttk.Frame(frame, padding=10, style="Card.TFrame")
        target_card.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        ts_hdr = ttk.Frame(target_card, style="Card.TFrame")
        ts_hdr.pack(fill="x", pady=(0, 6))
        ttk.Label(ts_hdr, text="✦ Destinatarios de la Alerta", style="Section.TLabel").pack(side="left")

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

        ttk.Button(ts_hdr, text="Limpiar", style="Ghost.TButton", command=_sel_none_targets).pack(side="right", padx=(2, 0))
        ttk.Button(ts_hdr, text="Todos", style="Ghost.TButton", command=_sel_all_targets).pack(side="right")

        cards = ttk.Frame(target_card, style="Card.TFrame")
        cards.pack(fill="x", pady=(4, 2))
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
                "button_style": "PersonalSelected.TButton",
            },
            {
                "key": "estudiantes",
                "label": "Estudiantes",
                "topic_var": self.topic_students_var,
                "port_var": self.lan_port_estudiante_var,
                "card_style": "EstudianteCard.TFrame",
                "header_style": "EstudianteHeader.TLabel",
                "body_style": "EstudianteBody.TLabel",
                "button_style": "EstudianteSelected.TButton",
            },
            {
                "key": "familiar",
                "label": "Familiar",
                "topic_var": self.topic_families_var,
                "port_var": self.lan_port_familiar_var,
                "card_style": "FamiliarCard.TFrame",
                "header_style": "FamiliarHeader.TLabel",
                "body_style": "FamiliarBody.TLabel",
                "button_style": "FamiliarSelected.TButton",
            },
        ]

        for idx, role in enumerate(role_defs):
            self._build_target_card(cards, idx, role)

        role_cards = cards.winfo_children()

        def _reflow_target_cards(event: tk.Event) -> None:
            compact = event.width < 480
            for col in range(3):
                cards.columnconfigure(
                    col,
                    weight=1 if (compact and col == 0) or not compact else 0,
                    uniform="" if compact else "roles",
                )
            for index, role_card in enumerate(role_cards):
                role_card.grid_configure(
                    row=index if compact else 0,
                    column=0 if compact else index,
                    padx=0 if compact else 4,
                    pady=(0, 8) if compact and index < len(role_cards) - 1 else 0,
                )

        cards.bind("<Configure>", _reflow_target_cards)

        if include_schedule_controls:
            self.schedule_controls_frame = ttk.Frame(frame, padding=10, style="Card.TFrame")
            self.schedule_controls_frame.grid(
                row=4, column=0, columnspan=3, sticky="ew", pady=(8, 0)
            )
            self._build_schedule_controls(self.schedule_controls_frame)

        # La misma acción cambia según el modo activo del editor compartido.
        self.smart_send_button = ttk.Button(
            frame,
            text="EMITIR ALERTA AHORA",
            style="All.TButton",
            command=self._submit_current_alert,
        )
        self.smart_send_button.grid(
            row=5, column=0, columnspan=3, sticky="ew", pady=(10, 8)
        )
        self._register_action_button(self.smart_send_button)

        self.clear_crisis_button = ttk.Button(
            frame,
            text="Finalizar Crisis Global (Fin de Alerta)",
            style="Ghost.TButton",
            command=self._guard_action(self._send_global_all_clear),
        )
        self.clear_crisis_button.grid(
            row=6, column=0, columnspan=3, sticky="ew", pady=(4, 0)
        )
        self._register_action_button(self.clear_crisis_button)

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

        def _reflow_channel_buttons(event: tk.Event) -> None:
            compact = event.width < 480
            for col in range(3):
                buttons_frame.columnconfigure(
                    col,
                    weight=1 if (compact and col == 0) or not compact else 0,
                    uniform="" if compact else "channels",
                )
            for index, button in enumerate(self._channel_buttons.values()):
                button.grid_configure(
                    row=index if compact else 0,
                    column=0 if compact else index,
                    padx=0 if compact else (0, 6) if index < 2 else 0,
                    pady=(0, 5) if compact and index < 2 else 0,
                )

        buttons_frame.bind("<Configure>", _reflow_channel_buttons)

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
        ttk.Label(frame, text="Fecha y hora de ejecución", style="Section.TLabel").grid(
            row=0, column=0, columnspan=4, sticky="w"
        )
        ttk.Label(
            frame,
            text="Usa la hora local del servidor. La programación conservará el contenido, los roles y canales seleccionados arriba.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=4, sticky="w", pady=(0, 8))

        fields = ttk.Frame(frame, style="Card.TFrame")
        fields.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(0, 8))
        fields.columnconfigure(0, weight=1)
        fields.columnconfigure(1, weight=1)

        # Cargar fecha/hora por defecto en formato argentino si está vacía
        if not self.schedule_date_var.get():
            self._set_schedule_in(5)

        # Box 1: Fecha (DD/MM/AAAA)
        date_box = ttk.Frame(fields, padding=8, style="Inset.TFrame")
        date_box.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        date_hdr = ttk.Frame(date_box, style="Inset.TFrame")
        date_hdr.pack(fill="x")
        ttk.Label(date_hdr, text="Fecha (DD/MM/AAAA)", style="Inset.TLabel").pack(side="left")

        btn_pick_date = ttk.Button(
            date_hdr,
            text="📅 Calendario y Hora",
            style="Ghost.TButton",
            command=self._open_date_picker_dialog,
        )
        btn_pick_date.pack(side="right")
        self._tooltip_manager.bind(btn_pick_date, "Abre el selector visual 2-en-1 para elegir fecha y hora exactas")

        entry_date = ttk.Entry(date_box, textvariable=self.schedule_date_var, width=14)
        entry_date.pack(fill="x", pady=(4, 2))
        entry_date.bind("<KeyRelease>", self._update_schedule_summary)
        self._bind_mousewheel_date_stepper(entry_date, self._step_schedule_date)

        # Box 2: Hora (HH:MM 24h)
        time_box = ttk.Frame(fields, padding=8, style="Inset.TFrame")
        time_box.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        time_hdr = ttk.Frame(time_box, style="Inset.TFrame")
        time_hdr.pack(fill="x")
        ttk.Label(time_hdr, text="Hora de Ejecución (24h)", style="Inset.TLabel").pack(side="left")

        time_combo_frame = ttk.Frame(time_box, style="Inset.TFrame")
        time_combo_frame.pack(fill="x", pady=(4, 2))

        hh_values = [f"{h:02d}" for h in range(24)]
        mm_values = [f"{m:02d}" for m in range(0, 60, 5)]

        hh_combo = ttk.Combobox(time_combo_frame, values=hh_values, width=4, state="readonly")
        hh_combo.set("12")
        hh_combo.pack(side="left")

        ttk.Label(time_combo_frame, text=":", style="Section.TLabel").pack(side="left", padx=2)

        mm_combo = ttk.Combobox(time_combo_frame, values=mm_values, width=4, state="readonly")
        mm_combo.set("00")
        mm_combo.pack(side="left")

        def _sync_time_combos_from_var() -> None:
            raw_t = self.schedule_time_var.get().strip()
            if ":" in raw_t:
                parts = raw_t.split(":")
                if len(parts) == 2 and parts[0] in hh_values and parts[1] in mm_values:
                    hh_combo.set(parts[0])
                    mm_combo.set(parts[1])

        def _on_time_combos_changed(_event=None) -> None:
            self.schedule_time_var.set(f"{hh_combo.get()}:{mm_combo.get()}")
            self._update_schedule_summary()

        def _step_time_combo(combo: ttk.Combobox, event: tk.Event, values: list[str]) -> str:
            if not values:
                return "break"
            curr = combo.get()
            try:
                idx = values.index(curr)
            except ValueError:
                idx = 0
            num = getattr(event, "num", None)
            delta = getattr(event, "delta", 0)
            if num == 4 or delta > 0:
                idx = (idx - 1) % len(values)
            elif num == 5 or delta < 0:
                idx = (idx + 1) % len(values)
            combo.set(values[idx])
            _on_time_combos_changed()
            return "break"

        hh_combo.bind("<<ComboboxSelected>>", _on_time_combos_changed)
        mm_combo.bind("<<ComboboxSelected>>", _on_time_combos_changed)

        hh_combo.bind("<Key>", lambda _e: "break")
        mm_combo.bind("<Key>", lambda _e: "break")

        hh_combo.bind("<MouseWheel>", lambda e: _step_time_combo(hh_combo, e, hh_values))
        hh_combo.bind("<Button-4>", lambda e: _step_time_combo(hh_combo, e, hh_values))
        hh_combo.bind("<Button-5>", lambda e: _step_time_combo(hh_combo, e, hh_values))

        mm_combo.bind("<MouseWheel>", lambda e: _step_time_combo(mm_combo, e, mm_values))
        mm_combo.bind("<Button-4>", lambda e: _step_time_combo(mm_combo, e, mm_values))
        mm_combo.bind("<Button-5>", lambda e: _step_time_combo(mm_combo, e, mm_values))

        self._tooltip_manager.bind(hh_combo, "Selecciona o gira la rueda del ratón para cambiar la hora de 00 a 23 hs")
        self._tooltip_manager.bind(mm_combo, "Selecciona o gira la rueda del ratón para cambiar los minutos en pasos de 5 min")

        # Fila Única de Presets Rápidos de 1-Toque (Relativos y Fijos)
        presets_panel = ttk.Frame(frame, style="Card.TFrame")
        presets_panel.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(0, 6))
        for col in range(7):
            presets_panel.columnconfigure(col, weight=1, uniform="sched_pre")

        ttk.Button(presets_panel, text="⚡ +5m", style="Ghost.TButton", command=lambda: [self._set_schedule_in(5), _sync_time_combos_from_var()]).grid(row=0, column=0, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="⚡ +15m", style="Ghost.TButton", command=lambda: [self._set_schedule_in(15), _sync_time_combos_from_var()]).grid(row=0, column=1, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="⚡ +30m", style="Ghost.TButton", command=lambda: [self._set_schedule_in(30), _sync_time_combos_from_var()]).grid(row=0, column=2, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="⚡ +1h", style="Ghost.TButton", command=lambda: [self._set_schedule_in(60), _sync_time_combos_from_var()]).grid(row=0, column=3, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="⏰ Hoy 12:00", style="Ghost.TButton", command=lambda: [self._set_schedule_date_preset(0), self._set_schedule_time_preset(12, 0), _sync_time_combos_from_var()]).grid(row=0, column=4, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="📅 Mañana 08:00", style="Ghost.TButton", command=lambda: [self._set_schedule_date_preset(1), self._set_schedule_time_preset(8, 0), _sync_time_combos_from_var()]).grid(row=0, column=5, sticky="ew", padx=1)
        ttk.Button(presets_panel, text="📅 En 7 Días", style="Ghost.TButton", command=lambda: [self._set_schedule_date_preset(7), _sync_time_combos_from_var()]).grid(row=0, column=6, sticky="ew", padx=1)

        def _reflow_schedule_fields(event: tk.Event) -> None:
            compact = event.width < 540
            date_box.grid_configure(row=0, column=0, padx=(0, 6) if not compact else 0, pady=0 if not compact else (0, 6))
            time_box.grid_configure(row=1 if compact else 0, column=0 if compact else 1, padx=(0, 6) if not compact else 0, pady=0)
            fields.columnconfigure(0, weight=1)
            fields.columnconfigure(1, weight=0 if compact else 1)

        fields.bind("<Configure>", _reflow_schedule_fields)

        # Banner de Resumen Legible en Tiempo Real
        self._schedule_summary_label = ttk.Label(
            frame,
            textvariable=self.schedule_summary_var,
            style="Muted.TLabel",
            font=self.fonts["small_bold"],
            foreground=self.colors.get("accent_glow", "#60A5FA"),
        )
        self._schedule_summary_label.grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 6))

        self._update_schedule_summary()

        # --- SELECCIÓN DE VÍA DE EJECUCIÓN (LOCAL VS NUBE) ---
        dispatch_header = ttk.Frame(frame, style="Card.TFrame")
        dispatch_header.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(12, 6))

        ttk.Label(dispatch_header, text="🌐 Motor de Ejecución (¿Dónde se despachará?)", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            dispatch_header,
            text="Selecciona quién enviará la alerta programada a la hora fijada:",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        dispatch_cards_frame = ttk.Frame(frame, style="Card.TFrame")
        dispatch_cards_frame.grid(row=6, column=0, columnspan=4, sticky="ew", pady=(0, 4))
        dispatch_cards_frame.columnconfigure(0, weight=1)
        dispatch_cards_frame.columnconfigure(1, weight=1)

        # 1. Card Local (Servidor de la Escuela)
        card_local = ttk.Frame(dispatch_cards_frame, padding=10, style="HomeCardHover.TFrame")
        card_local.grid(row=0, column=0, sticky="nsew", padx=(0, 4))

        # 2. Card Nube (Servidor en Internet)
        card_cloud = ttk.Frame(dispatch_cards_frame, padding=10, style="HomeCard.TFrame")
        card_cloud.grid(row=0, column=1, sticky="nsew", padx=(4, 0))

        def _update_dispatch_card_styles():
            current_mode = self.schedule_dispatch_mode_var.get()
            if current_mode == "local":
                card_local.configure(style="HomeCardHover.TFrame")
                card_cloud.configure(style="HomeCard.TFrame")
            else:
                card_local.configure(style="HomeCard.TFrame")
                card_cloud.configure(style="HomeCardHover.TFrame")

        # Contenido Card Local
        rb_local = ttk.Radiobutton(
            card_local,
            text="🖥️ Servidor de la Escuela (WiFi LAN + Nube)",
            variable=self.schedule_dispatch_mode_var,
            value="local",
            command=_update_dispatch_card_styles,
        )
        rb_local.pack(anchor="w")

        lbl_badge_local = ttk.Label(
            card_local,
            text="🟢 Recomendado en Horario Escolar",
            style="Muted.TLabel",
            font=self.fonts["small_bold"],
        )
        lbl_badge_local.pack(anchor="w", pady=(2, 4))

        desc_local = ttk.Label(
            card_local,
            text=(
                "• Transmite por la red WiFi interna (LAN) y Nube FCM.\n"
                "• Funciona aunque falle Internet en la escuela.\n"
                "⚠️ Requiere mantener esta PC encendida."
            ),
            style="Muted.TLabel",
            justify="left",
        )
        desc_local.pack(anchor="w")

        # Contenido Card Nube
        rb_cloud = ttk.Radiobutton(
            card_cloud,
            text="☁️ Servidor en la Nube (Sin depender de esta PC)",
            variable=self.schedule_dispatch_mode_var,
            value="cloud",
            command=_update_dispatch_card_styles,
        )
        rb_cloud.pack(anchor="w")

        lbl_badge_cloud = ttk.Label(
            card_cloud,
            text="💡 Ideal si la PC estará apagada",
            style="Muted.TLabel",
            font=self.fonts["small_bold"],
        )
        lbl_badge_cloud.pack(anchor="w", pady=(2, 4))

        desc_cloud = ttk.Label(
            card_cloud,
            text=(
                "• Disparo 100% automático desde Internet.\n"
                "• Puedes apagar esta computadora tranquilamente.\n"
                "📱 Envía notificaciones Push (Firebase FCM) a los celulares."
            ),
            style="Muted.TLabel",
            justify="left",
        )
        desc_cloud.pack(anchor="w")

        # Hacer las tarjetas clickeables completas
        def _select_local(_e=None):
            self.schedule_dispatch_mode_var.set("local")
            _update_dispatch_card_styles()

        def _select_cloud(_e=None):
            self.schedule_dispatch_mode_var.set("cloud")
            _update_dispatch_card_styles()

        card_local.bind("<Button-1>", _select_local)
        lbl_badge_local.bind("<Button-1>", _select_local)
        desc_local.bind("<Button-1>", _select_local)

        card_cloud.bind("<Button-1>", _select_cloud)
        lbl_badge_cloud.bind("<Button-1>", _select_cloud)
        desc_cloud.bind("<Button-1>", _select_cloud)

        # Reflow responsivo de las tarjetas de despacho
        def _reflow_dispatch_cards(event: tk.Event) -> None:
            compact = event.width < 550
            if compact:
                dispatch_cards_frame.columnconfigure(0, weight=1)
                dispatch_cards_frame.columnconfigure(1, weight=0)
                card_local.grid_configure(row=0, column=0, padx=0, pady=(0, 6))
                card_cloud.grid_configure(row=1, column=0, padx=0, pady=0)
            else:
                dispatch_cards_frame.columnconfigure(0, weight=1)
                dispatch_cards_frame.columnconfigure(1, weight=1)
                card_local.grid_configure(row=0, column=0, padx=(0, 4), pady=0)
                card_cloud.grid_configure(row=0, column=1, padx=(4, 0), pady=0)

        dispatch_cards_frame.bind("<Configure>", _reflow_dispatch_cards)

        frame.columnconfigure(0, weight=1)

    def _build_target_card(self, frame: ttk.Frame, column: int, role: dict) -> None:
        card = ttk.Frame(frame, padding=12, style=role["card_style"])
        card.grid(row=0, column=column, sticky="nsew", padx=4)

        header = ttk.Label(card, text=f"{role['label']}", style=role["header_style"], anchor="center")
        header.pack(fill="x")

        status_box = ttk.Frame(card, style=role["card_style"])
        status_box.pack(fill="x", pady=(8, 6))

        lan_lbl = ttk.Label(
            status_box,
            text="🟢 Vía LAN: ACTIVA",
            style=role["body_style"],
            font=self.fonts["small_bold"],
        )
        lan_lbl.pack(anchor="w", pady=(1, 1))

        fcm_lbl = ttk.Label(
            status_box,
            text="🟢 Vía FCM: ACTIVA",
            style=role["body_style"],
            font=self.fonts["small_bold"],
        )
        fcm_lbl.pack(anchor="w", pady=(1, 1))

        if not hasattr(self, "_role_card_status_labels"):
            self._role_card_status_labels = []
        self._role_card_status_labels.append((lan_lbl, fcm_lbl))

        direct_action_frame = ttk.Frame(card, style=role["card_style"])
        direct_action_frame.pack(fill="x", pady=(6, 0))

        def _toggle_this_role(rk=role["key"]):
            if rk == "personal":
                self.target_personal_var.set(not self.target_personal_var.get())
            elif rk == "estudiantes":
                self.target_estudiantes_var.set(not self.target_estudiantes_var.get())
            elif rk == "familiar":
                self.target_familiar_var.set(not self.target_familiar_var.get())
            self._update_smart_send_button()

        toggle_button = ttk.Button(
            direct_action_frame,
            text="+ Agregarlo al envio",
            style=role["button_style"],
            command=_toggle_this_role,
        )
        toggle_button.pack(fill="x")
        self._register_action_button(toggle_button)

        if not hasattr(self, "_target_toggle_buttons"):
            self._target_toggle_buttons = {}
        self._target_toggle_buttons[role["key"]] = toggle_button

        if not hasattr(self, "_role_cards_widgets"):
            self._role_cards_widgets = {}
        self._role_cards_widgets[role["key"]] = {
            "card": card,
            "header": header,
            "status_box": status_box,
            "lan_lbl": lan_lbl,
            "fcm_lbl": fcm_lbl,
            "action_frame": direct_action_frame,
            "button": toggle_button,
            "role": role,
        }

    def _open_calendar_picker(self, target_var: tk.StringVar, on_select=None) -> None:
        """
        Diálogo de calendario visual para seleccionar año, mes y día de forma intuitiva.
        """
        dialog = tk.Toplevel(self.root)
        dialog.title("📅 Seleccionar Fecha")
        dialog.geometry("340x360")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        curr_dt = self._parse_any_date(target_var.get())

        view_year = tk.IntVar(value=curr_dt.year)
        view_month = tk.IntVar(value=curr_dt.month)

        header = ttk.Frame(dialog, padding=10, style="Panel.TFrame")
        header.pack(fill="x")

        nav_month = ttk.Frame(header)
        nav_month.pack(fill="x", pady=(0, 4))

        lbl_title = ttk.Label(nav_month, text="", font=self.fonts["section"], anchor="center")

        def _update_calendar_grid():
            y = view_year.get()
            m = view_month.get()
            month_names = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
            lbl_title.configure(text=f"{month_names[m - 1]} {y}")

            for w in grid_frame.winfo_children():
                w.destroy()

            days_header = ["Lu", "Ma", "Mi", "Ju", "Vi", "Sá", "Do"]
            for idx, dname in enumerate(days_header):
                lbl = ttk.Label(grid_frame, text=dname, font=self.fonts["small_bold"], anchor="center", foreground=self.colors["muted"])
                lbl.grid(row=0, column=idx, sticky="nsew", pady=(0, 4))

            import calendar
            cal = calendar.monthcalendar(y, m)
            today_ar_str = datetime.now().strftime("%d/%m/%Y")
            current_var_ar = target_var.get().strip()
            if "-" in current_var_ar:
                current_var_ar = self._iso_to_ar_date(current_var_ar)

            for r_idx, week in enumerate(cal, start=1):
                for c_idx, day_num in enumerate(week):
                    if day_num == 0:
                        continue
                    date_ar_str = f"{day_num:02d}/{m:02d}/{y:04d}"
                    is_today = (date_ar_str == today_ar_str)
                    is_selected = (date_ar_str == current_var_ar)

                    btn_style = "Accent.TButton" if is_selected else ("Ghost.TButton" if is_today else "TButton")

                    def _select_day(dar=date_ar_str):
                        target_var.set(dar)
                        dialog.destroy()
                        if on_select:
                            on_select()

                    btn = ttk.Button(grid_frame, text=str(day_num), width=3, style=btn_style, command=_select_day)
                    btn.grid(row=r_idx, column=c_idx, padx=2, pady=2, sticky="nsew")

            for col in range(7):
                grid_frame.columnconfigure(col, weight=1)

        def _step_month(delta: int):
            m = view_month.get() + delta
            y = view_year.get()
            if m < 1:
                m = 12; y -= 1
            elif m > 12:
                m = 1; y += 1
            view_month.set(m)
            view_year.set(y)
            _update_calendar_grid()

        def _step_year(delta: int):
            view_year.set(view_year.get() + delta)
            _update_calendar_grid()

        ttk.Button(nav_month, text="<<", width=3, style="Ghost.TButton", command=lambda: _step_year(-1)).pack(side="left", padx=2)
        ttk.Button(nav_month, text="<", width=3, style="Ghost.TButton", command=lambda: _step_month(-1)).pack(side="left", padx=2)
        ttk.Button(nav_month, text=">>", width=3, style="Ghost.TButton", command=lambda: _step_year(1)).pack(side="right", padx=2)
        ttk.Button(nav_month, text=">", width=3, style="Ghost.TButton", command=lambda: _step_month(1)).pack(side="right", padx=2)
        lbl_title.pack(side="left", expand=True, fill="x")

        grid_frame = ttk.Frame(dialog, padding=10)
        grid_frame.pack(fill="both", expand=True)

        footer = ttk.Frame(dialog, padding=8)
        footer.pack(fill="x", side="bottom")

        def _select_today():
            target_var.set(datetime.now().strftime("%d/%m/%Y"))
            dialog.destroy()
            if on_select:
                on_select()

        ttk.Button(footer, text="Hoy", style="Accent.TButton", command=_select_today).pack(side="left")
        ttk.Button(footer, text="Cerrar", style="Ghost.TButton", command=dialog.destroy).pack(side="right")

        _update_calendar_grid()

    def _build_readings_dashboard(self, frame: ttk.Frame) -> None:
        """Panel para visualizar lecturas de alertas por fecha"""
        header = ttk.Frame(frame, style="Toolbar.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 10))

        date_controls = ttk.Frame(header, style="Toolbar.TFrame")
        action_controls = ttk.Frame(header, style="Toolbar.TFrame")
        date_controls.grid(row=0, column=0, sticky="w")
        action_controls.grid(row=0, column=1, sticky="e")
        header.columnconfigure(0, weight=1)

        ttk.Label(date_controls, text="Fecha", style="Muted.TLabel").pack(side="left", padx=(0, 4))
        self.readings_date_var = tk.StringVar(value=datetime.now().strftime("%d/%m/%Y"))
        date_entry = ttk.Entry(date_controls, textvariable=self.readings_date_var, width=12)
        date_entry.pack(side="left", padx=(0, 4))

        btn_cal = ttk.Button(date_controls, text="📅", width=3, style="Ghost.TButton", command=lambda: self._open_calendar_picker(self.readings_date_var, on_select=self._refresh_readings_data))
        btn_cal.pack(side="left", padx=(0, 6))

        date_entry.bind("<Return>", lambda _e: self._refresh_readings_data())
        date_entry.bind("<FocusOut>", lambda _e: self._refresh_readings_data())

        self._bind_mousewheel_date_stepper(date_entry, self._step_readings_date)
        self._bind_mousewheel_date_stepper(date_controls, self._step_readings_date)
        self._bind_mousewheel_date_stepper(btn_cal, self._step_readings_date)
        self._tooltip_manager.bind(date_entry, "Desliza la rueda del ratón para avanzar o retroceder de día al instante")
        self._tooltip_manager.bind(btn_cal, "Seleccionar fecha o deslizar rueda del ratón para cambiar de día")

        ttk.Button(date_controls, text="< Ant.", width=6, style="Ghost.TButton", command=lambda: self._step_readings_date(-1)).pack(side="left", padx=(0, 4))
        ttk.Button(date_controls, text="Hoy", style="Ghost.TButton", command=lambda: [self.readings_date_var.set(datetime.now().strftime("%d/%m/%Y")), self._refresh_readings_data()]).pack(side="left", padx=(0, 4))
        ttk.Button(date_controls, text="Sig. >", width=6, style="Ghost.TButton", command=lambda: self._step_readings_date(1)).pack(side="left")

        ttk.Button(
            action_controls,
            text="Finalizar Crisis Global",
            style="Ghost.TButton",
            command=self._guard_action(self._send_global_all_clear),
        ).pack(side="right", padx=(0, 8))

        ttk.Button(
            action_controls,
            text="Actualizar",
            style="Ghost.TButton",
            command=self._refresh_readings_data
        ).pack(side="right")

        def _reflow_readings_toolbar(event: tk.Event) -> None:
            compact = event.width < 760
            date_controls.grid_configure(row=0, column=0, columnspan=2 if compact else 1, sticky="w", pady=(0, 6) if compact else 0)
            action_controls.grid_configure(row=1 if compact else 0, column=0 if compact else 1, sticky="e" if not compact else "w", pady=0)

        header.bind("<Configure>", _reflow_readings_toolbar)

        # --- BARRA TÁCTICA ANCHA DE CONTROL DE ANCHO COMPLETO (MESA DE MANDO) ---
        status_filter_bar = ttk.Frame(frame, padding=8, style="Card.TFrame")
        status_filter_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))

        # 1. Filtros por Estado de Crisis
        ttk.Label(status_filter_bar, text="🔍 Estado:", style="Section.TLabel").pack(side="left", padx=(0, 4))

        self.readings_status_filter_var = tk.StringVar(value="todos")

        def _set_readings_filter(status_code: str):
            self.readings_status_filter_var.set(status_code)
            self._apply_readings_status_filter()

        ttk.Button(status_filter_bar, text="🟢 Estoy bien", style="StatusOk.TButton", command=lambda: _set_readings_filter("1")).pack(side="left", padx=3)
        ttk.Button(status_filter_bar, text="🟠 Necesito ayuda", style="StatusHelp.TButton", command=lambda: _set_readings_filter("2")).pack(side="left", padx=3)
        ttk.Button(status_filter_bar, text="🔴 Estoy en riesgo", style="StatusRisk.TButton", command=lambda: _set_readings_filter("3")).pack(side="left", padx=3)
        ttk.Button(status_filter_bar, text="👥 Todos los lectores", style="StatusAll.TButton", command=lambda: _set_readings_filter("todos")).pack(side="left", padx=3)

        # 2. Filtro por Curso / Año
        ttk.Label(status_filter_bar, text="🎓 Curso:", style="Section.TLabel").pack(side="left", padx=(12, 4))
        self.readings_grade_filter_var = tk.StringVar(value="Todos")
        grade_combo = ttk.Combobox(
            status_filter_bar,
            textvariable=self.readings_grade_filter_var,
            values=["Todos", "1A", "2A", "3A", "4A", "5A", "6A", "7A", "Egresados"],
            state="readonly",
            width=10
        )
        grade_combo.pack(side="left", padx=(0, 12))
        grade_combo.bind("<<ComboboxSelected>>", lambda _e: self._apply_readings_status_filter())

        # 3. Buscador en Tiempo Real por Nombre / DNI
        ttk.Label(status_filter_bar, text="🔎 Buscar:", style="Section.TLabel").pack(side="left", padx=(0, 4))
        self.readings_search_var = tk.StringVar()
        search_entry = ttk.Entry(status_filter_bar, textvariable=self.readings_search_var, width=16)
        search_entry.pack(side="left")
        self.readings_search_var.trace_add("write", lambda *_: self._apply_readings_status_filter())

        self._readings_role_views = {}
        self._readings_alert_label_map = {}
        self._readings_alert_label_by_id = {}
        self._readings_alert_label_map_by_role = {}
        self._readings_alert_label_by_id_by_role = {}

        content = ttk.Frame(frame, style="Card.TFrame")
        content.grid(row=2, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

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

        role_cards = []
        for col, role in enumerate(role_defs):
            content.columnconfigure(col, weight=1, uniform="readings")
            card = ttk.Frame(content, padding=10, style=role["card_style"])
            card.grid(row=0, column=col, sticky="nsew", padx=(0 if col == 0 else 8, 0))
            role_cards.append(card)

            ttk.Label(card, text=role["label"], style=role["header_style"], anchor="center").grid(
                row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8)
            )

            count_var = tk.StringVar(value="Leídos: 0 / 0")
            ttk.Label(card, textvariable=count_var, style=role["body_style"]).grid(
                row=1, column=0, columnspan=2, sticky="w", pady=(0, 8)
            )
            progress_var = tk.DoubleVar(value=0)
            percent_var = tk.StringVar(value="0%")
            ttk.Progressbar(
                card,
                variable=progress_var,
                maximum=100,
                style="Readings.Horizontal.TProgressbar",
            ).grid(row=2, column=0, sticky="ew", padx=(0, 8), pady=(0, 10))
            ttk.Label(card, textvariable=percent_var, style=role["body_style"]).grid(
                row=2, column=1, sticky="e", pady=(0, 10)
            )

            ttk.Label(card, text="Alerta del día", style=role["body_style"]).grid(
                row=3, column=0, sticky="w"
            )
            alert_var = tk.StringVar(value="Sin alertas")
            alert_combo = ttk.Combobox(card, textvariable=alert_var, state="readonly", width=30)
            alert_combo.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 8))
            alert_combo.bind(
                "<<ComboboxSelected>>",
                lambda _event, key=role["key"]: self._update_role_readings(key),
            )

            title_var = tk.StringVar(value="-")
            body_var = tk.StringVar(value="-")

            # --- BLOQUE TÍTULO DESTACADO ---
            title_box = ttk.Frame(card, padding=(8, 6), style="Inset.TFrame")
            title_box.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(0, 6))

            ttk.Label(
                title_box,
                text="📌 TÍTULO DE LA ALERTA",
                style="Muted.TLabel",
                font=self.fonts["small_bold"],
            ).pack(anchor="w")

            lbl_title_val = ttk.Label(
                title_box,
                textvariable=title_var,
                font=self.fonts["section"],
                foreground=self.colors["text"],
                wraplength=350,
                justify="left",
            )
            lbl_title_val.pack(fill="x", expand=True, anchor="w", pady=(2, 0))

            # --- BLOQUE CUERPO DEL MENSAJE ---
            body_box = ttk.Frame(card, padding=(8, 6), style="Inset.TFrame")
            body_box.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(0, 8))

            ttk.Label(
                body_box,
                text="💬 CUERPO DEL MENSAJE",
                style="Muted.TLabel",
                font=self.fonts["small_bold"],
            ).pack(anchor="w")

            lbl_body_val = ttk.Label(
                body_box,
                textvariable=body_var,
                font=self.fonts["body"],
                foreground=self.colors["text"],
                wraplength=350,
                justify="left",
            )
            lbl_body_val.pack(fill="x", expand=True, anchor="w", pady=(2, 0))

            columns = ("DNI", "Nombre", "Curso", "Hora", "Batería", "Estado")
            tree = ttk.Treeview(card, columns=columns, show="headings", height=8)
            tree.column("DNI", anchor="center", width=70, minwidth=55, stretch=False)
            tree.column("Nombre", anchor="w", width=130, minwidth=85, stretch=True)
            tree.column("Curso", anchor="center", width=50, minwidth=36, stretch=False)
            tree.column("Hora", anchor="center", width=60, minwidth=46, stretch=False)
            tree.column("Batería", anchor="center", width=60, minwidth=46, stretch=False)
            tree.column("Estado", anchor="center", width=140, minwidth=110, stretch=True)
            for col_name in columns:
                tree.heading(col_name, text=col_name)

            # --- TAGS CROMÁTICOS PARA FILAS COLOREADAS POR ESTADO ---
            tree.tag_configure("status_ok", background="#142D52", foreground="#F1F5F9")
            tree.tag_configure("status_help", background="#3A2D1D", foreground="#F59E0B")
            tree.tag_configure("status_risk", background="#3A1D2A", foreground="#EF4444")

            scrollbar = ttk.Scrollbar(card, orient="vertical", command=tree.yview)
            h_scrollbar = ttk.Scrollbar(card, orient="horizontal", command=tree.xview)
            tree.configure(yscroll=scrollbar.set, xscroll=h_scrollbar.set)
            tree.grid(row=7, column=0, sticky="nsew", pady=(8, 0))
            scrollbar.grid(row=7, column=1, sticky="ns", pady=(8, 0))
            h_scrollbar.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(2, 0))
            card.columnconfigure(0, weight=1)
            card.rowconfigure(7, weight=1)

            self._readings_role_views[role["key"]] = {
                "alert_var": alert_var,
                "alert_combo": alert_combo,
                "count_var": count_var,
                "progress_var": progress_var,
                "percent_var": percent_var,
                "title_var": title_var,
                "body_var": body_var,
                "lbl_title_val": lbl_title_val,
                "lbl_body_val": lbl_body_val,
                "tree": tree,
                "selected_id": None,
            }

        def _on_readings_resize(event: tk.Event) -> None:
            width = event.width
            if width < 980:
                cols = 1
                content.columnconfigure(0, weight=1, uniform="")
                content.columnconfigure(1, weight=0, uniform="")
                content.columnconfigure(2, weight=0, uniform="")
                for row, card in enumerate(role_cards):
                    card.grid_configure(row=row, column=0, padx=0, pady=(0, 8))
            else:
                cols = 3
                for col in range(3):
                    content.columnconfigure(col, weight=1, uniform="readings")
                for col, card in enumerate(role_cards):
                    card.grid_configure(row=0, column=col, padx=(0 if col == 0 else 8, 0), pady=0)

            wrap_w = max(220, (width // cols) - 48)
            for role_view in self._readings_role_views.values():
                if role_view.get("lbl_title_val"):
                    role_view["lbl_title_val"].configure(wraplength=wrap_w)
                if role_view.get("lbl_body_val"):
                    role_view["lbl_body_val"].configure(wraplength=wrap_w)

        content.bind("<Configure>", _on_readings_resize)

    def _step_readings_date(self, delta_days: int) -> None:
        try:
            curr = parse_flexible_date(self.readings_date_var.get().strip())
        except ValueError:
            curr = datetime.now()
        new_dt = curr + timedelta(days=delta_days)
        self.readings_date_var.set(new_dt.strftime("%d/%m/%Y"))
        self._refresh_readings_data()

    def _refresh_readings_data(self) -> None:
        """Consulta las lecturas fuera del hilo de Tk y conserva una sola petición activa."""
        self._readings_refresh_job = None
        if self._readings_request_in_flight or self._closing:
            return

        query_date = (
            getattr(self, "readings_date_var", tk.StringVar()).get().strip()
            or datetime.now().strftime("%Y-%m-%d")
        )
        base_url = self._get_api_base_url()
        self._readings_request_in_flight = True
        self._readings_request_generation += 1
        generation = self._readings_request_generation

        def worker() -> tuple[dict, dict[str, int], int]:
            response = self._api_request(
                "GET",
                f"/api/v1/dashboard/today-readings?date={query_date}",
                base_url=base_url,
                update_base_url=False,
            )
            if response.get("status") != "success":
                raise RuntimeError(response.get("message", "Error obteniendo lecturas"))

            data = response.get("data", {})
            alerts = data.get("alerts", [])
            totals_by_role = data.get("totals_by_role") or {}
            role_totals = {
                "estudiante": int(totals_by_role.get("estudiante", 0) or 0),
                "personal": int(totals_by_role.get("personal", 0) or 0),
                "familiar": int(totals_by_role.get("familiar", 0) or 0),
            }
            should_fetch_fallback = not any(role_totals.values())
            if not should_fetch_fallback:
                should_fetch_fallback = any(
                    (role_key := self._normalize_role_key(user.get("role"))) is not None
                    and role_totals.get(role_key, 0) == 0
                    for alert in alerts
                    for user in alert.get("users", [])
                )
            if should_fetch_fallback:
                fallback_totals = self._fetch_role_totals_from_users(base_url=base_url)
                for role_key in role_totals:
                    role_totals[role_key] = max(
                        role_totals[role_key], fallback_totals.get(role_key, 0)
                    )

            refresh_seconds = (
                READINGS_REFRESH_ACTIVE_SECONDS
                if alerts
                else READINGS_REFRESH_IDLE_SECONDS
            )
            return data, role_totals, refresh_seconds

        def on_success(result: tuple[dict, dict[str, int], int]) -> None:
            self._readings_request_in_flight = False
            data, role_totals, refresh_seconds = result
            date_is_current = query_date == self.readings_date_var.get().strip()
            request_is_current = generation == self._readings_request_generation
            if not request_is_current or not date_is_current:
                if self._current_view == "readings":
                    self._refresh_readings_data()
                return

            try:
                self._apply_readings_data(data, role_totals)
            except Exception:
                logging.getLogger(__name__).exception(
                    "No se pudieron renderizar las confirmaciones de lectura"
                )
                refresh_seconds = READINGS_REFRESH_IDLE_SECONDS
            if self._current_view == "readings":
                self._readings_refresh_job = self.root.after(
                    refresh_seconds * 1000,
                    self._refresh_readings_data,
                )

        def on_error(exc: Exception) -> None:
            self._readings_request_in_flight = False
            if generation != self._readings_request_generation:
                if self._current_view == "readings":
                    self._refresh_readings_data()
                return
            logging.getLogger(__name__).warning(
                "Consulta de lecturas falló (%s)", type(exc).__name__
            )
            if self._current_view == "readings":
                self._readings_refresh_job = self.root.after(
                    READINGS_REFRESH_IDLE_SECONDS * 1000,
                    self._refresh_readings_data,
                )

        self._submit_ui_task(
            "Consulta de lecturas",
            worker,
            on_success=on_success,
            on_error=on_error,
        )

    def _apply_readings_data(
        self, data: dict, role_totals: dict[str, int]
    ) -> None:
        alerts = data.get("alerts", [])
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

            raw_targets = alert.get("targets", [])
            if isinstance(raw_targets, str):
                try:
                    import json
                    raw_targets = json.loads(raw_targets)
                except Exception:
                    raw_targets = [raw_targets]
            if not isinstance(raw_targets, (list, tuple)):
                raw_targets = [raw_targets] if raw_targets else []

            targets = []
            has_all_targets = False
            for t in raw_targets:
                norm = self._normalize_role_key(str(t))
                if norm == "todos":
                    has_all_targets = True
                elif norm and norm not in targets:
                    targets.append(norm)

            if has_all_targets or not targets:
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

    def _stop_readings_auto_refresh(self) -> None:
        self._readings_request_generation += 1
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
            dt_local = dt_utc.astimezone(ARGENTINA_TIMEZONE)
            if only_time:
                return dt_local.strftime("%H:%M:%S")
            return dt_local.strftime("%d/%m/%Y %H:%M")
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
        if normalized.startswith("alerts_"):
            normalized = normalized[7:]
        aliases = {
            "estudiante": "estudiante",
            "estudiantes": "estudiante",
            "alumno": "estudiante",
            "alumnos": "estudiante",
            "student": "estudiante",
            "students": "estudiante",
            "personal": "personal",
            "staff": "personal",
            "docente": "personal",
            "docentes": "personal",
            "familiar": "familiar",
            "familia": "familiar",
            "familias": "familiar",
            "family": "familiar",
            "families": "familiar",
            "tutor": "familiar",
            "tutores": "familiar",
            "todos": "todos",
            "all": "todos",
            "*": "todos",
        }
        return aliases.get(normalized)

    def _fetch_role_totals_from_users(
        self, *, base_url: str | None = None
    ) -> dict[str, int]:
        now_ts = datetime.now().timestamp()
        if self._user_totals_cache and self._user_totals_cache_at is not None:
            if now_ts - self._user_totals_cache_at < 300:
                return dict(self._user_totals_cache)

        try:
            response = self._api_request(
                "GET",
                "/api/users?include_inactive=true",
                base_url=base_url,
                update_base_url=False,
            )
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

    def _apply_readings_status_filter(self) -> None:
        for role_key in ("estudiante", "personal", "familiar"):
            self._update_role_readings(role_key)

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
            self._set_reading_progress(view, 0, total_users)
            return

        view["selected_id"] = alert.get("message_id")
        view["title_var"].set(alert.get("title", "-"))
        view["body_var"].set(alert.get("body", "-"))

        readers = []
        status_filter = getattr(self, "readings_status_filter_var", None) and self.readings_status_filter_var.get()
        grade_filter = getattr(self, "readings_grade_filter_var", None) and self.readings_grade_filter_var.get()
        search_query = getattr(self, "readings_search_var", None) and self.readings_search_var.get().strip().lower()

        for user in alert.get("users", []):
            role = self._normalize_role_key(user.get("role"))
            if role != role_key:
                continue
            if not user.get("read_at"):
                continue

            # Filtro Mesa de Mando por código de status (1: OK, 2: Auxilio, 3: Riesgo)
            if status_filter and status_filter != "todos":
                st_code = str(user.get("status_code", 1))
                if st_code != status_filter:
                    continue

            # Filtro por Curso/Año
            if grade_filter and grade_filter != "Todos":
                u_grade = str(user.get("grade") or "").strip()
                if u_grade.lower() != grade_filter.lower():
                    continue

            # Buscador por DNI o Nombre
            if search_query:
                haystack = f"{user.get('dni','')} {user.get('first_name','')} {user.get('last_name','')} {user.get('name','')}".lower()
                if search_query not in haystack:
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

            # Telemetría de batería (v8.2.0)
            bat_val = user.get("battery")
            bat_str = f"{bat_val}% " if (bat_val is not None and bat_val != "") else "-"

            st_code = str(user.get("status_code", 1))
            if st_code == "2":
                st_txt = "🟠 NECESITO AYUDA"
                tag_name = "status_help"
            elif st_code == "3":
                st_txt = "🔴 ESTOY EN RIESGO"
                tag_name = "status_risk"
            else:
                st_txt = "🟢 ESTOY BIEN"
                tag_name = "status_ok"

            tree.insert("", "end", values=(dni, name, grade, hora, bat_str, st_txt), tags=(tag_name,))

        total_users = self._readings_role_totals.get(role_key, 0)
        count_var = view.get("count_var")
        if count_var:
            count_var.set(f"Leídos: {len(readers)} / {total_users}")
        self._set_reading_progress(view, len(readers), total_users)

    @staticmethod
    def _set_reading_progress(view: dict, read_count: int, total_count: int) -> None:
        progress = view.get("progress_var")
        percentage = view.get("percent_var")
        value = round(read_count / total_count * 100) if total_count > 0 else 0
        if progress is not None:
            progress.set(value)
        if percentage is not None:
            percentage.set(f"{value}%")

    def _build_log(self, frame: ttk.Frame) -> None:
        hdr = ttk.Frame(frame, style="Toolbar.TFrame")
        hdr.grid(row=0, column=0, sticky="ew")
        ttk.Label(hdr, text="Actividad reciente", style="Section.TLabel").pack(side="left")

        log_filter_bar = ttk.Frame(hdr, style="Toolbar.TFrame")
        log_filter_bar.pack(side="right")

        self.log_filter_var = tk.StringVar(value="todos")

        def _set_log_filter(level: str):
            self.log_filter_var.set(level)

        ttk.Button(log_filter_bar, text="🔴 Errores", style="Ghost.TButton", command=lambda: _set_log_filter("error")).pack(side="left", padx=2)
        ttk.Button(log_filter_bar, text="🟠 Advertencias", style="Ghost.TButton", command=lambda: _set_log_filter("warning")).pack(side="left", padx=2)
        ttk.Button(log_filter_bar, text="🔵 Info", style="Ghost.TButton", command=lambda: _set_log_filter("info")).pack(side="left", padx=2)
        ttk.Button(log_filter_bar, text="📋 Todos", style="Ghost.TButton", command=lambda: _set_log_filter("todos")).pack(side="left", padx=2)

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
        self._style_text_surface(self.log_text)
        self.log_text.grid(row=1, column=0, sticky="nsew", pady=(8, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

    def _build_schedule_list(
        self,
        frame: ttk.Frame,
        *,
        show_future_radar: bool = True,
    ) -> None:
        header = ttk.Frame(frame, style="Toolbar.TFrame")
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Historial de alertas programadas", style="Section.TLabel").pack(side="left")
        ttk.Label(
            header,
            text=f"Auto refresco cada {SCHEDULE_AUTO_REFRESH_SECONDS}s",
            style="Muted.TLabel",
        ).pack(side="right")
        schedules_history_summary_var = tk.StringVar(value="Esperando datos de programaciones…")
        self._schedule_summary_vars.append(schedules_history_summary_var)
        ttk.Label(
            frame,
            textvariable=schedules_history_summary_var,
            style="Muted.TLabel",
            wraplength=900,
            justify="left",
        ).pack(fill="x", pady=(0, 8))

        grid = ttk.Frame(frame, style="Main.TFrame")
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=3 if show_future_radar else 1, uniform="sch_cols")
        if show_future_radar:
            grid.columnconfigure(1, weight=2, uniform="sch_cols")
        grid.rowconfigure(0, weight=1)

        # ==========================================
        # COLUMNA IZQUIERDA: TABLA PRINCIPAL DE HISTORIAL
        # ==========================================
        left_card = ttk.Frame(grid, padding=12, style="Panel.TFrame")
        left_card.grid(
            row=0,
            column=0,
            columnspan=2 if show_future_radar else 1,
            sticky="nsew",
            padx=(0, 6) if show_future_radar else 0,
        )

        filter_frame = ttk.Frame(left_card, style="Toolbar.TFrame")
        filter_frame.pack(fill="x", pady=(0, 8))
        ttk.Label(filter_frame, text="Estado:").pack(side="left")
        status_values = ["Todos los Estados", "Pendiente", "Enviando", "Enviado", "Parcial", "Fallido", "Cancelado", "Vencido"]
        status_combo = ttk.Combobox(
            filter_frame,
            textvariable=self.schedule_filter_var,
            values=status_values,
            state="readonly",
            width=16,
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

        dispatch_now_btn = ttk.Button(
            action_frame,
            text="⚡ Despachar Ahora",
            style="Accent.TButton",
            command=self._guard_action(self._dispatch_selected_schedule_now),
        )
        dispatch_now_btn.pack(side="left", padx=(0, 6))
        self._register_action_button(dispatch_now_btn)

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

        purge_old = ttk.Button(
            action_frame,
            text="🧹 Purgar Finalizadas Antiguas",
            style="Ghost.TButton",
            command=self._guard_action(self._purge_old_schedules_dialog),
        )
        purge_old.pack(side="left", padx=(6, 0))

        tree_frame = ttk.Frame(left_card, style="Panel.TFrame")
        tree_frame.pack(fill="both", expand=True)
        tree_frame.rowconfigure(0, weight=1)
        tree_frame.columnconfigure(0, weight=1)

        columns = ("origin", "id", "status", "send_at", "cloud_mode", "targets", "title")
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=12)
        for col, text in [
            ("origin", "Origen ⇅"),
            ("id", "ID ⇅"),
            ("status", "Estado ⇅"),
            ("send_at", "Fecha/Hora ⇅"),
            ("cloud_mode", "Despacho ⇅"),
            ("targets", "Destinos ⇅"),
            ("title", "Título ⇅")
        ]:
            tree.heading(col, text=text, command=lambda _c=col, _t=tree: self._sort_tree_column(_t, _c, False))
        tree.heading("send_at", text="Fecha/Hora")
        tree.heading("cloud_mode", text="Despacho")
        tree.heading("targets", text="Destinos")
        tree.heading("title", text="Título")
        tree.column("origin", width=82, anchor="center")
        tree.column("id", width=45, anchor="center")
        tree.column("status", width=95, anchor="center")
        tree.column("send_at", width=130, anchor="center")
        tree.column("cloud_mode", width=100, anchor="center")
        tree.column("targets", width=140, anchor="w")
        tree.column("title", width=160, anchor="w")

        tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        horizontal_scrollbar = ttk.Scrollbar(tree_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal_scrollbar.set)
        horizontal_scrollbar.grid(row=1, column=0, sticky="ew")

        tree.tag_configure("error", foreground=self.colors["danger"])
        tree.tag_configure("expired", foreground=self.colors["muted"])
        tree.tag_configure("sent", foreground=self.colors["success"])
        tree.tag_configure("partial", foreground=self.colors["warning"])
        tree.tag_configure("scheduled", foreground=self.colors["accent"])
        tree.tag_configure("upcoming", foreground=self.colors["accent_glow"])
        tree.tag_configure("sending", foreground=self.colors["operational"])
        tree.tag_configure("cancelled", foreground=self.colors["muted"])

        self._schedule_tree = tree
        self._schedule_trees.append(tree)
        self._schedule_scrollbar = scrollbar
        self._schedule_scrollbars.append(scrollbar)

        if show_future_radar:
            right_card = ttk.Frame(grid, padding=12, style="Panel.TFrame")
            right_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

            ttk.Label(
                right_card,
                text="Radar de Envíos Futuros (Próximos)",
                style="Section.TLabel",
            ).pack(anchor="w", pady=(0, 4))
            ttk.Label(
                right_card,
                text="Próximas alertas agendadas ordenadas por cercanía en el tiempo.",
                style="Muted.TLabel",
            ).pack(anchor="w", pady=(0, 8))

            future_schedules_text = scrolledtext.ScrolledText(
                right_card,
                height=14,
                wrap="word",
                font=self.fonts["mono"],
                background=self.colors["log_bg"],
                foreground=self.colors["log_fg"],
                insertbackground=self.colors["accent_glow"],
                relief="flat",
                borderwidth=0,
            )
            self._style_text_surface(future_schedules_text)
            future_schedules_text.pack(fill="both", expand=True)
            self._schedule_future_texts.append(future_schedules_text)

            def _on_schedule_resize(event: tk.Event) -> None:
                if event.width < 900:
                    grid.columnconfigure(0, weight=1, uniform="")
                    grid.columnconfigure(1, weight=0, uniform="")
                    left_card.grid_configure(row=0, column=0, columnspan=1, padx=0, pady=(0, 10))
                    right_card.grid_configure(row=1, column=0, padx=0, pady=0)
                else:
                    grid.columnconfigure(0, weight=3, uniform="sch_cols")
                    grid.columnconfigure(1, weight=2, uniform="sch_cols")
                    left_card.grid_configure(
                        row=0,
                        column=0,
                        columnspan=1,
                        padx=(0, 6),
                        pady=0,
                    )
                    right_card.grid_configure(row=0, column=1, padx=(6, 0), pady=0)

            grid.bind("<Configure>", _on_schedule_resize)

    def _configure_logging(self) -> None:
        handler = TkLogHandler(self.log_text)
        self._log_handler = handler
        configure_logging(handler=handler)
        logging.getLogger(__name__).info("Interfaz grafica lista.")

    def _style_text_surface(self, widget: tk.Text) -> None:
        widget.configure(
            highlightthickness=1,
            highlightbackground=self.colors["border"],
            highlightcolor=self.colors["accent"],
            selectbackground=self.colors["accent_dark"],
            selectforeground="#FFFFFF",
        )
        scrollbar = getattr(widget, "vbar", None)
        if scrollbar is not None:
            scrollbar.configure(
                background=self.colors["card_alt"],
                activebackground=self.colors["card_hover"],
                troughcolor=self.colors["bg"],
                borderwidth=0,
                highlightthickness=0,
                relief="flat",
            )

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
        worker: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        if self._action_in_progress:
            return
        self._set_action_busy(True)

        def finish(result: Any) -> None:
            try:
                if on_done:
                    on_done(result)
            finally:
                self._set_action_busy(False)

        def fail(exc: Exception) -> None:
            logging.getLogger(__name__).warning(
                "%s falló (%s)", label, type(exc).__name__
            )
            try:
                if on_error:
                    on_error(exc)
                else:
                    messagebox.showerror(
                        f"Error: {label}",
                        f"No se pudo completar la operación.\n\n{exc}",
                        parent=self.root,
                    )
            finally:
                self._set_action_busy(False)

        if not self._submit_ui_task(
            label,
            worker,
            on_success=finish,
            on_error=fail,
        ):
            self._set_action_busy(False)

    @staticmethod
    def _hex_to_rgb(value: str) -> tuple[int, int, int]:
        value = value.lstrip("#")
        return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))

    def _draw_header(self, event: tk.Event | None = None) -> None:
        canvas = self.header
        canvas.delete("all")
        width = event.width if event is not None else canvas.winfo_width()
        height = event.height if event is not None else canvas.winfo_height()
        if width <= 1 or height <= 1:
            return

        start_color = self._hex_to_rgb(self.colors["header_start"])
        end_color = self._hex_to_rgb(self.colors["header_end"])
        for i in range(height):
            ratio = i / max(height - 1, 1)
            r = int(start_color[0] + (end_color[0] - start_color[0]) * ratio)
            g = int(start_color[1] + (end_color[1] - start_color[1]) * ratio)
            b = int(start_color[2] + (end_color[2] - start_color[2]) * ratio)
            color = f"#{r:02x}{g:02x}{b:02x}"
            canvas.create_line(0, i, width, i, fill=color)

        canvas.create_rectangle(0, height - 2, width, height, fill=self.colors["accent"], outline="")
        canvas.create_oval(width - 240, -100, width + 20, 130, fill=self.colors["header_orb_1"], outline="")
        canvas.create_text(
            24,
            23,
            text="SISTEMA ÁNGEL GUARDIÁN",
            anchor="w",
            fill=self.colors["accent_glow"],
            font=self.fonts["small_bold"],
        )
        canvas.create_text(
            24,
            51,
            text="Centro de operaciones",
            anchor="w",
            fill=self.colors["text"],
            font=self.fonts["display"],
        )

        if width < 500:
            return

        lan_enabled = bool(getattr(self, "enable_lan_var", None) and self.enable_lan_var.get())
        fcm_ready = bool(getattr(self, "_fcm_available", False))
        fcm_enabled = bool(getattr(self, "enable_fcm_var", None) and self.enable_fcm_var.get())
        credits = getattr(self, "_operational_credits_remaining", None)
        limit = getattr(self, "_operational_credits_limit", OPERATIONAL_DAILY_LIMIT)

        badges = [
            ("LAN", "HABILITADA" if lan_enabled else "INACTIVA", self.colors["success"] if lan_enabled else self.colors["muted"]),
            (
                "FCM",
                "HABILITADA" if fcm_ready and fcm_enabled else "CONFIGURAR" if not fcm_ready else "INACTIVA",
                self.colors["success"] if fcm_ready and fcm_enabled else self.colors["warning"] if not fcm_ready else self.colors["muted"],
            ),
            ("AVISOS", f"{credits}/{limit}" if credits is not None else "—", self.colors["accent_glow"]),
        ]
        badge_widths = (76, 94, 98)
        gap = 7
        total_width = sum(badge_widths) + gap * (len(badges) - 1)
        x = max(270, width - total_width - 20)
        for (label, value, state_color), badge_width in zip(badges, badge_widths):
            canvas.create_rectangle(
                x,
                24,
                x + badge_width,
                59,
                fill=self.colors["card"],
                outline=self.colors["border"],
            )
            canvas.create_oval(x + 9, 36, x + 17, 44, fill=state_color, outline="")
            canvas.create_text(
                x + 22,
                34,
                text=label,
                anchor="w",
                fill=self.colors["muted"],
                font=self.fonts["small"],
            )
            canvas.create_text(
                x + 22,
                49,
                text=value,
                anchor="w",
                fill=self.colors["text"],
                font=self.fonts["small_bold"],
            )
            x += badge_width + gap

    def _generate_event_id(self) -> None:
        self._set_event_id(generate_event_id(), auto=True)

    def _on_title_change(self, *_: object) -> None:
        if self._title_updating:
            return
        if getattr(self, "_suppress_text_events", False):
            return
        self._title_updating = True
        value = self.title_var.get()
        if len(value) > TITLE_LIMIT:
            value = value[:TITLE_LIMIT]
            self.title_var.set(value)
        color = self.colors["warning"] if len(value) >= TITLE_LIMIT else self.colors["muted"]
        self.title_count_label.configure(text=f"{len(value)}/{TITLE_LIMIT}", foreground=color)
        self._title_updating = False
        if not self._enforce_payload_limit():
            self._last_title = self.title_var.get()
        self._update_payload_bytes()
        self._save_current_gui_draft()
        self._update_gui_draft_buttons()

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
            title="Selecciona el archivo de credenciales de Firebase",
            filetypes=[("JSON", "*.json"), ("Todos los archivos", "*.*")],
        )
        if filename:
            try:
                config_dir = Path(self.config_path).resolve().parent
                selected_path = Path(filename).resolve()
                if selected_path.is_relative_to(config_dir):
                    rel = selected_path.relative_to(config_dir)
                    self.credentials_var.set(rel.as_posix())
                else:
                    self.credentials_var.set(selected_path.as_posix())
            except Exception:
                self.credentials_var.set(filename)

    def _get_default_title_for_category(self, category: str) -> str:
        cat = (category or "OPERATIONAL").strip().upper()
        titles = {
            "EMERGENCY": "ALERTA DE EMERGENCIA ESCOLAR",
            "SIMULACRO": "SIMULACRO INSTITUCIONAL",
            "OPERATIONAL": "AVISO OPERATIVO URGENTE",
        }
        return titles.get(cat, getattr(self.config, "default_title", "ALERTA ESCOLAR"))

    def _toggle_title(self) -> None:
        use_default = self.use_default_title_var.get()
        if hasattr(self, "config") and self.config and hasattr(self, "config_path") and self.config_path:
            self.config.use_default_title = use_default
            try:
                save_config(self.config, self.config_path)
            except Exception as e:
                logger.debug("Error guardando preferencia de título por defecto: %s", e)

        if use_default:
            cat = self._get_current_category_key()
            default_t = self._get_default_title_for_category(cat)
            self.title_var.set(default_t)
            if hasattr(self, "title_entry") and self.title_entry:
                self.title_entry.configure(state="disabled")
        else:
            if hasattr(self, "title_entry") and self.title_entry:
                self.title_entry.configure(state="normal")
        self._on_title_change()

    def _on_message_change(self, event: tk.Event) -> None:
        if getattr(self, "message_text", None) is None:
            return
        if getattr(self, "_suppress_text_events", False):
            self.message_text.edit_modified(False)
            return
        if self.message_text.edit_modified():
            self.message_text.edit_modified(False)
            if not self._enforce_payload_limit():
                self._last_message = self._get_message_text()
            self._update_payload_bytes()
            self._save_current_gui_draft()
            self._update_gui_draft_buttons()

    def _get_message_text(self) -> str:
        if getattr(self, "message_text", None) is None:
            return ""
        return self.message_text.get("1.0", "end-1c")

    def _resolve_title_for_payload(self) -> str:
        cat = self._get_current_category_key()
        if self.use_default_title_var.get():
            base = self._get_default_title_for_category(cat)
        else:
            base = self.title_var.get().strip() or self._get_default_title_for_category(cat)
        return base

    def _title_with_channel(self, title: str, channel: str) -> str:
        return title.strip() if title else "Alerta Escolar"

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
        return title, message

    def _payload_size(self, title: str, message: str) -> tuple[int, int]:
        combined = f"{title}{message}"
        return len(combined.encode("utf-8")), len(combined)

    def _show_limit_hint(self, text: str) -> None:
        if self._limit_hint_label is None:
            return
        self._limit_hint_label.configure(text=text, foreground=self.colors["warning"])
        self._limit_hint_label.grid(row=6, column=0, sticky="w", pady=(2, 0))

    def _clear_limit_hint(self) -> None:
        if self._limit_hint_label is None:
            return
        self._limit_hint_label.configure(text="", foreground=self.colors["muted"])
        self._limit_hint_label.grid_remove()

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
        color = self.colors["warning"] if used_chars >= MESSAGE_BODY_LIMIT else self.colors["muted"]
        label.configure(foreground=color, text=text)

        if hasattr(self, "preview_body_lbl") and self.preview_body_lbl:
            t_str = title.strip() or "Alerta General"
            m_str = message.strip() or "Contenido de la notificación..."
            if len(m_str) > 110:
                m_str = m_str[:110] + "..."
            self.preview_body_lbl.configure(text=f"🚨 {t_str}\n{m_str}")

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

        if self.use_default_title_var.get():
            default_t = self._get_default_title_for_category(normalized)
            self.title_var.set(default_t)

        if not has_custom_edits:
            self._apply_quick_message()

    def _get_current_category_key(self) -> str:
        if not hasattr(self, "alert_category_var"):
            return "OPERATIONAL"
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
            ("TODOS", "━━━ TODOS ━━━", ""),
            ("PERSONAL", "━━━ PERSONAL ━━━", ""),
            ("ESTUDIANTES", "━━━ ESTUDIANTES ━━━", ""),
            ("FAMILIA", "━━━ FAMILIAS ━━━", ""),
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
                    prefix = "    " if orig_idx == 0 else f"   {orig_idx + 1}. "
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
                combobox_values.append("━━━ PLANTILLAS DE PRUEBA ━━━")
                for tm in test_msgs:
                    formatted_item = f"    [{tm.get('target', 'TODOS')}] {tm.get('title', '')}"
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

        if not selected_raw or selected_raw.startswith("━━━") or "sin plantillas" in selected_raw:
            messagebox.showwarning("Selección Requerida", "Seleccione una plantilla válida de la lista para marcarla como predeterminada.", parent=self.root)
            return

        target_msg = getattr(self, "_item_template_map", {}).get(selected_raw)
        if not target_msg:
            clean_title = selected_raw.strip()
            if "]" in clean_title:
                clean_title = clean_title.split("]", 1)[1].strip()
            for m in msgs:
                if m.get("title", "").strip() == clean_title or clean_title in m.get("title", ""):
                    target_msg = m
                    break

        if not target_msg:
            messagebox.showwarning("Selección Requerida", "Seleccione un mensaje rápido oficial válido de la lista para marcarlo como predeterminado.", parent=self.root)
            return

        target_idx = None
        for idx, m in enumerate(msgs):
            if m.get("title") == target_msg.get("title") and m.get("body") == target_msg.get("body"):
                target_idx = idx
                break

        if target_idx is None:
            messagebox.showwarning("Selección Requerida", "No se encontró la plantilla en la lista oficial de esta categoría.", parent=self.root)
            return

        if target_idx == 0:
            messagebox.showinfo("Predeterminado", f"El mensaje '{target_msg.get('title')}' ya es el predeterminado para acceso rápido en {cat}.", parent=self.root)
            return

        default_msg = msgs.pop(target_idx)
        msgs.insert(0, default_msg)
        self.config.quick_messages[cat] = msgs

        try:
            save_config(self.config, Path(self.config_path))
            self._refresh_quick_messages_combo()
            self._apply_quick_message()
            messagebox.showinfo("Predeterminado Guardado", f"⭐ La plantilla [{default_msg.get('title')}] fue marcada como PREDETERMINADA (#1) para {cat}.", parent=self.root)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar la plantilla predeterminada: {e}", parent=self.root)

    def _open_quick_messages_manager(self) -> None:
        cat = self._get_current_category_key()
        category_names = {
            "EMERGENCY": "EMERGENCIA ESCOLAR",
            "SIMULACRO": "SIMULACRO INSTITUCIONAL",
            "OPERATIONAL": "AVISO OPERATIVO",
        }
        cat_label = category_names.get(cat, cat)

        dialog = tk.Toplevel(self.root)
        dialog.configure(background=self.colors["bg"])
        dialog.title(f"Gestionar Plantillas Rápidas Oficiales - {cat_label}")
        dialog.geometry("780x520")
        dialog.transient(self.root)
        dialog.grab_set()

        header_frame = ttk.Frame(dialog, padding=14)
        header_frame.pack(fill="x")

        title_box = ttk.Frame(header_frame)
        title_box.pack(fill="x")
        ttk.Label(title_box, text=f"Plantillas Predefinidas Oficiales: {cat_label}", style="Section.TLabel").pack(side="left")

        limit_badge_var = tk.StringVar()
        limit_label = ttk.Label(title_box, textvariable=limit_badge_var, style="Muted.TLabel", font=self.fonts["body_bold"])
        limit_label.pack(side="right")

        ttk.Label(header_frame, text="Administra las plantillas rápidas oficiales. La plantilla #1 se utiliza como el Disparo Rápido de Pánico en la Portada.", style="Muted.TLabel", wraplength=720).pack(anchor="w", pady=(2, 0))

        content_grid = ttk.Frame(dialog, padding=(14, 0, 14, 10))
        content_grid.pack(fill="both", expand=True)
        content_grid.columnconfigure(0, weight=2, uniform="qm_cols")
        content_grid.columnconfigure(1, weight=3, uniform="qm_cols")

        # COLUMNA IZQUIERDA: LISTA DE PLANTILLAS
        left_frame = ttk.Frame(content_grid, style="Panel.TFrame")
        left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ttk.Label(left_frame, text="Plantillas Oficiales", style="Section.TLabel").pack(anchor="w", padx=8, pady=(8, 4))

        list_box = tk.Listbox(
            left_frame,
            font=self.fonts["body"],
            selectmode="browse",
            height=12,
            background=self.colors["input_bg"],
            foreground=self.colors["text"],
            selectbackground=self.colors["accent_dark"],
            selectforeground="#FFFFFF",
            highlightthickness=1,
            highlightbackground=self.colors["border"],
            highlightcolor=self.colors["accent"],
            relief="flat",
            borderwidth=0,
        )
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

        prev_text_box = scrolledtext.ScrolledText(
            right_frame,
            height=7,
            wrap="word",
            font=self.fonts["body"],
            background=self.colors["log_bg"],
            foreground=self.colors["log_fg"],
            insertbackground=self.colors["accent_glow"],
            relief="flat",
            borderwidth=0,
            state="disabled",
        )
        self._style_text_surface(prev_text_box)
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
            limit_badge_var.set(f"Capacidad: {len(msgs)} / 24 plantillas oficiales")

            if orig_idx is None or orig_idx >= len(msgs):
                prev_title_var.set("Seleccione una plantilla")
                prev_status_var.set("")
                prev_text_box.configure(state="normal")
                prev_text_box.delete("1.0", "end")
                prev_text_box.configure(state="disabled")
                return

            curr = msgs[orig_idx]
            target_badge = f"[{curr.get('target', 'TODOS')}]"
            prev_title_var.set(f"{target_badge} {curr.get('title', '')}")
            if orig_idx == 0:
                prev_status_var.set(f"PREDETERMINADO | Destinatario: {curr.get('target', 'TODOS')}")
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
                ("TODOS", "TODOS"),
                ("PERSONAL", "PERSONAL"),
                ("ESTUDIANTES", "ESTUDIANTES"),
                ("FAMILIA", "FAMILIAS"),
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
                        prefix = " " if orig_idx == 0 else f"{orig_idx + 1}. "
                        display_text = f"   {prefix}{m.get('title', '')}"
                        list_box.insert(tk.END, display_text)
                        dialog_item_map[current_lb_idx] = orig_idx

                        if first_sel_listbox_idx is None:
                            first_sel_listbox_idx = current_lb_idx
                        if orig_idx == select_index:
                            target_sel_listbox_idx = current_lb_idx

                        current_lb_idx += 1

            limit_badge_var.set(f"Capacidad: {len(msgs)} / 24 plantillas oficiales")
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
            messagebox.showinfo("Predeterminado Guardado", f"'{item.get('title')}' guardado como predeterminado para {cat_label}.", parent=dialog)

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

        ttk.Button(btn_box, text="Nueva", style="Accent.TButton", command=_dlg_add).pack(side="left", padx=2)
        ttk.Button(btn_box, text="Editar", style="Ghost.TButton", command=_dlg_edit).pack(side="left", padx=2)
        ttk.Button(btn_box, text="Predeterminado", style="Ghost.TButton", command=_dlg_set_default).pack(side="left", padx=2)
        ttk.Button(btn_box, text="Eliminar", style="Danger.TButton", command=_dlg_delete).pack(side="left", padx=2)

    def _open_fcm_topic_cleaner_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.configure(background=self.colors["bg"])
        dialog.title("Purga y Mantenimiento de Tokens FCM Inactivos")
        dialog.geometry("640x460")
        dialog.transient(self.root)
        dialog.grab_set()

        header = ttk.Frame(dialog, padding=16)
        header.pack(fill="x")
        ttk.Label(header, text="🧹 Purga de Dispositivos y Tokens Obsoletos", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Permite limpiar dispositivos con tokens FCM inválidos, vacíos o sin actividad prolongada. (Nota: Si un usuario vuelve a abrir la app, su celular se auto-registra de inmediato sin perder datos).",
            style="Muted.TLabel",
            wraplength=600,
            justify="left"
        ).pack(anchor="w", pady=(2, 0))

        content = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        content.pack(fill="both", expand=True)

        card_opts = ttk.Frame(content, padding=12, style="Panel.TFrame")
        card_opts.pack(fill="x", pady=(0, 10))

        purge_empty_var = tk.BooleanVar(value=True)
        purge_stale_var = tk.BooleanVar(value=True)

        chk_empty = ttk.Checkbutton(card_opts, text="Eliminar dispositivos sin token FCM o con token inválido", variable=purge_empty_var)
        chk_empty.pack(anchor="w", pady=4)

        box_stale = ttk.Frame(card_opts)
        box_stale.pack(fill="x", pady=4)
        chk_stale = ttk.Checkbutton(box_stale, text="Eliminar dispositivos sin actividad por más de:", variable=purge_stale_var)
        chk_stale.pack(side="left")

        days_var = tk.StringVar(value="180 Días (6 Meses)")
        days_combo = ttk.Combobox(
            box_stale,
            textvariable=days_var,
            values=["60 Días (2 Meses)", "90 Días (3 Meses)", "180 Días (6 Meses)", "365 Días (1 Año)"],
            state="readonly",
            width=20
        )
        days_combo.pack(side="left", padx=(8, 0))

        status_lbl_var = tk.StringVar(value="Listo para iniciar purga de mantenimiento.")
        ttk.Label(content, textvariable=status_lbl_var, font=self.fonts["body_bold"], foreground=self.colors["accent"]).pack(anchor="w", pady=(8, 8))

        def _execute_purge():
            confirm = messagebox.askyesno(
                "Confirmar Purga de Tokens",
                "¿Está seguro de iniciar la limpieza de dispositivos obsoletos en la base de datos?",
                parent=dialog
            )
            if not confirm:
                return

            status_lbl_var.set("Analizando base de datos local y ejecutando purga...")
            dialog.update()

            selected_str = days_var.get()
            days_count = 180
            if "60" in selected_str: days_count = 60
            elif "90" in selected_str: days_count = 90
            elif "365" in selected_str: days_count = 365

            deleted_count = 0
            db_engine = None
            try:
                from sqlalchemy import create_engine
                from sqlalchemy.orm import Session
                from app import models
                from datetime import datetime, timedelta, timezone

                db_engine = create_engine(self.config.database_url, pool_pre_ping=True, pool_recycle=3600)
                with Session(db_engine) as db_session:
                    query = db_session.query(models.Device)
                    to_delete_ids = []
                    now = datetime.now(timezone.utc)
                    cutoff_date = now - timedelta(days=days_count)

                    for dev in query.all():
                        is_empty = purge_empty_var.get() and (not dev.fcm_token or len(dev.fcm_token.strip()) < 20)
                        is_stale = False
                        if purge_stale_var.get() and dev.updated_at:
                            try:
                                dev_dt = dev.updated_at if dev.updated_at.tzinfo else dev.updated_at.replace(tzinfo=timezone.utc)
                                if dev_dt < cutoff_date:
                                    is_stale = True
                            except Exception:
                                pass

                        if is_empty or is_stale:
                            to_delete_ids.append(dev.id)

                    if to_delete_ids:
                        deleted_count = db_session.query(models.Device).filter(models.Device.id.in_(to_delete_ids)).delete(synchronize_session=False)
                        db_session.commit()

            except Exception as e:
                logger.warning("Error en purga de dispositivos: %s", e)
                messagebox.showerror("Error de Base de Datos", f"No se pudo completar la purga: {e}", parent=dialog)
                status_lbl_var.set("Error al purgar la base de datos.")
                return
            finally:
                if db_engine is not None:
                    db_engine.dispose()

            msg = f"Purga de mantenimiento finalizada:\n\nRegistros de dispositivos obsoletos eliminados: {deleted_count}"
            status_lbl_var.set(f"Purga completada: {deleted_count} dispositivos eliminados.")
            messagebox.showinfo("Purga Completada", msg, parent=dialog)

        btn_run = ttk.Button(content, text="🧹 EJECUTAR PURGA DE DISPOSITIVOS INACTIVOS", style="Accent.TButton", command=_execute_purge)
        btn_run.pack(fill="x", ipady=8)

        footer_frame = ttk.Frame(dialog, padding=12)
        footer_frame.pack(fill="x", side="bottom")
        ttk.Button(footer_frame, text="Cerrar", command=dialog.destroy).pack(side="right")

    def _open_family_link_dialog(self, family_user_id: int | None = None) -> None:
        """
        Diálogo de gestión de vinculación entre un usuario Familiar (Tutor) y sus estudiantes a cargo (Hijos).
        """
        dialog = tk.Toplevel(self.root)
        dialog.title("👨‍👩‍👧 Vinculación de Estudiantes a Cargo - Ángel Guardián")
        dialog.geometry("680x520")
        dialog.transient(self.root)
        dialog.grab_set()

        header = ttk.Frame(dialog, padding=16)
        header.pack(fill="x")
        ttk.Label(header, text="👨‍👩‍👧 Asociación de Hijos a Cargo (Familiar)", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Vincule a este Padre/Madre/Tutor con sus estudiantes activos (vía DNI o UID). Si un familiar no conserva ningún hijo activo en la escuela, se marcará automáticamente en naranja.",
            style="Muted.TLabel",
            wraplength=640,
            justify="left"
        ).pack(anchor="w", pady=(2, 0))

        content = ttk.Frame(dialog, padding=(16, 0, 16, 16))
        content.pack(fill="both", expand=True)

        box_fam = ttk.Frame(content, padding=10, style="Panel.TFrame")
        box_fam.pack(fill="x", pady=(0, 10))

        ttk.Label(box_fam, text="1. Seleccione el Usuario Familiar (Tutor):", style="Section.TLabel").pack(anchor="w", pady=(0, 4))

        fam_var = tk.StringVar()
        fam_combo = ttk.Combobox(box_fam, textvariable=fam_var, width=50, state="readonly")
        fam_combo.pack(fill="x", pady=(0, 4))

        db_session = SessionLocal()
        families = db_session.query(models.User).filter(models.User.role == "familiar").order_by(models.User.name).all()
        fam_map = {}
        fam_list = []
        for f in families:
            label = f"{f.name} (DNI: {f.dni or 'S/D'} | UID: {f.uid or 'S/U'})"
            fam_map[label] = f.id
            fam_list.append(label)
        fam_combo['values'] = fam_list

        box_students = ttk.Frame(content, padding=10, style="Panel.TFrame")
        box_students.pack(fill="both", expand=True, pady=(0, 10))

        ttk.Label(box_students, text="2. Estudiantes Vincular / Desvincular:", style="Section.TLabel").pack(anchor="w", pady=(0, 4))

        input_frame = ttk.Frame(box_students)
        input_frame.pack(fill="x", pady=(0, 6))

        ttk.Label(input_frame, text="DNI o UID del Estudiante:", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        student_input_var = tk.StringVar()
        entry_stud = ttk.Entry(input_frame, textvariable=student_input_var, width=24)
        entry_stud.pack(side="left", padx=(0, 6))

        tree_st = ttk.Treeview(box_students, columns=("id", "dni", "name", "grade", "status"), show="headings", height=6)
        tree_st.heading("id", text="ID")
        tree_st.heading("dni", text="DNI")
        tree_st.heading("name", text="Estudiante (Hijo)")
        tree_st.heading("grade", text="Curso")
        tree_st.heading("status", text="Estado")
        tree_st.column("id", width=40, anchor="center")
        tree_st.column("dni", width=90, anchor="center")
        tree_st.column("name", width=220, anchor="w")
        tree_st.column("grade", width=70, anchor="center")
        tree_st.column("status", width=90, anchor="center")
        tree_st.pack(fill="both", expand=True, pady=(4, 6))

        def _refresh_linked_students(*_args):
            for r in tree_st.get_children():
                tree_st.delete(r)
            sel_label = fam_var.get()
            fam_id = fam_map.get(sel_label)
            if not fam_id:
                return
            linked = crud.get_family_students(db_session, fam_id)
            for s in linked:
                st_text = "🟢 ACTIVO" if s.active else "⚠️ INACTIVO"
                tree_st.insert("", "end", values=(s.id, s.dni or "-", s.name, s.initial_grade or "-", st_text))

        fam_combo.bind("<<ComboboxSelected>>", _refresh_linked_students)

        if family_user_id:
            for lbl, fid in fam_map.items():
                if fid == family_user_id:
                    fam_var.set(lbl)
                    _refresh_linked_students()
                    break

        def _add_student_link():
            sel_label = fam_var.get()
            fam_id = fam_map.get(sel_label)
            if not fam_id:
                messagebox.showwarning("Selección Requerida", "Selecciona primero un usuario Familiar.", parent=dialog)
                return
            val = student_input_var.get().strip()
            if not val:
                messagebox.showwarning("DNI / UID Requerido", "Ingresa el DNI o UID del estudiante a asociar.", parent=dialog)
                return
            res = crud.link_family_student_by_identifiers(db_session, fam_id, [val])
            if res:
                student_input_var.set("")
                _refresh_linked_students()
                messagebox.showinfo("Vínculo Agregado", "✅ Estudiante vinculado correctamente al familiar.", parent=dialog)
            else:
                messagebox.showerror("No Encontrado", f"No se encontró ningún estudiante activo con DNI/UID [{val}].", parent=dialog)

        def _remove_student_link():
            sel_tree = tree_st.selection()
            if not sel_tree:
                messagebox.showwarning("Selección Requerida", "Selecciona un estudiante de la lista para desvincular.", parent=dialog)
                return
            item_vals = tree_st.item(sel_tree[0], "values")
            st_id = int(item_vals[0])
            fam_id = fam_map.get(fam_var.get())
            if not fam_id: return

            db_session.query(models.FamilyStudentLink).filter(
                models.FamilyStudentLink.family_user_id == fam_id,
                models.FamilyStudentLink.student_user_id == st_id
            ).delete(synchronize_session=False)
            db_session.commit()
            _refresh_linked_students()
            messagebox.showinfo("Desvinculado", "✅ Estudiante desvinculado del familiar.", parent=dialog)

        btn_add = ttk.Button(input_frame, text="➕ Asociar Hijo", style="Accent.TButton", command=_add_student_link)
        btn_add.pack(side="left", padx=(0, 6))

        btn_del = ttk.Button(box_students, text="🗑️ Desvincular Seleccionado", style="Ghost.TButton", command=_remove_student_link)
        btn_del.pack(anchor="e")

        def _on_close():
            db_session.close()
            dialog.destroy()

        dialog.protocol("WM_DELETE_WINDOW", _on_close)

    def _apply_quick_message(self) -> None:
        cat = self._get_current_category_key()
        msgs = self.config.quick_messages.get(cat, [])
        selected_raw = self.quick_message_var.get()

        if not selected_raw or selected_raw.startswith("━━━") or "sin plantillas" in selected_raw:
            if hasattr(self, "_last_selected_qm_display") and self._last_selected_qm_display:
                self.quick_message_var.set(self._last_selected_qm_display)
            return

        target_msg = getattr(self, "_item_template_map", {}).get(selected_raw)
        if not target_msg:
            clean_title = selected_raw.strip().lstrip("1234567890. ").strip()
            for m in msgs:
                if m.get("title", "").strip() in clean_title or clean_title in m.get("title", ""):
                    target_msg = m
                    break

        if target_msg:
            self._last_selected_qm_display = selected_raw
            if self.use_default_title_var.get():
                self.use_default_title_var.set(False)
                self._toggle_title()
            self.title_var.set((target_msg.get("title") or "")[:38])
            self._set_message_text((target_msg.get("body") or "")[:500])
            self._last_message = (target_msg.get("body") or "")[:500]
            self._update_payload_bytes()
            self._save_current_gui_draft()

    def _show_quick_message_dialog(self, dialog_title: str, initial_title: str, initial_body: str, initial_target: str, on_save_cb) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.configure(background=self.colors["bg"])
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

        body_text = scrolledtext.ScrolledText(
            dialog,
            height=6,
            wrap="word",
            font=self.fonts["body"],
            background=self.colors["input_bg"],
            foreground=self.colors["text"],
            insertbackground=self.colors["accent_glow"],
            relief="flat",
            borderwidth=0,
        )
        self._style_text_surface(body_text)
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
            star_formatted = f" {formatted}"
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
            star_formatted = f" {formatted}"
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
            "OPERATIONAL": ("▲ AVISO OPERATIVO", "▲ Aviso Operativo"),
            "EMERGENCY": ("🛑 EMERGENCIA CRÍTICA", "🛑 Emergencia"),
            "SIMULACRO": ("🚨 SIMULACRO TÁCTICO", "🚨 Simulacro"),
        }
        styles = {
            "OPERATIONAL": ("OperationalActive.TButton", "Ghost.TButton"),
            "EMERGENCY": ("EmergencyActive.TButton", "Ghost.TButton"),
            "SIMULACRO": ("SimulacroActive.TButton", "Ghost.TButton"),
        }

        for key, button in self._category_buttons.items():
            is_active = (key == active)
            text_str = labels[key][0] if is_active else labels[key][1]
            style_str = styles[key][0] if is_active else styles[key][1]
            button.configure(text=text_str, style=style_str)

    def _show_category_info(self) -> None:
        messagebox.showinfo(
            "Categorías de alerta",
            "Aviso operativo: comunicaciones del día. Consume 1 de los 20 avisos operativos diarios.\n\n"
            "Emergencia: situaciones críticas. No tiene límite diario.\n\n"
            "Simulacro: entrenamiento preventivo. Posee audio y visuales diferenciados para no causar pánico.",
        )

    def _refresh_operational_credits(self) -> None:
        self._refresh_operational_credits_async()

    def _render_operational_credits(self, data: dict) -> None:
        label = getattr(self, "_operational_credits_label", None)
        if label is None:
            return
        remaining = int(data.get("remaining", 0))
        limit = int(data.get("limit", OPERATIONAL_DAILY_LIMIT))
        used = int(data.get("used", 0))
        self._operational_credits_remaining = remaining
        self._operational_credits_limit = limit
        color = self.colors["warning"] if remaining <= 0 else self.colors["muted"]
        label.configure(
            text=f"Avisos operativos restantes hoy: {remaining}/{limit} (usados {used})",
            foreground=color,
        )
        self._draw_header()

    def _refresh_operational_credits_async(self) -> None:
        if self._credits_request_in_flight or self._closing:
            return
        self._credits_request_in_flight = True
        self._credits_request_generation += 1
        generation = self._credits_request_generation
        base_url = self._get_api_base_url()

        def worker() -> dict:
            response = self._api_request(
                "GET",
                "/api/v1/operational-credits",
                base_url=base_url,
                update_base_url=False,
            )
            if response.get("status") != "success":
                raise RuntimeError(response.get("message", "No se pudieron consultar los créditos"))
            return response.get("data", {})

        def on_success(data: dict) -> None:
            self._credits_request_in_flight = False
            if generation == self._credits_request_generation and not self._closing:
                self._render_operational_credits(data)

        def on_error(exc: Exception) -> None:
            self._credits_request_in_flight = False
            if generation != self._credits_request_generation or self._closing:
                return
            self._operational_credits_remaining = None
            label = getattr(self, "_operational_credits_label", None)
            if label is not None:
                label.configure(
                    text=f"Avisos operativos restantes hoy: -/{OPERATIONAL_DAILY_LIMIT}",
                    foreground=self.colors["muted"],
                )
                self._draw_header()
            logging.getLogger(__name__).warning(
                "Consulta de créditos operativos falló (%s)", type(exc).__name__
            )

        self._submit_ui_task(
            "Consulta de créditos operativos",
            worker,
            on_success=on_success,
            on_error=on_error,
        )

    def _ensure_operational_credit_available(self) -> bool:
        if (self.alert_category_var.get() or "").strip().upper() != "OPERATIONAL":
            return True
        self._refresh_operational_credits_sync()
        if self._operational_credits_remaining == 0:
            messagebox.showerror("Límite diario", OPERATIONAL_LIMIT_MESSAGE)
            return False
        return True

    def _refresh_operational_credits_sync(self) -> None:
        base_url = self._get_api_base_url()
        self._credits_request_generation += 1
        try:
            response = self._api_request(
                "GET",
                "/api/v1/operational-credits",
                base_url=base_url,
            )
            if response.get("status") != "success":
                raise RuntimeError(response.get("message", "No se pudieron consultar los créditos"))
            self._render_operational_credits(response.get("data", {}))
        except Exception as exc:
            self._operational_credits_remaining = None
            label = getattr(self, "_operational_credits_label", None)
            if label is not None:
                label.configure(
                    text=f"Avisos operativos restantes hoy: -/{OPERATIONAL_DAILY_LIMIT}",
                    foreground=self.colors["muted"],
                )
                self._draw_header()
            logging.getLogger(__name__).warning(
                "Validación de créditos operativos falló (%s)", type(exc).__name__
            )

    def _show_async_error(self, title: str, message: str) -> None:
        if self._closing:
            return
        self._ui_result_queue.put(
            (
                "Notificación de error",
                None,
                None,
                lambda _result: messagebox.showerror(title, message, parent=self.root),
                None,
            )
        )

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
            "lan": ("Solo LAN", "Solo LAN", "LanChannelActive.TButton"),
            "fcm": ("Solo FCM", "Solo FCM", "FcmChannelActive.TButton"),
            "both": ("LAN + FCM", "LAN + FCM", "BothChannelActive.TButton"),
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
        lan_active = enable_lan
        fcm_active = enable_fcm and fcm_allowed

        success_color = self.colors.get("success", "#34D399")
        danger_color = self.colors.get("danger", "#F87171")

        if getattr(self, "_role_card_status_labels", None):
            for lan_lbl, fcm_lbl in self._role_card_status_labels:
                if lan_active:
                    lan_lbl.configure(text="🟢 Vía LAN: ACTIVA", foreground=success_color)
                else:
                    lan_lbl.configure(text="🔴 Vía LAN: INACTIVA", foreground=danger_color)

                if fcm_active:
                    fcm_lbl.configure(text="🟢 Vía FCM: ACTIVA", foreground=success_color)
                else:
                    fcm_lbl.configure(text="🔴 Vía FCM: INACTIVA", foreground=danger_color)

    def _sync_mode_toggles(self) -> None:
        if getattr(self, "lan_status_label", None):
            if self.enable_lan_var.get():
                text = "Red Local LAN: Activa"
                color = self.colors["success"]
            else:
                text = "Red Local LAN: Inactiva"
                color = self.colors["muted"]
            self.lan_status_label.configure(text=text, foreground=color)
        if getattr(self, "fcm_status_label", None):
            if not self._fcm_available:
                text = "FCM NO DISPONIBLE (ver credenciales)"
                color = self.colors["warning"]
            elif self.enable_fcm_var.get():
                text = "Notificaciones Nube FCM: Activas"
                color = self.colors["accent"]
            else:
                text = "Notificaciones Nube FCM: Inactivas"
                color = self.colors["muted"]
            self.fcm_status_label.configure(text=text, foreground=color)
        if hasattr(self, "header"):
            self._draw_header()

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
        self.schedule_date_var.set(target.strftime("%d/%m/%Y"))
        self.schedule_time_var.set(target.strftime("%H:%M"))
        self._update_schedule_summary()

    def _set_schedule_date_preset(self, days: int) -> None:
        target = datetime.now().astimezone() + timedelta(days=days)
        self.schedule_date_var.set(target.strftime("%d/%m/%Y"))
        self._update_schedule_summary()

    def _set_schedule_time_preset(self, hour: int, minute: int) -> None:
        self.schedule_time_var.set(f"{hour:02d}:{minute:02d}")
        self._update_schedule_summary()

    def _open_date_picker_dialog(self) -> None:
        """Abre un diálogo modal interactivo 2-en-1 para seleccionar Día, Mes, Año, Hora y Minutos."""
        dialog = tk.Toplevel(self.root)
        dialog.title("📅 Seleccionar Fecha y Hora de Ejecución")
        dialog.geometry("420x310")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.configure(background=self.colors["bg"])

        now = datetime.now()
        current_date_str = self.schedule_date_var.get().strip()
        current_time_str = self.schedule_time_var.get().strip()

        day_val, month_val, year_val = now.day, now.month, now.year
        if "/" in current_date_str:
            parts = current_date_str.split("/")
            if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
                day_val, month_val, year_val = int(parts[0]), int(parts[1]), int(parts[2])

        hour_val, min_val = 12, 0
        if ":" in current_time_str:
            t_parts = current_time_str.split(":")
            if len(t_parts) == 2 and t_parts[0].isdigit() and t_parts[1].isdigit():
                hour_val, min_val = int(t_parts[0]), int(t_parts[1])

        body = ttk.Frame(dialog, padding=16, style="Card.TFrame")
        body.pack(fill="both", expand=True)

        ttk.Label(body, text="📅 Selecciona la Fecha y Hora Exactas", style="Section.TLabel").pack(anchor="w", pady=(0, 10))

        # --- SECTOR FECHA ---
        date_sec = ttk.Frame(body, style="Card.TFrame")
        date_sec.pack(fill="x", pady=(0, 10))
        date_sec.columnconfigure(0, weight=1)
        date_sec.columnconfigure(1, weight=2)
        date_sec.columnconfigure(2, weight=1)

        ttk.Label(date_sec, text="Día", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        day_cb = ttk.Combobox(date_sec, values=[f"{d:02d}" for d in range(1, 32)], state="readonly", width=4)
        day_cb.set(f"{day_val:02d}")
        day_cb.grid(row=1, column=0, sticky="ew", padx=(0, 4))

        months_es = ["01 - Enero", "02 - Febrero", "03 - Marzo", "04 - Abril", "05 - Mayo", "06 - Junio",
                     "07 - Julio", "08 - Agosto", "09 - Septiembre", "10 - Octubre", "11 - Noviembre", "12 - Diciembre"]
        ttk.Label(date_sec, text="Mes", style="Muted.TLabel").grid(row=0, column=1, sticky="w")
        month_cb = ttk.Combobox(date_sec, values=months_es, state="readonly", width=14)
        month_cb.set(months_es[max(0, min(11, month_val - 1))])
        month_cb.grid(row=1, column=1, sticky="ew", padx=4)

        years = [str(y) for y in range(now.year, now.year + 10)]
        ttk.Label(date_sec, text="Año", style="Muted.TLabel").grid(row=0, column=2, sticky="w")
        year_cb = ttk.Combobox(date_sec, values=years, state="readonly", width=6)
        year_cb.set(str(year_val))
        year_cb.grid(row=1, column=2, sticky="ew", padx=(4, 0))

        # --- SECTOR HORA ---
        time_sec = ttk.Frame(body, style="Card.TFrame")
        time_sec.pack(fill="x", pady=(0, 10))
        time_sec.columnconfigure(0, weight=1)
        time_sec.columnconfigure(1, weight=1)

        ttk.Label(time_sec, text="Hora (24h)", style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        hh_cb = ttk.Combobox(time_sec, values=[f"{h:02d}" for h in range(24)], state="readonly", width=6)
        hh_cb.set(f"{hour_val:02d}")
        hh_cb.grid(row=1, column=0, sticky="w", padx=(0, 4))

        ttk.Label(time_sec, text="Minuto", style="Muted.TLabel").grid(row=0, column=1, sticky="w")
        mm_cb = ttk.Combobox(time_sec, values=[f"{m:02d}" for m in range(0, 60, 5)], state="readonly", width=6)
        mm_cb.set(f"{(min_val // 5) * 5:02d}")
        mm_cb.grid(row=1, column=1, sticky="w")

        # --- PRESETS RÁPIDOS DENTRO DEL MODAL ---
        modal_presets = ttk.Frame(body, style="Card.TFrame")
        modal_presets.pack(fill="x", pady=(0, 10))
        modal_presets.columnconfigure(0, weight=1)
        modal_presets.columnconfigure(1, weight=1)
        modal_presets.columnconfigure(2, weight=1)

        def _preset_modal_in(mins: int) -> None:
            t = datetime.now().astimezone() + timedelta(minutes=mins)
            day_cb.set(f"{t.day:02d}")
            month_cb.set(months_es[t.month - 1])
            year_cb.set(str(t.year))
            hh_cb.set(f"{t.hour:02d}")
            mm_cb.set(f"{(t.minute // 5) * 5:02d}")

        ttk.Button(modal_presets, text="⚡ +5 min", style="Ghost.TButton", command=lambda: _preset_modal_in(5)).grid(row=0, column=0, sticky="ew", padx=2)
        ttk.Button(modal_presets, text="⚡ +15 min", style="Ghost.TButton", command=lambda: _preset_modal_in(15)).grid(row=0, column=1, sticky="ew", padx=2)
        ttk.Button(modal_presets, text="⏰ Mañana 08:00", style="Ghost.TButton", command=lambda: [
            _preset_modal_in(1440),
            hh_cb.set("08"),
            mm_cb.set("00")
        ]).grid(row=0, column=2, sticky="ew", padx=2)

        def _apply_date_and_time() -> None:
            d_str = day_cb.get().split()[0].zfill(2)
            m_str = month_cb.get().split()[0].zfill(2)
            y_str = year_cb.get().strip()
            self.schedule_date_var.set(f"{d_str}/{m_str}/{y_str}")
            self.schedule_time_var.set(f"{hh_cb.get()}:{mm_cb.get()}")
            if hasattr(self, "_sync_time_combos") and callable(self._sync_time_combos):
                try:
                    self._sync_time_combos()
                except Exception:
                    pass
            self._update_schedule_summary()
            dialog.destroy()

        btns_frame = ttk.Frame(body, style="Card.TFrame")
        btns_frame.pack(fill="x", pady=(8, 0))
        ttk.Button(btns_frame, text="✓ Aplicar Fecha y Hora", style="Accent.TButton", command=_apply_date_and_time).pack(side="right")
        ttk.Button(btns_frame, text="Cancelar", style="Ghost.TButton", command=dialog.destroy).pack(side="right", padx=(0, 6))

    def _update_schedule_summary(self, _event=None) -> None:
        is_valid_future = False
        summary = ""
        try:
            target_dt = self._parse_schedule_datetime()
            now_dt = datetime.now().astimezone()
            diff_sec = int((target_dt - now_dt).total_seconds())

            days_es = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
            day_name = days_es[target_dt.weekday()]
            formatted_date_ar = target_dt.strftime("%d/%m/%Y a las %H:%M hs")

            if diff_sec <= 0:
                summary = "⚠️ La fecha y hora ingresada ya ha pasado (debe seleccionar una fecha futura)."
                is_valid_future = False
            else:
                hours = diff_sec // 3600
                mins = (diff_sec % 3600) // 60
                if hours >= 24:
                    days_rem = hours // 24
                    hrs_rem = hours % 24
                    rel_time = f"en {days_rem} día(s) y {hrs_rem} hora(s)"
                elif hours > 0:
                    rel_time = f"en {hours} hora(s) y {mins} minuto(s)"
                else:
                    rel_time = f"en {mins} minuto(s)"

                summary = f"🗓️ Se ejecutará el {day_name} {formatted_date_ar} ({rel_time})."
                is_valid_future = True

        except Exception:
            summary = "⚠️ Ingrese una fecha u hora válida (DD/MM/AAAA y HH:MM)."
            is_valid_future = False

        self.schedule_summary_var.set(summary)

        lbl = getattr(self, "_schedule_summary_label", None)
        if lbl:
            if is_valid_future:
                lbl.configure(foreground=self.colors.get("accent_glow", "#60A5FA"))
            else:
                lbl.configure(foreground=self.colors.get("emergency", "#EF4444"))

        btn_sched = getattr(self, "schedule_submit_button", None)
        if btn_sched:
            if not is_valid_future:
                btn_sched.configure(state="disabled")
            elif not getattr(self, "_action_in_progress", False):
                btn_sched.configure(state="normal")

    def _parse_schedule_datetime(self) -> datetime:
        date_raw = self.schedule_date_var.get().strip()
        time_raw = self.schedule_time_var.get().strip()
        if not date_raw:
            raise ValueError("La fecha es obligatoria (DD/MM/AAAA).")
        if not time_raw:
            raise ValueError("La hora es obligatoria (HH:MM).")

        if "/" in date_raw:
            parts = date_raw.split("/")
            if len(parts) == 3:
                day, month, year = parts[0].zfill(2), parts[1].zfill(2), parts[2]
                date_raw = f"{year}-{month}-{day}"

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

    def _api_request(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        base_url: str | None = None,
        update_base_url: bool = True,
    ) -> dict:
        base_url = (base_url or self._get_api_base_url()).rstrip("/")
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
            try:
                error_payload = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                error_payload = {}
            detail = (
                error_payload.get("detail") or error_payload.get("message")
                if isinstance(error_payload, dict)
                else None
            )
            raise RuntimeError(
                f"HTTP {exc.code}: {detail or raw or exc.reason}"
            ) from exc
        except URLError as exc:
            if isinstance(exc.reason, socket.timeout):
                raise RuntimeError("TIMEOUT_ERROR") from exc
            err_str = str(exc.reason)
            if "113" in err_str or "111" in err_str or "refused" in err_str.lower() or "unreachable" in err_str.lower():
                if update_base_url and "127.0.0.1" not in base_url and "localhost" not in base_url:
                    fallback_url = "http://127.0.0.1:8717"
                    url = f"{fallback_url}{path}"
                    try:
                        req_retry = Request(url, data=data, method=method, headers=headers)
                        with urlopen(req_retry, timeout=5) as resp_retry:
                            body_retry = resp_retry.read().decode("utf-8")
                        payload_retry = json.loads(body_retry) if body_retry else {}
                        if not isinstance(payload_retry, dict):
                            raise RuntimeError("Respuesta invalida de la API local")
                        self.api_base_url_var.set(fallback_url)
                        return payload_retry
                    except (HTTPError, URLError, OSError, json.JSONDecodeError, RuntimeError) as retry_exc:
                        logging.getLogger(__name__).warning(
                            "No se pudo usar el fallback local de API (%s)",
                            type(retry_exc).__name__,
                        )
                raise ConnectionError(f"No se pudo conectar a la API: {exc.reason}") from exc
            raise RuntimeError(f"No se pudo conectar a la API: {exc.reason}") from exc
        except socket.timeout:
            raise RuntimeError("TIMEOUT_ERROR")

        try:
            payload_json = json.loads(body) if body else {}
        except json.JSONDecodeError as exc:
            raise RuntimeError("Respuesta invalida de la API") from exc
        if not isinstance(payload_json, dict):
            raise RuntimeError("La API devolvió una respuesta JSON no válida")
        return payload_json

    def _build_schedule_payload(
        self,
        topics: list[str],
        lan_ports: list[int],
        send_all: bool,
        cloud_only: bool = False,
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
        send_lan = False if cloud_only else self.enable_lan_var.get()
        send_fcm = True if cloud_only else self.enable_fcm_var.get()
        if not cloud_only and not send_lan and not send_fcm:
            raise ValueError("Debes habilitar LAN, FCM o ambos antes de programar.")

        title = self._resolve_title_for_payload().strip()
        message = self._get_message_text().strip()
        if not title:
            raise ValueError("El título de la alerta es obligatorio.")
        if not message:
            raise ValueError("El mensaje de la alerta es obligatorio.")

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

    def _get_cloud_api_key(self) -> str:
        api_key = (getattr(self.config, "hosting_api_key", None) or "").strip()
        if not api_key:
            raise RuntimeError("HOSTING_API_KEY no está configurada.")
        return api_key

    def _get_cloud_hosting_url(self, path: str) -> str:
        hosting_base = (getattr(self.config, "hosting_base_url", None) or "https://agrotecnica717.edu.ar").rstrip("/")
        if "/api/" in hosting_base:
            base = hosting_base
        else:
            base = f"{hosting_base}/api/angel_guardian_v2"
        return f"{base}/{path.lstrip('/')}"

    def _create_cloud_schedule(self, payload: dict) -> dict:
        cloud_url = self._get_cloud_hosting_url("schedules/cloud")
        api_key = self._get_cloud_api_key()
        request = Request(
            cloud_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-API-KEY": api_key},
            method="POST",
        )
        try:
            with urlopen(request, timeout=10) as response:
                result = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(
                "No se pudo confirmar el alta en Nube PHP. Puede que la solicitud "
                "haya sido aceptada aunque se haya perdido la respuesta. Revisa la "
                "cola del hosting antes de volver a programarla."
            ) from exc

        if not isinstance(result, dict):
            raise RuntimeError(
                "Nube PHP devolvió una respuesta inválida. Revisa la cola del hosting "
                "antes de volver a programar."
            )
        if result.get("status") != "success" or not result.get("schedule_id"):
            detail = result.get("error", "respuesta sin confirmación ni ID de programación")
            raise RuntimeError(
                f"Nube PHP no confirmó la programación ({detail}). "
                "Revisa la cola del hosting antes de volver a intentarlo."
            )
        return result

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
            messagebox.showerror("Programación inválida", str(exc))
            return

        # Confirmación previa antes de agendar
        send_at_dt = self._parse_schedule_datetime()
        send_at_str = send_at_dt.strftime("%d/%m/%Y %H:%M hs")
        title_text = self.title_var.get().strip() or self.config.default_title
        msg_text = self._get_message_text().strip() or self.config.default_message
        preview_msg = (msg_text[:120] + "...") if len(msg_text) > 120 else msg_text

        confirm = messagebox.askyesno(
            "Confirmar Programación de Alerta",
            f"¿Está seguro de agendar la siguiente alerta futura?\n\n"
            f"Título: {title_text}\n"
            f"Mensaje: {preview_msg}\n"
            f"Fecha/Hora: {send_at_str}\n"
            f"Destinatario: [{label}]\n"
            "Despacho: Local (Python)\n\n"
            f"¿Desea guardar la programación ahora?"
        )
        if not confirm:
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
        self._refresh_operational_credits()

    def _schedule_alert_all(self) -> None:
        try:
            _current_config = self._build_current_config()
        except ValueError:
            return

        try:
            payload = self._build_schedule_payload([], [], send_all=True)
        except ValueError as exc:
            messagebox.showerror("Programación inválida", str(exc))
            return

        # Confirmación previa antes de agendar a todos
        send_at_dt = self._parse_schedule_datetime()
        send_at_str = send_at_dt.strftime("%d/%m/%Y %H:%M hs")
        title_text = self.title_var.get().strip() or self.config.default_title
        msg_text = self._get_message_text().strip() or self.config.default_message
        preview_msg = (msg_text[:120] + "...") if len(msg_text) > 120 else msg_text

        confirm = messagebox.askyesno(
            "Confirmar Programación Global",
            f"¿Está seguro de agendar la siguiente alerta futura a TODOS los roles?\n\n"
            f"Título: {title_text}\n"
            f"Mensaje: {preview_msg}\n"
            f"Fecha/Hora: {send_at_str}\n"
            f"Destinatarios: [Todos los Roles]\n"
            "Despacho: Local (Python)\n\n"
            f"¿Desea guardar la programación ahora?"
        )
        if not confirm:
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
        self._refresh_operational_credits()

    def _send_global_all_clear(self) -> None:
        confirm = messagebox.askyesno(
            "Finalizar Crisis Global",
            "¿Está seguro de enviar FIN DE CRISIS a los mismos destinatarios y canales "
            "de la emergencia o simulacro activo?\n\n"
            "Solo se emitirá si el servidor confirma una crisis activa. El resultado "
            "por canal se mostrará al finalizar.",
            parent=self.root,
        )
        if not confirm:
            return

        try:
            response = self._api_request("POST", "/api/v1/trigger_global_all_clear", {})
        except RuntimeError as exc:
            messagebox.showerror("API", str(exc))
            return

        data = response.get("data") if isinstance(response.get("data"), dict) else {}
        lan_result = data.get("lan") if isinstance(data.get("lan"), dict) else {}
        fcm_result = data.get("fcm") if isinstance(data.get("fcm"), dict) else {}
        outcome = _normalize_dispatch_outcome(
            response,
            send_lan=lan_result.get("status") != "skipped",
            send_fcm=fcm_result.get("status") != "skipped",
        )
        details = "\n".join(
            f"{channel}: {channel_result['status'].upper()}"
            + (
                f" — {channel_result['detail']}"
                if channel_result.get("detail")
                else ""
            )
            for channel, channel_result in outcome["channels"].items()
        )
        message = (
            f"{details or response.get('message', 'Sin resultado por canal')}\n\n"
            "El estado del canal no confirma recepción o lectura en cada dispositivo."
        )
        if outcome["status"] == "success":
            messagebox.showinfo("Cierre procesado", message, parent=self.root)
        elif outcome["status"] == "partial":
            messagebox.showwarning(
                "Cierre parcial — revisar canales", message, parent=self.root
            )
        else:
            messagebox.showerror(
                "Cierre no confirmado",
                f"{response.get('message', 'No se pudo finalizar la crisis')}\n\n{message}",
                parent=self.root,
            )

    def _format_schedule_targets(self, schedule: dict) -> str:
        if schedule.get("_source") == "cloud":
            targets = schedule.get("targets") or []
            if isinstance(targets, str):
                targets = json.loads(targets)
            if not isinstance(targets, list):
                raise ValueError("Los destinos de la programación PHP tienen un formato inválido.")
            labels = {
                "estudiante": "Estudiantes",
                "estudiantes": "Estudiantes",
                "personal": "Personal",
                "familia": "Familia",
                "familiar": "Familia",
            }
            names = [labels.get(str(target).lower(), str(target)) for target in targets]
            return f"FCM: {', '.join(names) if names else 'sin destinos'}"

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
        val = self.schedule_filter_var.get().strip().lower()
        mapping = {
            "pendiente": "scheduled",
            "enviando": "sending",
            "enviado": "sent",
            "parcial": "partial",
            "fallido": "failed",
            "cancelado": "cancelled",
            "vencido": "expired",
        }
        status_key = mapping.get(val, val)
        if status_key and status_key not in ("todos los estados", "todos"):
            return f"?status={status_key}&limit={SCHEDULE_MAX_ITEMS}"
        return f"?limit={SCHEDULE_MAX_ITEMS}"

    def _render_schedule_items(
        self, items: list[dict], cloud_error: str | None = None
    ) -> None:
        trees = getattr(self, "_schedule_trees", [])
        if not trees:
            return

        selections = []
        for tree in trees:
            selected_keys = set()
            for item_id in tree.selection():
                values = tree.item(item_id, "values")
                if len(values) >= 2:
                    selected_keys.add((str(values[0]), str(values[1])))
            selections.append((tree, selected_keys))
            children = tree.get_children()
            if children:
                tree.delete(*children)

        def timestamp_key(item: dict) -> datetime:
            raw_value = item.get("send_at") or item.get("scheduled_for") or ""
            try:
                parsed = datetime.fromisoformat(str(raw_value).replace("Z", "+00:00"))
            except ValueError:
                return datetime.max.replace(tzinfo=timezone.utc)
            if parsed.tzinfo is None:
                source_timezone = (
                    ARGENTINA_TIMEZONE if item.get("_source") == "cloud" else timezone.utc
                )
                parsed = parsed.replace(tzinfo=source_timezone)
            return parsed.astimezone(timezone.utc)

        unique_items = []
        seen_schedule_keys = set()
        for item in items:
            schedule_id = item.get("schedule_id") or item.get("id")
            source = item.get("_source", "python")
            if schedule_id is not None:
                key = (source, str(schedule_id))
                if key in seen_schedule_keys:
                    continue
                seen_schedule_keys.add(key)
            unique_items.append(item)

        items_sorted = sorted(unique_items, key=timestamp_key)
        now = datetime.now().astimezone()
        upcoming_cutoff = now + timedelta(hours=24)
        status_counts = {
            "scheduled": 0,
            "sending": 0,
            "sent": 0,
            "partial": 0,
            "processed": 0,
            "failed": 0,
            "cancelled": 0,
            "expired": 0,
        }
        upcoming_count = 0

        status_map = {
            "scheduled": "Pendiente",
            "sending": "Enviando",
            "sent": "Enviado",
            "partial": "Parcial · revisar canales",
            "processed": "Enviado",
            "failed": "Fallido",
            "cancelled": "Cancelado",
            "expired": "Vencido",
        }

        future_items = []

        for schedule in items_sorted:
            schedule_id = schedule.get("schedule_id") or schedule.get("id")
            raw_status = schedule.get("status", "").lower()
            status_counts[raw_status] = status_counts.get(raw_status, 0) + 1
            send_at_raw = schedule.get("send_at") or schedule.get("scheduled_for") or ""
            scheduled_at = None
            try:
                scheduled_at = datetime.fromisoformat(
                    str(send_at_raw).replace("Z", "+00:00")
                )
                if scheduled_at.tzinfo is None:
                    source_timezone = (
                        ARGENTINA_TIMEZONE if schedule.get("_source") == "cloud" else timezone.utc
                    )
                    scheduled_at = scheduled_at.replace(tzinfo=source_timezone)
                scheduled_at = scheduled_at.astimezone()
            except (TypeError, ValueError):
                pass
            is_upcoming = (
                raw_status == "scheduled"
                and scheduled_at is not None
                and now <= scheduled_at <= upcoming_cutoff
            )
            if is_upcoming:
                upcoming_count += 1
            status_display = (
                "Próxima" if is_upcoming else status_map.get(raw_status, raw_status)
            )

            send_at = self._format_timestamp_local(send_at_raw)
            title = schedule.get("title", "")
            targets = self._format_schedule_targets(schedule)
            source = schedule.get("_source", "python")
            source_display = "Nube PHP" if source == "cloud" else "Python"

            cloud_enabled = bool(schedule.get("cloud_schedule") or schedule.get("delegated_to_cloud"))
            cloud_mode_display = "FCM · Nube" if source == "cloud" else (
                "Sí (Nube)" if cloud_enabled else "Solo Local"
            )

            tag = ""
            if raw_status == "expired":
                tag = "expired"
            elif raw_status == "failed":
                tag = "error"
            elif raw_status in {"sent", "processed"}:
                tag = "sent"
            elif raw_status == "partial":
                tag = "partial"
            elif raw_status == "scheduled":
                tag = "upcoming" if is_upcoming else "scheduled"
            elif raw_status == "sending":
                tag = "sending"
            elif raw_status == "cancelled":
                tag = "cancelled"

            row_vals = (
                source_display,
                schedule_id,
                status_display,
                send_at,
                cloud_mode_display,
                targets,
                title,
            )
            for tree in trees:
                if tag:
                    tree.insert("", "end", values=row_vals, tags=(tag,))
                else:
                    tree.insert("", "end", values=row_vals)
            if raw_status == "scheduled":
                future_items.append(schedule)

        for tree in trees:
            self._reapply_sort_state(tree)

        for tree, selected_keys in selections:
            for item_id in tree.get_children():
                values = tree.item(item_id, "values")
                if len(values) >= 2 and (str(values[0]), str(values[1])) in selected_keys:
                    tree.selection_add(item_id)

        summary = (
            "En el filtro actual: "
            f"Pendientes {status_counts['scheduled']} · Próximas en 24 h {upcoming_count} · "
            f"En despacho {status_counts['sending']} · "
            f"Enviadas {status_counts['sent'] + status_counts['processed']} · "
            f"Parciales {status_counts['partial']} · "
            f"Fallidas {status_counts['failed']} · Canceladas {status_counts['cancelled']} · "
            f"Vencidas {status_counts['expired']}"
        )
        if cloud_error:
            summary += f" · Nube PHP no disponible: {cloud_error}"
        elif self.schedule_filter_var.get().strip().lower() not in {
            "", "todos", "todos los estados", "pendiente"
        }:
            summary += " · Nube PHP solo expone programaciones pendientes."
        for summary_var in getattr(self, "_schedule_summary_vars", []):
            summary_var.set(summary)

        # Ordenar envíos futuros por fecha cronológica más cercana
        future_items.sort(key=timestamp_key)

        # Actualizar Panel Lateral (Radar de Programaciones Futuras)
        for future_text in getattr(self, "_schedule_future_texts", []):
            future_text.configure(state="normal")
            future_text.delete("1.0", "end")
            if not future_items:
                future_text.insert("1.0", "No hay envíos futuros pendientes de ejecución.")
            else:
                out = []
                for idx, item in enumerate(future_items, 1):
                    s_id = item.get("schedule_id") or item.get("id")
                    t_title = item.get("title", "Sin título")
                    s_at_local = self._format_timestamp_local(
                        item.get("send_at") or item.get("scheduled_for", "")
                    )
                    t_targets = self._format_schedule_targets(item)
                    source = "Nube PHP" if item.get("_source") == "cloud" else "Python"

                    out.append(
                        f"========================================\n"
                        f" PRÓXIMA ALERTA #{idx} ({source} · ID: {s_id})\n"
                        f"----------------------------------------\n"
                        f"• Fecha/Hora: {s_at_local}\n"
                        f"• Título: {t_title}\n"
                        f"• Canales/Destinos: {t_targets}\n"
                    )
                future_text.insert("1.0", "\n".join(out))

            future_text.configure(state="disabled")

    def _refresh_schedules(self, silent: bool = False) -> None:
        if self._closing:
            return
        if self._schedules_request_in_flight:
            self._schedules_refresh_pending = True
            return
        self._schedules_refresh_pending = False
        query = self._build_schedule_query()
        selected_status = self.schedule_filter_var.get().strip().lower()
        base_url = self._get_api_base_url()
        self._schedules_request_in_flight = True

        def refresh_again_if_pending() -> None:
            if self._schedules_refresh_pending and self._current_view == "schedule":
                self._schedules_refresh_pending = False
                self._refresh_schedules(silent=True)

        def worker() -> tuple[list[dict], list[dict], str | None]:
            response = self._api_request(
                "GET",
                f"/api/schedules{query}",
                base_url=base_url,
                update_base_url=False,
            )
            if response.get("status") != "success":
                raise RuntimeError(response.get("message", "No se pudo obtener la lista"))
            local_items = response.get("data", {}).get("items", [])
            if not isinstance(local_items, list):
                raise RuntimeError("La API Python devolvió una lista de programaciones inválida.")
            if any(not isinstance(item, dict) for item in local_items):
                raise RuntimeError("La API Python devolvió una programación con formato inválido.")
            local_items = [{**item, "_source": "python"} for item in local_items]

            cloud_items: list[dict] = []
            cloud_error = None
            try:
                cloud_items = self._fetch_cloud_schedule_items()
                if selected_status in {"", "todos", "todos los estados", "pendiente"}:
                    local_items.extend(cloud_items)
            except (HTTPError, URLError, OSError, RuntimeError, ValueError, TypeError) as exc:
                cloud_error = "No se pudo consultar la cola remota; las filas Python siguen disponibles."
                logging.getLogger(__name__).warning(
                    "Consulta de la cola PHP falló (%s)", type(exc).__name__
                )
            return local_items, cloud_items, cloud_error

        def on_success(result: tuple[list[dict], list[dict], str | None]) -> None:
            self._schedules_request_in_flight = False
            if self._closing:
                return
            if query != self._build_schedule_query():
                if self._current_view == "schedule":
                    self._refresh_schedules(silent=True)
                return
            if self._current_view == "schedule":
                items, _cloud_items, cloud_error = result
                self._render_schedule_items(items, cloud_error)
            refresh_again_if_pending()

        def on_error(exc: Exception) -> None:
            self._schedules_request_in_flight = False
            logging.getLogger(__name__).warning(
                "Consulta de programaciones falló (%s)", type(exc).__name__
            )
            for summary_var in getattr(self, "_schedule_summary_vars", []):
                summary_var.set(
                    "No se pudo consultar la cola Python; revisa la conexión con la API local."
                )
            if not silent and not self._closing:
                messagebox.showerror("API", str(exc))
            refresh_again_if_pending()

        self._submit_ui_task(
            "Consulta de programaciones",
            worker,
            on_success=on_success,
            on_error=on_error,
        )

    def _fetch_cloud_schedule_items(self) -> list[dict]:
        cloud_url = self._get_cloud_hosting_url("schedules/cloud/list")
        api_key = self._get_cloud_api_key()
        request = Request(
            cloud_url,
            headers={"X-API-KEY": api_key},
            method="GET",
        )
        with urlopen(request, timeout=10) as response:
            text = response.read().decode("utf-8").lstrip("\ufeff \t\r\n").strip()
            if not text or not (text.startswith("{") or text.startswith("[")):
                return []
            result = json.loads(text)

        if not isinstance(result, dict) or result.get("status") != "success":
            detail = result.get("error", "respuesta inválida") if isinstance(result, dict) else "respuesta inválida"
            raise RuntimeError(f"Nube PHP no confirmó la consulta: {detail}")
        schedules = result.get("data")
        if not isinstance(schedules, list):
            raise RuntimeError("Nube PHP devolvió una lista de programaciones inválida.")

        normalized = []
        for schedule in schedules:
            if not isinstance(schedule, dict) or schedule.get("id") is None:
                raise RuntimeError("Nube PHP devolvió una programación sin identificador.")
            targets = schedule.get("targets") or []
            if isinstance(targets, str):
                targets = json.loads(targets)
            if not isinstance(targets, list):
                raise RuntimeError("Nube PHP devolvió destinos con un formato inválido.")
            send_at = schedule.get("send_at")
            if not isinstance(send_at, str) or not send_at.strip():
                raise RuntimeError("Nube PHP devolvió una programación sin fecha de envío.")
            try:
                parsed_send_at = datetime.fromisoformat(
                    send_at.strip().replace("Z", "+00:00")
                )
            except ValueError as exc:
                raise RuntimeError("Nube PHP devolvió una fecha de envío inválida.") from exc
            if parsed_send_at.tzinfo is None:
                parsed_send_at = parsed_send_at.replace(tzinfo=ARGENTINA_TIMEZONE)
            normalized.append(
                {
                    **schedule,
                    "schedule_id": schedule["id"],
                    "status": "scheduled",
                    "targets": targets,
                    "send_at": parsed_send_at.isoformat(),
                    "_source": "cloud",
                }
            )
        return normalized

    def _start_schedule_auto_refresh(self) -> None:
        self._stop_schedule_auto_refresh()

        def tick() -> None:
            if self._current_view == "schedule":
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

    def _dispatch_selected_schedule_now(self) -> None:
        trees = getattr(self, "_schedule_trees", [])
        tree = trees[-1] if trees else self._schedule_tree
        if tree is None:
            return
        selected = tree.selection()
        if not selected:
            messagebox.showinfo("Despachar envío", "Seleccione una alerta programada de la lista para despachar inmediatamente.")
            return
        values = tree.item(selected[0], "values")
        if len(values) < 2:
            return
        source, schedule_id = values[0], values[1]
        proceed = messagebox.askyesno(
            "Despacho Inmediato",
            f"¿Despachar inmediatamente la programación #{schedule_id} ({source})?",
        )
        if not proceed:
            return
        try:
            self.api.post(f"/api/v1/schedules/{schedule_id}/dispatch", {})
            self._refresh_schedules()
            messagebox.showinfo("Despachado", f"Alerta programada #{schedule_id} despachada inmediatamente.")
        except Exception as e:
            logger.warning("Error despachando alerta programada: %s", e)

    def _cancel_selected_schedule(self) -> None:
        trees = getattr(self, "_schedule_trees", [])
        tree = trees[-1] if trees else self._schedule_tree
        if tree is None:
            return
        selected = tree.selection()
        if not selected:
            messagebox.showinfo("Cancelar envio", "Selecciona un envio para cancelar.")
            return
        values = tree.item(selected[0], "values")
        if len(values) < 2:
            return
        source, schedule_id = values[0], values[1]
        proceed = messagebox.askyesno(
            "Cancelar envio",
            f"Cancelar programación de {source} ID {schedule_id}?",
        )
        if not proceed:
            return
        if source == "Nube PHP":
            try:
                cloud_url = self._get_cloud_hosting_url("schedules/cloud/cancel")
                api_key = self._get_cloud_api_key()
                request = Request(
                    cloud_url,
                    data=json.dumps({"id": schedule_id}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "X-API-KEY": api_key},
                    method="POST",
                )
                with urlopen(request, timeout=10) as response:
                    result = json.loads(response.read().decode("utf-8"))
            except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
                messagebox.showerror("Nube PHP", f"No se pudo confirmar la cancelación: {exc}")
                return
            if not isinstance(result, dict) or result.get("status") != "success":
                messagebox.showerror(
                    "Nube PHP",
                    result.get("error", "Nube PHP no confirmó la cancelación.")
                    if isinstance(result, dict)
                    else "Nube PHP devolvió una respuesta inválida.",
                )
                return
        else:
            try:
                response = self._api_request("DELETE", f"/api/schedules/{schedule_id}")
            except RuntimeError as exc:
                messagebox.showerror("API", str(exc))
                return
            if response.get("status") != "success":
                messagebox.showerror("API", response.get("message", "No se pudo cancelar"))
                return
        logging.getLogger(__name__).info(
            "Programación %s de %s cancelada.", schedule_id, source
        )
        self._refresh_schedules(silent=True)
        self._refresh_operational_credits()

    def _cancel_all_schedules(self) -> None:
        proceed = messagebox.askyesno(
            "Cancelar envios",
            "Cancelar todos los envios pendientes de Python y Nube PHP?",
        )
        if not proceed:
            return

        local_error = None
        count = 0
        try:
            response = self._api_request("POST", "/api/schedules/cancel?status=scheduled")
            if response.get("status") == "success":
                count = response.get("data", {}).get("count", 0)
            else:
                local_error = response.get("message", "La API local no confirmó la cancelación.")
        except RuntimeError as exc:
            local_error = str(exc)

        cloud_error = None
        try:
            cloud_url = self._get_cloud_hosting_url("schedules/cloud/cancel")
            api_key = self._get_cloud_api_key()
            req = Request(
                cloud_url,
                data=json.dumps({}).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-API-KEY": api_key},
                method="POST",
            )
            with urlopen(req, timeout=10) as resp:
                cloud_result = json.loads(resp.read().decode("utf-8"))
            if cloud_result.get("status") != "success":
                cloud_error = cloud_result.get("error", "Nube PHP no confirmó la cancelación.")
        except Exception as exc:
            cloud_error = (
                "No se pudo confirmar la cancelación en Nube PHP. "
                "Comprueba la cola remota antes de volver a programar."
            )
            logging.warning("No se pudo confirmar cancelación en Nube PHP: %s", exc)

        logging.getLogger(__name__).info("Envios cancelados: %s", count)
        self._refresh_schedules(silent=True)
        self._refresh_operational_credits()
        if local_error or cloud_error:
            local_summary = local_error or f"{count} pendientes cancelados"
            cloud_summary = cloud_error or "cancelación confirmada"
            messagebox.showwarning(
                "Cancelación parcial o no confirmada",
                f"Python: {local_summary}\n\nNube PHP: {cloud_summary}",
                parent=self.root,
            )
        else:
            messagebox.showinfo(
                "Programaciones canceladas",
                f"Python: {count} pendientes cancelados.\nNube PHP: cancelación confirmada.",
                parent=self.root,
            )

    def _purge_old_schedules_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.configure(background=self.colors["bg"])
        dialog.title("Purga de Programaciones Finalizadas")
        dialog.geometry("540x320")
        dialog.transient(self.root)
        dialog.grab_set()

        header = ttk.Frame(dialog, padding=16)
        header.pack(fill="x")
        ttk.Label(header, text="🧹 Limpieza de Programaciones Finalizadas", style="Section.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Elimina de la base de datos registros de alertas programadas que ya fueron enviadas, vencidas o canceladas hace más de X días.",
            style="Muted.TLabel",
            wraplength=500,
            justify="left"
        ).pack(anchor="w", pady=(2, 0))

        content = ttk.Frame(dialog, padding=16)
        content.pack(fill="both", expand=True)

        ttk.Label(content, text="Conservar registros recientes de los últimos:", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        days_var = tk.StringVar(value="30 Días")
        days_combo = ttk.Combobox(content, textvariable=days_var, values=["15 Días", "30 Días", "60 Días", "90 Días"], state="readonly", width=20)
        days_combo.pack(anchor="w", pady=(0, 12))

        def _execute_purge():
            confirm = messagebox.askyesno("Confirmar Purga", "¿Eliminar registros antiguos de programaciones finalizadas?", parent=dialog)
            if not confirm:
                return

            days = 30
            val = days_var.get()
            if "15" in val: days = 15
            elif "60" in val: days = 60
            elif "90" in val: days = 90

            try:
                from sqlalchemy import create_engine
                from sqlalchemy.orm import Session
                from app import models
                from datetime import datetime, timedelta, timezone

                db_engine = create_engine(self.config.database_url, pool_pre_ping=True, pool_recycle=3600)
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                deleted = 0
                with Session(db_engine) as db_session:
                    query = db_session.query(models.ScheduledNotification).filter(
                        models.ScheduledNotification.status.in_(["sent", "processed", "cancelled", "expired", "failed"])
                    )
                    to_del = [s.id for s in query.all() if s.created_at and (s.created_at if s.created_at.tzinfo else s.created_at.replace(tzinfo=timezone.utc)) < cutoff]
                    if to_del:
                        deleted = db_session.query(models.ScheduledNotification).filter(models.ScheduledNotification.id.in_(to_del)).delete(synchronize_session=False)
                        db_session.commit()
                messagebox.showinfo("Purga Completada", f"Se eliminaron {deleted} registros antiguos de programaciones.", parent=dialog)
                dialog.destroy()
                self._refresh_schedules()
            except Exception as e:
                messagebox.showerror("Error", f"No se pudo completar la purga: {e}", parent=dialog)

        ttk.Button(content, text="🧹 LIMPIAR REGISTROS ANTIGUOS", style="Accent.TButton", command=_execute_purge).pack(fill="x", ipady=6)

    def _build_current_config(self) -> AppConfig:
        enable_lan = self.config.enable_lan
        enable_fcm = self.config.enable_fcm
        message = self.message_text.get("1.0", "end").strip() or self.config.default_message
        if self.use_default_title_var.get():
            default_title = self.config.default_title
        else:
            default_title = self.title_var.get().strip() or self.config.default_title
        raw_cred_path = self.credentials_var.get().strip() or self.config.firebase_credentials_path
        if raw_cred_path:
            try:
                config_dir = Path(self.config_path).resolve().parent
                cred_path_obj = Path(raw_cred_path).resolve()
                if cred_path_obj.is_relative_to(config_dir):
                    raw_cred_path = cred_path_obj.relative_to(config_dir).as_posix()
                else:
                    raw_cred_path = cred_path_obj.as_posix()
            except Exception:
                pass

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
                "firebase_credentials_path": raw_cred_path,
                "api_base_url": self.api_base_url_var.get().strip() or self.config.api_base_url,
                "default_event_id": self.event_id_var.get().strip() or self.config.default_event_id,
                "default_title": default_title,
                "default_message": message,
                "enable_lan": enable_lan,
                "enable_fcm": enable_fcm,
                "low_resource_mode": self.low_resource_var.get(),
                "ram_profile": getattr(self.config, "ram_profile", "auto"),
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

    def _get_active_draft_key(self, target_role: str | None = None) -> tuple[str, str]:
        cat = self._get_current_category_key()
        active_r = target_role if target_role is not None else getattr(self, "_active_gui_draft_role", "todos")
        return (cat, active_r.strip().lower())

    def _switch_gui_draft_context(self, target_role: str) -> None:
        """
        Alterna entre los borradores fijos por audiencia en el Servidor Python.
        """
        curr_role = getattr(self, "_active_gui_draft_role", "todos")
        self._save_current_gui_draft(curr_role)

        self._active_gui_draft_role = target_role
        self._load_gui_draft(target_role)
        self._update_gui_draft_buttons()

    def _clear_title_input(self) -> None:
        if hasattr(self, "title_var"):
            self.title_var.set("")
            self._save_current_gui_draft()
            self._update_gui_draft_buttons()

    def _clear_message_input(self) -> None:
        if hasattr(self, "message_text"):
            self.message_text.delete("1.0", "end")
            self._save_current_gui_draft()
            self._update_gui_draft_buttons()

    def _update_gui_draft_buttons(self) -> None:
        if not hasattr(self, "_gui_draft_buttons"):
            return
        active_role = getattr(self, "_active_gui_draft_role", "todos")
        cat = self._get_current_category_key()

        labels = {
            "todos": "👥 Todos",
            "estudiante": "👤 Estudiantes",
            "personal": "🏢 Personal",
            "familiar": "👥 Familias",
        }

        for r_key, btn in self._gui_draft_buttons.items():
            key = (cat, r_key)
            draft = getattr(self, "_gui_topic_drafts", {}).get(key, {})
            title_text = (draft.get("title") or "").strip()
            body_text = (draft.get("body") or "").strip()

            if r_key == active_role:
                curr_body = (self.message_text.get("1.0", "end-1c") if hasattr(self, "message_text") else "").strip()
                curr_title = (self.title_var.get() if hasattr(self, "title_var") else "").strip()
                has_text = bool(curr_title or curr_body or title_text or body_text)
            else:
                has_text = bool(title_text or body_text)

            base_lbl = labels.get(r_key, r_key)
            disp = f"{base_lbl} •" if has_text else base_lbl

            btn.configure(text=disp)
            if r_key == active_role:
                btn.configure(style="Accent.TButton")
            else:
                btn.configure(style="Ghost.TButton")

        if hasattr(self, "_draft_status_lbl") and self._draft_status_lbl:
            role_names = {
                "todos": "👥 Todos (Toda la comunidad)",
                "estudiante": "👤 Estudiantes",
                "personal": "🏢 Personal / Docentes",
                "familiar": "👥 Familias / Tutores",
            }
            active_desc = role_names.get(active_role, active_role)
            self._draft_status_lbl.configure(text=f"Borrador activo: {active_desc}")

    def _save_current_gui_draft(self, target_role: str | None = None) -> None:
        if not hasattr(self, "_gui_topic_drafts"):
            self._gui_topic_drafts = {}
        role = target_role if target_role is not None else getattr(self, "_active_gui_draft_role", "todos")
        key = self._get_active_draft_key(role)
        title = getattr(self, "title_var", None) and self.title_var.get() or ""
        body = self.message_text.get("1.0", "end-1c") if hasattr(self, "message_text") else ""
        self._gui_topic_drafts[key] = {"title": title, "body": body}

    def _load_gui_draft(self, target_role: str | None = None) -> None:
        if not hasattr(self, "_gui_topic_drafts"):
            self._gui_topic_drafts = {}
        role = target_role if target_role is not None else getattr(self, "_active_gui_draft_role", "todos")
        key = self._get_active_draft_key(role)
        draft = self._gui_topic_drafts.get(key)
        if draft:
            if hasattr(self, "title_var"):
                self.title_var.set(draft.get("title", ""))
            if hasattr(self, "message_text"):
                self.message_text.delete("1.0", "end")
                self.message_text.insert("1.0", draft.get("body", ""))

    def _clear_gui_draft(self) -> None:
        active_role = getattr(self, "_active_gui_draft_role", "todos")
        role_labels = {
            "todos": "Todos",
            "estudiante": "Estudiantes",
            "personal": "Personal",
            "familiar": "Familias",
        }
        role_name = role_labels.get(active_role, active_role)

        confirm = messagebox.askyesno(
            "Vaciar Borrador de Tópico",
            f"¿Desea vaciar el borrador guardado únicamente para la audiencia '{role_name}'?\n\nEsto borrará el título y mensaje guardados solo para este tópico.",
            parent=self.root
        )
        if not confirm:
            return

        key = self._get_active_draft_key(active_role)
        if hasattr(self, "_gui_topic_drafts") and key in self._gui_topic_drafts:
            del self._gui_topic_drafts[key]

        if hasattr(self, "title_var"):
            self.title_var.set("")
        if hasattr(self, "message_text"):
            self.message_text.delete("1.0", "end")

        self._update_gui_draft_buttons()
        messagebox.showinfo("Borrador Vaciado", f"🗑️ Se vació el borrador del tópico '{role_name}'.", parent=self.root)
        messagebox.showinfo("Borrador Limpiado", "🗑️ El borrador de este tópico/categoría fue limpiado.", parent=self.root)

    def _save_current_draft_as_quick_message(self) -> None:
        """
        Convierte el título y mensaje de la caja activa en una plantilla rápida permanente.
        """
        cat = self._get_current_category_key()
        title = self.title_var.get().strip()
        body = self.message_text.get("1.0", "end-1c").strip()

        if not title or not body:
            messagebox.showwarning("Texto Requerido", "Para guardar como plantilla, debe ingresar un Título y un Mensaje en las cajas de texto.", parent=self.root)
            return

        msgs = self.config.quick_messages.get(cat, [])
        if len(msgs) >= 24:
            messagebox.showwarning("Límite Alcanzado", f"Se ha alcanzado el límite máximo de 24 plantillas para la categoría {cat}.", parent=self.root)
            return

        new_msg = {"title": title, "body": body, "is_default": False}
        msgs.append(new_msg)
        self.config.quick_messages[cat] = msgs

        try:
            save_config(self.config, Path(self.config_path))
            self._update_quick_messages_spinner()
            messagebox.showinfo("Plantilla Guardada", f"✅ La plantilla [{title}] se guardó correctamente en la biblioteca de {cat}.", parent=self.root)
        except Exception as e:
            messagebox.showerror("Error de Guardado", f"No se pudo guardar la plantilla: {e}", parent=self.root)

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

    def _send_alert_via_api(
        self, payload: dict, *, base_url: str | None = None
    ) -> dict:
        return self._api_request(
            "POST",
            "/api/send",
            payload,
            base_url=base_url,
            update_base_url=False,
        )

    def _show_dispatch_outcome(
        self, result: dict[str, Any], *, title: str, event_id: str
    ) -> None:
        channel_lines = []
        for channel, outcome in result.get("channels", {}).items():
            status = outcome.get("status", "error").upper()
            detail = outcome.get("detail")
            channel_lines.append(
                f"{channel}: {status}" + (f" — {detail}" if detail else "")
            )
        channels_text = "\n".join(channel_lines) or "No hubo confirmación por canal."
        route_text = (
            "Despacho local; puede no figurar en el registro central."
            if result.get("route") == "local"
            else "El servidor aceptó el despacho; esto no confirma recepción o lectura en cada dispositivo."
        )
        message = (
            f"Título: {title}\n"
            f"ID: {result.get('message_id') or event_id}\n"
            f"{channels_text}\n\n{route_text}"
        )
        status = result.get("status")
        if status == "success":
            messagebox.showinfo("Resultado del despacho", message, parent=self.root)
        elif status == "partial":
            messagebox.showwarning(
                "Despacho parcial — no reintentar automáticamente",
                message,
                parent=self.root,
            )
        else:
            messagebox.showerror("Despacho no confirmado", message, parent=self.root)

    def _dispatch_alert_with_api(
        self,
        *,
        label: str,
        alert: AlertPayload,
        config: AppConfig,
        topics: list[str],
        lan_ports: list[int],
        send_lan: bool,
        send_fcm: bool,
        metadata: dict[str, str],
        category: str,
    ) -> None:
        payload = self._build_send_payload(
            title=alert.title,
            message=alert.message,
            topics=topics,
            lan_ports=lan_ports,
            send_lan=send_lan,
            send_fcm=send_fcm,
            message_id=alert.event_id,
        )
        api_base_url = self._get_api_base_url()

        def display_result(result: dict[str, Any]) -> None:
            self._after_send()
            self._show_dispatch_outcome(
                result, title=alert.title, event_id=alert.event_id
            )

        def api_worker() -> dict[str, Any]:
            response = self._send_alert_via_api(payload, base_url=api_base_url)
            outcome = _normalize_dispatch_outcome(
                response, send_lan=send_lan, send_fcm=send_fcm
            )
            if outcome["status"] == "error":
                details = "; ".join(
                    f"{channel}: {value['detail'] or value['status']}"
                    for channel, value in outcome["channels"].items()
                )
                raise RuntimeError(
                    details or outcome["detail"] or "La API no confirmó el despacho."
                )
            outcome["route"] = "api"
            return outcome

        def local_worker() -> dict[str, Any]:
            local_result = dispatch_alert(
                alert,
                config,
                send_lan=send_lan,
                send_fcm=send_fcm,
                topics=topics,
                lan_ports=lan_ports,
                alert_metadata=metadata,
            )
            outcome = _normalize_dispatch_outcome(
                local_result, send_lan=send_lan, send_fcm=send_fcm
            )
            outcome["route"] = "local"
            if outcome["status"] == "error":
                details = "; ".join(
                    f"{channel}: {value['detail'] or value['status']}"
                    for channel, value in outcome["channels"].items()
                )
                raise RuntimeError(details or "El despacho local no fue confirmado.")
            return outcome

        def handle_api_error(exc: Exception) -> None:
            if isinstance(exc, ConnectionError) and category != "OPERATIONAL":
                if messagebox.askyesno(
                    "API inaccesible",
                    f"No se pudo establecer conexión con la API para {label}.\n\n"
                    "¿Desea intentar un despacho local? Puede quedar fuera del registro "
                    "central. Esta opción no está disponible ante un timeout o rechazo "
                    "de autenticación.",
                    parent=self.root,
                ):
                    if not self._closing:
                        self.root.after(
                            0,
                            lambda: self._run_action_in_background(
                                f"{label} (despacho local)",
                                local_worker,
                                on_done=display_result,
                            ),
                        )
                else:
                    messagebox.showwarning(
                        "No se realizó el fallback",
                        "No se inició un despacho local. Verifique la conexión antes de "
                        "decidir cómo continuar.",
                        parent=self.root,
                    )
                return

            if "TIMEOUT_ERROR" in str(exc):
                message = (
                    "La respuesta de la API agotó el tiempo de espera. El resultado es "
                    "incierto: verifique Actividad antes de cualquier nuevo intento. "
                    "No se hizo fallback ni reintento automático."
                )
            elif category == "OPERATIONAL" and isinstance(exc, ConnectionError):
                message = (
                    "Los avisos operativos requieren la API para validar el límite diario. "
                    "No se realizó despacho local."
                )
            else:
                message = f"No se confirmó el despacho: {exc}"
            messagebox.showerror("Despacho no confirmado", message, parent=self.root)

        self._run_action_in_background(
            f"Envío {label}",
            api_worker,
            on_done=display_result,
            on_error=handle_api_error,
        )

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
                [current_config.fcm_topic_students],
                [current_config.lan_port_estudiante],
            ),
            "personal": (
                "Personal",
                [current_config.fcm_topic_staff],
                [current_config.lan_port_personal],
            ),
            "familiar": (
                "Familiar",
                [current_config.fcm_topic_families],
                [current_config.lan_port_familiar],
            ),
            "todos": (
                "Toda la institución",
                [
                    current_config.fcm_topic_students,
                    current_config.fcm_topic_staff,
                    current_config.fcm_topic_families,
                ],
                [
                    current_config.lan_port_estudiante,
                    current_config.lan_port_personal,
                    current_config.lan_port_familiar,
                ],
            ),
        }
        role = role_map.get(role_key)
        if role is None:
            logging.getLogger(__name__).error("Rol de despacho desconocido: %s", role_key)
            messagebox.showerror(
                "Destinatario inválido",
                "No se pudo determinar el grupo destinatario. No se envió la alerta.",
                parent=self.root,
            )
            return
        label, topics, lan_ports = role
        if not send_lan and not send_fcm:
            messagebox.showwarning(
                "Canales desactivados",
                "Active LAN, FCM o ambos antes de emitir. No se envió la alerta.",
                parent=self.root,
            )
            return

        channels = "LAN + FCM" if send_lan and send_fcm else "LAN" if send_lan else "FCM"
        confirmed = self._show_dispatch_confirmation_dialog(
            title=alert.title,
            body=alert.message,
            target_label=label,
            channels=channels,
            category=self.alert_category_var.get(),
        )
        if not confirmed:
            return

        alert_metadata = self._build_alert_metadata()
        alert_category = (self.alert_category_var.get() or "").strip().upper()
        self._dispatch_alert_with_api(
            label=label,
            alert=alert,
            config=current_config,
            topics=topics,
            lan_ports=lan_ports,
            send_lan=send_lan,
            send_fcm=send_fcm,
            metadata=alert_metadata,
            category=alert_category,
        )

    def _show_dispatch_confirmation_dialog(
        self,
        title: str,
        body: str,
        target_label: str,
        channels: str,
        category: str | None = None,
    ) -> bool:
        """
        Diálogo modal de confirmación táctica previa a la emisión de una alerta.
        Muestra metadatos, título y mensaje en cajas estructuradas.
        El botón Cancelar recibe el foco inicial por defecto para evitar disparos por error.
        """
        result = [False]

        dialog = tk.Toplevel(self.root)
        dialog.title("🛡️ CONFIRMAR TRANSMISIÓN DE ALERTA")
        dialog.geometry("520x440")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()

        cat_upper = (category or "OPERATIONAL").strip().upper()
        cat_meta = {
            "EMERGENCY": ("🚨 ALERTA CRÍTICA DE EMERGENCIA", "#DC2626", "EmergencyActive.TButton"),
            "SIMULACRO": ("📋 SIMULACRO INSTITUCIONAL", "#7C3AED", "SimulacroActive.TButton"),
            "OPERATIONAL": ("▲ AVISO OPERATIVO INSTITUCIONAL", "#D97706", "OperationalActive.TButton"),
        }
        cat_title, cat_color, btn_style = cat_meta.get(cat_upper, cat_meta["OPERATIONAL"])

        main_frame = ttk.Frame(dialog, padding=16, style="Panel.TFrame")
        main_frame.pack(fill="both", expand=True)

        # 1. Encabezado por Categoría
        header_box = ttk.Frame(main_frame, padding=(10, 6), style="Card.TFrame")
        header_box.pack(fill="x", pady=(0, 10))
        ttk.Label(
            header_box,
            text=cat_title,
            font=("Segoe UI", 11, "bold"),
            foreground=cat_color,
        ).pack(anchor="w")

        # 2. Metadatos Inset (Audiencia + Canales)
        meta_box = ttk.Frame(main_frame, padding=(10, 8), style="Inset.TFrame")
        meta_box.pack(fill="x", pady=(0, 8))
        meta_box.columnconfigure(0, weight=1)
        meta_box.columnconfigure(1, weight=1)

        ttk.Label(meta_box, text=f"👥 Destinatarios: {target_label}", style="Section.TLabel", font=self.fonts["small_bold"]).grid(row=0, column=0, sticky="w")
        ttk.Label(meta_box, text=f"🌐 Canales: {channels}", style="Section.TLabel", font=self.fonts["small_bold"]).grid(row=0, column=1, sticky="w")

        # 3. Caja Inset de Título
        title_box = ttk.Frame(main_frame, padding=(10, 6), style="Inset.TFrame")
        title_box.pack(fill="x", pady=(0, 8))
        ttk.Label(title_box, text="📌 TÍTULO DE LA ALERTA", style="Muted.TLabel", font=self.fonts["small_bold"]).pack(anchor="w")
        ttk.Label(
            title_box,
            text=title or "(Sin título)",
            font=self.fonts["section"],
            foreground=self.colors["text"],
            wraplength=460,
            justify="left",
        ).pack(anchor="w", pady=(2, 0))

        # 4. Caja Inset de Mensaje
        body_box = ttk.Frame(main_frame, padding=(10, 6), style="Inset.TFrame")
        body_box.pack(fill="both", expand=True, pady=(0, 10))
        ttk.Label(body_box, text="💬 CUERPO DEL MENSAJE", style="Muted.TLabel", font=self.fonts["small_bold"]).pack(anchor="w")

        msg_scroll = scrolledtext.ScrolledText(
            body_box,
            height=4,
            wrap="word",
            font=self.fonts["body"],
            background=self.colors["input_bg"],
            foreground=self.colors["text"],
            relief="flat",
            borderwidth=0,
        )
        msg_scroll.insert("1.0", body or "(Sin contenido)")
        msg_scroll.configure(state="disabled")
        self._style_text_surface(msg_scroll)
        msg_scroll.pack(fill="both", expand=True, pady=(4, 0))

        # 5. Advertencia de Seguridad
        ttk.Label(
            main_frame,
            text="⚠️ Esta acción transmitirá la alerta de forma inmediata. El despacho no se puede revertir.",
            style="Muted.TLabel",
            font=self.fonts["small"],
            wraplength=480,
        ).pack(anchor="w", pady=(0, 10))

        # 6. Botones de Acción Simétricos con Cerrojo de Seguridad
        btn_box = ttk.Frame(main_frame, style="Panel.TFrame")
        btn_box.pack(fill="x", side="bottom")
        btn_box.columnconfigure(0, weight=1, uniform="dlg_btn")
        btn_box.columnconfigure(1, weight=1, uniform="dlg_btn")

        def _on_cancel(_event=None) -> None:
            result[0] = False
            dialog.destroy()

        def _on_confirm() -> None:
            result[0] = True
            dialog.destroy()

        btn_cancel = ttk.Button(
            btn_box,
            text="🛑 CANCELAR / DETENER",
            style="Ghost.TButton",
            command=_on_cancel,
        )
        btn_cancel.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        btn_confirm = ttk.Button(
            btn_box,
            text="⚡ TRANSMITIR AHORA",
            style=btn_style,
            command=_on_confirm,
        )
        btn_confirm.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # Cerrojo de Seguridad: El botón Cancelar tiene el foco inicial
        btn_cancel.focus_set()
        dialog.bind("<Escape>", _on_cancel)

        self.root.wait_window(dialog)
        return result[0]

    def _submit_current_alert(self) -> None:
        self._send_smart_alert()

    def _update_smart_send_button(self) -> None:
        p = self.target_personal_var.get()
        e = self.target_estudiantes_var.get()
        f = self.target_familiar_var.get()

        # Actualizar aspecto táctil y colores de las tarjetas completas de selección
        roles_states = {
            "personal": p,
            "estudiantes": e,
            "familiar": f,
        }
        if getattr(self, "_role_cards_widgets", None):
            for r_key, is_selected in roles_states.items():
                w = self._role_cards_widgets.get(r_key)
                if not w:
                    continue
                role_def = w["role"]
                cap_key = "Personal" if r_key == "personal" else ("Estudiante" if r_key == "estudiantes" else "Familiar")

                if is_selected:
                    w["card"].configure(style=role_def["card_style"])
                    w["header"].configure(style=role_def["header_style"])
                    w["status_box"].configure(style=role_def["card_style"])
                    w["lan_lbl"].configure(style=role_def["body_style"])
                    w["fcm_lbl"].configure(style=role_def["body_style"])
                    w["action_frame"].configure(style=role_def["card_style"])
                    w["button"].configure(text="- Quitarlo del envio", style=role_def["button_style"])
                else:
                    w["card"].configure(style=f"{cap_key}CardInactive.TFrame")
                    w["header"].configure(style=f"{cap_key}HeaderInactive.TLabel")
                    w["status_box"].configure(style=f"{cap_key}CardInactive.TFrame")
                    w["lan_lbl"].configure(style=f"{cap_key}BodyInactive.TLabel")
                    w["fcm_lbl"].configure(style=f"{cap_key}BodyInactive.TLabel")
                    w["action_frame"].configure(style=f"{cap_key}CardInactive.TFrame")
                    w["button"].configure(text="+ Agregarlo al envio", style="Ghost.TButton")

        active_cat = (self.alert_category_var.get() or "OPERATIONAL").strip().upper()
        if active_cat == "EMERGENCY":
            btn_style = "EmergencyActive.TButton"
            cat_label = "EMERGENCIA CRÍTICA"
        elif active_cat == "SIMULACRO":
            btn_style = "SimulacroActive.TButton"
            cat_label = "SIMULACRO TÁCTICO"
        else:
            btn_style = "OperationalActive.TButton"
            cat_label = "AVISO OPERATIVO"

        count = sum([p, e, f])
        label = (
            f"⚡ EMITIR {cat_label} · {count}/3 roles"
            if count > 0
            else "SELECCIONE AL MENOS 1 DESTINATARIO"
        )

        if hasattr(self, "smart_send_button"):
            self.smart_send_button.configure(text=label, style=btn_style if count > 0 else "Ghost.TButton")
            if count == 0:
                self.smart_send_button.configure(state="disabled")
            elif not getattr(self, "_action_in_progress", False):
                self.smart_send_button.configure(state="normal")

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
        if not send_lan and not send_fcm:
            messagebox.showwarning(
                "Canales desactivados",
                "Active LAN, FCM o ambos antes de emitir. No se envió la alerta.",
                parent=self.root,
            )
            return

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
        channels = "LAN + FCM" if send_lan and send_fcm else "LAN" if send_lan else "FCM"
        confirmed = messagebox.askyesno(
            "Confirmar despacho inmediato",
            f"¿Emitir esta alerta ahora?\n\n"
            f"Título: {alert.title}\n"
            f"Destinatarios: {label_str}\n"
            f"Canales: {channels}\n\n"
            f"{alert.message}\n\n"
            "El despacho puede no ser reversible.",
            parent=self.root,
        )
        if not confirmed:
            return

        alert_metadata = self._build_alert_metadata()
        alert_category = (self.alert_category_var.get() or "").strip().upper()
        self._dispatch_alert_with_api(
            label=label_str,
            alert=alert,
            config=current_config,
            topics=topics,
            lan_ports=ports,
            send_lan=send_lan,
            send_fcm=send_fcm,
            metadata=alert_metadata,
            category=alert_category,
        )

    def _schedule_smart_alert(self) -> None:
        if self._action_in_progress:
            return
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
        cloud_enabled = self.schedule_dispatch_mode_var.get() == "cloud"

        try:
            payload = self._build_schedule_payload(
                topics,
                ports,
                send_all=send_all,
                cloud_only=cloud_enabled,
            )
        except ValueError as exc:
            messagebox.showerror("Programación inválida", str(exc))
            return

        send_at = self._parse_schedule_datetime()
        now_dt = datetime.now().astimezone()
        if (send_at - now_dt).total_seconds() <= 0:
            messagebox.showerror(
                "Fecha y Hora Inválida",
                "No se puede programar una alerta para una fecha u hora que ya ha pasado o es de ejecución inmediata. Por favor seleccione una fecha y hora futura.",
                parent=self.root,
            )
            return
        channels = []
        if cloud_enabled:
            channels.append("FCM vía Nube PHP")
        elif self.enable_lan_var.get():
            channels.append("LAN")
        if not cloud_enabled and self.enable_fcm_var.get():
            channels.append("FCM")
        category = self._get_current_category_key()
        api_base_url = self._get_api_base_url() if not cloud_enabled else None
        title = payload["title"]
        body = payload["body"]
        preview = body if len(body) <= 180 else f"{body[:177]}..."
        dispatch_description = (
            "Nube PHP (solo FCM; depende del cron del hosting)"
            if cloud_enabled
            else "Local (Python)"
        )
        confirmed = messagebox.askyesno(
            "Revisar programación",
            "Se guardará la siguiente alerta:\n\n"
            f"Título: {title}\n"
            f"Categoría: {self._get_current_category_key()}\n"
            f"Mensaje: {preview}\n"
            f"Destinatarios: {label_str}\n"
            f"Despachador/canal: {dispatch_description} · {' + '.join(channels)}\n"
            f"Fecha y hora: {send_at.astimezone().strftime('%d/%m/%Y %H:%M')}\n"
            "Se usará un solo despachador; no se crea una segunda cola.\n\n"
            "¿Guardar y programar?",
            parent=self.root,
        )
        if not confirmed:
            return

        cloud_targets = []
        if e:
            cloud_targets.append("estudiante")
        if p:
            cloud_targets.append("personal")
        if f:
            cloud_targets.append("familia")
        cloud_payload = {
            "title": title,
            "message": body,
            "category": category,
            "targets": cloud_targets,
            "send_at": send_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
        def worker() -> dict:
            if cloud_enabled:
                cloud_result = self._create_cloud_schedule(cloud_payload)
                return {"dispatch_mode": "cloud", "cloud": cloud_result}

            response = self._api_request(
                "POST",
                "/api/schedules",
                payload,
                base_url=api_base_url,
                update_base_url=False,
            )
            if response.get("status") != "success":
                raise RuntimeError(
                    response.get("message", "La API local no guardó la programación.")
                )
            return {
                "local": response,
                "dispatch_mode": "local",
            }

        def on_success(result: dict) -> None:
            try:
                if result["dispatch_mode"] == "cloud":
                    cloud_id = result["cloud"]["schedule_id"]
                    messagebox.showinfo(
                        "Programación en Nube PHP",
                        f"La programación quedó confirmada en Nube PHP (ID {cloud_id}).\n\n"
                        "Despachará por FCM si el cron del hosting está activo. "
                        "No se creó una programación Python local. La cola remota aparecerá "
                        "en la tabla combinada mientras siga pendiente y puede cancelarse "
                        "seleccionando su fila.",
                        parent=self.root,
                    )
                    return

                self._refresh_operational_credits()
                schedule = result["local"].get("data", {}).get("schedule", {})
                schedule_id = schedule.get("schedule_id", "—")
                messagebox.showinfo(
                    "Alerta programada",
                    f"La programación local #{schedule_id} se guardó correctamente.\n\n"
                    f"{send_at.strftime('%d/%m/%Y %H:%M')} · {label_str}",
                    parent=self.root,
                )
            finally:
                self._set_action_busy(False)

        def on_error(exc: Exception) -> None:
            logging.getLogger(__name__).warning(
                "No se pudo guardar la programación (%s)", type(exc).__name__
            )
            messagebox.showerror(
                "No se pudo programar",
                str(exc),
                parent=self.root,
            )
            self._set_action_busy(False)

        self._set_action_busy(True)
        if not self._submit_ui_task(
            "Crear programación",
            worker,
            on_success=on_success,
            on_error=on_error,
        ):
            self._set_action_busy(False)
            return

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
        if not send_lan and not send_fcm:
            messagebox.showwarning(
                "Canales desactivados",
                "Active LAN, FCM o ambos antes de emitir. No se envió la alerta.",
                parent=self.root,
            )
            return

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
        channels = "LAN + FCM" if send_lan and send_fcm else "LAN" if send_lan else "FCM"
        confirmed = messagebox.askyesno(
            "Confirmar despacho inmediato",
            f"¿Emitir esta alerta ahora a toda la institución?\n\n"
            f"Título: {alert.title}\n"
            f"Destinatarios: Estudiantes, Personal y Familia\n"
            f"Canales: {channels}\n\n"
            f"{alert.message}\n\n"
            "El despacho puede no ser reversible.",
            parent=self.root,
        )
        if not confirmed:
            return

        alert_metadata = self._build_alert_metadata()
        alert_category = (self.alert_category_var.get() or "").strip().upper()
        self._dispatch_alert_with_api(
            label="Toda la institución",
            alert=alert,
            config=current_config,
            topics=topics,
            lan_ports=ports,
            send_lan=send_lan,
            send_fcm=send_fcm,
            metadata=alert_metadata,
            category=alert_category,
        )

    def _send_alert(self) -> None:
        self._send_alert_to_role("estudiantes")

    def _save_config(self) -> None:
        try:
            current_config = self._build_current_config()
        except ValueError as exc:
            messagebox.showerror("Error en Configuración", str(exc), parent=self.root)
            return
        save_config(current_config, self.config_path)
        self.config = current_config
        logging.getLogger(__name__).info("Configuración guardada en %s", self.config_path)
        messagebox.showinfo(
            "Configuración Guardada",
            f"✅ La configuración fue guardada exitosamente en:\n{self.config_path}",
            parent=self.root,
        )

    def _load_config(self) -> None:
        filename = filedialog.askopenfilename(
            title="Selecciona configuración",
            filetypes=[("JSON", "*.json"), ("Todos los archivos", "*.*")],
        )
        if not filename:
            return
        self.config_path = filename
        self.config = load_config(filename)
        self._populate_from_config()
        logging.getLogger(__name__).info("Configuración cargada desde %s", self.config_path)
        messagebox.showinfo(
            "Configuración Cargada",
            f"✅ Configuración cargada correctamente desde:\n{filename}",
            parent=self.root,
        )

    def _export_full_system_backup_action(self) -> None:
        destination = filedialog.asksaveasfilename(
            title="Exportar Respaldo Completo e Integral del Sistema",
            defaultextension=".agbackup",
            filetypes=[("Respaldo Ángel Guardián (.agbackup)", "*.agbackup"), ("Paquete ZIP (.zip)", "*.zip"), ("Todos los archivos", "*.*")],
            initialfile=f"angel_guardian_respaldo_completo_{datetime.now().strftime('%Y%m%d_%H%M%S')}.agbackup",
            parent=self.root,
        )
        if not destination:
            return

        try:
            current_config = self._build_current_config()
            save_config(current_config, self.config_path)
            self.config = current_config
            database_url = self._database_url_for_backup()
        except Exception as exc:
            messagebox.showerror(
                "Error de preparación",
                f"No se pudo preparar la configuración o base de datos: {exc}",
                parent=self.root,
            )
            return

        def exported(path: Path) -> None:
            timestamp = datetime.now(timezone.utc).isoformat()
            self.config.last_backup_at = timestamp
            marker_saved = True
            try:
                mark_full_system_backup(timestamp)
            except Exception as exc:
                marker_saved = False
                logger.warning("No se pudo guardar la marca persistente del respaldo: %s", exc)
            try:
                save_config(self.config, Path(self.config_path))
            except Exception as exc:
                messagebox.showwarning(
                    "Fecha de respaldo no guardada",
                    "El respaldo completo se creó, pero no se pudo registrar la fecha "
                    f"en config.json:\n{exc}",
                    parent=self.root,
                )
            else:
                marker_saved = True
            if marker_saved and hasattr(self, "_backup_banner_frame"):
                self._backup_banner_frame.pack_forget()
            messagebox.showinfo(
                "Respaldo Completo Completado",
                f"Se exportó exitosamente el paquete de respaldo completo del sistema:\n{path}\n\n"
                "El paquete incluye la Base de Datos completa, configuraciones, plantillas oficiales y datos geográficos.\n"
                "Se recomienda conservar una copia de este archivo en un pendrive o unidad externa.",
                parent=self.root,
            )

        from app.services.system_backup import export_full_system_backup
        self._submit_ui_task(
            "export-full-backup",
            lambda: export_full_system_backup(self.config_path, database_url, destination),
            on_success=exported,
            on_error=lambda exc: messagebox.showerror(
                "Error al exportar respaldo completo", str(exc), parent=self.root
            ),
        )

    def _trigger_server_update_action(self) -> None:
        """Ejecuta actualizar_servidor.bat en un subproceso independiente."""
        base_dir = Path(self.config_path).expanduser().resolve().parent
        bat_path = base_dir / "actualizar_servidor.bat"
        if not bat_path.is_file():
            bat_path = Path("C:/AngelGuardian/PanelAlertasEscolares/actualizar_servidor.bat")

        if not bat_path.is_file():
            messagebox.showwarning(
                "Script No Encontrado",
                f"No se encontró el script de actualización en:\n{bat_path}\n\n"
                "Asegúrate de que la aplicación esté instalada en la estructura oficial (C:\\AngelGuardian).",
                parent=self.root,
            )
            return

        confirm = messagebox.askyesno(
            "Actualizar Servidor Central",
            "¿Deseas ejecutar la actualización del Servidor Central desde GitHub?\n\n"
            "• Se descargará el último código fuente corregido desde GitHub.\n"
            "• Se actualizarán las librerías del entorno virtual.\n"
            "• El servicio de fondo AngelGuardianServer se reiniciará automáticamente.\n\n"
            "Frecuencia recomendada: Ocasional / Tras meses (Desarrollo por 1 sola persona).",
            parent=self.root,
        )
        if not confirm:
            return

        try:
            import subprocess
            if sys.platform == "win32":
                subprocess.Popen(
                    f'cmd.exe /c start "Actualizando Servidor Angel Guardian" "{bat_path}"',
                    cwd=str(base_dir),
                    shell=True,
                )
            else:
                subprocess.Popen(["bash", str(bat_path)], cwd=str(base_dir))

            messagebox.showinfo(
                "Actualización Iniciada",
                "El actualizador se está ejecutando en una consola externa.\n\n"
                "1. Espera a que la consola complete la descarga y se cierre sola.\n"
                "2. El servicio de fondo AngelGuardianServer se reiniciará con el nuevo código.\n"
                "3. Para ver cambios visuales en este panel, cierra y vuelve a abrir la aplicación.",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror(
                "Error al Iniciar Actualizador",
                f"No se pudo ejecutar el script de actualización: {exc}",
                parent=self.root,
            )

    def _import_full_system_backup_action(self) -> None:
        filename = filedialog.askopenfilename(
            title="Restaurar Respaldo Completo e Integral",
            filetypes=[("Respaldo Ángel Guardián (.agbackup / .zip)", "*.agbackup *.zip"), ("Todos los archivos", "*.*")],
            parent=self.root,
        )
        if not filename:
            return

        confirmed = messagebox.askyesno(
            "Confirmar Restauración Completa",
            "Se reemplazarán la Base de Datos, las plantillas oficiales y los archivos de configuración de este servidor.\n\n"
            "El sistema generará una copia de seguridad automática pre-restauración antes de procesar los cambios.\n\n"
            "¿Desea continuar?",
            parent=self.root,
        )
        if not confirmed:
            return

        try:
            database_url = self._database_url_for_backup()
            safety_dir = get_user_data_dir() / "backups"
        except Exception as exc:
            messagebox.showerror("Error de preparación", str(exc), parent=self.root)
            return

        def imported(result_tuple: tuple[Path, Path]) -> None:
            safety_path, _ = result_tuple
            self.config.last_backup_at = datetime.now(timezone.utc).isoformat()
            try:
                save_config(self.config, Path(self.config_path))
            except Exception:
                pass
            if hasattr(self, "_backup_banner_frame"):
                self._backup_banner_frame.pack_forget()
            messagebox.showinfo(
                "Restauración Completa Exitosa",
                "Se ha restaurado exitosamente todo el sistema (Base de Datos + Configuración + Plantillas).\n\n"
                f"Respaldo de seguridad previo conservado en:\n{safety_path}",
                parent=self.root,
            )

        from app.services.system_backup import import_full_system_backup
        self._submit_ui_task(
            "import-full-backup",
            lambda: import_full_system_backup(filename, self.config_path, database_url, safety_dir),
            on_success=imported,
            on_error=lambda exc: messagebox.showerror(
                "Error al restaurar respaldo completo", str(exc), parent=self.root
            ),
        )

    def _export_config_bundle(self) -> None:
        destination = filedialog.asksaveasfilename(
            title="Exportar configuración y plantillas",
            defaultextension=".zip",
            filetypes=[("Paquete de configuración", "*.zip")],
            initialfile="angel_guardian_configuracion.zip",
            parent=self.root,
        )
        if not destination:
            return
        try:
            current_config = self._build_current_config()
            save_config(current_config, self.config_path)
            self.config = current_config
            load_test_quick_messages(
                Path(self.config_path).parent / "test_quick_messages.json"
            )
        except Exception as exc:
            messagebox.showerror(
                "No se pudo preparar la configuración",
                str(exc),
                parent=self.root,
            )
            return

        def exported(path: Path) -> None:
            messagebox.showinfo(
                "Configuración exportada",
                f"Se guardaron config.json, quick_messages.json y "
                f"test_quick_messages.json en:\n{path}\n\n"
                "El paquete contiene secretos de configuración. Protege el archivo. "
                "Las credenciales Firebase se deben copiar por separado.",
                parent=self.root,
            )

        self._submit_ui_task(
            "export-config",
            lambda: export_config_bundle(self.config_path, destination),
            on_success=exported,
            on_error=lambda exc: messagebox.showerror(
                "Error al exportar configuración", str(exc), parent=self.root
            ),
        )

    def _import_config_bundle(self) -> None:
        filename = filedialog.askopenfilename(
            title="Importar paquete de configuración",
            filetypes=[("Paquete de configuración", "*.zip")],
            parent=self.root,
        )
        if not filename:
            return
        confirmed = messagebox.askyesno(
            "Reemplazar configuración",
            "Se reemplazarán config.json, quick_messages.json y "
            "test_quick_messages.json de esta instalación.\n\n"
            "La configuración puede contener tokens o claves. Continúa solo si "
            "confías en el archivo seleccionado.",
            parent=self.root,
        )
        if not confirmed:
            return

        destination_dir = Path(self.config_path).resolve().parent

        def imported(config_path: Path) -> None:
            try:
                self.config_path = str(config_path)
                self.config = load_config(self.config_path)
                self._populate_from_config()
            except Exception as exc:
                messagebox.showerror(
                    "Configuración importada con error",
                    f"Los archivos se copiaron, pero no se pudo cargar la configuración:\n{exc}",
                    parent=self.root,
                )
                return
            messagebox.showinfo(
                "Configuración importada",
                "Se cargaron la configuración y las plantillas de mensajes en la interfaz. "
                "Los cambios de servicios y conexiones se aplicarán al reiniciar el servidor.",
                parent=self.root,
            )

        self._submit_ui_task(
            "import-config",
            lambda: import_config_bundle(filename, destination_dir),
            on_success=imported,
            on_error=lambda exc: messagebox.showerror(
                "Error al importar configuración", str(exc), parent=self.root
            ),
        )

    def _database_url_for_backup(self) -> str:
        return load_settings().database_url

    def _submit_database_operation(
        self,
        label: str,
        worker: Callable[[], Any],
        *,
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None],
    ) -> None:
        if not self._database_operation_lock.acquire(blocking=False):
            messagebox.showwarning(
                "Operación en curso",
                "Espera a que termine el respaldo o la restauración PostgreSQL actual.",
                parent=self.root,
            )
            return

        def run() -> Any:
            try:
                return worker()
            finally:
                self._database_operation_lock.release()

        if not self._submit_ui_task(
            label,
            run,
            on_success=on_success,
            on_error=on_error,
        ):
            self._database_operation_lock.release()

    def _export_database_backup(self) -> None:
        destination = filedialog.asksaveasfilename(
            title="Exportar respaldo PostgreSQL",
            defaultextension=".dump",
            filetypes=[("Respaldo PostgreSQL", "*.dump"), ("Todos los archivos", "*.*")],
            initialfile=f"angel_guardian_{datetime.now().strftime('%Y%m%d_%H%M%S')}.dump",
            parent=self.root,
        )
        if not destination:
            return
        try:
            database_url = self._database_url_for_backup()
        except Exception as exc:
            messagebox.showerror(
                "No se pudo leer PostgreSQL", str(exc), parent=self.root
            )
            return

        def exported(path: Path) -> None:
            messagebox.showinfo(
                "Respaldo completado",
                f"El respaldo PostgreSQL fue creado y verificado:\n{path}\n\n"
                "Copia este archivo fuera del equipo antes de reinstalar Ubuntu.",
                parent=self.root,
            )

        self._submit_database_operation(
            "export-postgresql",
            lambda: export_database(database_url, destination),
            on_success=exported,
            on_error=lambda exc: messagebox.showerror(
                "Error al exportar PostgreSQL", str(exc), parent=self.root
            ),
        )

    def _import_database_backup(self) -> None:
        archive = filedialog.askopenfilename(
            title="Selecciona el respaldo PostgreSQL",
            filetypes=[("Respaldo PostgreSQL", "*.dump"), ("Todos los archivos", "*.*")],
            parent=self.root,
        )
        if not archive:
            return
        confirmed = messagebox.askyesno(
            "Restaurar base PostgreSQL",
            "La restauración reemplazará los objetos que coincidan con el respaldo "
            "en la base configurada. Puede eliminar o sobrescribir datos existentes. "
            "Los objetos que no estén en el archivo podrían permanecer.\n\n"
            "Antes de continuar se creará y verificará un respaldo de la base actual. "
            "No envíes alertas ni realices sincronizaciones durante la operación; evita también "
            "escrituras de otros servidores o clientes. Al terminar debes reiniciar el servidor.\n\n"
            "¿Continuar?",
            parent=self.root,
        )
        if not confirmed:
            return

        try:
            database_url = self._database_url_for_backup()
        except Exception as exc:
            messagebox.showerror(
                "No se pudo leer PostgreSQL", str(exc), parent=self.root
            )
            return
        backup_dir = get_user_data_dir() / "backups"
        safety_backup = backup_dir / (
            f"pre_restore_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.dump"
        )

        def imported(path: Path) -> None:
            messagebox.showinfo(
                "Restauración completada",
                "La base se restauró correctamente.\n\n"
                f"Respaldo previo a la restauración:\n{path}\n\n"
                "Detén y vuelve a iniciar el servidor antes de seguir operando para "
                "renovar conexiones y estados en memoria.",
                parent=self.root,
            )

        self._submit_database_operation(
            "import-postgresql",
            lambda: import_database(database_url, archive, safety_backup),
            on_success=imported,
            on_error=lambda exc: messagebox.showerror(
                "Error al restaurar PostgreSQL", str(exc), parent=self.root
            ),
        )

    def _test_database_connection(self) -> None:
        """Comprueba y diagnostica el estado y salud de la base de datos PostgreSQL en 1 clic."""
        db_url = self.config.database_url or ""
        if not db_url.strip():
            messagebox.showwarning("Diagnóstico BD", "No hay URL de base de datos configurada.", parent=self.root)
            return

        try:
            from sqlalchemy import create_engine, text
            from sqlalchemy.orm import Session

            engine = create_engine(db_url, pool_pre_ping=True, pool_recycle=3600)
            with Session(engine) as session:
                ver = session.execute(text("SELECT version();")).scalar()
                users_cnt = session.execute(text("SELECT COUNT(*) FROM users;")).scalar() if session.execute(text("SELECT 1 FROM information_schema.tables WHERE table_name='users';")).scalar() else 0

            engine.dispose()
            messagebox.showinfo(
                "🩺 Diagnóstico de Base de Datos",
                f"✅ Conexión Exitosa a PostgreSQL:\n\n"
                f"- Estado: Operativo\n"
                f"- Versión: {str(ver).split(',')[0] if ver else 'OK'}\n"
                f"- Usuarios en Padrón: {users_cnt}\n\n"
                f"La base de datos PostgreSQL responde correctamente.",
                parent=self.root
            )
        except Exception as e:
            messagebox.showerror(
                "❌ Error de Conexión a Base de Datos",
                f"No se pudo conectar a PostgreSQL:\n\n{e}\n\n"
                f"Verifica que el servicio de PostgreSQL esté iniciado en la PC.",
                parent=self.root
            )

    def _test_lan_broadcast(self) -> None:
        """Emite una ráfaga UDP de prueba por la red escolar para verificar puertos 5005, 5006 y 5007."""
        try:
            from app.services.lan import send_lan_broadcast_message
            cfg = self._build_current_config()
            count = send_lan_broadcast_message(
                cfg,
                title="PRUEBA TÁCTICA DE RED LAN",
                body="Verificación de conectividad en puertos 5005, 5006 y 5007",
                category="OPERATIONAL",
                target_roles=["estudiante", "personal", "familiar"],
            )
            messagebox.showinfo(
                "📡 Prueba UDP Lanzada",
                f"Se emitieron ráfagas de prueba por la red WiFi local (Broadcast: {cfg.broadcast_address}).\n\n"
                f"Paquetes de prueba enviados a los puertos:\n"
                f"• {cfg.lan_port_estudiante} (Estudiantes)\n"
                f"• {cfg.lan_port_personal} (Personal)\n"
                f"• {cfg.lan_port_familiar} (Familias)\n\n"
                f"Total de ráfagas emitidas: {count}",
                parent=self.root,
            )
        except Exception as exc:
            messagebox.showerror("Error en Prueba LAN", f"No se pudo realizar la prueba UDP:\n{exc}", parent=self.root)

    def _build_right(self, frame: ttk.Frame) -> None:
        self._credentials_entry = None
        self._browse_button = None
        self._broadcast_entry = None
        self._api_url_entry = None
        self.lan_toggle = None
        self.fcm_toggle = None
        self.lan_status_label = None
        self.fcm_status_label = None

        ttk.Label(frame, text="Canales y Configuración del Servidor Central", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w"
        )
        ttk.Label(
            frame,
            text="Gestión unificada de red LAN, Firebase FCM, API local, rendimiento y copias de respaldo.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # CONTENEDOR PRINCIPAL EN 2 COLUMNAS RESPONSIVAS
        cfg_grid = ttk.Frame(frame, style="Main.TFrame")
        cfg_grid.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(0, 0))

        col_left = ttk.Frame(cfg_grid, style="Main.TFrame")
        col_right = ttk.Frame(cfg_grid, style="Main.TFrame")

        # ==========================================
        # COLUMNA IZQUIERDA: TARJETA 1 (SERVICIOS DE RED) + TARJETA 2 (RENDIMIENTO)
        # ==========================================

        # MASTER CARD 1: CONECTIVIDAD Y SERVICIOS DE RED
        net_card = ttk.Frame(col_left, padding=14, style="Card.TFrame")
        net_card.pack(fill="x", pady=(0, 10))

        ttk.Label(net_card, text="🔌 Conectividad y Servicios de Red", style="Section.TLabel").pack(anchor="w", pady=(0, 2))
        ttk.Label(net_card, text="Configura las vías de transmisión LAN, API local y Firebase FCM.", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        # --- LAN Broadcast ---
        lan_box = ttk.Frame(net_card, style="Card.TFrame")
        lan_box.pack(fill="x", pady=(0, 8))
        lan_box.columnconfigure(0, weight=1)

        lan_hdr = ttk.Frame(lan_box, style="Card.TFrame")
        lan_hdr.pack(fill="x")
        ttk.Label(lan_hdr, text="🖥️ Red Escolar LAN (Broadcast)", style="Section.TLabel", font=self.fonts["small_bold"]).pack(side="left")

        self.lan_status_label = ttk.Label(
            lan_hdr,
            text="LAN DESACTIVADO",
            style="Muted.TLabel",
            font=self.fonts["small"],
        )
        self.lan_status_label.pack(side="right")

        ttk.Label(lan_box, text="Broadcast", style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        self._broadcast_entry = ttk.Entry(lan_box, textvariable=self.broadcast_var)
        self._broadcast_entry.pack(fill="x", pady=(2, 2))
        ttk.Label(lan_box, textvariable=self.broadcast_detected_var, style="Muted.TLabel").pack(anchor="w", pady=(0, 4))

        btn_lan_test = ttk.Button(
            lan_box,
            text="📡 Probar Transmisión LAN (UDP)",
            style="Ghost.TButton",
            command=self._test_lan_broadcast,
        )
        btn_lan_test.pack(anchor="w", pady=(2, 0))
        self._tooltip_manager.bind(btn_lan_test, "Envía un paquete UDP de prueba por la red WiFi escolar para verificar que los switches/APs no bloqueen los puertos 5005-5007")

        ttk.Separator(net_card, orient="horizontal").pack(fill="x", pady=8)

        # --- API URL ---
        api_box = ttk.Frame(net_card, style="Card.TFrame")
        api_box.pack(fill="x", pady=(0, 8))
        api_box.columnconfigure(0, weight=1)

        ttk.Label(api_box, text="🌐 API URL Local", style="Section.TLabel", font=self.fonts["small_bold"]).pack(anchor="w", pady=(0, 2))
        self._api_url_entry = ttk.Entry(api_box, textvariable=self.api_base_url_var)
        self._api_url_entry.pack(fill="x", pady=(2, 6))

        btn_box = ttk.Frame(api_box, style="Card.TFrame")
        btn_box.pack(fill="x")
        self._btn_detect_local = ttk.Button(btn_box, text="Localhost (127.0.0.1)", style="Ghost.TButton", command=self._fill_local_ip_api)
        self._btn_detect_local.pack(side="left", padx=(0, 4))
        self._btn_detect_network = ttk.Button(btn_box, text="Detectar IP Red", style="Ghost.TButton", command=self._fill_network_ip_api)
        self._btn_detect_network.pack(side="left", padx=(0, 4))
        ttk.Button(btn_box, text="🩺 Diagnóstico BD", style="Ghost.TButton", command=self._test_database_connection).pack(side="left")

        ttk.Separator(net_card, orient="horizontal").pack(fill="x", pady=8)

        # --- Firebase Push FCM ---
        fcm_box = ttk.Frame(net_card, style="Card.TFrame")
        fcm_box.pack(fill="x")
        fcm_box.columnconfigure(0, weight=1)

        fcm_hdr = ttk.Frame(fcm_box, style="Card.TFrame")
        fcm_hdr.pack(fill="x")
        ttk.Label(fcm_hdr, text="☁️ Firebase Push FCM", style="Section.TLabel", font=self.fonts["small_bold"]).pack(side="left")

        self.fcm_status_label = ttk.Label(
            fcm_hdr,
            text="FCM DESACTIVADO",
            style="Muted.TLabel",
            font=self.fonts["small"],
        )
        self.fcm_status_label.pack(side="right")

        ttk.Label(fcm_box, text="Credenciales (JSON)", style="Muted.TLabel").pack(anchor="w", pady=(4, 0))

        cred_box = ttk.Frame(fcm_box, style="Card.TFrame")
        cred_box.pack(fill="x", pady=(2, 0))
        cred_box.columnconfigure(0, weight=1)

        self._credentials_entry = ttk.Entry(cred_box, textvariable=self.credentials_var)
        self._credentials_entry.grid(row=0, column=0, sticky="ew")
        self._browse_button = ttk.Button(
            cred_box, text="Buscar", style="Ghost.TButton", command=self._browse_credentials
        )
        self._browse_button.grid(row=0, column=1, sticky="w", padx=(6, 0))

        # MASTER CARD 2: RENDIMIENTO Y PURGA DE RECURSOS
        perf_card = ttk.Frame(col_left, padding=14, style="Card.TFrame")
        perf_card.pack(fill="x", pady=(0, 0))

        ttk.Label(perf_card, text="⚡ Rendimiento y Purga de Recursos", style="Section.TLabel").pack(anchor="w", pady=(0, 2))
        ttk.Label(perf_card, text="Ajusta el perfil de memoria RAM y limpia dispositivos inactivos.", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        # Slider RAM
        ram_keys = ["4gb", "8gb", "12gb", "16gb", "auto"]
        initial_ram_key = getattr(self.config, "ram_profile", "auto") or "auto"
        initial_slider_pos = ram_keys.index(initial_ram_key) if initial_ram_key in ram_keys else 4

        self.ram_slider_var = tk.IntVar(value=initial_slider_pos)
        self.ram_status_var = tk.StringVar(value="Calculando perfil de RAM...")

        slider_container = ttk.Frame(perf_card, style="Card.TFrame")
        slider_container.pack(fill="x", pady=(2, 4))

        ram_scale = tk.Scale(
            slider_container,
            from_=0,
            to=4,
            orient="horizontal",
            variable=self.ram_slider_var,
            showvalue=0,
            length=360,
            bg=self.colors["card_alt"],
            fg=self.colors["text"],
            troughcolor=self.colors["bg"],
            activebackground=self.colors["accent"],
            highlightthickness=0,
            bd=0,
            command=self._on_ram_slider_change,
        )
        ram_scale.pack(fill="x", expand=True)

        ticks_frame = ttk.Frame(slider_container, style="Card.TFrame")
        ticks_frame.pack(fill="x", pady=(2, 4))
        for col_idx, tick_txt in enumerate(["4GB", "8GB", "12GB", "16GB+", "AUTO 🤖"]):
            ticks_frame.columnconfigure(col_idx, weight=1)
            ttk.Label(ticks_frame, text=tick_txt, style="Muted.TLabel", font=("JetBrains Mono", 8, "bold"), anchor="center" if col_idx < 4 else "e").grid(row=0, column=col_idx, sticky="ew")

        self.lbl_ram_status = ttk.Label(
            perf_card,
            textvariable=self.ram_status_var,
            style="Muted.TLabel",
            font=("JetBrains Mono", 8, "bold"),
            foreground=self.colors["accent_glow"],
            wraplength=380,
        )
        self.lbl_ram_status.pack(anchor="w", pady=(2, 6))
        self._update_ram_status_display(ram_keys[initial_slider_pos])

        ttk.Separator(perf_card, orient="horizontal").pack(fill="x", pady=6)

        # Purga FCM
        ttk.Label(perf_card, text="🧹 Mantenimiento de Tokens FCM", style="Section.TLabel", font=self.fonts["small_bold"]).pack(anchor="w", pady=(4, 2))
        ttk.Button(perf_card, text="🧹 Purgar Dispositivos y Tokens Obsoletos", style="Ghost.TButton", command=self._open_fcm_topic_cleaner_dialog).pack(fill="x", pady=(4, 0))

        # ==========================================
        # COLUMNA DERECHA: MASTER CARD 3 (CONFIGURACIÓN, RESPALDOS Y SISTEMA)
        # ==========================================

        sys_card = ttk.Frame(col_right, padding=14, style="Card.TFrame")
        sys_card.pack(fill="x", pady=(0, 0))

        ttk.Label(sys_card, text="📦 Configuración, Respaldos y Sistema", style="Section.TLabel").pack(anchor="w", pady=(0, 2))
        ttk.Label(sys_card, text="Guarda config.json, gestiona respaldos del sistema y actualiza.", style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        # --- BLOQUE 1: GUARDAR Y CARGAR CONFIGURACIÓN (config.json) ---
        ttk.Label(sys_card, text="💾 Guardado de Configuración (config.json)", style="Section.TLabel", font=self.fonts["small_bold"]).pack(anchor="w", pady=(0, 4))

        cfg_actions_box = ttk.Frame(sys_card, style="Card.TFrame")
        cfg_actions_box.pack(fill="x", pady=(0, 6))
        cfg_actions_box.columnconfigure(0, weight=1)
        cfg_actions_box.columnconfigure(1, weight=1)

        btn_save_cfg = ttk.Button(cfg_actions_box, text="💾 Guardar Configuración", style="Accent.TButton", command=self._save_config)
        btn_save_cfg.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._tooltip_manager.bind(btn_save_cfg, "Guarda todos los cambios realizados en config.json")

        btn_load_cfg = ttk.Button(cfg_actions_box, text="📂 Cargar Configuración", style="Ghost.TButton", command=self._load_config)
        btn_load_cfg.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self._tooltip_manager.bind(btn_load_cfg, "Carga la configuración almacenada en el archivo config.json")

        ttk.Separator(sys_card, orient="horizontal").pack(fill="x", pady=8)

        # --- BLOQUE 2: RESPALDOS Y MIGRACIÓN (.AGBACKUP / .ZIP / .DUMP) ---
        ttk.Label(sys_card, text="📦 Copias de Seguridad y Migración (.AGBACKUP)", style="Section.TLabel", font=self.fonts["small_bold"]).pack(anchor="w", pady=(0, 2))
        ttk.Label(
            sys_card,
            text="Exporta e importa paquetes completos con Base de Datos, plantillas y mapas.",
            style="Muted.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 6))

        # Respaldos Completos (.AGBACKUP)
        backup_btns_box = ttk.Frame(sys_card, style="Card.TFrame")
        backup_btns_box.pack(fill="x", pady=(0, 4))
        backup_btns_box.columnconfigure(0, weight=1)
        backup_btns_box.columnconfigure(1, weight=1)

        ttk.Button(backup_btns_box, text="📦 Exportar Respaldo (.AGBACKUP)", style="Accent.TButton", command=self._export_full_system_backup_action).grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        ttk.Button(backup_btns_box, text="📥 Restaurar Respaldo (.AGBACKUP)", style="Ghost.TButton", command=self._import_full_system_backup_action).grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 4))

        # Respaldos Secundarios
        ttk.Button(backup_btns_box, text="📄 Exportar Config (.ZIP)", style="Ghost.TButton", command=self._export_config_bundle).grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=(0, 4))
        ttk.Button(backup_btns_box, text="📥 Importar Config (.ZIP)", style="Ghost.TButton", command=self._import_config_bundle).grid(row=1, column=1, sticky="ew", padx=(4, 0), pady=(0, 4))
        ttk.Button(backup_btns_box, text="🗄️ Exportar PostgreSQL (.DUMP)", style="Ghost.TButton", command=self._export_database_backup).grid(row=2, column=0, sticky="ew", padx=(0, 4))
        ttk.Button(backup_btns_box, text="🔄 Restaurar PostgreSQL (.DUMP)", style="Ghost.TButton", command=self._import_database_backup).grid(row=2, column=1, sticky="ew", padx=(4, 0))

        ttk.Separator(sys_card, orient="horizontal").pack(fill="x", pady=8)

        # --- BLOQUE 3: ACTUALIZACIÓN REMOTA DESDE GITHUB ---
        ttk.Label(sys_card, text="🔄 Actualizaciones del Servidor Central", style="Section.TLabel", font=self.fonts["small_bold"]).pack(anchor="w", pady=(0, 2))
        ttk.Label(
            sys_card,
            text="Descarga código actualizado de GitHub y reinicia el servicio AngelGuardianServer.",
            style="Muted.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 6))

        btn_update_srv = ttk.Button(
            sys_card,
            text="🔄 Actualizar Servidor desde GitHub",
            style="Ghost.TButton",
            command=self._trigger_server_update_action,
        )
        btn_update_srv.pack(anchor="w")
        self._tooltip_manager.bind(
            btn_update_srv,
            "Ejecuta actualizar_servidor.bat, descarga el último código de GitHub y reinicia el servicio de fondo NSSM"
        )

        # REFLOW RESPONSIVO DEL CONTENEDOR DE CONFIGURACIÓN
        def _reflow_config_grid(event: tk.Event) -> None:
            width = event.width
            if width < 720:
                cfg_grid.columnconfigure(0, weight=1, uniform="")
                cfg_grid.columnconfigure(1, weight=0, uniform="")
                col_left.grid_configure(row=0, column=0, columnspan=2, sticky="ew", padx=0, pady=(0, 10))
                col_right.grid_configure(row=1, column=0, columnspan=2, sticky="ew", padx=0, pady=0)
            else:
                cfg_grid.columnconfigure(0, weight=1, uniform="cfg_cols")
                cfg_grid.columnconfigure(1, weight=1, uniform="cfg_cols")
                col_left.grid_configure(row=0, column=0, columnspan=1, sticky="nsew", padx=(0, 6), pady=0)
                col_right.grid_configure(row=0, column=1, columnspan=1, sticky="nsew", padx=(6, 0), pady=0)

        cfg_grid.bind("<Configure>", _reflow_config_grid)

        frame.columnconfigure(0, weight=1)

        self._update_fcm_availability()
        self._toggle_lan()
        self._toggle_fcm()
        self._update_detected_broadcast()

        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=1)

        self._update_fcm_availability()
        self._toggle_lan()
        self._toggle_fcm()
        self._update_detected_broadcast()

    def _on_ram_slider_change(self, val: str) -> None:
        if getattr(self, "_ram_debounce_job", None) is not None:
            try:
                self.root.after_cancel(self._ram_debounce_job)
            except Exception:
                pass
            self._ram_debounce_job = None

        ram_keys = ["4gb", "8gb", "12gb", "16gb", "auto"]
        try:
            pos = int(float(val))
            key = ram_keys[pos] if 0 <= pos < len(ram_keys) else "auto"
        except (ValueError, TypeError):
            key = "auto"

        self._update_ram_status_display(key)
        self._ram_debounce_job = self.root.after(150, lambda: self._apply_ram_profile(key))

    def _update_ram_status_display(self, key: str) -> None:
        from app.config import resolve_ram_profile
        p = resolve_ram_profile(key)
        detected_gb = p["detected_ram_gb"]
        label = p["label"]
        auto_text = f" (Detección Inteligente: {detected_gb} GB RAM)" if key == "auto" else ""
        text = f"💡 MEMORIA DETECTADA: {detected_gb} GB RAM | MODO: {label}{auto_text} · Refresco: {p['auto_refresh_seconds']}s"
        self.ram_status_var.set(text)

    def _apply_ram_profile(self, key: str) -> None:
        self._ram_debounce_job = None
        from app.config import resolve_ram_profile
        p = resolve_ram_profile(key)

        self.config.ram_profile = key
        self.config.low_resource_mode = p["low_resource_mode"]
        self.low_resource_var.set(p["low_resource_mode"])

        if hasattr(self, "config_path") and self.config_path:
            try:
                save_config(self.config, Path(self.config_path))
            except Exception:
                pass

        # Aplicar intervalos runtime en vivo sin reiniciar
        global SCHEDULE_AUTO_REFRESH_SECONDS, READINGS_REFRESH_ACTIVE_SECONDS
        SCHEDULE_AUTO_REFRESH_SECONDS = p["auto_refresh_seconds"]
        READINGS_REFRESH_ACTIVE_SECONDS = p["readings_refresh_seconds"]

        if hasattr(self, "_start_dashboard_auto_refresh"):
            self._start_dashboard_auto_refresh()

        logger.info("⚡ Perfil de RAM aplicado en caliente y guardado en config.json: %s", p["label"])

    def _flash_btn_feedback(self, button: ttk.Button, success_text: str, original_text: str) -> None:
        try:
            button.configure(text=success_text)
            self.root.after(1800, lambda: button.configure(text=original_text))
        except Exception:
            pass

    def _extract_configured_port(self) -> int:
        url = ""
        if hasattr(self, "api_base_url_var"):
            url = self.api_base_url_var.get().strip()
        if not url and hasattr(self, "config") and self.config:
            url = self.config.api_base_url or ""
        if ":" in url:
            try:
                port_str = url.split(":")[-1].split("/")[0]
                if port_str.isdigit():
                    return int(port_str)
            except Exception:
                pass
        return 8717

    def _fill_local_ip_api(self) -> None:
        port = self._extract_configured_port()
        url = f"http://127.0.0.1:{port}"
        self.api_base_url_var.set(url)
        if hasattr(self, "config") and self.config:
            self.config.api_base_url = url
            try:
                save_config(self.config, Path(self.config_path))
            except Exception:
                logger.exception("No se pudo guardar la URL local de la API")
        logger.info("URL de API interna configurada a %s", url)
        if hasattr(self, "_btn_detect_local") and self._btn_detect_local:
            self._flash_btn_feedback(self._btn_detect_local, "✅ Localhost Guardado", "Usar Localhost (127.0.0.1)")

    def _fill_network_ip_api(self) -> None:
        ip = get_ip_local() or "127.0.0.1"
        port = self._extract_configured_port()
        url = f"http://{ip}:{port}"
        self.api_base_url_var.set(url)
        if hasattr(self, "config") and self.config:
            self.config.api_base_url = url
            try:
                save_config(self.config, Path(self.config_path))
            except Exception:
                logger.exception("No se pudo guardar la IP de red de la API")
        logger.info("URL de API interna configurada a %s", url)
        if hasattr(self, "_btn_detect_network") and self._btn_detect_network:
            self._flash_btn_feedback(self._btn_detect_network, f"✅ IP {ip} Guardada", "Detectar IP de Red")

def run_gui(config: AppConfig, config_path: str, api_base_url: str | None = None, start_minimized: bool = False) -> None:
    # Soporte Nativo High-DPI V2 para Windows 11/10 (Anti-borrosidad en monitores HD/4K)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_ssize_t(-2))
        except Exception:
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                try:
                    import ctypes
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass

    from app.ui.single_instance import SingleInstanceGuard
    root = tk.Tk()
    if start_minimized:
        root.withdraw()

    gui = AlertGui(root, config, config_path, api_base_url=api_base_url)

    guard = SingleInstanceGuard(8719, fallback_port=8729, on_focus_callback=gui.restore_window_to_foreground)
    if not guard.acquire_or_focus():
        logger.info("GUI del Servidor ya en ejecución. Enfocando ventana primaria...")
        try:
            root.destroy()
        except Exception:
            pass
        return

    if start_minimized:
        root.withdraw()
    else:
        root.deiconify()
        root.lift()
    try:
        root.mainloop()
    finally:
        guard.release()
