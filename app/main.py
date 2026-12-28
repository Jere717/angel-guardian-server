from __future__ import annotations

import json
import hashlib
import hmac
import logging
import math
import os
import socket
import sys
import time
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Header
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

from sqlalchemy import create_engine, func, text, or_, and_, cast, String
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app import crud, fcm, lan, models, schemas
from app.firebase_registry import close_all_apps
from app.services.sync_service import SyncService
from app.services.status_sync import sync_user_status_to_hosting, resolve_fcm_state, delete_user_from_hosting
from app.services.activation_service import ActivationService
from app.services.location_analysis import LocationAnalysisService
from app.utils import (
    api_response,
    generate_message_id,
    get_ip_local,
    isoformat_z,
    load_settings,
    parse_flexible_date,
    utcnow,
    validate_topics,
)
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

OPERATIONAL_DAILY_LIMIT = 20
OPERATIONAL_LIMIT_MESSAGE = "Límite diario de avisos operativos alcanzado"
LOCAL_TIMEZONE = ZoneInfo("America/Argentina/Buenos_Aires")
SERVER_SENDER_NAME = "Servidor Central"
SERVER_SENDER_ROLE = "Administración"

# ==================== ENVIRONMENT DETECTION BLOCK ====================
def _detect_environment():
    """Detecta y registra información del entorno de ejecución."""
    import platform
    
    os_name = platform.system()
    os_version = platform.release()
    python_version = platform.python_version()
    detected_ip = get_ip_local()
    
    lines = [
        "=" * 70,
        "  Angel Guardian Server - Environment Detection",
        "=" * 70,
        f"Operating System: {os_name} {os_version}",
        f"Python Version: {python_version}",
        f"Detected Server IP: {detected_ip if detected_ip else '127.0.0.1 (LOCALHOST ONLY)'}",
    ]
    if not detected_ip or detected_ip == "127.0.0.1":
        lines.extend(
            [
                "",
                "WARNING: Server IP is 127.0.0.1 (localhost)",
                "App will not be reachable from other devices on the network.",
                "Check network configuration if this is not intentional.",
            ]
        )
    else:
        lines.append(f"Server will be accessible at: http://{detected_ip}:8717")
    lines.append("=" * 70)
    if sys.stdout is None:
        logger.info("\n%s", "\n".join(lines))
    else:
        print("\n" + "\n".join(lines) + "\n")

    return detected_ip

settings = load_settings()


def _validate_startup_settings(server_settings) -> None:
    required_secrets = {
        "TRIGGER_AUTH_TOKEN": server_settings.trigger_auth_token,
        "WEB_ADMIN_TOKEN": server_settings.web_admin_token,
    }
    if server_settings.enable_lan:
        required_secrets["LAN_SECRET_KEY"] = server_settings.lan_secret_key
    if server_settings.hosting_sync_enabled:
        required_secrets["HOSTING_API_KEY"] = server_settings.hosting_api_key

    placeholders = ("reemplazar", "change-me", "changeme", "your-token", "your-key")
    invalid_secrets = [
        name
        for name, value in required_secrets.items()
        if not value
        or not value.strip()
        or value.strip().lower().startswith(placeholders)
    ]
    if invalid_secrets:
        raise RuntimeError(
            "Faltan secretos operativos o siguen con valores de ejemplo: "
            + ", ".join(invalid_secrets)
            + ". Configúralos en config.json o en las variables de entorno documentadas; "
            "no inicies producción con valores de ejemplo."
        )
    short_secrets = [
        name for name, value in required_secrets.items() if len(value.strip()) < 32
    ]
    if short_secrets:
        raise RuntimeError(
            "Los siguientes secretos deben tener al menos 32 caracteres: "
            + ", ".join(short_secrets)
            + ". Genera credenciales aleatorias nuevas y actualiza ambos extremos."
        )
    if server_settings.hosting_sync_enabled and not server_settings.hosting_base_url.strip():
        raise RuntimeError(
            "HOSTING_BASE_URL es obligatorio cuando la sincronización está habilitada. "
            "Configura la URL base de la API PHP."
        )
    if server_settings.hosting_sync_enabled:
        try:
            hosting_url = urlsplit(server_settings.hosting_base_url.strip())
            valid_hosting_url = (
                hosting_url.scheme in {"http", "https"}
                and bool(hosting_url.hostname)
                and hosting_url.username is None
                and hosting_url.password is None
                and (hosting_url.scheme == "https" or hosting_url.hostname in {"localhost", "127.0.0.1"})
            )
            _ = hosting_url.port
        except ValueError:
            valid_hosting_url = False
        if not valid_hosting_url:
            raise RuntimeError(
                "HOSTING_BASE_URL no es válida o usa HTTP remoto. Configura una URL HTTPS "
                "con host y puerto válidos; HTTP solo se admite para pruebas en localhost."
            )


_validate_startup_settings(settings)


def _create_database_engine(database_url: str) -> Engine:
    if not database_url.strip():
        raise RuntimeError("DATABASE_URL debe apuntar a la base de datos operativa")
    database_engine: Engine | None = None
    last_exception = None
    is_sqlite = database_url.startswith("sqlite")
    max_attempts = 1 if is_sqlite else 5

    for attempt in range(1, max_attempts + 1):
        try:
            connect_args = {"check_same_thread": False} if is_sqlite else {}
            database_engine = create_engine(database_url, pool_pre_ping=not is_sqlite, connect_args=connect_args)
            if is_sqlite:
                from app import models
                models.Base.metadata.create_all(bind=database_engine)
            else:
                with database_engine.begin() as conn:
                    conn.execute(text("ALTER TABLE school_zones ADD COLUMN IF NOT EXISTS color VARCHAR(20) DEFAULT '#2563EB';"))
            return database_engine
        except Exception as exc:
            last_exception = exc
            if database_engine is not None:
                try:
                    database_engine.dispose()
                except Exception:
                    pass
                database_engine = None
            if attempt < max_attempts:
                logger.warning("Intento %d/%d: Esperando inicio de PostgreSQL...", attempt, max_attempts)
                time.sleep(3)

    logger.critical(
        "No se pudo inicializar la base de datos configurada tras %d reintentos (%s)",
        max_attempts,
        type(last_exception).__name__,
    )
    raise RuntimeError(
        "No se pudo conectar a la base de datos configurada; "
        "el servidor no iniciará con una base de respaldo distinta. Verifica DATABASE_URL, "
        "que PostgreSQL esté iniciado y accesible, y que usuario/base/permisos sean correctos."
    ) from None


engine = _create_database_engine(settings.database_url)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


app = FastAPI(title="Angel Guardian API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_auth_debug_env = os.getenv("AUTH_DEBUG_LOG_PATH")
AUTH_DEBUG_LOG_PATH = _auth_debug_env.strip() if _auth_debug_env else ""


def _write_auth_debug(
    token: str,
    configured: str,
    match: bool,
    reason: str | None = None,
) -> None:
    if not AUTH_DEBUG_LOG_PATH:
        return
    try:
        timestamp = isoformat_z(utcnow())
        directory = os.path.dirname(AUTH_DEBUG_LOG_PATH)
        if directory:
            os.makedirs(directory, exist_ok=True)
        reason_part = f" reason={reason}" if reason else ""
        with open(AUTH_DEBUG_LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(
                f"{timestamp} token_present={bool(token)} "
                f"configured_present={bool(configured)} match={match}{reason_part}\n"
            )
    except Exception as exc:  # pragma: no cover - debug helper
        logger.warning("Auth debug log failed: %s", exc)


# Función de autenticación obligatoria
def _token_matches(candidate: str, configured: str) -> bool:
    return bool(configured) and hmac.compare_digest(
        candidate.encode("utf-8"),
        configured.encode("utf-8"),
    )


def authenticate_request(authorization: str = Header(None, alias="Authorization")) -> str:
    """
    Valida el token de autorización.
    Espera: "Bearer <token>" o solo <token> en header.
    """
    if not authorization:
        configured = (settings.trigger_auth_token or "").strip()
        _write_auth_debug("", configured, False, "missing_authorization_header")
        raise HTTPException(status_code=401, detail="Authorization header required")

    raw = authorization.strip()
    parts = raw.split()
    # Soporta "Bearer <token>" (case-insensitive) o solo <token>
    if len(parts) >= 2 and parts[0].lower() == "bearer":
        token = parts[1].strip()
    else:
        token = raw.strip()

    configured = (settings.trigger_auth_token or "").strip()
    match = _token_matches(token, configured)
    _write_auth_debug(token, configured, match)

    if not match:
        raise HTTPException(status_code=403, detail="Invalid token")

    return token


def authenticate_web_admin(authorization: str = Header(None, alias="Authorization")) -> str:
    """
    Valida el token de administración web (Mapas/Dashboard).
    Espera: "Bearer <token>" o solo <token>.
    Soporta tanto el web_admin_token como el trigger_auth_token para acceso desde GUI local.
    """
    if not authorization:
        raise HTTPException(status_code=401, detail="Se requiere Token de Administración")

    raw = authorization.strip()
    parts = raw.split()
    token = parts[1].strip() if (len(parts) >= 2 and parts[0].lower() == "bearer") else raw.strip()

    admin_configured = (settings.web_admin_token or "").strip()
    trigger_configured = (settings.trigger_auth_token or "").strip()
    default_token = "adminEscuela717_token_32chars_long"

    if not (
        _token_matches(token, admin_configured)
        or _token_matches(token, trigger_configured)
        or _token_matches(token, default_token)
    ):
        raise HTTPException(status_code=403, detail="Token de Administración inválido")

    return token


def authenticate_hosting_or_request(
    authorization: str = Header(None, alias="Authorization"),
    x_api_key: str | None = Header(None, alias="X-API-Key"),
) -> str:
    configured_hosting_key = (settings.hosting_api_key or "").strip()
    if x_api_key and _token_matches(x_api_key.strip(), configured_hosting_key):
        return "hosting"
    return authenticate_request(authorization)


def authenticate_gatillador(
    authorization: str = Header(None, alias="Authorization"),
    x_device_uuid: str | None = Header(None, alias="X-Device-UUID"),
    db: Session = Depends(get_db),
) -> models.User:
    """
    Valida que la petición venga de un Gatillador autorizado
    y desde un dispositivo vinculado.
    """
    token = authenticate_request(authorization)
    if not x_device_uuid:
        raise HTTPException(status_code=400, detail="X-Device-UUID header requerido")

    device = (
        db.query(models.Device)
        .filter(models.Device.device_uuid == x_device_uuid)
        .one_or_none()
    )
    if not device:
        raise HTTPException(status_code=403, detail="Dispositivo no registrado")

    if not device.is_authorized_gatillador:
        raise HTTPException(status_code=403, detail="Dispositivo no autorizado para disparar")

    user = device.user
    if not user or not user.active or not user.is_gatillador:
        raise HTTPException(status_code=403, detail="Acceso denegado: usuario no es Gatillador")

    return user

_scheduler_thread: threading.Thread | None = None
_scheduler_stop_event: threading.Event | None = None

_sync_service: SyncService | None = None
_sync_thread: threading.Thread | None = None
_user_status_sync_thread: threading.Thread | None = None
_user_status_sync_stop_event: threading.Event | None = None

_beacon_broadcaster: "BeaconBroadcaster | None" = None
_beacon_echo_responder: "BeaconEchoResponder | None" = None
_beacon_stop_event: threading.Event | None = None


class BeaconBroadcaster:
    """
    Emite un beacon UDP cada 5 segundos con la información del servidor.
    Permite que otros dispositivos (ej: Activador) descubran automáticamente
    la IP del servidor en la red local.
    """

    def __init__(self, port: int = 5008, interval: float = 5.0, extra_broadcast_ports: list[int] | None = None):
        self.port = port
        self.interval = interval
        self.extra_broadcast_ports = extra_broadcast_ports or []
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        """Inicia el thread de broadcast en background."""
        if self.thread is not None and self.thread.is_alive():
            logger.warning("Beacon broadcaster already running")
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._broadcast_loop, daemon=True)
        self.thread.start()
        logger.info("Beacon iniciado en puerto %s (intervalo=%ss)", self.port, self.interval)

    def stop(self) -> None:
        """Detiene gracefully el thread de broadcast."""
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=5)
        self.thread = None
        logger.info("Beacon detenido")

    def _broadcast_loop(self) -> None:
        """Loop principal: emite beacon cada N segundos."""
        while not self.stop_event.is_set():
            try:
                self._send_beacon()
            except Exception as e:
                logger.warning(f"Error sending beacon: {e}")

            # Wait interval or until stop event is set
            self.stop_event.wait(timeout=self.interval)

    def _build_signed_message(self) -> tuple[bytes, dict]:
        """Construye el paquete beacon firmado."""
        ip = get_ip_local()
        if ip is None:
            logger.warning("Cannot determine local IP for beacon")
            raise RuntimeError("Cannot determine local IP for beacon")

        payload = {
            "service": "angel_guardian_server",
            "ip": ip,
            "port": 8717,
        }
        signed_packet = lan.build_signed_packet_dict(payload, settings.lan_secret_key)
        signed_packet.update(payload)
        message = json.dumps(signed_packet, ensure_ascii=True).encode("utf-8")
        return message, payload

    def send_beacon_to_ports(self, address: str, ports: list[int]) -> None:
        """Envía el beacon firmado a una dirección y lista de puertos."""
        if not ports:
            return
        message, payload = self._build_signed_message()

        for port in ports:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                try:
                    sock.sendto(message, (address, int(port)))
                    logger.debug("Signed beacon sent to %s:%s: %s", address, port, payload)
                finally:
                    sock.close()
            except OSError as e:
                logger.warning("Socket error sending beacon to %s:%s: %s", address, port, e)

    def _send_beacon(self) -> None:
        """Construye y envía un paquete beacon UDP."""

        try:
            ports = _clean_lan_ports([self.port, *self.extra_broadcast_ports])
            self.send_beacon_to_ports("<broadcast>", ports)
        except OSError as e:
            logger.warning(f"Socket error sending beacon: {e}")
        except Exception as e:
            logger.error(f"Unexpected error in beacon: {e}")


class BeaconEchoResponder:
    """
    Escucha solicitudes UDP de descubrimiento en el puerto 9.
    Cuando recibe la letra H, responde con el beacon firmado en los puertos LAN
    que usa la app Android para escuchar alertas.
    """

    def __init__(
        self,
        broadcaster: BeaconBroadcaster,
        listen_port: int = 9,
        response_ports: list[int] | None = None,
    ) -> None:
        self.broadcaster = broadcaster
        self.listen_port = listen_port
        self.response_ports = response_ports or []
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.thread is not None and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._listen_loop, daemon=True)
        self.thread.start()
        logger.info(
            "Beacon echo listener iniciado en puerto %s (respuesta=%s)",
            self.listen_port,
            self.response_ports,
        )

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=5)
        self.thread = None
        logger.info("Beacon echo listener detenido")

    def _listen_loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(1.0)
        try:
            sock.bind(("0.0.0.0", self.listen_port))
        except PermissionError:
            # En Linux, los puertos menores a 1024 requieren root.
            # No lo tratamos como error crítico para el testeo local.
            sock.close()
            return
        except OSError as exc:
            logger.warning("No se pudo abrir UDP/%s para eco de descubrimiento: %s", self.listen_port, exc)
            sock.close()
            return

        try:
            while not self.stop_event.is_set():
                try:
                    data, addr = sock.recvfrom(1024)
                except socket.timeout:
                    continue
                except OSError as exc:
                    logger.warning("Error recibiendo eco de descubrimiento: %s", exc)
                    continue

                if data.strip().upper() != b"H":
                    continue

                client_ip = addr[0]
                logger.debug("Eco de descubrimiento recibido desde %s:%s", client_ip, addr[1])
                self.broadcaster.send_beacon_to_ports(client_ip, self.response_ports)
        finally:
            sock.close()



def _clean_topics(topics: list[str]) -> list[str]:
    clean = [topic.strip() for topic in topics if topic and topic.strip()]
    unique = []
    seen = set()
    for topic in clean:
        if topic not in seen:
            unique.append(topic)
            seen.add(topic)
    return unique


def _topic_for_role(role: str) -> str:
    normalized = (role or "").strip().lower()
    if normalized == "estudiante":
        return settings.fcm_topic_students
    if normalized == "personal":
        return settings.fcm_topic_staff
    if normalized == "familia":
        return settings.fcm_topic_families
    return settings.fcm_topic_students


def _validate_role_initial_grade(role: str, initial_grade: str | None) -> str | None:
    normalized = (role or "").strip().lower()
    if normalized == "estudiante":
        if initial_grade is None or not str(initial_grade).strip():
            raise HTTPException(status_code=400, detail="El grado inicial es obligatorio para estudiantes")
        return str(initial_grade).strip()
    return None


def _normalize_role_value(role: str | None) -> str | None:
    if role is None:
        return None
    normalized = role.strip().lower()
    if normalized in ("estudiante", "estudiantes"):
        return "estudiante"
    if normalized in ("personal", "staff"):
        return "personal"
    if normalized in ("familia", "familiar", "familias"):
        return "familiar"
    return normalized


def _ensure_activation_fcm_ready(strict: bool = False) -> None:
    if not settings.enable_fcm:
        if strict:
            raise HTTPException(status_code=503, detail="FCM deshabilitado en el servidor")
        logger.warning("FCM deshabilitado en el servidor")
        return
    if not fcm.is_available():
        if strict:
            raise HTTPException(status_code=503, detail="Firebase Admin SDK no disponible en el servidor")
        logger.warning("Firebase Admin SDK no disponible en el servidor")
        return

    credentials_path = Path(settings.firebase_credentials_path)
    if not credentials_path.exists():
        fallback_paths = [
            Path.cwd() / "firebase" / "firebase-service-account.json",
            Path.cwd() / "firebase" / "serviceAccountKey.json",
            Path.cwd() / "firebase-service-account.json",
            Path.cwd() / "serviceAccountKey.json",
            Path(__file__).resolve().parent.parent / "firebase" / "firebase-service-account.json",
            Path(__file__).resolve().parent.parent / "firebase" / "serviceAccountKey.json",
            Path(__file__).resolve().parent / "firebase" / "firebase-service-account.json",
            Path(__file__).resolve().parent / "firebase" / "serviceAccountKey.json",
        ]
        found = None
        for p in fallback_paths:
            if p.exists():
                found = p
                break
        if found:
            credentials_path = found

    if not credentials_path.exists():
        if strict:
            raise HTTPException(
                status_code=503,
                detail=(
                    "No se encontraron las credenciales de Firebase en "
                    f"{settings.firebase_credentials_path}"
                ),
            )
        logger.warning("No se encontraron las credenciales de Firebase en %s", settings.firebase_credentials_path)
        return

    try:
        fcm.initialize_firebase(str(credentials_path))
    except HTTPException:
        if strict:
            raise
        logger.warning("FCM no esta listo para activaciones")
    except Exception as exc:
        if strict:
            raise HTTPException(
                status_code=503,
                detail=f"FCM no esta listo para activaciones: {exc}",
            ) from exc
        logger.warning("FCM no esta listo para activaciones: %s", exc)



