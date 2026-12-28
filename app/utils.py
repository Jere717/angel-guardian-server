from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import math
from pathlib import Path
import json
import logging
import os
import random
import re
import secrets
import string
import sys
import hashlib
from typing import Optional, Tuple
import socket
import struct

try:
    import fcntl
except Exception:  # pragma: no cover - platform specific
    fcntl = None

try:
    import psutil
except Exception:  # pragma: no cover - optional dependency
    psutil = None

import ipaddress

logger = logging.getLogger(__name__)

DEFAULT_DATABASE_URL = "postgresql+psycopg2://angel_guardian_user:angelguardian@localhost:5432/angel_guardian"
DEFAULT_CONFIG_PATH = "config.json"
DEFAULT_SCHEDULE_POLL_SECONDS = 5
DEFAULT_SCHEDULE_GRACE_SECONDS = 60
DEFAULT_SCHEDULE_MAX_BATCH = 25
DEFAULT_HOSTING_SYNC_INTERVAL_SECONDS = 30
DEFAULT_HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS = 900
DEFAULT_MAX_DEVICES_PER_USER = 1

TOPIC_PATTERN = re.compile(r"^[a-zA-Z0-9-_.~%]{1,900}$")


@dataclass(frozen=True)
class Settings:
    database_url: str
    firebase_credentials_path: str
    fcm_topic_students: str
    fcm_topic_staff: str
    fcm_topic_families: str
    lan_port_estudiante: int
    lan_port_personal: int
    lan_port_familiar: int
    broadcast_address: str
    lan_retries: int
    lan_retry_delay_ms: int
    lan_secret_key: str
    enable_lan: bool
    enable_fcm: bool
    low_resource_mode: bool
    default_source: str
    trigger_auth_token: str
    web_admin_token: str
    schedule_poll_seconds: int
    schedule_grace_seconds: int
    schedule_max_batch: int
    hosting_base_url: str = ""
    hosting_api_key: str = ""
    hosting_sync_interval_seconds: int = DEFAULT_HOSTING_SYNC_INTERVAL_SECONDS
    hosting_sync_enabled: bool = False
    hosting_user_status_sync_interval_seconds: int = DEFAULT_HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS
    max_devices_per_user: int = DEFAULT_MAX_DEVICES_PER_USER


