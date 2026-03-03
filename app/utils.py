from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import random
import re
import string
import sys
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

DEFAULT_DATABASE_URL = "postgresql+psycopg2://postgres:postgres@localhost:5432/angel_guardian"
DEFAULT_CONFIG_PATH = "config.json"
DEFAULT_SCHEDULE_POLL_SECONDS = 5
DEFAULT_SCHEDULE_GRACE_SECONDS = 60
DEFAULT_SCHEDULE_MAX_BATCH = 25

TOPIC_PATTERN = re.compile(r"^[a-zA-Z0-9-_.~%]{1,900}$")


@dataclass(frozen=True)
class Settings:
    database_url: str
    firebase_credentials_path: str
    fcm_topic_students: str
    fcm_topic_staff: str
    fcm_topic_families: str
    lan_port_students: int
    lan_port_staff: int
    lan_port_families: int
    broadcast_address: str
    lan_retries: int
    lan_retry_delay_ms: int
    enable_lan: bool
    enable_fcm: bool
    default_source: str
    trigger_auth_token: str
    schedule_poll_seconds: int
    schedule_grace_seconds: int
    schedule_max_batch: int


def _read_config(path: str) -> dict:
    config_path = Path(path)
    if not config_path.exists():
        return {}
    try:
        return json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _resolve_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_default_config_path() -> str:
    env_path = os.getenv("AG_CONFIG_PATH")
    if env_path:
        return env_path
    base_dir = _resolve_base_dir()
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
    firebase_credentials_path = os.getenv(
        "FIREBASE_CREDENTIALS_PATH",
        data.get("firebase_credentials_path", "firebase/serviceAccountKey.json"),
    )
    legacy_topic = data.get("fcm_topic", "school_alerts")
    fcm_topic_students = os.getenv(
        "FCM_TOPIC_STUDENTS",
        data.get("fcm_topic_students", legacy_topic or "school_alerts"),
    )
    fcm_topic_staff = os.getenv(
        "FCM_TOPIC_STAFF",
        data.get("fcm_topic_staff", "staff"),
    )
    fcm_topic_families = os.getenv(
        "FCM_TOPIC_FAMILIES",
        data.get("fcm_topic_families", "familias"),
    )
    legacy_port_raw = os.getenv("LAN_PORT", str(data.get("lan_port", 5005)))
    legacy_port = int(legacy_port_raw) if legacy_port_raw.isdigit() else 5005
    lan_port_students_raw = os.getenv(
        "LAN_PORT_STUDENTS",
        str(data.get("lan_port_students", legacy_port)),
    )
    lan_port_staff_raw = os.getenv(
        "LAN_PORT_STAFF",
        str(data.get("lan_port_staff", 5006)),
    )
    lan_port_families_raw = os.getenv(
        "LAN_PORT_FAMILIES",
        str(data.get("lan_port_families", 5007)),
    )
    lan_port_students = int(lan_port_students_raw) if lan_port_students_raw.isdigit() else legacy_port
    lan_port_staff = int(lan_port_staff_raw) if lan_port_staff_raw.isdigit() else legacy_port
    lan_port_families = int(lan_port_families_raw) if lan_port_families_raw.isdigit() else legacy_port
    broadcast_address = os.getenv(
        "BROADCAST_ADDRESS",
        data.get("broadcast_address", "192.168.0.255"),
    )
    lan_retries = int(os.getenv("LAN_RETRIES", data.get("lan_retries", 1)))
    lan_retry_delay_ms = int(
        os.getenv("LAN_RETRY_DELAY_MS", data.get("lan_retry_delay_ms", 150))
    )
    enable_lan = _parse_bool(os.getenv("ENABLE_LAN"), bool(data.get("enable_lan", True)))
    enable_fcm = _parse_bool(os.getenv("ENABLE_FCM"), bool(data.get("enable_fcm", True)))
    default_source = os.getenv("DEFAULT_SOURCE", data.get("default_source", "server"))
    trigger_auth_token = (
        os.getenv("TRIGGER_AUTH_TOKEN")
        or os.getenv("GATILLADOR_AUTH_TOKEN")
        or data.get("trigger_auth_token", "")
    )

    schedule_poll_seconds = int(
        os.getenv(
            "SCHEDULE_POLL_SECONDS",
            data.get("schedule_poll_seconds", DEFAULT_SCHEDULE_POLL_SECONDS),
        )
    )
    schedule_grace_seconds = int(
        os.getenv(
            "SCHEDULE_GRACE_SECONDS",
            data.get("schedule_grace_seconds", DEFAULT_SCHEDULE_GRACE_SECONDS),
        )
    )
    schedule_max_batch = int(
        os.getenv(
            "SCHEDULE_MAX_BATCH",
            data.get("schedule_max_batch", DEFAULT_SCHEDULE_MAX_BATCH),
        )
    )

    return Settings(
        database_url=str(database_url),
        firebase_credentials_path=str(firebase_credentials_path),
        fcm_topic_students=str(fcm_topic_students),
        fcm_topic_staff=str(fcm_topic_staff),
        fcm_topic_families=str(fcm_topic_families),
        lan_port_students=lan_port_students,
        lan_port_staff=lan_port_staff,
        lan_port_families=lan_port_families,
        broadcast_address=str(broadcast_address),
        lan_retries=lan_retries,
        lan_retry_delay_ms=lan_retry_delay_ms,
        enable_lan=enable_lan,
        enable_fcm=enable_fcm,
        default_source=str(default_source),
        trigger_auth_token=str(trigger_auth_token),
        schedule_poll_seconds=max(1, int(schedule_poll_seconds)),
        schedule_grace_seconds=max(0, int(schedule_grace_seconds)),
        schedule_max_batch=max(1, int(schedule_max_batch)),
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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


def activation_expires_at(hours: int = 24) -> datetime:
    return utcnow() + timedelta(hours=hours)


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


def api_response(status: str, message: str, data: Optional[dict] = None) -> dict:
    payload = {"status": status, "message": message}
    if data is not None:
        payload["data"] = data
    return payload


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