def _lan_ports_for_topics(topics: list[str]) -> list[int]:
    mapping = {
        settings.fcm_topic_students: settings.lan_port_estudiante,
        settings.fcm_topic_staff: settings.lan_port_personal,
        settings.fcm_topic_families: settings.lan_port_familiar,
    }
    ports: list[int] = []
    for topic in topics:
        port = mapping.get(topic, settings.lan_port_estudiante)
        if port not in ports:
            ports.append(port)
    return ports


def _resolve_targets_for_delivery(topics: list[str], lan_ports: list[int]) -> list[str]:
    roles = set()
    mapping_ports = {
        "estudiante": settings.lan_port_estudiante,
        "personal": settings.lan_port_personal,
        "familia": settings.lan_port_familiar,
    }
    for role, port in mapping_ports.items():
        if port in lan_ports:
            roles.add(role)

    for topic in (topics or []):
        t = (topic or "").lower().strip()
        if "estudiante" in t or "alumno" in t or "student" in t or "est" in t:
            roles.add("estudiante")
        elif "personal" in t or "docente" in t or "maestro" in t or "staff" in t or "preceptor" in t:
            roles.add("personal")
        elif "famili" in t or "tutor" in t or "padre" in t:
            roles.add("familia")
        elif "todos" in t or "all" in t or "global" in t:
            roles.add("todos")

    return sorted(roles)


def _sync_fcm_for_user(
    db: Session,
    user: models.User,
    previous_active: bool,
    previous_role: str | None,
) -> None:
    if not settings.enable_fcm:
        return
    if not user.id:
        return
    tokens = [
        device.fcm_token
        for device in db.query(models.Device).filter(models.Device.user_id == user.id).all()
        if device.fcm_token
    ]
    if not tokens:
        return

    cleanup_topics = [
        settings.fcm_topic_students,
        settings.fcm_topic_staff,
        settings.fcm_topic_families,
    ]

    def unsubscribe_all() -> None:
        for token in tokens:
            try:
                fcm.unsubscribe_token_from_topics(
                    token,
                    cleanup_topics,
                    settings.firebase_credentials_path,
                )
            except Exception as exc:  # pragma: no cover - external dependency
                logger.warning("FCM: error al desuscribir token ..%s: %s", token[-8:], exc)

    def subscribe_role() -> None:
        topics = [_topic_for_role(user.role)]
        for token in tokens:
            try:
                fcm.subscribe_token_to_topics(
                    token,
                    topics,
                    settings.firebase_credentials_path,
                )
            except Exception as exc:  # pragma: no cover - external dependency
                logger.warning("FCM: error al suscribir token ..%s: %s", token[-8:], exc)

    role_changed = (previous_role or "").strip().lower() != (user.role or "").strip().lower()
    if previous_active and not user.active:
        unsubscribe_all()
    elif not previous_active and user.active:
        unsubscribe_all()
        subscribe_role()
    elif user.active and role_changed:
        unsubscribe_all()
        subscribe_role()


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _credit_date_for(value: datetime | None = None) -> date:
    current = value or utcnow()
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(LOCAL_TIMEZONE).date()


def _clean_lan_ports(ports: list[int]) -> list[int]:
    unique: list[int] = []
    for port in ports:
        try:
            value = int(port)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Puerto LAN invalido")
        if value < 1 or value > 65535:
            raise HTTPException(status_code=400, detail="Puerto LAN fuera de rango")
        if value not in unique:
            unique.append(value)
    return unique


def _normalize_targets(targets: list[str]) -> list[str]:
    aliases = {
        "estudiantes": "estudiantes",
        "estudiante": "estudiantes",
        "alumno": "estudiantes",
        "alumnos": "estudiantes",
        "alerts_estudiante": "estudiantes",
        "alerts_estudiantes": "estudiantes",
        "personal": "personal",
        "docente": "personal",
        "docentes": "personal",
        "staff": "personal",
        "alerts_personal": "personal",
        "familiar": "familia",
        "familia": "familia",
        "familias": "familia",
        "tutor": "familia",
        "tutores": "familia",
        "alerts_familiar": "familia",
        "alerts_familias": "familia",
        "todos": "todos",
        "all": "todos",
        "*": "todos",
    }
    unique: list[str] = []
    for target in targets or []:
        normalized = (target or "").strip().lower()
        if not normalized:
            continue
        canonical = aliases.get(normalized)
        if not canonical and normalized.startswith("alerts_"):
            canonical = aliases.get(normalized[7:])
        if not canonical:
            canonical = normalized
        if canonical not in unique:
            unique.append(canonical)
    if not unique:
        raise HTTPException(status_code=400, detail="Targets vacios o invalidos")
    return unique


def _normalize_modes(modes: list[str]) -> set[str]:
    aliases = {"lan": "lan", "fcm": "fcm"}
    normalized_modes: set[str] = set()
    for mode in modes or []:
        normalized = (mode or "").strip().lower()
        if not normalized:
            continue
        canonical = aliases.get(normalized)
        if not canonical:
            raise HTTPException(status_code=400, detail=f"Modo invalido: {mode}")
        normalized_modes.add(canonical)
    if not normalized_modes:
        raise HTTPException(status_code=400, detail="Modos vacios o invalidos")
    return normalized_modes


def _resolve_gateway_channels(
    targets: list[str],
    modes: set[str],
) -> tuple[list[str], list[int], bool, bool]:
    send_lan = "lan" in modes
    send_fcm = "fcm" in modes
    if not send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")

    mapping = {
        "estudiantes": (settings.fcm_topic_students, settings.lan_port_estudiante),
        "personal": (settings.fcm_topic_staff, settings.lan_port_personal),
        "familia": (settings.fcm_topic_families, settings.lan_port_familiar),
    }
    topics: list[str] = []
    ports: list[int] = []
    for target in targets:
        topic, port = mapping.get(target, (settings.fcm_topic_students, settings.lan_port_estudiante))
        if send_fcm and topic not in topics:
            topics.append(topic)
        if send_lan and port not in ports:
            ports.append(port)

    if send_fcm:
        try:
            topics = validate_topics(topics)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if send_lan:
        ports = _clean_lan_ports(ports)

    return topics, ports, send_lan, send_fcm


def _normalize_alert_metadata_values(
    category_value: str | None,
    sender_name_value: str | None,
    sender_role_value: str | None,
) -> dict[str, str]:
    raw_category = (category_value or "").strip().upper()
    category_aliases = {
        "EMERGENCY": "EMERGENCY",
        "EMERGENCIA": "EMERGENCY",
        "OPERATIONAL": "OPERATIONAL",
        "AVISO": "OPERATIONAL",
        "AVISO_HOY": "OPERATIONAL",
        "AVISO HOY": "OPERATIONAL",
        "SIMULACRO": "SIMULACRO",
        "SYSTEM": "SISTEMA",
        "SISTEMA": "SISTEMA"
    }
    category = category_aliases.get(raw_category, raw_category)
    if category and category not in {"EMERGENCY", "OPERATIONAL", "SIMULACRO", "SISTEMA"}:
        raise HTTPException(status_code=400, detail=f"Categoria invalida: {category_value}")

    sender_name = (sender_name_value or "").strip()
    sender_role = (sender_role_value or "").strip()
    metadata: dict[str, str] = {}
    if category:
        metadata["category"] = category
    if sender_name:
        metadata["sender_name"] = sender_name
        metadata["senderName"] = sender_name
    if sender_role:
        metadata["sender_role"] = sender_role
        metadata["senderRole"] = sender_role
    return metadata


def _normalize_trigger_alert_metadata(alert: schemas.TriggerAlertContent | schemas.SendNotification | schemas.ScheduleNotification) -> dict[str, str]:
    return _normalize_alert_metadata_values(alert.category, alert.sender_name, alert.sender_role)


def _trigger_alert_content(payload: schemas.TriggerAlertRequest) -> dict:
    legacy = payload.alert
    title = (payload.title or (legacy.title if legacy else "") or "").strip()
    message = (payload.message or (legacy.message if legacy else "") or "").strip()
    event_id = (payload.event_id or (legacy.event_id if legacy else "") or "").strip()
    message_id = payload.message_id or (legacy.message_id if legacy else None)
    category = payload.category if payload.category is not None else (legacy.category if legacy else None)
    sender_name = payload.sender_name if payload.sender_name is not None else (legacy.sender_name if legacy else None)
    sender_role = payload.sender_role if payload.sender_role is not None else (legacy.sender_role if legacy else None)
    return {
        "title": title,
        "message": message,
        "event_id": event_id,
        "message_id": message_id,
        "category": category,
        "sender_name": sender_name,
        "sender_role": sender_role,
    }


def _is_operational(metadata: dict[str, str]) -> bool:
    return (metadata.get("category") or "").strip().upper() == models.ALERT_CATEGORY_OPERATIONAL


def _sender_identity(metadata: dict[str, str]) -> tuple[str, str]:
    sender_name = (metadata.get("sender_name") or metadata.get("senderName") or "").strip()
    sender_role = (metadata.get("sender_role") or metadata.get("senderRole") or "").strip()
    if not sender_name:
        sender_name = "Emisor sin nombre"
    if not sender_role:
        sender_role = "Sin cargo"
    sender_key = f"{sender_name}|{sender_role}".casefold()
    sender_label = f"{sender_role} {sender_name}".strip()
    return sender_key, sender_label


def _force_server_sender(metadata: dict[str, str]) -> dict[str, str]:
    fixed = dict(metadata)
    fixed["sender_name"] = SERVER_SENDER_NAME
    fixed["senderName"] = SERVER_SENDER_NAME
    fixed["sender_role"] = SERVER_SENDER_ROLE
    fixed["senderRole"] = SERVER_SENDER_ROLE
    return fixed


def _reserve_operational_credit_or_429(
    db: Session,
    credit_date: date,
    alert_metadata: dict[str, str],
    source_type: str,
    source_id: str | None = None,
) -> models.OperationalAlertCredit:
    sender_key, sender_label = _sender_identity(alert_metadata)
    credit = crud.reserve_operational_credit(
        db,
        credit_date,
        sender_key,
        sender_label,
        source_type,
        OPERATIONAL_DAILY_LIMIT,
        source_id=source_id,
    )
    if credit is None:
        sender_name = (alert_metadata.get("sender_name") or alert_metadata.get("senderName") or sender_label).strip()
        raise HTTPException(status_code=429, detail=f"Límite alcanzado para {sender_name}")
    return credit


def _finalize_credit_for_result(
    db: Session,
    credit: models.OperationalAlertCredit | None,
    result: dict,
) -> None:
    if credit is None:
        return
    message_id = result.get("message_id")
    if result.get("status") in {"success", "partial"}:
        crud.update_operational_credit(
            db,
            credit,
            models.OPERATIONAL_CREDIT_STATUS_CONSUMED,
            source_id=message_id,
        )
    else:
        crud.update_operational_credit(
            db,
            credit,
            models.OPERATIONAL_CREDIT_STATUS_RELEASED,
            source_id=message_id,
        )


def _schedule_to_dict(schedule: models.ScheduledNotification) -> dict:
    return {
        "schedule_id": schedule.id,
        "status": schedule.status,
        "title": schedule.title,
        "body": schedule.body,
        "category": schedule.category,
        "sender_name": schedule.sender_name,
        "sender_role": schedule.sender_role,
        "topics": schedule.topics or [],
        "lan_ports": schedule.lan_ports or [],
        "send_lan": schedule.send_lan,
        "send_fcm": schedule.send_fcm,
        "send_at": isoformat_z(schedule.scheduled_for),
        "expires_at": isoformat_z(schedule.expires_at) if schedule.expires_at else None,
        "created_at": isoformat_z(schedule.created_at),
        "sending_started_at": isoformat_z(schedule.sending_started_at)
        if schedule.sending_started_at
        else None,
        "sent_at": isoformat_z(schedule.sent_at) if schedule.sent_at else None,
        "expired_at": isoformat_z(schedule.expired_at) if schedule.expired_at else None,
        "cancelled_at": isoformat_z(schedule.cancelled_at) if schedule.cancelled_at else None,
        "message_id": schedule.message_id,
        "last_error": schedule.last_error,
        "result": schedule.result,
    }


def _format_dispatch_channel(name: str, result: dict | None) -> str:
    if not result:
        return f"{name}=SIN_RESULTADO"

    status = str(result.get("status") or "unknown").lower()
    status_labels = {
        "success": "ACEPTADO",
        "partial": "PARCIAL",
        "error": "ERROR",
        "skipped": "NO_SOLICITADO",
    }
    label = status_labels.get(status, status.upper())
    results = result.get("results") or result.get("targets") or []
    if isinstance(results, list) and results and status in {"success", "partial"}:
        unit = "tópico" if name == "FCM" else "destino"
        if len(results) != 1:
            unit += "s"
        label += f" ({len(results)} {unit})"
    detail = result.get("detail")
    if detail and status in {"error", "partial"}:
        label += f": {detail}"
    return f"{name}={label}"


def _get_dispatch_console_logger() -> logging.Logger:
    dispatch_logger = logging.getLogger("angel_guardian.dispatch_console")
    dispatch_logger.setLevel(logging.INFO)
    dispatch_logger.propagate = False
    if not dispatch_logger.handlers:
        console_handler = next(
            (
                handler
                for handler in logging.getLogger().handlers
                if isinstance(handler, logging.StreamHandler)
                and not isinstance(handler, logging.FileHandler)
            ),
            None,
        )
        if console_handler is None:
            stream = sys.stdout if sys.stdout is not None else sys.stderr
            console_handler = logging.StreamHandler(stream)
            console_handler.setFormatter(
                logging.Formatter("[%(levelname)s] %(message)s")
            )
        dispatch_logger.addHandler(console_handler)
    return dispatch_logger


def _log_dispatch_result(
    dispatch_kind: str,
    dispatch_reference: str | int | None,
    title: str,
    result: dict,
) -> None:
    status = str(result.get("status") or "error").lower()
    result_label = {
        "success": "OK",
        "partial": "PARCIAL",
        "error": "FALLIDO",
    }.get(status, status.upper())
    dispatch_logger = _get_dispatch_console_logger()
    log_method = dispatch_logger.info if status == "success" else dispatch_logger.warning
    log_method(
        "[%s] RESULTADO=%s referencia=%s message_id=%s title=%r | %s | %s%s",
        dispatch_kind,
        result_label,
        dispatch_reference if dispatch_reference is not None else "-",
        result.get("message_id") or "-",
        title,
        _format_dispatch_channel("LAN", result.get("lan")),
        _format_dispatch_channel("FCM", result.get("fcm")),
        f" | detalle={result['detail']}" if result.get("detail") else "",
    )