def _read_config(path: str) -> dict:
    config_path = Path(path)
    if not config_path.exists():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{config_path.name} no contiene JSON válido (línea {exc.lineno}, "
            f"columna {exc.colno}). Corrige el archivo y vuelve a iniciar."
        ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(
            f"No se pudo leer {config_path.name} ({type(exc).__name__}). "
            "Comprueba permisos y que el archivo use UTF-8."
        ) from None
    if not isinstance(data, dict):
        raise RuntimeError(
            f"{config_path.name} debe contener un objeto JSON; restaura una copia válida."
        )
    return data


def _parse_bool(value: object | None, default: bool, name: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if not isinstance(value, str):
        raise RuntimeError(f"{name} debe ser true/false (o 1/0).")
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise RuntimeError(
        f"{name} debe ser true/false (o 1/0); revisa config.json o la variable de entorno."
    )


def _parse_int_setting(
    name: str,
    value: object,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        raise RuntimeError(
            f"{name} debe ser un número entero entre {minimum} y {maximum}."
        ) from None
    if not minimum <= parsed <= maximum:
        raise RuntimeError(
            f"{name} debe estar entre {minimum} y {maximum}; corrige la configuración."
        )
    return parsed


def _resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_user_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.getenv("LOCALAPPDATA")
        local_dir = Path(base) if base else Path.home() / "AppData" / "Local"
        return local_dir / "AngelGuardian" / "Servidor"
    base = os.getenv("XDG_DATA_HOME")
    data_dir = Path(base) if base else Path.home() / ".local" / "share"
    return data_dir / "angel-guardian" / "server"


def get_full_backup_marker_path() -> Path:
    return get_user_data_dir() / "full_backup_marker.json"


def mark_full_system_backup(timestamp: str | None = None) -> Path:
    marker_path = get_full_backup_marker_path()
    marker_path.parent.mkdir(parents=True, exist_ok=True)
    marker_timestamp = timestamp or isoformat_z(utcnow())
    temp_path = marker_path.with_suffix(".tmp")
    temp_path.write_text(
        json.dumps({"last_backup_at": marker_timestamp}, ensure_ascii=True),
        encoding="utf-8",
    )
    os.replace(temp_path, marker_path)
    return marker_path


def read_full_system_backup_at() -> str:
    marker_path = get_full_backup_marker_path()
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("last_backup_at", "") or "")
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        pass
    return ""


def get_default_config_path() -> str:
    env_path = os.getenv("AG_CONFIG_PATH")
    if env_path:
        return env_path
    base_dir = _resolve_base_dir()
    if getattr(sys, "frozen", False):
        legacy_path = base_dir / "config.json"
        if legacy_path.exists():
            return str(legacy_path)
        return str(get_user_data_dir() / "config.json")
    candidate = base_dir / "config.json"
    if candidate.exists():
        return str(candidate)
    cwd_candidate = Path("config.json")
    if cwd_candidate.exists():
        return str(cwd_candidate)
    return str(candidate)


def load_settings() -> Settings:
    config_path = get_default_config_path()
    data = _read_config(config_path)

    database_url = os.getenv("DATABASE_URL", data.get("database_url", DEFAULT_DATABASE_URL))
    firebase_credentials_path = Path(
        os.getenv(
            "FIREBASE_CREDENTIALS_PATH",
            data.get("firebase_credentials_path", "firebase/serviceAccountKey.json"),
        )
    ).expanduser()
    if not firebase_credentials_path.is_absolute():
        firebase_credentials_path = Path(config_path).resolve().parent / firebase_credentials_path
    legacy_topic = data.get("fcm_topic", "alerts_estudiante")
    fcm_topic_students = os.getenv(
        "FCM_TOPIC_STUDENTS",
        data.get("fcm_topic_students", legacy_topic or "alerts_estudiante"),
    )
    fcm_topic_staff = os.getenv(
        "FCM_TOPIC_STAFF",
        data.get("fcm_topic_staff", "alerts_personal"),
    )
    fcm_topic_families = os.getenv(
        "FCM_TOPIC_FAMILIES",
        data.get("fcm_topic_families", "alerts_familiar"),
    )
    legacy_port_raw = os.getenv("LAN_PORT", data.get("lan_port", 5005))
    legacy_port = _parse_int_setting("LAN_PORT", legacy_port_raw, 5005, 1, 65535)
    lan_port_estudiante_raw = os.getenv(
        "LAN_PORT_ESTUDIANTE",
        str(data.get("lan_port_estudiante", legacy_port)),
    )
    lan_port_personal_raw = os.getenv(
        "LAN_PORT_PERSONAL",
        str(data.get("lan_port_personal", 5006)),
    )
    lan_port_familiar_raw = os.getenv(
        "LAN_PORT_FAMILIAR",
        str(data.get("lan_port_familiar", 5007)),
    )
    lan_port_estudiante = _parse_int_setting(
        "LAN_PORT_ESTUDIANTE", lan_port_estudiante_raw, legacy_port, 1, 65535
    )
    lan_port_personal = _parse_int_setting(
        "LAN_PORT_PERSONAL", lan_port_personal_raw, 5006, 1, 65535
    )
    lan_port_familiar = _parse_int_setting(
        "LAN_PORT_FAMILIAR", lan_port_familiar_raw, 5007, 1, 65535
    )
    broadcast_address = os.getenv(
        "BROADCAST_ADDRESS",
        data.get("broadcast_address", "192.168.0.255"),
    )
    lan_retries = _parse_int_setting(
        "LAN_RETRIES", os.getenv("LAN_RETRIES", data.get("lan_retries", 1)), 1, 0, 10
    )
    lan_retry_delay_ms = _parse_int_setting(
        "LAN_RETRY_DELAY_MS",
        os.getenv("LAN_RETRY_DELAY_MS", data.get("lan_retry_delay_ms", 150)),
        150,
        0,
        60_000,
    )
    lan_secret_key = os.getenv(
        "LAN_SECRET_KEY",
        data.get("lan_secret_key", ""),
    )
    enable_lan = _parse_bool(
        os.getenv("ENABLE_LAN", data.get("enable_lan", True)),
        True,
        "ENABLE_LAN",
    )
    enable_fcm = _parse_bool(
        os.getenv("ENABLE_FCM", data.get("enable_fcm", True)),
        True,
        "ENABLE_FCM",
    )
    if enable_lan and len(
        {lan_port_estudiante, lan_port_personal, lan_port_familiar}
    ) != 3:
        raise RuntimeError(
            "LAN_PORT_ESTUDIANTE, LAN_PORT_PERSONAL y LAN_PORT_FAMILIAR deben ser "
            "distintos para que los tres receptores puedan iniciar."
        )
    low_resource_mode = _parse_bool(
        os.getenv("LOW_RESOURCE_MODE", data.get("low_resource_mode", False)),
        False,
        "LOW_RESOURCE_MODE",
    )
    default_source = os.getenv("DEFAULT_SOURCE", data.get("default_source", "server"))
    trigger_auth_token = (
        os.getenv("TRIGGER_AUTH_TOKEN")
        or os.getenv("GATILLADOR_AUTH_TOKEN")
        or data.get("trigger_auth_token", "")
    )
    web_admin_token = (
        os.getenv("WEB_ADMIN_TOKEN")
        or data.get("web_admin_token")
        or trigger_auth_token
    )

    schedule_poll_seconds = _parse_int_setting(
        "SCHEDULE_POLL_SECONDS",
        os.getenv(
            "SCHEDULE_POLL_SECONDS",
            data.get("schedule_poll_seconds", DEFAULT_SCHEDULE_POLL_SECONDS),
        ),
        DEFAULT_SCHEDULE_POLL_SECONDS,
        1,
        3600,
    )
    schedule_grace_seconds = _parse_int_setting(
        "SCHEDULE_GRACE_SECONDS",
        os.getenv(
            "SCHEDULE_GRACE_SECONDS",
            data.get("schedule_grace_seconds", DEFAULT_SCHEDULE_GRACE_SECONDS),
        ),
        DEFAULT_SCHEDULE_GRACE_SECONDS,
        0,
        86_400,
    )
    schedule_max_batch = _parse_int_setting(
        "SCHEDULE_MAX_BATCH",
        os.getenv(
            "SCHEDULE_MAX_BATCH",
            data.get("schedule_max_batch", DEFAULT_SCHEDULE_MAX_BATCH),
        ),
        DEFAULT_SCHEDULE_MAX_BATCH,
        1,
        1000,
    )
    hosting_base_url = os.getenv(
        "HOSTING_BASE_URL",
        data.get("hosting_base_url", ""),
    )
    hosting_api_key = os.getenv(
        "HOSTING_API_KEY",
        data.get("hosting_api_key", ""),
    )
    hosting_sync_interval_seconds = _parse_int_setting(
        "HOSTING_SYNC_INTERVAL_SECONDS",
        os.getenv(
            "HOSTING_SYNC_INTERVAL_SECONDS",
            data.get("hosting_sync_interval_seconds", DEFAULT_HOSTING_SYNC_INTERVAL_SECONDS),
        ),
        DEFAULT_HOSTING_SYNC_INTERVAL_SECONDS,
        1,
        86_400,
    )
    hosting_sync_enabled = _parse_bool(
        os.getenv("HOSTING_SYNC_ENABLED", data.get("hosting_sync_enabled", False)),
        False,
        "HOSTING_SYNC_ENABLED",
    )
    hosting_user_status_sync_interval_seconds = _parse_int_setting(
        "HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS",
        os.getenv(
            "HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS",
            data.get(
                "hosting_user_status_sync_interval_seconds",
                DEFAULT_HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS,
            ),
        ),
        DEFAULT_HOSTING_USER_STATUS_SYNC_INTERVAL_SECONDS,
        60,
        604_800,
    )
    max_devices_per_user = _parse_int_setting(
        "MAX_DEVICES_PER_USER",
        os.getenv(
            "MAX_DEVICES_PER_USER",
            data.get("max_devices_per_user", DEFAULT_MAX_DEVICES_PER_USER),
        ),
        DEFAULT_MAX_DEVICES_PER_USER,
        0,
        100,
    )

    return Settings(
        database_url=str(database_url),
        firebase_credentials_path=str(firebase_credentials_path),
        fcm_topic_students=str(fcm_topic_students),
        fcm_topic_staff=str(fcm_topic_staff),
        fcm_topic_families=str(fcm_topic_families),
        lan_port_estudiante=lan_port_estudiante,
        lan_port_personal=lan_port_personal,
        lan_port_familiar=lan_port_familiar,
        broadcast_address=str(broadcast_address),
        lan_retries=lan_retries,
        lan_retry_delay_ms=lan_retry_delay_ms,
        lan_secret_key=str(lan_secret_key),
        enable_lan=enable_lan,
        enable_fcm=enable_fcm,
        low_resource_mode=low_resource_mode,
        default_source=str(default_source),
        trigger_auth_token=str(trigger_auth_token),
        web_admin_token=str(web_admin_token),
        schedule_poll_seconds=max(1, int(schedule_poll_seconds)),
        schedule_grace_seconds=max(0, int(schedule_grace_seconds)),
        schedule_max_batch=max(1, int(schedule_max_batch)),
        hosting_base_url=str(hosting_base_url),
        hosting_api_key=str(hosting_api_key),
        hosting_sync_interval_seconds=max(1, int(hosting_sync_interval_seconds)),
        hosting_sync_enabled=hosting_sync_enabled,
        hosting_user_status_sync_interval_seconds=max(
            60, int(hosting_user_status_sync_interval_seconds)
        ),
        max_devices_per_user=max_devices_per_user,
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_retry_after_seconds(value: str | None) -> int | None:
    if not value:
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(
                0,
                math.ceil((retry_at - datetime.now(timezone.utc)).total_seconds()),
            )
        except (TypeError, ValueError, OverflowError):
            return None


def isoformat_z(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def generate_activation_code() -> str:
    letters = "".join(random.choice(string.ascii_uppercase) for _ in range(4))
    digits = "".join(random.choice(string.digits) for _ in range(4))
    return f"{letters}{digits}"


def generate_message_id() -> str:
    stamp = utcnow().strftime("%Y%m%d")
    suffix = "".join(random.choice(string.digits) for _ in range(4))
    return f"MSG-{stamp}-{suffix}"


def activation_expires_at(seconds: int = 60) -> datetime:
    return utcnow() + timedelta(seconds=seconds)


def validate_topics(topics: list[str]) -> list[str]:
    clean = [topic.strip() for topic in topics if topic and topic.strip()]
    unique = []
    seen = set()
    for topic in clean:
        if topic not in seen:
            unique.append(topic)
            seen.add(topic)
    invalid = [topic for topic in unique if not TOPIC_PATTERN.match(topic)]
    if invalid:
        raise ValueError(f"Invalid FCM topics: {', '.join(invalid)}")
    return unique


TARGET_ROLE_ALIASES = {
    "estudiante": "estudiante",
    "estudiantes": "estudiante",
    "alumno": "estudiante",
    "alumnos": "estudiante",
    "student": "estudiante",
    "students": "estudiante",
    "alerts_estudiante": "estudiante",
    "alerts_estudiantes": "estudiante",
    "personal": "personal",
    "staff": "personal",
    "docente": "personal",
    "docentes": "personal",
    "alerts_personal": "personal",
    "familiar": "familiar",
    "familia": "familiar",
    "familias": "familiar",
    "family": "familiar",
    "families": "familiar",
    "tutor": "familiar",
    "tutores": "familiar",
    "alerts_familiar": "familiar",
    "alerts_familias": "familiar",
    "todos": "todos",
    "all": "todos",
    "*": "todos",
}


def normalize_target_role(value: str | None) -> str:
    """Normaliza cualquier alias o canal de destinatario (p.ej. 'alerts_personal', 'docentes', 'personal') a su clave canónica."""
    raw = (value or "").strip().lower()
    if raw.startswith("alerts_"):
        raw_clean = raw[7:]
    else:
        raw_clean = raw
    return TARGET_ROLE_ALIASES.get(raw, TARGET_ROLE_ALIASES.get(raw_clean, raw_clean))


def api_response(status: str, message: str, data: Optional[dict] = None) -> dict:
    payload = {"status": status, "message": message}
    if data is not None:
        payload["data"] = data
    return payload


def hash_password(password: str) -> str:
    """Genera un hash seguro para contraseñas."""
    salt = secrets.token_hex(16)
    phash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
    return f"{salt}${phash.hex()}"


def verify_password(password: str, hashed_password: str | None) -> bool:
    """Verifica una contraseña contra su hash."""
    if not hashed_password or '$' not in hashed_password:
        return False
    try:
        salt, phash = hashed_password.split('$')
        new_phash = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 100000)
        return new_phash.hex() == phash
    except Exception:
        return False


def _ioctl_get_ipv4(sock: socket.socket, ifname: str, request: int) -> Optional[str]:
    if fcntl is None:
        return None
    ifreq = struct.pack("256s", ifname[:15].encode("utf-8"))
    try:
        res = fcntl.ioctl(sock.fileno(), request, ifreq)
    except OSError:
        return None
    return socket.inet_ntoa(res[20:24])


def detect_broadcast_address() -> Optional[str]:
    if psutil is not None:
        try:
            for _name, addrs in psutil.net_if_addrs().items():
                for addr in addrs:
                    if addr.family != socket.AF_INET:
                        continue
                    if not addr.address or addr.address.startswith("127."):
                        continue
                    if addr.address.startswith("169.254."):
                        continue
                    if not addr.netmask:
                        continue
                    network = ipaddress.ip_network(
                        f"{addr.address}/{addr.netmask}", strict=False
                    )
                    return str(network.broadcast_address)
        except Exception:
            pass

    try:
        interfaces = socket.if_nameindex()
    except AttributeError:
        return None

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _, ifname in interfaces:
            if ifname == "lo":
                continue
            addr = _ioctl_get_ipv4(sock, ifname, 0x8915)  # SIOCGIFADDR
            if not addr or addr.startswith("127."):
                continue
            broadcast = _ioctl_get_ipv4(sock, ifname, 0x8919)  # SIOCGIFBRDADDR
            if broadcast:
                return broadcast
    finally:
        sock.close()
    return None


def resolve_broadcast_address_with_source(value: Optional[str]) -> Tuple[str, str]:
    if not value:
        detected = detect_broadcast_address()
        if detected:
            return detected, "auto"
        return "255.255.255.255", "fallback"

    normalized = value.strip().lower()
    if normalized in {"<broadcast>", "broadcast", "auto", "autodetect"}:
        detected = detect_broadcast_address()
        if detected:
            return detected, "auto"
        return "255.255.255.255", "fallback"
    return value, "manual"


def resolve_broadcast_address(value: Optional[str]) -> str:
    resolved, _source = resolve_broadcast_address_with_source(value)
    return resolved


def _is_usable_ipv4(ip: str | None) -> bool:
    if not ip:
        return False
    try:
        parsed = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return (
        parsed.version == 4
        and not parsed.is_loopback
        and not parsed.is_link_local
        and not parsed.is_multicast
        and not parsed.is_unspecified
    )


def _is_virtual_interface(iface_name: str) -> bool:
    """
    Detecta si una interfaz de red es virtual (VMware, VirtualBox, Docker, VPN, etc.)
    
    Args:
        iface_name: Nombre de la interfaz de red
        
    Returns:
        True si es virtual, False si es física
    """
    virtual_patterns = {
        'vmware', 'virtualbox', 'vbox', 'docker', 'br-', 'veth',
        'tap', 'tun', 'vlan', 'vpn', 'tappan', 'wg', 'utun',
        'lo', 'localhost', 'virt', 'hyperv'
    }
    iface_lower = iface_name.lower()
    return any(pattern in iface_lower for pattern in virtual_patterns)


def get_ip_local() -> Optional[str]:
    """
    Obtiene la dirección IP local del servidor de forma robusta y multiplataforma.
    
    Método: Consulta al stack de red del SO (Linux/Windows) qué IP usaría para 
    conectarse a internet, evitando:
    - localhost/loopback (127.*)
    - Direcciones link-local (169.254.*)
    - Interfaces virtuales (VMware, VirtualBox, Docker, VPNs)
    - Interfaces inactivas
    
    Returns:
        IP local válida (ej: "10.0.20.232") o None si no se encuentra
    """
    # Intento 1: Método UDP socket (ROBUSTO - Funciona igual en Linux/Windows)
    # Consulta la tabla de ruteo del SO sin enviar datos reales
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            # Conecta a una IP externa (8.8.8.8) para forzar al OS a elegir 
            # la interfaz con salida a internet. No envía datos reales.
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if _is_usable_ipv4(ip):
                logger.debug("IP detectada via socket UDP method: %s", ip)
                return ip
        finally:
            sock.close()
    except Exception as e:
        logger.debug("Socket UDP method failed: %s", e)

    # Intento 2: Recorrer interfaces activas (descartando virtuales)
    if psutil is not None:
        try:
            stats = psutil.net_if_stats()
            for iface_name, addrs in psutil.net_if_addrs().items():
                # Saltar interfaces virtuales
                if _is_virtual_interface(iface_name):
                    logger.debug("Skipping virtual interface: %s", iface_name)
                    continue
                    
                iface_stats = stats.get(iface_name)
                if iface_stats is not None and not iface_stats.isup:
                    logger.debug("Skipping inactive interface: %s", iface_name)
                    continue
                    
                for addr in addrs:
                    if addr.family != socket.AF_INET:
                        continue
                    ip = addr.address
                    if _is_usable_ipv4(ip):
                        logger.debug("IP detectada via interface scan: %s from %s", ip, iface_name)
                        return ip
        except Exception as e:
            logger.debug("Interface iteration failed: %s", e)

    # Fallback: resolver hostname local (menos confiable en redes complejas)
    try:
        hostname = socket.gethostname()
        ip = socket.gethostbyname(hostname)
        if _is_usable_ipv4(ip):
            logger.warning("IP detectada via hostname (fallback): %s", ip)
            return ip
    except Exception as e:
        logger.debug("gethostname/gethostbyname fallback failed: %s", e)

    logger.error("Could not determine local IP address - server may not be reachable from network")
    return None


def parse_flexible_date(date_str: str | None) -> datetime:
    """
    Parsea de forma flexible cadenas de fecha en formatos ISO (YYYY-MM-DD),
    formato argentino/visual (DD/MM/AAAA) o estampas de tiempo ISO 8601.
    Si date_str es None o está vacío, retorna la fecha y hora actual.
    """
    if not date_str or not str(date_str).strip():
        return datetime.now()

    raw = str(date_str).strip()

    # Si contiene separador de hora ('T' o espacio), tomar únicamente la parte de fecha
    if "T" in raw:
        raw = raw.split("T")[0]
    elif " " in raw:
        raw = raw.split(" ")[0]

    formats = [
        "%Y-%m-%d",  # ISO standard: 2026-12-23
        "%d/%m/%Y",  # Formato Argentino / Visual: 23/12/2026
        "%d-%m-%Y",  # Formato Guiones: 23-12-2026
        "%Y/%m/%d",  # Formato Alternativo: 2026/12/23
    ]

    for fmt in formats:
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue

    raise ValueError(f"Formato de fecha no reconocido: '{date_str}'. Usar YYYY-MM-DD o DD/MM/AAAA.")