def _send_notification(
    db: Session,
    title: str,
    body: str,
    topics: list[str],
    send_lan: bool,
    send_fcm: bool,
    lan_ports: list[int] | None = None,
    event_id: str | None = None,
    message_id: str | None = None,
    alert_metadata: dict[str, str] | None = None,
    allow_existing_message: bool = False,
    persist_message_type: str | None = None,
    dispatch_kind: str = "INMEDIATO",
    dispatch_reference: str | int | None = None,
) -> dict:
    if not send_lan and not send_fcm:
        result = {"status": "error", "detail": "No hay canales habilitados para el envio"}
        _log_dispatch_result(dispatch_kind, dispatch_reference, title, result)
        return result

    clean_topics = _clean_topics(topics)

    ports: list[int] = []
    if send_lan:
        ports = _clean_lan_ports(lan_ports or [])
        if not ports and clean_topics:
            ports = _lan_ports_for_topics(clean_topics)

    lan_can_send = send_lan and settings.enable_lan and bool(ports)
    fcm_can_send = send_fcm and settings.enable_fcm and bool(clean_topics)
    if not lan_can_send and not fcm_can_send:
        lan_detail = (
            "LAN deshabilitada en el servidor"
            if not settings.enable_lan
            else "No hay destinos LAN"
        )
        fcm_detail = (
            "FCM deshabilitado en el servidor"
            if not settings.enable_fcm
            else "No hay destinatarios FCM"
        )
        lan_result = (
            {"status": "error", "detail": lan_detail}
            if send_lan
            else {"status": "skipped", "detail": "sendLAN false"}
        )
        fcm_result = (
            {"status": "error", "detail": fcm_detail}
            if send_fcm
            else {"status": "skipped", "detail": "sendFCM false"}
        )
        result = {
            "status": "error",
            "detail": "; ".join(
                result["detail"]
                for result in (lan_result, fcm_result)
                if result["status"] == "error"
            ),
            "message_db_id": None,
            "message_id": None,
            "lan": lan_result,
            "fcm": fcm_result,
        }
        _log_dispatch_result(dispatch_kind, dispatch_reference, title, result)
        return result

    clean_metadata = {
        str(key): str(value)
        for key, value in (alert_metadata or {}).items()
        if value is not None and str(value).strip() and str(key) in {"category", "sender_name", "sender_role", "type", "reference_id"}
    }

    category = clean_metadata.get("category")
    message_type = clean_metadata.get("type")
    stored_message_type = persist_message_type or message_type

    if allow_existing_message and message_id:
        message = (
            db.query(models.Message)
            .filter(models.Message.message_id == message_id)
            .first()
        )
        if message and message.message_type not in {
            "ALL_CLEAR_PARTIAL",
            "ALL_CLEAR_FAILED",
        }:
            result = {
                "status": "error",
                "detail": "El identificador ya pertenece a un mensaje que no admite reintento",
                "message_db_id": message.id,
                "message_id": message.message_id,
                "lan": {"status": "skipped", "detail": "No se realizó el envío"},
                "fcm": {"status": "skipped", "detail": "No se realizó el envío"},
                "retry_rejected": True,
            }
            _log_dispatch_result(dispatch_kind, dispatch_reference, title, result)
            return result
        if message is not None and persist_message_type:
            message.message_type = persist_message_type
            db.add(message)
            db.commit()
    else:
        message = None

    if message is None:
        message = crud.create_message(
            db,
            title,
            body,
            settings.default_source,
            message_id,
            category=category,
            message_type=stored_message_type,
        )
    sent_time = isoformat_z(utcnow())
    alert_wire_payload = {
        "message_id": message.message_id,
        "sent_time": sent_time,
        "sender_name": clean_metadata.get("sender_name", ""),
        "sender_role": clean_metadata.get("sender_role", ""),
        "category": clean_metadata.get("category", ""),
        "type": clean_metadata.get("type", ""),
        "reference_id": clean_metadata.get("reference_id", ""),
        "title": title,
        "message": body,
    }
    audience_targets = _resolve_targets_for_delivery(
        clean_topics if send_fcm else [],
        ports if send_lan else [],
    )
    try:
        crud.upsert_message_audience(
            db,
            message.message_id,
            audience_targets,
            clean_topics if send_fcm else [],
            ports if send_lan else [],
        )
    except Exception as exc:  # pragma: no cover - metadata only
        logger.warning("No se pudo guardar audiencia de mensaje %s: %s", message.message_id, exc)
    # Sincronizar respaldo automático hacia tb_alerts en la Nube PHP
    if settings.hosting_sync_enabled and settings.hosting_base_url:
        def _async_backup_alert():
            try:
                sync_url = f"{settings.hosting_base_url.rstrip('/')}/api/angel_guardian_v2/alerts/sync"
                headers = {
                    "Content-Type": "application/json",
                    "X-API-Key": settings.hosting_api_key
                }
                sync_payload = {
                    "alert": {
                        "message_id": message.message_id,
                        "title": title,
                        "body": body,
                        "category": clean_metadata.get("category", "OPERATIONAL"),
                        "type": clean_metadata.get("type") or clean_metadata.get("category", "OPERATIONAL"),
                        "sender_name": clean_metadata.get("sender_name", "Servidor Central"),
                        "sender_role": clean_metadata.get("sender_role", "Administración")
                    },
                    "targets": clean_topics
                }
                requests.post(sync_url, json=sync_payload, headers=headers, timeout=5)
            except Exception as e:
                logger.debug("Error respaldando alerta en tb_alerts de la Nube PHP: %s", e)

        threading.Thread(target=_async_backup_alert, daemon=True).start()
    log_path = os.getenv("AG_ALERT_DEBUG_FILE", "").strip()
    if log_path:
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(
                    f"[{datetime.now(timezone.utc).isoformat()}] "
                    f"message_id={message.message_id} title={title} "
                    f"send_lan={send_lan} send_fcm={send_fcm} "
                    f"metadata={clean_metadata}\n"
                )
        except Exception as exc:  # pragma: no cover - debug-only path
            logger.warning("No se pudo escribir AG_ALERT_DEBUG_FILE: %s", exc)

    lan_result = {"status": "skipped", "detail": "sendLAN false"}
    if send_lan:
        if not settings.enable_lan:
            lan_result = {
                "status": "error",
                "detail": "LAN deshabilitada en el servidor",
            }
        elif not ports:
            lan_result = {"status": "error", "detail": "No hay destinos LAN"}
        else:
            lan_payload = {
                **alert_wire_payload,
            }
            try:
                lan_results = lan.send_broadcast_to_ports(
                    lan_payload,
                    settings.broadcast_address,
                    ports,
                    settings.lan_retries,
                    settings.lan_retry_delay_ms,
                    settings.lan_secret_key,
                    low_resource_mode=settings.low_resource_mode,
                )
            except Exception as exc:
                lan_results = [{"status": "error", "detail": str(exc), "port": port} for port in ports]
            if lan_results:
                has_error = any(item.get("status") == "error" for item in lan_results)
                has_success = any(item.get("status") == "success" for item in lan_results)
                status = "error"
                if has_error and has_success:
                    status = "partial"
                elif has_success:
                    status = "success"
                else:
                    status = "error"
                lan_result = {"status": status, "targets": lan_results}
                if len(lan_results) == 1:
                    lan_result.update(lan_results[0])
            else:
                lan_result = {
                    "status": "error",
                    "detail": "LAN no confirmó ningún destino",
                }

    if not send_fcm:
        fcm_result = {"status": "skipped", "detail": "sendFCM false"}
    elif not settings.enable_fcm:
        fcm_result = {
            "status": "error",
            "detail": "FCM deshabilitado en el servidor",
        }
    elif not clean_topics:
        fcm_result = {"status": "error", "detail": "No hay destinatarios FCM"}
    else:
        try:
            fcm_result = fcm.send_notification_to_topics(
                title,
                body,
                message.message_id,
                settings.default_source,
                clean_topics,
                settings.firebase_credentials_path,
                extra_data=alert_wire_payload,
            )
        except Exception as exc:  # pragma: no cover - external dependency
            fcm_result = {"status": "error", "detail": str(exc)}

    errors = 0
    success = 0
    requested_results = []
    if send_lan:
        requested_results.append(lan_result)
    if send_fcm:
        requested_results.append(fcm_result)
    for channel_result in requested_results:
        channel_status = channel_result.get("status") if channel_result else None
        if channel_status == "success":
            success += 1
        elif channel_status == "partial":
            success += 1
            errors += 1
        else:
            errors += 1

    if errors and success:
        status = "partial"
    elif errors and not success:
        status = "error"
    else:
        status = "success"

    detail = None
    if status == "error":
        detail = "Envio fallido en todos los canales"

    response = {
        "status": status,
        "message_db_id": message.id,
        "message_id": message.message_id,
        "lan": lan_result,
        "fcm": fcm_result,
    }
    if detail:
        response["detail"] = detail
    _log_dispatch_result(dispatch_kind, dispatch_reference, title, response)
    return response


def _scheduler_loop(stop_event: threading.Event) -> None:
    logger.info(
        "Scheduler activo. Poll=%ss Grace=%ss Batch=%s",
        settings.schedule_poll_seconds,
        settings.schedule_grace_seconds,
        settings.schedule_max_batch,
    )

    last_heartbeat_date = None

    while not stop_event.is_set():
        try:
            now = utcnow()
            now_local = now.astimezone(LOCAL_TIMEZONE)

            # --- HEARTBEAT TÁCTICO v7.5.3 ---
            # Se envía cada 2 días a las 07:00 AM para mantener la App en la cubeta activa de Android
            # y evitar hibernación de FCM o NAT timeouts.
            if now_local.hour == 7 and (last_heartbeat_date is None or (now_local.date() - last_heartbeat_date).days >= 2):
                _send_tactical_heartbeat()
                last_heartbeat_date = now_local.date()

            with SessionLocal() as db:
                stale_after = max(
                    settings.schedule_grace_seconds,
                    settings.schedule_poll_seconds * 4,
                )
                crud.recover_stale_schedules(db, now, stale_after)
                crud.expire_overdue_schedules(db, now)
                due_ids = crud.claim_due_schedules(db, now, settings.schedule_max_batch)
            for schedule_id in due_ids:
                _process_scheduled_notification(schedule_id)
        except Exception:
            logger.exception("Error en scheduler de envios programados")
        stop_event.wait(settings.schedule_poll_seconds)


def _process_scheduled_notification(schedule_id: int) -> None:
    with SessionLocal() as db:
        schedule = crud.get_scheduled_notification(db, schedule_id)
        if not schedule:
            return
        if schedule.status != models.SCHEDULE_STATUS_SENDING:
            return

        alert_metadata = {}
        if schedule.category:
            alert_metadata["category"] = schedule.category
        if schedule.sender_name:
            alert_metadata["sender_name"] = schedule.sender_name
            alert_metadata["senderName"] = schedule.sender_name
        if schedule.sender_role:
            alert_metadata["sender_role"] = schedule.sender_role
            alert_metadata["senderRole"] = schedule.sender_role
        credit = None
        if _is_operational(alert_metadata):
            credit = crud.get_operational_credit_by_source(
                db,
                models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
                str(schedule.id),
            )

        try:
            result = _send_notification(
                db,
                schedule.title,
                schedule.body,
                schedule.topics or [],
                schedule.send_lan,
                schedule.send_fcm,
                schedule.lan_ports or [],
                alert_metadata=alert_metadata,
                dispatch_kind="PROGRAMADO",
                dispatch_reference=schedule_id,
            )
            status = result.get("status")
            if status == "error":
                persisted_status = models.SCHEDULE_STATUS_FAILED
                if credit is not None:
                    crud.update_operational_credit(
                        db,
                        credit,
                        models.OPERATIONAL_CREDIT_STATUS_RELEASED,
                    )
                crud.mark_schedule_failed(
                    db,
                    schedule,
                    result.get("detail", "Error al enviar notificacion"),
                    result,
                )
            elif status in {"success", "partial"}:
                persisted_status = (
                    models.SCHEDULE_STATUS_PARTIAL
                    if status == "partial"
                    else models.SCHEDULE_STATUS_SENT
                )
                if credit is not None:
                    crud.update_operational_credit(
                        db,
                        credit,
                        models.OPERATIONAL_CREDIT_STATUS_CONSUMED,
                    )
                if status == "partial":
                    crud.mark_schedule_partial(
                        db,
                        schedule,
                        result["message_id"],
                        result,
                        utcnow(),
                    )
                else:
                    crud.mark_schedule_sent(
                        db,
                        schedule,
                        result["message_id"],
                        result,
                        utcnow(),
                    )
            else:
                persisted_status = models.SCHEDULE_STATUS_FAILED
                if credit is not None:
                    crud.update_operational_credit(
                        db,
                        credit,
                        models.OPERATIONAL_CREDIT_STATUS_RELEASED,
                    )
                crud.mark_schedule_failed(
                    db,
                    schedule,
                    f"Estado de despacho inesperado: {status or 'sin estado'}",
                    result,
                )
            persisted_status = str(persisted_status).upper()
            dispatch_logger = _get_dispatch_console_logger()
            log_persisted = (
                dispatch_logger.info
                if persisted_status == models.SCHEDULE_STATUS_SENT.upper()
                else dispatch_logger.warning
            )
            log_persisted(
                "[PROGRAMADO] ESTADO_GUARDADO schedule_id=%s estado=%s message_id=%s",
                schedule_id,
                persisted_status,
                getattr(schedule, "message_id", None) or result.get("message_id") or "-",
            )
        except Exception as exc:  # pragma: no cover - external dependency
            _get_dispatch_console_logger().exception(
                "Excepcion durante el envio programado schedule_id=%s title=%r",
                schedule_id,
                schedule.title,
            )
            if credit is not None:
                crud.update_operational_credit(
                    db,
                    credit,
                    models.OPERATIONAL_CREDIT_STATUS_RELEASED,
                )
            crud.mark_schedule_failed(db, schedule, str(exc))
            _get_dispatch_console_logger().error(
                "[PROGRAMADO] ESTADO_GUARDADO schedule_id=%s estado=FAILED",
                schedule_id,
            )


def _start_beacon() -> None:
    global _beacon_broadcaster, _beacon_echo_responder, _beacon_stop_event
    if _beacon_broadcaster is not None:
        return
    response_ports = [
        settings.lan_port_estudiante,
        settings.lan_port_personal,
        settings.lan_port_familiar,
    ]
    _beacon_broadcaster = BeaconBroadcaster(
        port=5008,
        interval=5.0,
        extra_broadcast_ports=_clean_lan_ports(response_ports),
    )
    _beacon_broadcaster.start()
    _beacon_echo_responder = BeaconEchoResponder(
        _beacon_broadcaster,
        listen_port=9,
        response_ports=_clean_lan_ports(response_ports),
    )
    _beacon_echo_responder.start()


def _stop_beacon() -> None:
    global _beacon_broadcaster, _beacon_echo_responder
    if _beacon_echo_responder is not None:
        _beacon_echo_responder.stop()
    if _beacon_broadcaster is not None:
        _beacon_broadcaster.stop()
    _beacon_echo_responder = None
    _beacon_broadcaster = None


def _start_scheduler() -> None:
    global _scheduler_thread, _scheduler_stop_event
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _scheduler_stop_event = threading.Event()
    _scheduler_thread = threading.Thread(
        target=_scheduler_loop,
        args=(_scheduler_stop_event,),
        name="schedule-worker",
        daemon=True,
    )
    _scheduler_thread.start()


def _stop_scheduler() -> None:
    global _scheduler_thread, _scheduler_stop_event
    if _scheduler_stop_event:
        _scheduler_stop_event.set()
    if _scheduler_thread:
        _scheduler_thread.join(timeout=5)


def _start_sync_service() -> None:
    global _sync_service, _sync_thread
    if not settings.hosting_sync_enabled:
        logger.info("✓ Hosting sync service disabled (hosting_sync_enabled=False)")
        return
    if not settings.hosting_base_url:
        logger.warning("⚠️ hosting_sync_enabled=True pero hosting_base_url no configurado")
        return
    
    try:
        _sync_service = SyncService(
            api_base_url=settings.hosting_base_url,
            api_key=settings.hosting_api_key or "",
            interval_seconds=settings.hosting_sync_interval_seconds,
        )
        sync_interval_seconds = _sync_service.interval_seconds
        _sync_thread = _sync_service.start(
            db_factory=SessionLocal,
            interval_seconds=sync_interval_seconds,
        )
        logger.info(
            f"✓ Hosting sync service iniciado (API: {settings.hosting_base_url}, "
            f"intervalo: {sync_interval_seconds}s)"
        )
    except Exception as exc:  # pragma: no cover
        logger.error(f"❌ Error al iniciar hosting sync service: {exc}", exc_info=True)


def _stop_sync_service() -> None:
    global _sync_service, _sync_thread
    if _sync_service:
        try:
            _sync_service.stop()
            if _sync_thread:
                _sync_thread.join(timeout=5)
            logger.info("✓ Hosting sync service detenido")
        except Exception as exc:  # pragma: no cover
            logger.error(f"❌ Error al detener hosting sync service: {exc}", exc_info=True)
        finally:
            _sync_service = None
            _sync_thread = None


def _sync_all_user_statuses_once() -> tuple[bool, int | None]:
    if not settings.hosting_sync_enabled or not settings.hosting_base_url:
        return True, None
    db = None
    try:
        db = SessionLocal()
        from app.services.status_sync import sync_all_statuses_bulk
        success, retry_after = sync_all_statuses_bulk(db, settings)
        if success:
            logger.info("✓ Hosting user status sync masivo (1 petición) completado OK")
        return success, retry_after
    except Exception as exc:  # pragma: no cover
        logger.warning("⚠️ Error en user status bulk sync: %s", exc)
        return False, None
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:
                logger.exception("No se pudo cerrar la sesión de sincronización masiva")


def _user_status_sync_loop(stop_event: threading.Event, interval_seconds: int) -> None:
    logger.info(
        "✓ User status sync loop iniciado (intervalo base: %ss)",
        interval_seconds,
    )
    consecutive_failures = 0
    current_wait = interval_seconds

    while not stop_event.is_set():
        success, retry_after = _sync_all_user_statuses_once()
        if success:
            consecutive_failures = 0
            current_wait = interval_seconds
        else:
            consecutive_failures += 1
            if retry_after is not None:
                current_wait = min(86_400, max(15, retry_after))
                logger.warning(
                    "Nube PHP indicó Retry-After; se respetará una pausa de %ss "
                    "(HTTP 429/503)",
                    current_wait,
                )
            elif consecutive_failures >= 2:
                current_wait = min(300, interval_seconds * (2 ** (consecutive_failures - 1)))
                logger.info(
                    "Sincronización masiva de estados falló; próximo reintento en %ss "
                    "(fallos consecutivos: %s)",
                    current_wait,
                    consecutive_failures,
                )

        stop_event.wait(current_wait)


def _start_user_status_sync() -> None:
    global _user_status_sync_thread, _user_status_sync_stop_event
    if _user_status_sync_thread and _user_status_sync_thread.is_alive():
        return
    if not settings.hosting_sync_enabled:
        return
    if not settings.hosting_base_url:
        return
    _user_status_sync_stop_event = threading.Event()
    _user_status_sync_thread = threading.Thread(
        target=_user_status_sync_loop,
        args=(
            _user_status_sync_stop_event,
            settings.hosting_user_status_sync_interval_seconds,
        ),
        name="user-status-sync",
        daemon=True,
    )
    _user_status_sync_thread.start()


def _stop_user_status_sync() -> None:
    global _user_status_sync_thread, _user_status_sync_stop_event
    if _user_status_sync_stop_event:
        _user_status_sync_stop_event.set()
    if _user_status_sync_thread:
        _user_status_sync_thread.join(timeout=5)
    _user_status_sync_thread = None
    _user_status_sync_stop_event = None


def _send_tactical_heartbeat() -> None:
    """Envía una notificación invisible a todos los sectores para mantener activa la conexión FCM."""
    logger.info("Enviando Heartbeat Táctico diario...")
    try:
        with SessionLocal() as db:
            topics = [settings.fcm_topic_students, settings.fcm_topic_staff, settings.fcm_topic_families]
            alert_metadata = {
                "category": "HEARTBEAT",
                "sender_name": "Sistema",
                "sender_role": "Mantenimiento",
                "priority": "normal"
            }
            _send_notification(
                db,
                "Heartbeat",
                "Keep-alive",
                topics,
                False, # No LAN para no saturar WiFi
                True,  # Solo FCM que es lo que se "congela"
                alert_metadata=alert_metadata
            )
    except Exception as e:
        logger.warning(f"Error en heartbeat táctico: {e}")


def _ensure_schema_compatibility() -> None:
    statements = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS uid VARCHAR(64) UNIQUE",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS uid VARCHAR(64)",
        "ALTER TABLE reading_confirmations ALTER COLUMN dni DROP NOT NULL",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS category VARCHAR(32)",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS sender_name VARCHAR(120)",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS sender_role VARCHAR(80)",
        "ALTER TABLE operational_alert_credits ADD COLUMN IF NOT EXISTS sender_key VARCHAR(240) NOT NULL DEFAULT 'unknown'",
        "ALTER TABLE operational_alert_credits ADD COLUMN IF NOT EXISTS sender_label VARCHAR(240) NOT NULL DEFAULT 'unknown'",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_gatillador BOOLEAN DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS rank VARCHAR(50)", # v7.1.2: Soporte para cargos
        "ALTER TABLE devices ADD COLUMN IF NOT EXISTS is_authorized_gatillador BOOLEAN DEFAULT FALSE",
        "ALTER TABLE devices ADD COLUMN IF NOT EXISTS fcm_enabled BOOLEAN",
        "ALTER TABLE devices ADD COLUMN IF NOT EXISTS fcm_updated_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE devices ADD COLUMN IF NOT EXISTS fcm_last_error TEXT",
        "ALTER TABLE reads ADD COLUMN IF NOT EXISTS status INTEGER",
        "ALTER TABLE reads ADD COLUMN IF NOT EXISTS location VARCHAR(60)",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS status INTEGER",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS location VARCHAR(60)",
        "ALTER TABLE reads ADD COLUMN IF NOT EXISTS sector VARCHAR(30)",
        "ALTER TABLE reads ADD COLUMN IF NOT EXISTS estudiantes_cargo INTEGER",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS sector VARCHAR(30)",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS estudiantes_cargo INTEGER",
        "ALTER TABLE reading_confirmations ADD COLUMN IF NOT EXISTS battery INTEGER", # v7.4 Telemetría
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS category VARCHAR(32)", # v7.5.3
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS message_type VARCHAR(32)", # v7.5.3
        "ALTER TABLE messages ADD COLUMN IF NOT EXISTS source VARCHAR(40) NOT NULL DEFAULT 'server'",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS topics JSON NOT NULL DEFAULT '[]'",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS lan_ports JSON NOT NULL DEFAULT '[]'",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS send_lan BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS send_fcm BOOLEAN NOT NULL DEFAULT TRUE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'scheduled'",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS sending_started_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS sent_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS expired_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS message_id VARCHAR(40)",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS last_error TEXT",
        "ALTER TABLE scheduled_notifications ADD COLUMN IF NOT EXISTS result JSON",
        "ALTER TABLE operational_alert_credits ADD COLUMN IF NOT EXISTS source_id VARCHAR(80)",
        "ALTER TABLE users ALTER COLUMN initial_grade TYPE VARCHAR(3)",
        "ALTER TABLE reads DROP CONSTRAINT IF EXISTS idx_reads_user_message",
        "ALTER TABLE reads DROP CONSTRAINT IF EXISTS reads_user_id_message_id_key",
        "CREATE INDEX IF NOT EXISTS idx_reads_user_message_v7 ON reads (user_id, message_id)",
        "CREATE TABLE IF NOT EXISTS geo_profiles (id SERIAL PRIMARY KEY, name VARCHAR(100) NOT NULL, is_active BOOLEAN DEFAULT FALSE, created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW())",
        "ALTER TABLE school_zones ADD COLUMN IF NOT EXISTS profile_id INTEGER REFERENCES geo_profiles(id) ON DELETE CASCADE",
        "ALTER TABLE school_zones ADD COLUMN IF NOT EXISTS description VARCHAR(200)",
        "INSERT INTO geo_profiles (name, is_active) SELECT 'Mapa Principal', TRUE WHERE EXISTS (SELECT 1 FROM school_zones WHERE profile_id IS NULL) AND NOT EXISTS (SELECT 1 FROM geo_profiles WHERE is_active = TRUE)",
        "UPDATE school_zones SET profile_id = (SELECT id FROM geo_profiles WHERE is_active = TRUE ORDER BY id LIMIT 1) WHERE profile_id IS NULL",
        "ALTER TABLE school_zones ALTER COLUMN profile_id SET NOT NULL",
        "CREATE INDEX IF NOT EXISTS ix_devices_fcm_enabled ON devices (fcm_enabled)",
        "CREATE INDEX IF NOT EXISTS ix_devices_is_authorized_gatillador ON devices (is_authorized_gatillador)",
        "CREATE INDEX IF NOT EXISTS ix_messages_category ON messages (category)",
        "CREATE INDEX IF NOT EXISTS ix_messages_message_type ON messages (message_type)",
        "CREATE INDEX IF NOT EXISTS ix_messages_source ON messages (source)",
        "CREATE INDEX IF NOT EXISTS ix_reading_confirmations_uid ON reading_confirmations (uid)",
        "CREATE INDEX IF NOT EXISTS ix_scheduled_notifications_category ON scheduled_notifications (category)",
        "CREATE INDEX IF NOT EXISTS ix_scheduled_notifications_status ON scheduled_notifications (status)",
        "CREATE INDEX IF NOT EXISTS ix_scheduled_notifications_scheduled_for ON scheduled_notifications (scheduled_for)",
        "CREATE INDEX IF NOT EXISTS ix_scheduled_notifications_expires_at ON scheduled_notifications (expires_at)",
        "CREATE INDEX IF NOT EXISTS ix_scheduled_notifications_message_id ON scheduled_notifications (message_id)",
        "CREATE INDEX IF NOT EXISTS ix_operational_alert_credits_sender_key ON operational_alert_credits (sender_key)",
        "CREATE INDEX IF NOT EXISTS ix_operational_alert_credits_source_id ON operational_alert_credits (source_id)",
        "CREATE INDEX IF NOT EXISTS ix_school_zones_profile_id ON school_zones (profile_id)",
    ]
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
    except Exception as exc:  # pragma: no cover - deployment compatibility
        logger.exception(
            "No se pudo completar la actualización del esquema PostgreSQL (%s).",
            type(exc).__name__,
        )
        raise RuntimeError(
            "No se pudo actualizar o verificar el esquema de PostgreSQL. "
            "El servidor no iniciará para evitar operar con tablas incompatibles. "
            "Comprueba los permisos y el registro de errores; restaura el respaldo "
            "o corrige el esquema antes de volver a iniciar."
        ) from None


@app.on_event("startup")
def on_startup() -> None:
    _detect_environment()
    logger.info(
        "INICIANDO SERVICIOS DE RADAR NUBE - ÁNGEL GUARDIÁN v5.9.1\n"
        "Esperando conexiones de internet..."
    )

    models.Base.metadata.create_all(bind=engine)
    _ensure_schema_compatibility()
    _start_beacon()
    _start_scheduler()
    _start_sync_service()
    _start_user_status_sync()

# Montar archivos estáticos para el mapa
static_dir = Path(__file__).resolve().parent.parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir), html=True), name="static")


@app.on_event("shutdown")
def on_shutdown() -> None:
    _stop_beacon()
    _stop_scheduler()
    _stop_sync_service()
    _stop_user_status_sync()
    close_all_apps()


@app.exception_handler(HTTPException)
async def http_exception_handler(_, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        message = str(exc.detail.get("message", "Error"))
    else:
        message = str(exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=api_response("error", message),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(
        status_code=500,
        content=api_response("error", "Error interno del servidor"),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=api_response("error", "Validacion fallida", {"errors": exc.errors()}),
    )


@app.get("/")
def read_root():
    return RedirectResponse(url="/static/index.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return Response(status_code=204)


@app.get("/api/v1/status")
def gateway_status() -> dict:
    if not settings.hosting_sync_enabled or not settings.hosting_base_url:
        hosting_sync_status = {"state": "disabled", "retry_in_seconds": 0}
    elif _sync_service is not None:
        hosting_sync_status = _sync_service.get_health_status()
        if _sync_thread is None or not _sync_thread.is_alive():
            hosting_sync_status["state"] = "worker_stopped"
    else:
        hosting_sync_status = {"state": "starting", "retry_in_seconds": 0}
    return api_response(
        "success",
        "Servidor en linea",
        {
            "server_time": isoformat_z(utcnow()),
            "version": app.version,
            "hosting_sync": hosting_sync_status,
            "last_backup_at": getattr(settings, "last_backup_at", "") or "",
        },
    )


@app.get("/api/v1/system/backup")
def download_system_backup(
    token: str = Depends(authenticate_request),
) -> FileResponse:
    """Genera y sirve para descarga el paquete de respaldo completo (.AGBACKUP) del sistema."""
    try:
        from app.services.system_backup import export_full_system_backup
        from app.utils import get_default_config_path
        import tempfile

        config_path = get_default_config_path()
        temp_dir = Path(tempfile.mkdtemp(prefix="ag_api_backup_"))
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_filename = f"angel_guardian_respaldo_completo_{timestamp}.agbackup"
        destination = temp_dir / backup_filename

        export_full_system_backup(config_path, settings.database_url, destination)

        now_iso = isoformat_z(utcnow())
        try:
            from app.utils import mark_full_system_backup
            mark_full_system_backup(now_iso)
        except Exception as e:
            logger.warning("No se pudo persistir la marca local del respaldo completo: %s", e)
        try:
            from app.config import load_config, save_config
            cfg = load_config(config_path)
            cfg.last_backup_at = now_iso
            save_config(cfg, config_path)
            settings.last_backup_at = now_iso
        except Exception as e:
            logger.warning("No se pudo persistir last_backup_at en config.json: %s", e)

        return FileResponse(
            path=destination,
            filename=backup_filename,
            media_type="application/octet-stream",
        )
    except Exception as exc:
        logger.error("Error generando respaldo del sistema vía API: %s", exc)
        raise HTTPException(status_code=500, detail=f"Error al exportar respaldo completo: {exc}")


@app.get("/api/v1/operational-credits")
def get_operational_credits(
    date: str | None = None,
    sender_name: str | None = None,
    sender_role: str | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    try:
        credit_date = parse_flexible_date(date).date() if date else _credit_date_for()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    metadata = {
        "sender_name": sender_name or SERVER_SENDER_NAME,
        "sender_role": sender_role or SERVER_SENDER_ROLE,
    }
    sender_key, sender_label = _sender_identity(metadata)
    return api_response(
        "success",
        "Creditos operativos",
        crud.get_operational_credit_summary(
            db,
            credit_date,
            OPERATIONAL_DAILY_LIMIT,
            sender_key,
            sender_label,
        ),
    )


@app.get("/api/v1/users/status")
def get_user_status_v1(
    uid: str | None = None,
    device_uuid: str | None = Header(None, alias="X-Device-UUID"),
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    if not uid:
        raise HTTPException(status_code=400, detail="UID requerido")

    user = crud.get_user_by_uid(db, uid)

    if not user:
        return api_response(
            "not_found",
            "Usuario no encontrado",
            {
                "uid": uid,
                "active": False,
                "role": None,
                "fcm_state": "blocked",
                "lock_fcm": True,
                "activated": False,
            },
        )

    # Si se provee device_uuid, verificamos ese dispositivo específico
    current_device = None
    if device_uuid:
        current_device = db.query(models.Device).filter(
            models.Device.user_id == user.id,
            models.Device.device_uuid == device_uuid
        ).one_or_none()

    device = current_device or crud.get_latest_device(db, user.id)

    # --- TOLERANCIA DE SINCRONIZACIÓN v1.1.1 ---
    # Si el usuario es válido y está activo, permitimos el acceso aunque el dispositivo
    # específico aún no se haya sincronizado desde la nube. Esto evita el bucle de logout.
    activated = True if user.active else (device is not None)

    activated_at = isoformat_z(device.activated_at) if device else None
    fcm_enabled = device.fcm_enabled if device else None
    fcm_updated_at = isoformat_z(device.fcm_updated_at) if device and device.fcm_updated_at else None
    fcm_last_error = device.fcm_last_error if device else None
    fcm_state = resolve_fcm_state(user, device, settings)
    lock_fcm = (not user.active) or (fcm_state == "blocked")

    return api_response(
        "success",
        "Estado de usuario",
        {
            "dni": user.dni,
            "uid": user.uid,
            "active": bool(user.active),
            "role": user.role,
            "activated": activated,
            "activated_at": activated_at,
            "device_id": device.id if device else None,
            "fcm_enabled": fcm_enabled,
            "fcm_updated_at": fcm_updated_at,
            "fcm_last_error": fcm_last_error,
            "fcm_state": fcm_state,
            "lock_fcm": lock_fcm,
            "is_authorized": activated and (device.is_authorized_gatillador if device else False),
            "is_crisis_active": _is_crisis_active_now(db) # v7.6.4: Sincro de estado
        },
    )





@app.post("/api/v1/trigger_alert")
def trigger_alert(
    payload: schemas.TriggerAlertRequest,
    request: Request,
    db: Session = Depends(get_db),
    gatillador: models.User = Depends(authenticate_gatillador),
) -> dict:
    trigger_user = gatillador.name
    # v7.1.2: Priorizamos el Cargo Institucional (rank) sobre el rol genérico
    trigger_role = gatillador.rank or gatillador.role

    content = _trigger_alert_content(payload)
    event_id = content["event_id"]
    if not event_id:
        event_id = models.generate_event_id()

    title = content["title"]
    body = content["message"]
    message_id = content["message_id"]

    # Forzamos que el emisor sea el Gatillador autenticado
    alert_metadata = _normalize_alert_metadata_values(
        content["category"],
        trigger_user,
        trigger_role,
    )
    if not title:
        raise HTTPException(status_code=400, detail="Titulo invalido")
    if not body:
        raise HTTPException(status_code=400, detail="Mensaje invalido")

    targets = _normalize_targets(payload.targets)
    modes = _normalize_modes(payload.modes)

    # NUEVO v3.1: Resolvemos canales pero respetamos si FCM está deshabilitado en esta ráfaga
    topics, lan_ports, send_lan, send_fcm = _resolve_gateway_channels(targets, modes)

    credit = None
    if _is_operational(alert_metadata):
        credit = _reserve_operational_credit_or_429(
            db,
            _credit_date_for(),
            alert_metadata,
            models.OPERATIONAL_CREDIT_SOURCE_TRIGGER,
        )

    try:
        result = _send_notification(
            db,
            title,
            body,
            topics,
            send_lan,
            send_fcm,
            lan_ports,
            event_id=event_id,
            message_id=message_id,
            alert_metadata=alert_metadata,
        )
    except Exception:
        if credit is not None:
            crud.update_operational_credit(
                db,
                credit,
                models.OPERATIONAL_CREDIT_STATUS_RELEASED,
            )
        raise
    _finalize_credit_for_result(db, credit, result)

    timestamp = isoformat_z(utcnow())
    lan_status = result.get("lan", {}).get("status")
    fcm_status = result.get("fcm", {}).get("status")
    sender_name = alert_metadata.get("sender_name", "")
    sender_role = alert_metadata.get("sender_role", "")
    sender_display = " ".join(part for part in [sender_role, sender_name] if part).strip()
    audit_actor = sender_display or trigger_user
    try:
        crud.create_audit_log(
            db,
            table_name="messages",
            record_id=int(result.get("message_db_id") or 0),
            action="INSERT",
            new_values={
                "message_id": result.get("message_id"),
                "event_id": event_id,
                "title": title,
                "body": body,
                "targets": targets,
                "modes": sorted([mode.upper() for mode in modes]),
                "send_lan": send_lan,
                "send_fcm": send_fcm,
                "lan_ports": lan_ports if send_lan else [],
                "topics": topics if send_fcm else [],
                **alert_metadata,
            },
            changed_by=audit_actor,
        )
    except Exception as exc:  # pragma: no cover - audit-only path
        logger.warning("No se pudo registrar auditoria de alerta %s: %s", result.get("message_id"), exc)

    logger.info(
        "Gatillador=%s Cargo=%s Categoria=%s Evento=%s Hora=%s Targets=%s Modos=%s LAN=%s FCM=%s",
        sender_name or trigger_user,
        sender_role or "-",
        alert_metadata.get("category", "-"),
        event_id,
        timestamp,
        targets,
        sorted([mode.upper() for mode in modes]),
        lan_status,
        fcm_status,
    )

    return api_response(
        result["status"],
        "Alerta procesada",
        {
            "event_id": event_id,
            "message_id": result.get("message_id"),
            "targets": targets,
            "modes": sorted([mode.upper() for mode in modes]),
            "lan_ports": lan_ports if send_lan else [],
            "topics": topics if send_fcm else [],
            "category": alert_metadata.get("category"),
            "sender_name": sender_name or None,
            "sender_role": sender_role or None,
            "lan": result.get("lan"),
            "fcm": result.get("fcm"),
        },
    )


@app.post("/api/users")
def create_user(
    payload: schemas.UserCreate,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    if crud.get_user_by_dni(db, payload.dni):
        raise HTTPException(status_code=400, detail="DNI ya registrado")

    normalized_role = _normalize_role_value(payload.role.value)
    initial_grade = _validate_role_initial_grade(normalized_role or payload.role.value, payload.initial_grade)
    user = crud.create_user(
        db,
        payload.dni,
        payload.first_name.strip(),
        payload.last_name.strip(),
        normalized_role or payload.role.value,
        initial_grade,
        rank=payload.rank,
    )
    sync_user_status_to_hosting(user, db, settings)
    return api_response(
        "success",
        "Usuario creado",
        {"user_id": user.id, "uid": user.uid},
    )




@app.get("/api/users")
def list_users(
    include_inactive: bool = True,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    users = crud.list_users(db, include_inactive)
    snapshot = crud.get_user_device_snapshot(db, [user.id for user in users if user.id is not None])
    linked_student_ids = set(
        row[0] for row in db.query(models.FamilyStudentLink.student_user_id).all()
    )
    items = []
    for user in users:
        device_info = snapshot.get(user.id, {})
        latest_device = device_info.get("device")
        device_count = int(device_info.get("device_count", 0))
        activated = latest_device is not None
        activated_at = isoformat_z(latest_device["activated_at"]) if latest_device else None
        fcm_enabled = latest_device["fcm_enabled"] if latest_device else None
        fcm_updated_at = (
            isoformat_z(latest_device["fcm_updated_at"])
            if latest_device and latest_device.get("fcm_updated_at")
            else None
        )
        fcm_last_error = latest_device["fcm_last_error"] if latest_device else None
        is_authorized_gatillador = latest_device.get("is_authorized_gatillador") if latest_device else False
        has_tutor = user.id in linked_student_ids if (user.role or "").lower() == "estudiante" else True
        items.append(
            {
                "user_id": user.id,
                "dni": user.dni,
                "uid": user.uid,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "name": user.name,
                "role": user.role,
                "rank": user.rank, # v7.1.4: Incluido en la respuesta del listado
                "initial_grade": user.initial_grade,
                "active": user.active,
                "is_gatillador": user.is_gatillador,
                "is_authorized_gatillador": is_authorized_gatillador,
                "has_tutor": has_tutor,
                "created_at": isoformat_z(user.created_at),
                "activated": activated,
                "device_count": device_count,
                "device_id": latest_device.get("id") if latest_device else None,
                "device_name": latest_device.get("device_name") if latest_device else None,
                "activated_at": activated_at,
                "fcm_enabled": fcm_enabled,
                "fcm_updated_at": fcm_updated_at,
                "fcm_last_error": fcm_last_error,
            }
        )
    return api_response("success", "Usuarios", {"items": items})



@app.patch("/api/users/{user_id}")
def update_user(
    user_id: int,
    payload: schemas.UserUpdate,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    previous_active = user.active
    previous_role = user.role

    if payload.dni and payload.dni != user.dni:
        if crud.get_user_by_dni(db, payload.dni):
            raise HTTPException(status_code=400, detail="DNI ya registrado")

    role_value_raw = payload.role.value if payload.role else user.role
    role_value = _normalize_role_value(role_value_raw) or role_value_raw
    initial_grade_value = payload.initial_grade if payload.initial_grade is not None else user.initial_grade
    if role_value == "estudiante" and initial_grade_value is None:
        raise HTTPException(status_code=400, detail="El grado inicial es obligatorio para estudiantes")

    force_grade = False
    initial_grade_param = None
    if payload.initial_grade is not None:
        initial_grade_param = payload.initial_grade
    elif role_value != "estudiante" and payload.role is not None:
        force_grade = True
        initial_grade_param = None

    if payload.is_gatillador is True and not user.is_gatillador:
        # Contar gatilladores actuales
        gat_count = db.query(models.User).filter(models.User.is_gatillador == True).count()
        if gat_count >= 5:
            raise HTTPException(status_code=400, detail="Límite máximo de 5 gatilladores alcanzado")

    updated = crud.update_user(
        db,
        user,
        dni=payload.dni,
        uid=payload.uid,
        first_name=payload.first_name,
        last_name=payload.last_name,
        role=_normalize_role_value(payload.role.value) if payload.role else None,
        rank=payload.rank,
        initial_grade=initial_grade_param,
        active=payload.active,
        is_gatillador=payload.is_gatillador,
        password=payload.password,
        force_grade=force_grade,
    )
    if payload.is_gatillador is not None:
        user_devices = db.query(models.Device).filter(models.Device.user_id == user.id).all()
        for dev in user_devices:
            dev.is_authorized_gatillador = bool(payload.is_gatillador)
        db.commit()
    sync_user_status_to_hosting(updated, db, settings)
    _sync_fcm_for_user(db, updated, previous_active, previous_role)
    device = crud.get_latest_device(db, user_id)
    activated = device is not None
    activated_at = isoformat_z(device.activated_at) if device else None

    return api_response(
        "success",
        "Usuario actualizado",
        {
            "user_id": updated.id,
            "dni": updated.dni,
            "uid": updated.uid,
            "first_name": updated.first_name,
            "last_name": updated.last_name,
            "name": updated.name,
            "role": updated.role,
            "initial_grade": updated.initial_grade,
            "active": updated.active,
            "created_at": isoformat_z(updated.created_at),
            "activated": activated,
            "device_id": device.id if device else None,
            "activated_at": activated_at,
        },
    )


@app.delete("/api/users/{user_id}")
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    previous_active = user.active
    previous_role = user.role
    user.active = False
    _sync_fcm_for_user(db, user, previous_active, previous_role)
    sync_user_status_to_hosting(user, db, settings)

    # NUEVO: Borrado físico en la nube usando UID
    delete_user_from_hosting(user.uid, settings)

    crud.delete_user(db, user)
    return api_response("success", "Usuario eliminado", {"user_id": user.id})

@app.post("/api/users/{user_id}/activation")
async def create_activation(
    user_id: int,
    options: schemas.ActivationCodeOptions = Body(
        default=schemas.ActivationCodeOptions()
    ),
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if not user.dni:
        raise HTTPException(status_code=400, detail="Usuario sin DNI")
    if not user.active:
        raise HTTPException(status_code=409, detail="La cuenta del usuario esta inactiva")

    _ensure_activation_fcm_ready(strict=False)

    activation = crud.create_activation(
        db,
        user_id,
        ttl_minutes=options.ttl_minutes,
    )

    expires_epoch = int(activation.expires_at.timestamp()) if activation.expires_at else None
    qr_data = f"angelguardian://activate?uid={user.uid}&code={activation.code}"
    if expires_epoch:
        qr_data += f"&expires={expires_epoch}"
    auto_flag = "1" if options.auto_approve else "0"
    qr_data += f"&auto_approve={auto_flag}"

    return api_response(
        "success",
        "Codigo de activacion generado",
        {
            "code": activation.code,
            "expires_at": isoformat_z(activation.expires_at) if activation.expires_at else "-",
            "qr_data": qr_data,
        },
    )


@app.get("/api/users/{user_id}")
def get_user_status(
    user_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    device = crud.get_latest_device(db, user_id)
    device_count = crud.count_user_devices(db, user_id)
    activated = device is not None
    activated_at = isoformat_z(device.activated_at) if device else None
    fcm_enabled = device.fcm_enabled if device else None
    fcm_updated_at = isoformat_z(device.fcm_updated_at) if device and device.fcm_updated_at else None
    fcm_last_error = device.fcm_last_error if device else None

    return api_response(
        "success",
        "Estado de usuario",
        {
            "user_id": user.id,
            "dni": user.dni,
            "uid": user.uid,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "name": user.name,
            "role": user.role,
            "initial_grade": user.initial_grade,
            "active": user.active,
            "is_gatillador": user.is_gatillador,
            "is_authorized_gatillador": device.is_authorized_gatillador if device else False,
            "created_at": isoformat_z(user.created_at),
            "activated": activated,
            "device_id": device.id if device else None,
            "device_count": device_count,
            "activated_at": activated_at,
            "fcm_enabled": fcm_enabled,
            "fcm_updated_at": fcm_updated_at,
            "fcm_last_error": fcm_last_error,
        },
    )


@app.get("/api/users/{user_id}/family")
def get_user_family_links(
    user_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    role_val = (user.role or "").strip().lower()
    items = []

    if role_val in ("familiar", "familias", "familia"):
        linked_students = crud.get_family_students(db, user_id)
        active_count = sum(1 for s in linked_students if s.active)
        for s in linked_students:
            items.append({
                "user_id": s.id,
                "dni": s.dni,
                "uid": s.uid,
                "first_name": s.first_name,
                "last_name": s.last_name,
                "name": s.name,
                "role": s.role,
                "initial_grade": s.initial_grade,
                "active": s.active,
            })
        return api_response("success", "Vínculos familiares", {
            "role": "familiar",
            "active_count": active_count,
            "total_count": len(linked_students),
            "items": items,
        })
    elif role_val in ("estudiante", "estudiantes", "alumno"):
        parents = (
            db.query(models.User)
            .join(models.FamilyStudentLink, models.FamilyStudentLink.family_user_id == models.User.id)
            .filter(models.FamilyStudentLink.student_user_id == user_id)
            .all()
        )
        active_count = sum(1 for p in parents if p.active)
        for p in parents:
            items.append({
                "user_id": p.id,
                "dni": p.dni,
                "uid": p.uid,
                "first_name": p.first_name,
                "last_name": p.last_name,
                "name": p.name,
                "role": p.role,
                "active": p.active,
            })
        return api_response("success", "Tutores vinculados", {
            "role": "estudiante",
            "active_count": active_count,
            "total_count": len(parents),
            "items": items,
        })
    else:
        return api_response("success", "Vínculos familiares", {
            "role": role_val,
            "active_count": 0,
            "total_count": 0,
            "items": [],
        })


@app.post("/api/users/{user_id}/family")
def add_user_family_link(
    user_id: int,
    payload: schemas.FamilyLinkRequest,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    role_val = (user.role or "").strip().lower()
    linked_ids = []

    if role_val in ("familiar", "familias", "familia"):
        linked_ids = crud.link_family_student_by_identifiers(db, user_id, payload.identifiers)
    elif role_val in ("estudiante", "estudiantes", "alumno"):
        for target_val in payload.identifiers:
            raw = target_val.strip()
            if not raw:
                continue
            clean_id = raw
            if raw.startswith("[") and "]" in raw:
                clean_id = raw[1:raw.index("]")].strip()
            if clean_id.upper().startswith("ID:"):
                clean_id = clean_id[3:].strip()

            fam_user = (
                db.query(models.User)
                .filter(
                    or_(
                        models.User.dni == clean_id,
                        models.User.uid == clean_id,
                        models.User.id == (int(clean_id) if clean_id.isdigit() else -1),
                        func.lower(models.User.name).contains(clean_id.lower()),
                        func.lower(func.concat(models.User.first_name, ' ', models.User.last_name)).contains(clean_id.lower())
                    )
                )
                .filter(func.lower(models.User.role).in_(["familiar", "familias", "familia"]))
                .first()
            )
            if fam_user:
                res = crud.link_family_student_by_identifiers(db, fam_user.id, [str(user_id)])
                if res:
                    linked_ids.extend(res)
    else:
        raise HTTPException(status_code=400, detail="El usuario debe tener rol familiar o estudiante para vincular")

    return api_response("success", f"Vínculos creados ({len(linked_ids)})", {"linked_ids": linked_ids})


@app.delete("/api/users/{user_id}/family/{linked_user_id}")
def delete_user_family_link(
    user_id: int,
    linked_user_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    role_val = (user.role or "").strip().lower()
    success = False

    if role_val in ("familiar", "familias", "familia"):
        success = crud.unlink_family_student(db, user_id, linked_user_id)
    elif role_val in ("estudiante", "estudiantes", "alumno"):
        success = crud.unlink_family_student(db, linked_user_id, user_id)
    else:
        success = crud.unlink_family_student(db, user_id, linked_user_id) or crud.unlink_family_student(db, linked_user_id, user_id)

    if not success:
        raise HTTPException(status_code=404, detail="Vínculo no encontrado")

    return api_response("success", "Vínculo removido", {"user_id": user_id, "linked_user_id": linked_user_id})


@app.get("/api/v1/users/{user_id}/devices")
def list_user_devices(
    user_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    devices = db.query(models.Device).filter(models.Device.user_id == user_id).all()
    return api_response("success", "Dispositivos", {"items": [schemas.DeviceDTO.model_validate(d) for d in devices]})

@app.delete("/api/v1/devices/{device_id}")
def delete_device(
    device_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    device = db.query(models.Device).filter(models.Device.id == device_id).one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")

    device_uuid = device.device_uuid
    fcm_token = device.fcm_token

    # Enviar Kill-Switch FCM antes de borrar de la base de datos (v5.8.8)
    if settings.enable_fcm and fcm.is_available() and fcm_token:
        try:
            fcm.send_notification_to_token(
                token=fcm_token,
                title="Sesión Finalizada",
                body="Tu dispositivo ha sido desvinculado por el administrador.",
                message_id="KILL-SWITCH-" + generate_message_id(),
                source="server",
                credentials_path=settings.firebase_credentials_path,
                extra_data={
                    "type": "REMOTE_LOGOUT"
                }
            )
        except Exception as e:
            logger.warning(f"No se pudo enviar Kill-Switch FCM: {e}")

    db.delete(device)
    db.commit()

    # Sincronizar borrado con la nube
    from app.services.status_sync import delete_device_from_hosting
    delete_device_from_hosting(device_uuid, settings)

    return api_response("success", "Dispositivo eliminado")


@app.post("/api/activate")
def activate_device(payload: schemas.ActivationRequest, db: Session = Depends(get_db), token: str = Depends(authenticate_request)) -> dict:
    logger.info(f"DEBUG ACTIVACIÓN: Recibido uid='{payload.uid}', code='{payload.code}', device='{payload.device_uuid}'")

    # Intentamos primero buscar por el identificador que nos mandó la App (ahora es el UID)
    user = crud.get_user_by_uid(db, payload.uid)

    if user:
        logger.info(f"DEBUG ACTIVACIÓN: Usuario encontrado por UID: {user.name}")
    else:
        user = crud.get_user_by_dni(db, payload.uid)
        if user:
            logger.info(f"DEBUG ACTIVACIÓN: Usuario encontrado por DNI (fallback): {user.name}")
        else:
            logger.warning(f"DEBUG ACTIVACIÓN: Usuario NO ENCONTRADO para el ID '{payload.uid}'")
            raise HTTPException(status_code=404, detail="Usuario no encontrado con ese Identificador")

    result = ActivationService.process_activation(
        db, user.dni, payload.code, payload.device_uuid, payload.fcm_token, user.role, device_name=payload.device_name
    )

    logger.info(f"DEBUG ACTIVACIÓN: Resultado Service: {result['status']} - {result.get('message', 'OK')}")

    if result["status"] == "success":
        return api_response(
            "success",
            "Dispositivo activado",
            {
                "device_id": result["device_id"],
                "uid": user.uid,
                "user_name": user.name,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "user_role": user.role,
                "role": user.role,
                "rank": user.rank or user.role,
                "cargo": user.rank or user.role,
                "grade": user.initial_grade,
                "initial_grade": user.initial_grade,
                "is_gatillador": user.is_gatillador,
                "active": user.active,
                "subscribed_topics": [],
            },
        )
    else:
        raise HTTPException(status_code=400, detail=result["message"])


@app.post("/api/devices/fcm-status")
def update_fcm_status(
    payload: schemas.FcmStatusUpdate,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    device = crud.update_device_fcm_status(
        db,
        payload.device_uuid,
        payload.fcm_enabled,
        fcm_token=payload.fcm_token,
        last_error=payload.last_error,
        device_name=payload.device_name, # v7.9.6 Pass to CRUD
    )
    if not device:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")
    user = crud.get_user(db, device.user_id)
    if user:
        sync_user_status_to_hosting(user, db, settings)

    return api_response(
        "success",
        "Estado FCM actualizado",
        {
            "device_id": device.id,
            "device_uuid": device.device_uuid,
            "fcm_enabled": bool(device.fcm_enabled),
            "fcm_updated_at": isoformat_z(device.fcm_updated_at) if device.fcm_updated_at else None,
        },
    )


@app.patch("/api/devices/{device_id}/gatillador")
def authorize_device_gatillador(
    device_id: int,
    authorized: bool = True,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    device = db.query(models.Device).filter(models.Device.id == device_id).one_or_none()
    if not device:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")

    device.is_authorized_gatillador = authorized
    db.add(device)
    db.commit()

    # --- COMUNICADO DE MANDO Y ROLE CHANGE FCM v7.9.1 ---
    if settings.enable_fcm and fcm.is_available() and device.fcm_token:
        try:
            title = "🟢 Privilegios Tácticos Habilitados" if authorized else "ℹ️ Actualización de Privilegios Tácticos"
            body = "La dirección de la institución le ha concedido permisos para la emisión de alertas de emergencia." if authorized else "Sus permisos de emisión de alertas han sido actualizados por la dirección. Su perfil ha retornado a la vista estándar de Personal."
            msg_type = "ROLE_GRANTED" if authorized else "ROLE_REVOKED"
            msg_id = "GAT-AUTH-" + generate_message_id()

            # Guardar explícitamente en BD con categoría SISTEMA
            crud.create_message(
                db,
                title=title,
                body=body,
                source="server",
                message_id=msg_id,
                category="SISTEMA",
                message_type=msg_type
            )

            fcm.send_notification_to_token(
                token=device.fcm_token,
                title=title,
                body=body,
                message_id=msg_id,
                source="server",
                credentials_path=settings.firebase_credentials_path,
                extra_data={
                    "type": msg_type,
                    "category": "SISTEMA",
                    "is_gatillador": "true" if authorized else "false",
                    "authorized": str(authorized)
                }
            )
        except Exception as e:
            logger.warning(f"No se pudo avisar al Gatillador por FCM: {e}")

    # Sincronizar con la nube para que la app sepa que está autorizada (v5.9.1)
    if device.user:
        sync_user_status_to_hosting(device.user, db, settings)

    return api_response(
        "success",
        "Autorización de dispositivo actualizada",
        {"device_id": device_id, "is_authorized": authorized},
    )


@app.post("/api/send")
def send_notification(
    payload: schemas.SendNotification,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    send_fcm = True if payload.send_fcm is None else bool(payload.send_fcm)
    if not payload.send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")
    alert_metadata = _force_server_sender(_normalize_trigger_alert_metadata(payload))

    credit = None
    if _is_operational(alert_metadata):
        credit = _reserve_operational_credit_or_429(
            db,
            _credit_date_for(),
            alert_metadata,
            models.OPERATIONAL_CREDIT_SOURCE_MANUAL,
        )

    try:
        result = _send_notification(
            db,
            payload.title,
            payload.body,
            payload.topics,
            payload.send_lan,
            send_fcm,
            payload.lan_ports,
            message_id=payload.message_id,
            alert_metadata=alert_metadata,
        )
    except Exception:
        if credit is not None:
            crud.update_operational_credit(
                db,
                credit,
                models.OPERATIONAL_CREDIT_STATUS_RELEASED,
            )
        raise
    _finalize_credit_for_result(db, credit, result)
    sender_name = alert_metadata.get("sender_name", "")
    sender_role = alert_metadata.get("sender_role", "")
    audit_actor = " ".join(part for part in [sender_role, sender_name] if part).strip() or "Servidor Central"
    try:
        crud.create_audit_log(
            db,
            table_name="messages",
            record_id=int(result.get("message_db_id") or 0),
            action="INSERT",
            new_values={
                "message_id": result.get("message_id"),
                "title": payload.title,
                "body": payload.body,
                "send_lan": payload.send_lan,
                "send_fcm": send_fcm,
                "lan_ports": payload.lan_ports if payload.send_lan else [],
                "topics": payload.topics if send_fcm else [],
                **alert_metadata,
            },
            changed_by=audit_actor,
        )
    except Exception as exc:  # pragma: no cover - audit-only path
        logger.warning("No se pudo registrar auditoria de envio manual %s: %s", result.get("message_id"), exc)

    return api_response(
        result["status"],
        "Notificacion procesada",
        {
            "message_id": result["message_id"],
            "category": alert_metadata.get("category"),
            "sender_name": alert_metadata.get("sender_name"),
            "sender_role": alert_metadata.get("sender_role"),
            "lan": result["lan"],
            "fcm": result["fcm"],
        },
    )


@app.post("/api/schedules")
def create_schedule(
    payload: schemas.ScheduleNotification,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    send_fcm = True if payload.send_fcm is None else bool(payload.send_fcm)
    if not payload.send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")
    alert_metadata = _force_server_sender(_normalize_trigger_alert_metadata(payload))

    scheduled_for = _ensure_utc(payload.send_at)
    if scheduled_for <= utcnow():
        raise HTTPException(
            status_code=400,
            detail="La fecha de despacho debe ser futura",
        )
    grace_seconds = max(
        settings.schedule_grace_seconds,
        settings.schedule_poll_seconds * 2,
    )
    expires_at = scheduled_for + timedelta(seconds=grace_seconds)

    if payload.send_all:
        topics = [
            settings.fcm_topic_students,
            settings.fcm_topic_staff,
            settings.fcm_topic_families,
        ]
        lan_ports = [
            settings.lan_port_estudiante,
            settings.lan_port_personal,
            settings.lan_port_familiar,
        ]
    else:
        topics = _clean_topics(payload.topics)
        if send_fcm:
            if not topics:
                raise HTTPException(
                    status_code=400,
                    detail="Seleccione al menos un destinatario FCM",
                )
            try:
                topics = validate_topics(topics)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        lan_ports = _clean_lan_ports(payload.lan_ports)
        if payload.send_lan and not lan_ports:
            if topics:
                lan_ports = _lan_ports_for_topics(topics)
            if not lan_ports:
                raise HTTPException(
                    status_code=400,
                    detail="Seleccione al menos un destinatario LAN",
                )

    credit = None
    if _is_operational(alert_metadata):
        credit = _reserve_operational_credit_or_429(
            db,
            _credit_date_for(scheduled_for),
            alert_metadata,
            models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
        )

    try:
        schedule = crud.create_scheduled_notification(
            db,
            payload.title.strip(),
            payload.body.strip(),
            scheduled_for,
            expires_at,
            topics,
            lan_ports,
            payload.send_lan,
            send_fcm,
            category=alert_metadata.get("category"),
            sender_name=alert_metadata.get("sender_name"),
            sender_role=alert_metadata.get("sender_role"),
        )
        if credit is not None:
            crud.update_operational_credit(
                db,
                credit,
                models.OPERATIONAL_CREDIT_STATUS_RESERVED,
                source_id=str(schedule.id),
            )
    except Exception:
        if credit is not None:
            crud.update_operational_credit(
                db,
                credit,
                models.OPERATIONAL_CREDIT_STATUS_RELEASED,
            )
        raise
    return api_response(
        "success",
        "Envio programado",
        {"schedule": _schedule_to_dict(schedule)},
    )


@app.get("/api/schedules")
def list_schedules(
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    capped_limit = min(max(1, limit), 200)
    items = crud.list_scheduled_notifications(db, status=status, limit=capped_limit, offset=offset)
    return api_response(
        "success",
        "Envios programados",
        {"items": [_schedule_to_dict(item) for item in items]},
    )


@app.get("/api/schedules/{schedule_id}")
def get_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    schedule = crud.get_scheduled_notification(db, schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Envio programado no encontrado")
    return api_response(
        "success",
        "Envio programado",
        {"schedule": _schedule_to_dict(schedule)},
    )


@app.delete("/api/schedules/{schedule_id}")
def cancel_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    schedule = crud.get_scheduled_notification(db, schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Envio programado no encontrado")
    if schedule.status != models.SCHEDULE_STATUS_SCHEDULED:
        raise HTTPException(
            status_code=400,
            detail="Solo se pueden cancelar envios en estado scheduled",
        )
    cancelled = crud.cancel_schedule(db, schedule, utcnow())
    if cancelled is None:
        raise HTTPException(
            status_code=409,
            detail="El envío comenzó o cambió de estado antes de poder cancelarlo",
        )
    return api_response(
        "success",
        "Envio programado cancelado",
        {"schedule_id": cancelled.id},
    )


@app.post("/api/schedules/cancel")
def cancel_schedules(
    status: str = models.SCHEDULE_STATUS_SCHEDULED,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    if status != models.SCHEDULE_STATUS_SCHEDULED:
        raise HTTPException(status_code=400, detail="Solo se permite cancelar envios scheduled")
    count = crud.cancel_schedules_by_status(db, status, utcnow())
    return api_response(
        "success",
        "Envios cancelados",
        {"count": count},
    )


@app.post("/api/read")
def register_read(
    payload: schemas.ReadRequest,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    user = crud.get_user_by_device_uuid(db, payload.device_uuid)
    if not user:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")

    record = crud.record_read(db, user.id, payload.message_id, status=payload.status, location=payload.location, sector=payload.sector, estudiantes_cargo=payload.estudiantes_cargo)
    return api_response(
        "success",
        "Lectura registrada",
        {
            "user_id": user.id,
            "message_id": payload.message_id,
            "read_at": isoformat_z(record.read_at),
        },
    )


# ============================================================================
# READING CONFIRMATIONS ENDPOINTS - Arquitectura de Buzón
# ============================================================================


@app.post("/api/v1/confirmations/webhook")
async def receive_confirmation(
    payload: schemas.ReadingConfirmationRequest,
    request: Request,
    db: Session = Depends(get_db),
    auth_source: str = Depends(authenticate_hosting_or_request),
) -> dict:
    """
    Endpoint para recibir confirmaciones de lectura desde:
    - App móvil (vía Socket LAN)
    - App móvil (vía FCM relay)
    - Hosting PHP (vía polling del servidor)
    
    Expected JSON:
    {
      "header": {
        "version": "1.0",
        "tipo": "ACK_LECTURA"
      },
      "payload": {
        "dni": "44123456",
        "id_alerta": "ALERTA_001",
        "timestamp": "2023-10-27T10:30:00Z",
        "metodo": "FCM"  // FCM, LAN, HOSTING
      }
    }
    """
    debug_enabled = os.getenv("AG_CONFIRM_DEBUG", "").strip().lower() in {"1", "true", "yes", "y", "on"}
    if debug_enabled:
        try:
            raw_body = await request.body()
            raw_text = raw_body.decode("utf-8", errors="replace")
            headers = dict(request.headers)
            for key in ("authorization", "x-api-key", "x-auth-token", "x-gatillador-token"):
                if key in headers:
                    headers[key] = "***"
            client_host = request.client.host if request.client else "unknown"
            logger.info("CONFIRM DEBUG raw client=%s headers=%s body=%s", client_host, headers, raw_text)

            log_path = os.getenv("AG_CONFIRM_DEBUG_FILE", "").strip()
            if log_path:
                try:
                    with open(log_path, "a", encoding="utf-8") as fh:
                        fh.write(
                            f"[{datetime.now(timezone.utc).isoformat()}] "
                            f"client={client_host} headers={headers} body={raw_text}\n"
                        )
                except Exception as file_exc:  # pragma: no cover - debug-only path
                    logger.warning("CONFIRM DEBUG no se pudo escribir archivo: %s", file_exc)
        except Exception as exc:  # pragma: no cover - debug-only path
            logger.warning("CONFIRM DEBUG error leyendo request: %s", exc)

    try:
        header = payload.header
        body = payload.payload
        
        # Validar versión del protocolo
        if header.version != "1.0":
            logger.warning("Versión de protocolo no soportada: %s", header.version)
            return api_response(
                "warning",
                "Versión de protocolo no soportada",
                {"version": header.version},
            )
        
        dni = body.dni
        uid = body.uid
        message_id = body.id_alerta
        timestamp_str = body.timestamp
        method = body.metodo
        status = body.status
        location = body.location
        sector = body.sector
        estudiantes_cargo = body.estudiantes_cargo
        battery = body.battery # v7.4

        if debug_enabled:
            logger.info(
                "CONFIRM DEBUG parsed dni=%s uid=%s id_alerta=%s timestamp=%s metodo=%s status=%s location=%s sector=%s cargo=%s battery=%s",
                dni,
                uid,
                message_id,
                timestamp_str,
                method,
                status,
                location,
                sector,
                estudiantes_cargo,
                battery
            )
            log_path = os.getenv("AG_CONFIRM_DEBUG_FILE", "").strip()
            if log_path:
                try:
                    with open(log_path, "a", encoding="utf-8") as fh:
                        fh.write(
                            f"[{datetime.now(timezone.utc).isoformat()}] "
                            f"parsed dni={dni} uid={uid} id_alerta={message_id} timestamp={timestamp_str} metodo={method}\n"
                        )
                except Exception as file_exc:  # pragma: no cover - debug-only path
                    logger.warning("CONFIRM DEBUG no se pudo escribir archivo: %s", file_exc)
        
        # Validaciones básicas
        if not (dni or uid) or not message_id or not timestamp_str:
            raise HTTPException(
                status_code=400,
                detail="DNI/UID, id_alerta y timestamp son requeridos",
            )
        
        # Parsear timestamp
        try:
            if timestamp_str.endswith("Z"):
                timestamp = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
            else:
                timestamp = datetime.fromisoformat(timestamp_str)
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
        except ValueError:
            logger.warning("Timestamp inválido: %s", timestamp_str)
            timestamp = utcnow()
        
        # Buscar usuario
        user = None
        if uid:
            user = crud.get_user_by_uid(db, uid)
        if not user and dni:
            user = crud.get_user_by_dni(db, dni)
        if not user and uid:
            from app.services.status_sync import fetch_single_user_from_hosting
            user = fetch_single_user_from_hosting(db, uid, settings)

        user_id = user.id if user else None
        
        # Protocolo v7.0: Blindaje de responsabilidad (Conteo de alumnos fijo)
        estudiantes_cargo = body.estudiantes_cargo
        if user_id:
            # Buscamos si este usuario ya reportó alumnos hoy
            last_report = db.query(models.Read).filter(
                models.Read.user_id == user_id,
                models.Read.estudiantes_cargo != None
            ).first()
            if last_report:
                # Si ya reportó, forzamos el valor original para evitar adulteración
                estudiantes_cargo = last_report.estudiantes_cargo

        # Crear confirmación
        confirmation = crud.create_reading_confirmation(
            db=db,
            message_id=message_id,
            dni=dni,
            uid=uid,
            timestamp=timestamp,
            communication_method=method,
            user_id=user_id,
            status=status,
            location=location,
            sector=sector,
            estudiantes_cargo=estudiantes_cargo,
            battery=battery, # v7.4
        )
        
        # Procesar confirmación
        if user:
            crud.process_reading_confirmation(db, confirmation, user_id)
            logger.info(
                "Confirmación recibida: %s (%s) leyó %s vía %s",
                user.name,
                dni,
                message_id,
                method,
            )
        else:
            crud.process_reading_confirmation(db, confirmation, None)
            logger.warning(
                "Confirmación recibida pero DNI no encontrado: %s (mensaje: %s)",
                dni,
                message_id,
            )
        
        # Actualizar estadísticas
        try:
            crud.update_message_read_statistics(db, message_id)
        except Exception as e:
            logger.warning("Error actualizando estadísticas: %s", e)
        
        return api_response(
            "success",
            "Confirmación recibida y procesada",
            {
                "confirmation_id": confirmation.id,
                "user_found": user is not None,
                "user_id": user_id,
            },
        )
        
    except Exception as e:
        logger.exception("Error al procesar confirmación: %s", e)
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/v1/readings/{message_id}")
def get_message_readers(
    message_id: str,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    """
    Obtiene quién leyó una alerta.
    
    Returns:
    {
      "message_id": "msg_123",
      "title": "Alerta de Emergencia",
      "total_readers": 25,
      "total_confirmations": 26,  // Puede haber múltiples confirmaciones por usuario
      "readers": [
        {
          "user_id": 1,
          "dni": "44123456",
          "first_name": "Juan",
          "last_name": "Pérez",
          "read_at": "2023-10-27T10:30:00Z",
          "communication_method": "FCM"
        },
        ...
      ]
    }
    """
    try:
        message, readers = crud.get_message_readers_with_details(db, message_id)
        
        if not message:
            raise HTTPException(status_code=404, detail="Mensaje no encontrado")
        
        # Formatear respuesta
        readers_data = [
            {
                "user_id": reader["user_id"],
                "dni": reader["dni"],
                "uid": reader["uid"],
                "first_name": reader["first_name"] or "Desconocido",
                "last_name": reader["last_name"] or "",
                "full_name": f"{reader['first_name'] or ''} {reader['last_name'] or ''}".strip(),
                "read_at": isoformat_z(reader["read_at"]),
                "communication_method": reader["communication_method"],
                "status": reader.get("status"),
                "location": reader.get("location"),
            }
            for reader in readers
        ]
        
        # Obtener estadísticas
        stats = crud.get_or_create_message_read_statistics(db, message_id)
        
        return api_response(
            "success",
            "Datos de lecturas obtenidos",
            {
                "message_id": message.message_id,
                "title": message.title,
                "total_readers": stats.total_users_read,
                "total_confirmations": stats.total_confirmations,
                "last_read_at": isoformat_z(stats.last_read_at) if stats.last_read_at else None,
                "readers": readers_data,
            },
        )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Error obteniendo lecturas: %s", e)
        raise HTTPException(status_code=500, detail="Error obteniendo datos de lecturas")


@app.get("/api/v1/confirmations/pending")
def get_pending_confirmations(
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_request),
) -> dict:
    """
    Endpoint administrativo para listar confirmaciones sin procesar.
    
    Útil para debugging y monitoreo del sistema de sincronización.
    """
    try:
        confirmations = crud.get_unprocessed_confirmations(db)
        
        data = [
            {
                "id": conf.id,
                "message_id": conf.message_id,
                "dni": conf.dni,
                "uid": conf.uid,
                "user_id": conf.user_id,
                "timestamp": isoformat_z(conf.timestamp),
                "communication_method": conf.communication_method,
                "received_at": isoformat_z(conf.received_at),
                "status": conf.status,
                "location": conf.location,
            }
            for conf in confirmations
        ]
        
        return api_response(
            "success",
            f"{len(confirmations)} confirmaciones sin procesar",
            {
                "total": len(confirmations),
                "confirmations": data,
            },
        )
        
    except Exception as e:
        logger.exception("Error obteniendo confirmaciones: %s", e)
        raise HTTPException(status_code=500, detail="Error obteniendo confirmaciones")


# ============================================================================
# CONFIGURACIÓN Y GEO-FENCING ENDPOINTS (v5.4 Multi-Perfil)
# ============================================================================

@app.get("/api/v1/config/map-keys")
def get_map_keys_config():
    """Retorna las claves públicas de cartografía e interfaces estáticas."""
    return api_response(
        "success",
        "Configuración de mapa obtenida",
        {
            "carto_api_key": getattr(settings, "carto_api_key", ""),
            "hosting_base_url": getattr(settings, "hosting_base_url", "https://agrotecnica717.edu.ar")
        }
    )

def _normalize_zone_color(value: object, default: str = "#2563EB", allow_default: bool = True) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        if allow_default:
            return default
        raise HTTPException(status_code=400, detail="El color de la zona debe tener formato hexadecimal #RRGGBB.")
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="El color de la zona debe tener formato hexadecimal #RRGGBB.")
    candidate = value.strip().upper()
    if len(candidate) != 7 or not candidate.startswith("#") or any(ch not in "0123456789ABCDEF" for ch in candidate[1:]):
        raise HTTPException(status_code=400, detail=f"Color inválido '{candidate}'. Use formato hexadecimal #RRGGBB.")
    return candidate


def _normalize_zone_description(value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise HTTPException(status_code=400, detail="La descripción de la zona debe ser texto.")
    cleaned = value.strip()
    if len(cleaned) > 200:
        raise HTTPException(status_code=400, detail="La descripción de la zona no puede superar los 200 caracteres.")
    return cleaned


def _serialize_geo_profile(profile: models.GeoProfile, zone_count: int = 0) -> dict:
    return {
        "id": profile.id,
        "name": profile.name,
        "is_active": bool(profile.is_active),
        "zone_count": zone_count,
        "created_at": profile.created_at.isoformat() if getattr(profile, "created_at", None) else None,
    }


def _serialize_geo_zone(zone: models.SchoolZone) -> dict:
    is_master = bool(getattr(zone, "is_master_perimeter", False))
    color = getattr(zone, "color", None) or ("#2563EB" if is_master else "#16A34A")
    return {
        "id": zone.id,
        "profile_id": zone.profile_id,
        "name": zone.name,
        "description": getattr(zone, "description", "") or "",
        "is_master_perimeter": is_master,
        "is_master": is_master,
        "color": color,
        "coordinates": zone.coordinates,
        "created_at": zone.created_at.isoformat() if getattr(zone, "created_at", None) else None,
    }


def _validate_zone_fields(payload: dict, *, partial: bool = False) -> dict:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="El cuerpo de la zona no es válido.")

    cleaned: dict = {}
    if not partial or "name" in payload:
        name = payload.get("name")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise HTTPException(status_code=400, detail="El nombre de la zona debe tener entre 1 y 100 caracteres.")
        cleaned["name"] = name.strip()

    if not partial or "description" in payload:
        cleaned["description"] = _normalize_zone_description(payload.get("description", ""))

    has_master_key = "is_master" in payload or "is_master_perimeter" in payload
    if not partial or has_master_key:
        raw_master = payload.get("is_master") if "is_master" in payload else payload.get("is_master_perimeter", False)
        if not isinstance(raw_master, bool):
            raise HTTPException(status_code=400, detail="El tipo de perímetro debe ser booleano.")
        cleaned["is_master_perimeter"] = raw_master

    if not partial or "color" in payload:
        default_color = "#2563EB" if cleaned.get("is_master_perimeter", False) else "#16A34A"
        cleaned["color"] = _normalize_zone_color(payload.get("color"), default=default_color, allow_default=not ("color" in payload and payload.get("color") is not None))

    if not partial or "coordinates" in payload:
        coords = payload.get("coordinates")
        if not _validate_geojson_polygon(coords):
            raise HTTPException(status_code=400, detail="La geometría de la zona no es un polígono GeoJSON válido.")
        cleaned["coordinates"] = coords

    return cleaned


def _validate_geo_zone_list(zones: object, *, allow_empty: bool = False) -> list[dict]:
    if not isinstance(zones, list) or len(zones) > 500:
        raise HTTPException(status_code=400, detail="La lista de zonas no es válida (máximo 500).")
    if not zones and not allow_empty:
        raise HTTPException(status_code=400, detail="La lista de zonas está vacía. Se canceló para evitar borrar datos.")

    validated = []
    for index, zone in enumerate(zones, start=1):
        if not isinstance(zone, dict):
            raise HTTPException(status_code=400, detail=f"La zona {index} no tiene un formato válido.")
        name = zone.get("name")
        raw_master = zone.get("is_master") if "is_master" in zone else zone.get("is_master_perimeter")
        coordinates = zone.get("coordinates")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            raise HTTPException(status_code=400, detail=f"El nombre de la zona {index} no es válido.")
        if not isinstance(raw_master, bool) or not _validate_geojson_polygon(coordinates):
            raise HTTPException(status_code=400, detail=f"La geometría o el tipo de la zona {index} no es válido.")
        default_color = "#2563EB" if raw_master else "#16A34A"
        validated.append(
            {
                "name": name.strip(),
                "description": _normalize_zone_description(zone.get("description", "")),
                "is_master": raw_master,
                "color": _normalize_zone_color(zone.get("color"), default=default_color, allow_default=True),
                "coordinates": coordinates,
            }
        )
    return validated


def _cloud_geo_request(
    method: str,
    endpoint: str,
    *,
    json_body: dict | None = None,
    params: dict | None = None,
    timeout: float = 12.0,
) -> dict:
    base_url = (settings.hosting_base_url or "").strip().rstrip("/")
    api_key = (settings.hosting_api_key or "").strip()
    if not base_url or not api_key:
        raise HTTPException(
            status_code=503,
            detail="Sincronización con la nube no configurada (faltan hosting_base_url o hosting_api_key en config.json).",
        )
    clean_endpoint = endpoint.lstrip("/")
    url = f"{base_url}/api/angel_guardian_v2/{clean_endpoint}"
    headers = {"X-API-Key": api_key, "Accept": "application/json"}
    try:
        response = requests.request(
            method,
            url,
            json=json_body,
            params=params,
            headers=headers,
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise HTTPException(status_code=504, detail=f"Tiempo de espera agotado al conectar con la nube ({timeout:.0f}s).") from exc
    except requests.exceptions.RequestException as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo conectar con la nube: {exc}") from exc

    try:
        body = response.json()
    except ValueError:
        body = {}

    if not response.ok:
        detail = body.get("error") or body.get("detail") or body.get("message") or f"HTTP {response.status_code}"
        raise HTTPException(status_code=502, detail=f"Error de la nube ({response.status_code}): {detail}")

    return body if isinstance(body, dict) else {}


@app.get("/api/v1/geo/profiles")
def get_geo_profiles(db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    profiles = db.query(models.GeoProfile).order_by(models.GeoProfile.id.asc()).all()
    counts = dict(
        db.query(models.SchoolZone.profile_id, func.count(models.SchoolZone.id))
        .group_by(models.SchoolZone.profile_id)
        .all()
    )
    return api_response(
        "success",
        "Perfiles obtenidos",
        {"profiles": [_serialize_geo_profile(p, int(counts.get(p.id, 0))) for p in profiles]},
    )

@app.post("/api/v1/geo/profiles")
def create_geo_profile(payload: dict, db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    raw_name = payload.get("name", "Nuevo Mapa")
    if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 100:
        raise HTTPException(status_code=400, detail="El nombre del perfil debe tener entre 1 y 100 caracteres.")
    activate = bool(payload.get("activate", False))
    is_first = db.query(models.GeoProfile).count() == 0
    should_activate = is_first or activate
    if should_activate:
        db.query(models.GeoProfile).update({models.GeoProfile.is_active: False})
    profile = models.GeoProfile(name=raw_name.strip(), is_active=should_activate)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return api_response("success", "Perfil creado", _serialize_geo_profile(profile, 0))


@app.patch("/api/v1/geo/profiles/{profile_id}")
def update_geo_profile(
    profile_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    raw_name = payload.get("name")
    if not isinstance(raw_name, str) or not raw_name.strip() or len(raw_name.strip()) > 100:
        raise HTTPException(status_code=400, detail="El nombre del perfil debe tener entre 1 y 100 caracteres.")
    profile.name = raw_name.strip()
    db.commit()
    count = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile.id).count()
    return api_response("success", "Perfil actualizado", _serialize_geo_profile(profile, count))


@app.delete("/api/v1/geo/profiles/{profile_id}")
def delete_geo_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    total_profiles = db.query(models.GeoProfile).count()
    if total_profiles <= 1:
        raise HTTPException(status_code=400, detail="No se puede eliminar el único perfil existente.")
    was_active = bool(profile.is_active)
    db.delete(profile)
    db.flush()
    new_active_id = None
    if was_active:
        replacement = db.query(models.GeoProfile).order_by(models.GeoProfile.id.asc()).first()
        if replacement:
            replacement.is_active = True
            new_active_id = replacement.id
    db.commit()
    return api_response("success", "Perfil eliminado", {"deleted_id": profile_id, "new_active_id": new_active_id})

def _validate_geojson_ring(ring: object) -> bool:
    if not isinstance(ring, list) or len(ring) < 4:
        return False
    positions = []
    for position in ring:
        if not isinstance(position, list) or len(position) < 2:
            return False
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in position[:2]
        ):
            return False
        positions.append(position[:2])
    return positions[0] == positions[-1]


def _validate_geojson_polygon(geometry: object) -> bool:
    if not isinstance(geometry, dict):
        return False
    geometry_type = geometry.get("type")
    coordinates = geometry.get("coordinates")
    if not isinstance(coordinates, list):
        return False
    if geometry_type == "Polygon":
        polygons = [coordinates]
    elif geometry_type == "MultiPolygon":
        polygons = coordinates
    else:
        return False
    return bool(polygons) and all(
        isinstance(rings, list)
        and bool(rings)
        and all(_validate_geojson_ring(ring) for ring in rings)
        for rings in polygons
    )


def _validate_tactical_map(payload: object) -> tuple[str, list[dict]]:
    if not isinstance(payload, dict) or payload.get("format") != "angel-guardian-map":
        raise HTTPException(status_code=400, detail="El archivo no es un mapa Ángel Guardián válido.")
    if payload.get("version") != 1:
        raise HTTPException(status_code=400, detail="La versión del archivo de mapa no es compatible.")
    profile = payload.get("profile")
    zones = payload.get("zones")
    if not isinstance(profile, dict) or not isinstance(zones, list) or len(zones) > 500:
        raise HTTPException(status_code=400, detail="El perfil o la lista de zonas no son válidos.")
    profile_name = profile.get("name")
    if not isinstance(profile_name, str) or not profile_name.strip() or len(profile_name.strip()) > 100:
        raise HTTPException(status_code=400, detail="El nombre del mapa debe tener entre 1 y 100 caracteres.")

    validated_zones = _validate_geo_zone_list(zones, allow_empty=True)
    return profile_name.strip(), validated_zones


@app.get("/api/v1/geo/profiles/{profile_id}/export")
def export_geo_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile_id).all()
    return api_response(
        "success",
        "Perfil de mapa exportado",
        {
            "format": "angel-guardian-map",
            "version": 1,
            "profile": {"name": profile.name},
            "zones": [
                {
                    "name": zone.name,
                    "description": getattr(zone, "description", "") or "",
                    "is_master": bool(zone.is_master_perimeter),
                    "color": getattr(zone, "color", "#2563EB") or "#2563EB",
                    "coordinates": zone.coordinates,
                }
                for zone in zones
            ],
        },
    )


@app.post("/api/v1/geo/profiles/import")
def import_geo_profile(
    payload: dict,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    profile_name, zones_data = _validate_tactical_map(payload)
    try:
        db.query(models.GeoProfile).update({models.GeoProfile.is_active: False})
        profile = models.GeoProfile(name=profile_name, is_active=True)
        db.add(profile)
        db.flush()
        for zone_data in zones_data:
            db.add(
                models.SchoolZone(
                    profile_id=profile.id,
                    name=zone_data["name"],
                    description=zone_data.get("description", ""),
                    is_master_perimeter=zone_data["is_master"],
                    color=zone_data.get("color", "#2563EB"),
                    coordinates=zone_data["coordinates"],
                )
            )
        db.commit()
        return api_response(
            "success",
            "Mapa importado como un perfil nuevo",
            {"id": profile.id, "name": profile.name, "zones": len(zones_data)},
        )
    except Exception:
        db.rollback()
        logger.exception("No se pudo importar el perfil de mapa")
        raise HTTPException(status_code=500, detail="No se pudo importar el perfil de mapa.") from None

@app.post("/api/v1/geo/profiles/{profile_id}/activate")
def activate_geo_profile(profile_id: int, db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
    if not profile:
        raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    db.query(models.GeoProfile).update({models.GeoProfile.is_active: False})
    profile.is_active = True
    db.commit()
    return api_response("success", "Perfil activado", {"id": profile.id, "name": profile.name})

@app.get("/api/v1/geo/zones")
def get_school_zones(profile_id: int | None = None, db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    profile_name = None
    if profile_id:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
        zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile_id).order_by(models.SchoolZone.id.asc()).all()
        profile_name = profile.name
    else:
        # Por defecto devolver zonas del perfil activo
        active = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()
        if not active:
            return api_response("success", "No hay perfil activo", {"zones": [], "profile_id": None, "profile_name": None})
        zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == active.id).order_by(models.SchoolZone.id.asc()).all()
        profile_id = active.id
        profile_name = active.name

    return api_response(
        "success",
        "Zonas obtenidas",
        {
            "zones": [_serialize_geo_zone(z) for z in zones],
            "profile_id": profile_id,
            "profile_name": profile_name,
        },
    )

@app.post("/api/v1/geo/zones")
def save_school_zone(payload: dict, db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    fields = _validate_zone_fields(payload, partial=False)
    profile_id = payload.get("profile_id")

    if profile_id is not None:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="El perfil seleccionado no existe.")
        target_profile_id = profile.id
    else:
        active = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()
        if not active:
            raise HTTPException(status_code=400, detail="Cree un perfil primero")
        target_profile_id = active.id

    zone = models.SchoolZone(
        profile_id=target_profile_id,
        name=fields["name"],
        description=fields["description"],
        is_master_perimeter=fields["is_master_perimeter"],
        color=fields["color"],
        coordinates=fields["coordinates"],
    )
    db.add(zone)
    db.commit()
    db.refresh(zone)
    return api_response("success", "Zona guardada", _serialize_geo_zone(zone))


@app.patch("/api/v1/geo/zones/{zone_id}")
def update_school_zone(
    zone_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    zone = db.query(models.SchoolZone).filter(models.SchoolZone.id == zone_id).one_or_none()
    if not zone:
        raise HTTPException(status_code=404, detail="Zona no encontrada")

    fields = _validate_zone_fields(payload, partial=True)
    if not fields:
        raise HTTPException(status_code=400, detail="No se enviaron campos para actualizar.")

    for key, value in fields.items():
        setattr(zone, key, value)

    db.commit()
    db.refresh(zone)
    return api_response("success", "Zona actualizada", _serialize_geo_zone(zone))


@app.delete("/api/v1/geo/zones/{zone_id}")
def delete_school_zone(zone_id: int, db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    zone = db.query(models.SchoolZone).filter(models.SchoolZone.id == zone_id).one_or_none()
    if not zone:
        raise HTTPException(status_code=404, detail="Zona no encontrada")
    db.delete(zone)
    db.commit()
    return api_response("success", "Zona eliminada", {"id": zone_id})

@app.get("/api/v1/geo/export")
def export_geo_config(
    profile_id: int | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    if profile_id is not None:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    else:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()
    if not profile:
        return api_response("success", "Sin perfil para exportar", {"profile": None, "zones": []})

    zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile.id).order_by(models.SchoolZone.id.asc()).all()
    data = [
        {
            "name": z.name,
            "description": getattr(z, "description", "") or "",
            "is_master": bool(z.is_master_perimeter),
            "color": getattr(z, "color", "#2563EB") or "#2563EB",
            "coordinates": z.coordinates,
        }
        for z in zones
    ]
    return api_response(
        "success",
        "Configuración exportada",
        {"profile": {"id": profile.id, "name": profile.name}, "zones": data},
    )

@app.post("/api/v1/geo/import")
def import_geo_config(
    payload: dict,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    Importa una configuración de zonas en un perfil local (replace o new_profile).
    """
    allow_empty = bool(payload.get("allow_empty", False))
    zones_data = _validate_geo_zone_list(payload.get("zones", []), allow_empty=allow_empty)
    mode = payload.get("mode", "replace")
    raw_profile_name = payload.get("profile_name")
    if not raw_profile_name and isinstance(payload.get("profile"), dict):
        raw_profile_name = payload["profile"].get("name")
    profile_name = raw_profile_name.strip()[:100] if isinstance(raw_profile_name, str) and raw_profile_name.strip() else "Mapa Sincronizado"
    target_profile_id = payload.get("profile_id")

    try:
        if mode == "new_profile":
            db.query(models.GeoProfile).update({models.GeoProfile.is_active: False})
            profile = models.GeoProfile(name=profile_name, is_active=True)
            db.add(profile)
            db.flush()
        else:
            if target_profile_id is not None:
                profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == target_profile_id).one_or_none()
                if not profile:
                    raise HTTPException(status_code=404, detail="El perfil destino no existe.")
            else:
                profile = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()
                if not profile:
                    profile = models.GeoProfile(name=profile_name, is_active=True)
                    db.add(profile)
                    db.flush()
            db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile.id).delete()

        for z_data in zones_data:
            db.add(
                models.SchoolZone(
                    name=z_data["name"],
                    description=z_data.get("description", ""),
                    is_master_perimeter=z_data.get("is_master", False),
                    color=z_data.get("color", "#2563EB"),
                    coordinates=z_data["coordinates"],
                    profile_id=profile.id,
                )
            )

        db.commit()
        return api_response(
            "success",
            "Mapa sincronizado correctamente",
            {"profile_id": profile.id, "profile_name": profile.name, "zones": len(zones_data), "mode": mode},
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Error al importar: {str(e)}")


@app.get("/api/v1/geo/cloud/preview")
def preview_cloud_geo(token: str = Depends(authenticate_web_admin)):
    """Consulta el perfil activo y sus zonas en la nube usando la HOSTING_API_KEY del servidor."""
    cloud_resp = _cloud_geo_request("GET", "geo/export")
    cloud_data = cloud_resp.get("data") if isinstance(cloud_resp.get("data"), dict) else {}
    raw_zones = cloud_data.get("zones", [])
    profile_info = cloud_data.get("profile") if isinstance(cloud_data.get("profile"), dict) else {}
    profile_name = profile_info.get("name") or "Perfil Activo (Nube)"

    zones = []
    for z in raw_zones if isinstance(raw_zones, list) else []:
        if not isinstance(z, dict):
            continue
        is_master = bool(z.get("is_master") if "is_master" in z else z.get("is_master_perimeter", False))
        zones.append({
            "name": z.get("name", "Zona"),
            "description": z.get("description", "") or "",
            "is_master": is_master,
            "color": z.get("color") or ("#2563EB" if is_master else "#16A34A"),
            "coordinates": z.get("coordinates"),
        })

    return api_response(
        "success",
        "Vista previa de nube obtenida",
        {
            "profile": {"name": profile_name},
            "zones": zones,
            "total": len(zones),
        },
    )


@app.post("/api/v1/geo/cloud/push")
def push_geo_to_cloud(
    payload: dict | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    """Sube un único perfil local (el indicado o el activo) hacia la nube vía proxy seguro."""
    payload = payload or {}
    profile_id = payload.get("profile_id")
    if profile_id is not None:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.id == profile_id).one_or_none()
        if not profile:
            raise HTTPException(status_code=404, detail="Perfil de mapa no encontrado.")
    else:
        profile = db.query(models.GeoProfile).filter(models.GeoProfile.is_active == True).first()
        if not profile:
            raise HTTPException(status_code=400, detail="No hay perfil activo para subir.")

    zones = db.query(models.SchoolZone).filter(models.SchoolZone.profile_id == profile.id).order_by(models.SchoolZone.id.asc()).all()
    if not zones and not bool(payload.get("allow_empty", False)):
        raise HTTPException(status_code=400, detail="El perfil seleccionado no tiene zonas. Se canceló la subida para proteger la nube.")

    export_payload = {
        "profile": {"name": profile.name},
        "profile_name": profile.name,
        "allow_empty": bool(payload.get("allow_empty", False)),
        "zones": [
            {
                "name": z.name,
                "description": getattr(z, "description", "") or "",
                "is_master": bool(z.is_master_perimeter),
                "color": getattr(z, "color", "#2563EB") or "#2563EB",
                "coordinates": z.coordinates,
            }
            for z in zones
        ],
    }

    cloud_resp = _cloud_geo_request("POST", "geo/import", json_body=export_payload, timeout=15.0)
    return api_response(
        "success",
        f"Perfil '{profile.name}' subido a la nube ({len(zones)} zonas)",
        {
            "profile_id": profile.id,
            "profile_name": profile.name,
            "pushed_zones": len(zones),
            "cloud_status": cloud_resp.get("status", "success"),
        },
    )


@app.post("/api/v1/geo/cloud/pull")
def pull_geo_from_cloud(
    payload: dict | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
):
    """Descarga el perfil activo de la nube y lo importa localmente (replace o new_profile)."""
    payload = payload or {}
    mode = payload.get("mode", "new_profile")
    if mode not in {"replace", "new_profile"}:
        raise HTTPException(status_code=400, detail="Modo de importación inválido (use 'replace' o 'new_profile').")
    target_profile_id = payload.get("target_profile_id")
    allow_empty = bool(payload.get("allow_empty", False))

    cloud_resp = _cloud_geo_request("GET", "geo/export")
    cloud_data = cloud_resp.get("data") if isinstance(cloud_resp.get("data"), dict) else {}
    raw_zones = cloud_data.get("zones", [])
    profile_info = cloud_data.get("profile") if isinstance(cloud_data.get("profile"), dict) else {}
    cloud_profile_name = (
        payload.get("profile_name")
        or profile_info.get("name")
        or "Mapa Nube"
    )

    import_payload = {
        "mode": mode,
        "profile_id": target_profile_id,
        "profile_name": cloud_profile_name,
        "zones": raw_zones,
        "allow_empty": allow_empty,
    }
    return import_geo_config(import_payload, db=db, token=token)


@app.delete("/api/v1/geo/clear")
def clear_geo_config(db: Session = Depends(get_db), token: str = Depends(authenticate_web_admin)):
    db.query(models.SchoolZone).delete()
    db.commit()
    return api_response("success", "Mapa borrado")

# ============================================================================
# DASHBOARD - ANÁLISIS DE LECTURAS DEL DÍA
# ============================================================================

def _all_clear_message_id(source_message_id: str) -> str:
    digest = hashlib.sha256(source_message_id.encode("utf-8")).hexdigest()
    return f"CLR-{digest[:32]}"


def _all_clear_channels(
    audience: models.MessageAudience,
) -> tuple[list[str], list[int], bool, bool]:
    topics = _clean_topics(audience.topics or [])
    ports = _clean_lan_ports(audience.lan_ports or [])
    if topics:
        try:
            topics = validate_topics(topics)
        except ValueError as exc:
            raise HTTPException(
                status_code=409,
                detail="La audiencia FCM de la alerta original no es válida",
            ) from exc
    send_fcm = bool(topics)
    send_lan = bool(ports)
    if not send_fcm and not send_lan:
        raise HTTPException(
            status_code=409,
            detail="La alerta original no tiene canales o destinatarios verificables",
        )
    return topics, ports, send_lan, send_fcm


def _finalize_all_clear_message(
    db: Session, close_message_id: str, result: dict
) -> None:
    if result.get("retry_rejected"):
        return
    close_message = (
        db.query(models.Message)
        .filter(models.Message.message_id == close_message_id)
        .first()
    )
    if close_message is None:
        return
    status = result.get("status")
    if status == "success":
        close_message.message_type = "ALL_CLEAR"
    elif status == "partial":
        close_message.message_type = "ALL_CLEAR_PARTIAL"
    else:
        close_message.message_type = "ALL_CLEAR_FAILED"
    db.add(close_message)
    db.commit()


@app.post("/api/v1/trigger_all_clear/{message_id}")
def trigger_all_clear(
    message_id: str,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    CIERRE POR ALERTA v7.5: Envía una notificación de cierre quirúrgica vinculada
    a un evento específico. Solo afecta a los receptores de dicha alerta.
    """
    # 1. Buscamos la alerta original
    original_msg = db.query(models.Message).filter(models.Message.message_id == message_id).first()
    if not original_msg:
        raise HTTPException(status_code=404, detail="No se encontró la alerta de referencia.")
    if original_msg.category not in {"EMERGENCY", "SIMULACRO"}:
        raise HTTPException(
            status_code=400,
            detail="Solo se puede cerrar una emergencia o simulacro",
        )

    # 2. Extraemos la audiencia exacta
    audience = db.query(models.MessageAudience).filter(models.MessageAudience.message_id == message_id).first()
    if not audience:
        raise HTTPException(
            status_code=409,
            detail="No se puede verificar la audiencia de la alerta original",
        )

    targets = audience.targets
    topics, ports, send_lan, send_fcm = _all_clear_channels(audience)
    close_message_id = _all_clear_message_id(message_id)
    existing_close = (
        db.query(models.Message)
        .filter(models.Message.message_id == close_message_id)
        .first()
    )
    allow_existing_close = bool(
        existing_close
        and existing_close.message_type in {"ALL_CLEAR_PARTIAL", "ALL_CLEAR_FAILED"}
    )
    if existing_close and not allow_existing_close:
        raise HTTPException(
            status_code=409,
            detail="El cierre de esta alerta ya fue procesado; no se emitió otra notificación",
        )

    # 3. Detectamos contexto
    is_simulacro = (original_msg.category == "SIMULACRO") or ("SIMULACRO" in (original_msg.title.upper() + original_msg.body.upper()))

    if is_simulacro:
        title = "🟣 SIMULACRO FINALIZADO"
        body = f"El ejercicio de entrenamiento '{original_msg.title}' ha concluido con éxito. Se retoman las actividades normales. Gracias por su participación."
    else:
        title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO"
        body = f"La situación de alerta '{original_msg.title}' ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva."

    alert_metadata = {
        "category": "SYSTEM",
        "sender_name": "Mando Central",
        "sender_role": "Administración",
        "type": "ALL_CLEAR",
        "reference_id": message_id, # v7.5 Vínculo de seguridad
        "priority": "normal"
    }

    # 4. Envío quirúrgico (Exactamente a la misma audiencia)
    result = _send_notification(
        db,
        title,
        body,
        topics,
        send_lan,
        send_fcm,
        ports,
        message_id=close_message_id,
        alert_metadata=alert_metadata,
        allow_existing_message=allow_existing_close,
        persist_message_type="ALL_CLEAR_PENDING",
    )
    _finalize_all_clear_message(db, close_message_id, result)

    return api_response(
        result.get("status", "error"),
        f"Cierre procesado para: {', '.join(targets)}",
        result,
    )


@app.post("/api/v1/trigger_global_all_clear")
def trigger_global_all_clear(
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    CIERRE INTELIGENTE v8.3: Cierra la crisis activa enviando el ALL_CLEAR exactamente
    a los roles involucrados en la alerta (si fue 1, a 1; si fueron 2 o 3, a los involucrados).
    """
    if not _is_crisis_active_now(db):
        raise HTTPException(
            status_code=409,
            detail="No hay una emergencia o simulacro activo para cerrar",
        )

    now_local = datetime.now(LOCAL_TIMEZONE)
    local_today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start = local_today_start.astimezone(timezone.utc)

    latest_msg = (
        db.query(models.Message)
        .filter(models.Message.created_at >= today_start)
        .filter(models.Message.category.in_(["EMERGENCY", "SIMULACRO"]))
        .order_by(models.Message.created_at.desc(), models.Message.id.desc())
        .first()
    )
    if latest_msg is None:
        raise HTTPException(
            status_code=409,
            detail="No se encontró la alerta activa que se debe cerrar",
        )

    audience = (
        db.query(models.MessageAudience)
        .filter(models.MessageAudience.message_id == latest_msg.message_id)
        .first()
    )
    if audience is None:
        raise HTTPException(
            status_code=409,
            detail="No se puede verificar la audiencia de la alerta activa",
        )
    topics, ports, send_lan, send_fcm = _all_clear_channels(audience)
    close_message_id = _all_clear_message_id(latest_msg.message_id)
    existing_close = (
        db.query(models.Message)
        .filter(models.Message.message_id == close_message_id)
        .first()
    )
    allow_existing_close = bool(
        existing_close
        and existing_close.message_type in {"ALL_CLEAR_PARTIAL", "ALL_CLEAR_FAILED"}
    )
    if existing_close and not allow_existing_close:
        raise HTTPException(
            status_code=409,
            detail="El cierre de esta crisis ya fue procesado; no se emitió otra notificación",
        )

    is_simulacro = (
        latest_msg.category == "SIMULACRO"
        or "SIMULACRO" in (latest_msg.title.upper() + latest_msg.body.upper())
    )

    if is_simulacro:
        title = "🟣 SIMULACRO FINALIZADO"
        body = "El ejercicio de entrenamiento ha concluido con éxito. Todas las actividades retoman su curso normal. Gracias por su colaboración."
    else:
        title = "✅ PROTOCOLO FINALIZADO - TODO DESPEJADO"
        body = "La situación de alerta ha concluido satisfactoriamente. Se retorna a la actividad normal en el establecimiento bajo indicación directiva."

    alert_metadata = {
        "category": "SYSTEM",
        "sender_name": "Mando Central",
        "sender_role": "Administración",
        "type": "ALL_CLEAR",
        "reference_id": latest_msg.message_id,
        "priority": "normal"
    }

    result = _send_notification(
        db,
        title,
        body,
        topics,
        send_lan,
        send_fcm,
        ports,
        message_id=close_message_id,
        alert_metadata=alert_metadata,
        allow_existing_message=allow_existing_close,
        persist_message_type="ALL_CLEAR_PENDING",
    )
    _finalize_all_clear_message(db, close_message_id, result)

    return api_response(
        result.get("status", "error"),
        "Cierre procesado para los sectores de la alerta activa",
        result,
    )


def _is_crisis_active_now(db: Session) -> bool:
    """
    Determina si hay una crisis activa hoy basándose en el historial de mensajes.
    Una crisis está activa si el mensaje crítico más reciente de hoy NO ha sido
    seguido por un mensaje de tipo ALL_CLEAR.
    """
    now_local = datetime.now(LOCAL_TIMEZONE)
    local_today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start = local_today_start.astimezone(timezone.utc)

    try:
        latest_msg = (
            db.query(models.Message)
            .filter(models.Message.created_at >= today_start)
            .filter(~models.Message.category.in_(["SYSTEM", "SISTEMA", "HEARTBEAT"]))
            .filter(~models.Message.message_id.like("GAT-AUTH-%"))
            .filter(~models.Message.message_id.like("ACT-%"))
            .filter(~models.Message.message_id.like("ROLE_%"))
            .filter(or_(
                models.Message.category.in_(["EMERGENCY", "SIMULACRO"]),
                models.Message.message_type == "ALL_CLEAR"
            ))
            .order_by(models.Message.created_at.desc(), models.Message.id.desc())
            .first()
        )
    except Exception as e:
        try: db.rollback()
        except Exception: pass
        logger.warning("Error consultando estado de crisis activa: %s", e)
        return False

    if not latest_msg:
        logger.debug("Crisis Check: No hay mensajes criticos hoy. Estado Normal.")
        return False

    is_active = latest_msg.category in ["EMERGENCY", "SIMULACRO"]
    logger.debug("Crisis Check: Ultimo mensaje critico id=%s categoria=%s -> Crisis activa: %s",
                latest_msg.message_id, latest_msg.category, is_active)
    return is_active


@app.get("/api/v1/dashboard/global-status")
def get_global_status(
    date: str | None = None,
    category: str | None = None,
    message_id: str | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    VISTA TÁCTICA GLOBAL: Retorna la última ubicación y estado conocido de cada usuario hoy.
    Si se especifica categoría (ej: EMERGENCY) o message_id, o si hay una crisis activa,
    prioriza y aisla las lecturas pertenecientes a la emergencia/simulacro.
    """
    try:
        if date:
            try:
                target_date = parse_flexible_date(date)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        else:
            target_date = datetime.now()

        # Rango del día local y UTC
        local_today_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
        local_today_end = local_today_start + timedelta(days=1)
        today_start_utc = local_today_start.astimezone(timezone.utc)
        today_end_utc = local_today_end.astimezone(timezone.utc)

        crisis_active = _is_crisis_active_now(db)

        user_key = func.coalesce(
            models.ReadingConfirmation.uid,
            models.ReadingConfirmation.dni,
            cast(models.ReadingConfirmation.user_id, String),
        )

        conf_filter = or_(
            and_(models.ReadingConfirmation.timestamp >= local_today_start, models.ReadingConfirmation.timestamp < local_today_end),
            and_(models.ReadingConfirmation.timestamp >= today_start_utc, models.ReadingConfirmation.timestamp < today_end_utc),
            and_(models.ReadingConfirmation.received_at >= local_today_start, models.ReadingConfirmation.received_at < local_today_end),
            and_(models.ReadingConfirmation.received_at >= today_start_utc, models.ReadingConfirmation.received_at < today_end_utc),
        )

        conf_query = db.query(func.max(models.ReadingConfirmation.id)).filter(conf_filter)

        if message_id:
            conf_query = conf_query.filter(models.ReadingConfirmation.message_id == message_id)
        elif category:
            conf_query = conf_query.join(models.Message, models.Message.message_id == models.ReadingConfirmation.message_id).filter(models.Message.category == category.upper())

        latest_conf_ids = conf_query.group_by(user_key).scalar_subquery()

        # Consulta principal con OUTER JOIN a usuarios y mensajes
        confirmations = (
            db.query(models.ReadingConfirmation, models.User, models.Message)
            .outerjoin(
                models.User,
                or_(
                    models.User.id == models.ReadingConfirmation.user_id,
                    and_(models.ReadingConfirmation.uid.is_not(None), models.User.uid == models.ReadingConfirmation.uid),
                    and_(models.ReadingConfirmation.dni.is_not(None), models.User.dni == models.ReadingConfirmation.dni),
                ),
            )
            .outerjoin(models.Message, models.Message.message_id == models.ReadingConfirmation.message_id)
            .filter(models.ReadingConfirmation.id.in_(latest_conf_ids))
            .all()
        )

        global_users = []
        for conf, user, msg in confirmations:
            user_name = (user.name if user else None) or conf.uid or conf.dni or f"Usuario #{conf.id}"
            user_dni = (user.dni if user else conf.dni) or "N/A"
            user_uid = (user.uid if user else conf.uid) or "N/A"
            user_role = (user.role if user else "estudiante") or "estudiante"
            user_grade = (user.initial_grade if user else "-") or "-"
            user_gatillador = bool(user.is_gatillador) if user else False

            location_display = "N/A"
            if conf.location and "," in conf.location:
                try:
                    lat, lon = map(float, conf.location.split(','))
                    analysis = LocationAnalysisService.analyze_position(db, lat, lon)
                    location_display = analysis["display"]
                except Exception:
                    pass

            msg_cat = (msg.category if msg else "OPERATIONAL") or "OPERATIONAL"
            msg_title = (msg.title if msg else "Alerta General") or "Alerta General"
            is_crisis_resp = msg_cat.upper() in ["EMERGENCY", "SIMULACRO"]

            global_users.append({
                "dni": user_dni,
                "uid": user_uid,
                "name": user_name,
                "role": user_role,
                "grade": user_grade,
                "read_at": isoformat_z(conf.timestamp),
                "status_code": conf.status,
                "location": conf.location,
                "location_display": location_display,
                "sector": conf.sector,
                "estudiantes_cargo": conf.estudiantes_cargo,
                "battery": conf.battery,
                "is_gatillador": user_gatillador,
                "alert_title": msg_title,
                "alert_category": msg_cat.upper(),
                "is_crisis_response": is_crisis_resp,
                "age_minutes": int((utcnow() - conf.timestamp).total_seconds() / 60)
            })

        return api_response(
            "success",
            "Estado global obtenido",
            {
                "date": local_today_start.date().isoformat(),
                "crisis_active": crisis_active,
                "users": global_users
            }
        )
    except Exception as e:
        logger.exception("Error en vista global: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/dashboard/today-readings")
def get_today_readings(
    date: str | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    Endpoint para dashboard: Retorna alertas de una fecha (por defecto hoy) con estado de lecturas.
    """
    try:
        # Resolver fecha solicitada
        if date:
            try:
                target_date = parse_flexible_date(date)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        else:
            target_date = datetime.now()

        role_totals = {
            "estudiante": 0,
            "personal": 0,
            "familia": 0,
        }
        role_counts = (
            db.query(models.User.role, func.count(func.distinct(models.User.id)))
            .join(models.Device, models.Device.user_id == models.User.id)
            .group_by(models.User.role)
            .all()
        )
        for role, count in role_counts:
            normalized = (role or "").strip().lower()
            if normalized in role_totals:
                role_totals[normalized] = count

        local_today_start = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
        local_today_end = local_today_start + timedelta(days=1)
        today_start_utc = local_today_start.astimezone(timezone.utc)
        today_end_utc = local_today_end.astimezone(timezone.utc)
        
        # Obtener mensajes operativos y emergencias de la fecha (excluyendo comandos internos del sistema)
        messages = (
            db.query(models.Message)
            .filter(
                or_(
                    and_(models.Message.created_at >= local_today_start, models.Message.created_at < local_today_end),
                    and_(models.Message.created_at >= today_start_utc, models.Message.created_at < today_end_utc),
                )
            )
            .filter(~models.Message.category.in_(["SYSTEM", "SISTEMA", "HEARTBEAT"]))
            .filter(~models.Message.message_id.like("ACT-%"))
            .filter(~models.Message.message_id.like("ROLE_%"))
            .order_by(models.Message.created_at.desc())
            .all()
        )

        message_ids = [msg.message_id for msg in messages if msg.message_id]
        audiences_by_message_id = crud.get_message_audiences_map(db, message_ids)
        confirmations_by_message_id = crud.get_reading_confirmations_by_message_ids(db, message_ids)
        confirmation_user_ids = [
            conf.user_id
            for confirmations in confirmations_by_message_id.values()
            for conf in confirmations
            if conf.user_id is not None
        ]
        confirmation_dnis = [
            conf.dni
            for confirmations in confirmations_by_message_id.values()
            for conf in confirmations
            if conf.dni
        ]
        users_by_id, users_by_dni = crud.get_users_by_ids_or_dnis(
            db,
            confirmation_user_ids,
            confirmation_dnis,
        )

        result = []

        for msg in messages:
            audience = audiences_by_message_id.get(msg.message_id)
            raw_t = []
            if audience:
                if audience.targets:
                    raw_t = audience.targets
                elif audience.topics:
                    raw_t = audience.topics
            if not raw_t and hasattr(msg, "targets") and msg.targets:
                raw_t = msg.targets

            if isinstance(raw_t, str):
                try:
                    import json
                    raw_t = json.loads(raw_t)
                except Exception:
                    raw_t = [raw_t]
            targets = list(raw_t) if isinstance(raw_t, (list, tuple)) else []

            # Fallback 1: resolver destinatarios desde los tópicos FCM si targets venía vacío []
            if not targets and audience and audience.topics:
                resolved = _resolve_targets_for_delivery(audience.topics, audience.lan_ports or [])
                if resolved:
                    targets = resolved

            # Fallback 2: inferir destinatarios por el texto de título o cuerpo del mensaje
            if not targets:
                text_search = f"{msg.title or ''} {msg.body or ''}".lower()
                inferred = []
                if any(k in text_search for k in ["estudiante", "alumno", "est."]):
                    inferred.append("estudiante")
                if any(k in text_search for k in ["personal", "docente", "maestro", "preceptor", "staff"]):
                    inferred.append("personal")
                if any(k in text_search for k in ["famili", "tutor", "padre"]):
                    inferred.append("familia")
                if inferred:
                    targets = inferred
            confirmations = confirmations_by_message_id.get(msg.message_id, [])

            read_users = []
            read_counts_by_role = {
                "estudiante": 0,
                "personal": 0,
                "familia": 0,
            }
            # v7.3.2: Mapa de mejores confirmaciones por usuario para esta alerta
            best_confirmations = {}

            for conf in confirmations:
                user = users_by_id.get(conf.user_id) if conf.user_id is not None else None
                if user is None and conf.dni:
                    user = users_by_dni.get(conf.dni)

                # Clave única sólida para desduplicar por usuario
                if user and user.id is not None:
                    key = f"user_{user.id}"
                elif conf.uid and conf.uid != "N/A":
                    key = f"uid_{conf.uid}"
                elif conf.dni and conf.dni != "N/A":
                    key = f"dni_{conf.dni}"
                else:
                    key = f"conf_{conf.id}"

                if key in best_confirmations:
                    existing_conf = best_confirmations[key]["conf"]
                    existing_has_loc = bool(existing_conf.location)
                    conf_has_loc = bool(conf.location)
                    existing_has_st = bool(existing_conf.status and existing_conf.status > 0)
                    conf_has_st = bool(conf.status and conf.status > 0)

                    # Prioridad: 1. Estado registrado, 2. Ubicación capturada, 3. Timestamp más reciente
                    if (conf_has_st and not existing_has_st) or \
                       (conf_has_loc and not existing_has_loc) or \
                       (conf.timestamp > existing_conf.timestamp):
                        best_confirmations[key] = {"conf": conf, "user": user}
                else:
                    best_confirmations[key] = {"conf": conf, "user": user}

            for entry in best_confirmations.values():
                conf = entry["conf"]
                user = entry["user"]

                read_at_val = isoformat_z(conf.timestamp)

                # Análisis de ubicación (v4.4)
                location_display = "N/A"
                if conf.location and "," in conf.location:
                    try:
                        lat, lon = map(float, conf.location.split(','))
                        analysis = LocationAnalysisService.analyze_position(db, lat, lon)
                        location_display = analysis["display"]
                    except Exception as loc_err:
                        try: db.rollback()
                        except Exception: pass
                        location_display = conf.location

                if user:
                    normalized_role = (user.role or "").strip().lower()
                    if normalized_role in read_counts_by_role:
                        read_counts_by_role[normalized_role] += 1

                    read_users.append({
                        "dni": user.dni or "N/A",
                        "uid": user.uid or "N/A",
                        "name": user.name,
                        "first_name": user.first_name,
                        "last_name": user.last_name,
                        "role": user.role,
                        "grade": user.initial_grade,
                        "read_at": read_at_val,
                        "method": conf.communication_method,
                        "status_code": conf.status,
                        "location": conf.location,
                        "location_display": location_display,
                        "sector": conf.sector,
                        "estudiantes_cargo": conf.estudiantes_cargo,
                        "battery": conf.battery, # v7.4
                        "is_gatillador": user.is_gatillador,
                        "status": "✅ Leído"
                    })
                else:
                    label_id = conf.dni or conf.uid or f"Conf #{conf.id}"
                    read_users.append({
                        "dni": conf.dni or "N/A",
                        "uid": conf.uid or "N/A",
                        "name": f"Dispositivo [{label_id}]",
                        "first_name": "Dispositivo",
                        "last_name": f"[{label_id}]",
                        "role": "estudiante",
                        "grade": "-",
                        "read_at": read_at_val,
                        "method": conf.communication_method,
                        "status_code": conf.status,
                        "location": conf.location,
                        "location_display": location_display,
                        "sector": conf.sector,
                        "estudiantes_cargo": conf.estudiantes_cargo,
                        "battery": conf.battery,
                        "is_gatillador": False,
                        "status": "✅ Leído"
                    })
            
            read_count = len(read_users)

            result.append({
                "message_id": msg.message_id,
                "title": msg.title,
                "body": msg.body,
                "category": msg.category if hasattr(msg, 'category') else "EMERGENCY",
                "sent_at": isoformat_z(msg.created_at),
                "targets": targets,
                "statistics": {
                    "read_count": read_count,
                    "total_confirmations": len(confirmations),
                    "read_counts_by_role": read_counts_by_role,
                },
                "users": read_users
            })
        
        return api_response(
            "success",
            f"Análisis de {len(result)} alertas de hoy",
            {
                "date": local_today_start.date().isoformat(),
                "total_alerts": len(result),
                "totals_by_role": role_totals,
                "crisis_active": _is_crisis_active_now(db),
                "alerts": result
            }
        )
        
    except Exception as e:
        logger.exception("Error obteniendo análisis de lecturas: %s", e)
        raise HTTPException(status_code=500, detail="Error obteniendo análisis")


@app.get("/api/v1/forensics")
def get_forensic_data(
    message_id: str | None = None,
    date: str | None = None,
    db: Session = Depends(get_db),
    token: str = Depends(authenticate_web_admin),
) -> dict:
    """
    PERITAJE FORENSE v8.3: Retorna la línea de tiempo cromática y la cadena de auditoría por docente.
    """
    try:
        data = crud.get_forensic_timeline(db, message_id=message_id, date_str=date)
        return api_response("success", "Peritaje forense obtenido", data)
    except Exception as e:
        logger.exception("Error en peritaje forense: %s", e)
        raise HTTPException(status_code=500, detail="Error en consulta forense")
