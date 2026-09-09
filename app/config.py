from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os


DEFAULT_CONFIG = {
    "fcm_topic": "alerts_estudiante",
    "fcm_topic_students": "alerts_estudiante",
    "fcm_topic_staff": "alerts_personal",
    "fcm_topic_families": "alerts_familia",
    "lan_port": 5005,
    "lan_port_estudiante": 5005,
    "lan_port_personal": 5006,
    "lan_port_familiar": 5007,
    "broadcast_address": "<broadcast>",
    "lan_retries": 1,
    "lan_retry_delay_ms": 150,
    "lan_secret_key": "e07ae586affa247ba279b6d93f0e1c8ac41afc14b02c2cc23a1e8a3cbbf0075a",
    "firebase_credentials_path": "firebase/serviceAccountKey.json",
    "default_event_id": "evento-12345",
    "default_title": "Alerta General",
    "default_message": "Se requiere atención inmediata en el punto de encuentro.",
    "enable_lan": True,
    "enable_fcm": True,
    "low_resource_mode": False,
    "api_base_url": "http://127.0.0.1:8000",
    "trigger_auth_token": "",
    "max_devices_per_user": 5,
    "version": "8.2.0-COMMAND",
}


@dataclass
class AppConfig:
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
    firebase_credentials_path: str
    default_event_id: str
    default_title: str
    default_message: str
    enable_lan: bool
    enable_fcm: bool
    low_resource_mode: bool
    api_base_url: str
    trigger_auth_token: str
    max_devices_per_user: int
    version: str = "8.2.0-COMMAND"

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        data = data or {}
        merged = {**DEFAULT_CONFIG, **data}
        legacy_topic = merged.get("fcm_topic", DEFAULT_CONFIG["fcm_topic"])
        legacy_port = merged.get("lan_port", DEFAULT_CONFIG["lan_port"])
        fcm_topic_students = merged["fcm_topic_students"]
        if "fcm_topic_students" not in data and legacy_topic:
            fcm_topic_students = str(legacy_topic)
        fcm_topic_staff = merged["fcm_topic_staff"]
        fcm_topic_families = merged["fcm_topic_families"]
        lan_port_estudiante = merged["lan_port_estudiante"]
        if "lan_port_estudiante" not in data and legacy_port:
            lan_port_estudiante = int(legacy_port)
        lan_port_personal = merged["lan_port_personal"]
        lan_port_familiar = merged["lan_port_familiar"]
        api_base_url = str(data.get("api_base_url", "") or "")
        max_devices_raw = merged.get("max_devices_per_user", DEFAULT_CONFIG["max_devices_per_user"])
        try:
            max_devices_per_user = int(max_devices_raw)
        except (TypeError, ValueError):
            max_devices_per_user = int(DEFAULT_CONFIG["max_devices_per_user"])

        return cls(
            fcm_topic_students=str(fcm_topic_students),
            fcm_topic_staff=str(fcm_topic_staff),
            fcm_topic_families=str(fcm_topic_families),
            lan_port_estudiante=int(lan_port_estudiante),
            lan_port_personal=int(lan_port_personal),
            lan_port_familiar=int(lan_port_familiar),
            broadcast_address=str(merged["broadcast_address"]),
            lan_retries=int(merged["lan_retries"]),
            lan_retry_delay_ms=int(merged["lan_retry_delay_ms"]),
            lan_secret_key=str(merged["lan_secret_key"]),
            firebase_credentials_path=str(merged["firebase_credentials_path"]),
            default_event_id=str(merged["default_event_id"]),
            default_title=str(merged["default_title"]),
            default_message=str(merged["default_message"]),
            enable_lan=bool(merged["enable_lan"]),
            enable_fcm=bool(merged["enable_fcm"]),
            low_resource_mode=bool(merged.get("low_resource_mode", False)),
            api_base_url=api_base_url,
            trigger_auth_token=str(merged.get("trigger_auth_token", "")),
            max_devices_per_user=max(0, int(max_devices_per_user)),
            version=str(merged.get("version", DEFAULT_CONFIG["version"])),
        )

    def to_dict(self) -> dict:
        return {
            "fcm_topic": self.fcm_topic_students,
            "fcm_topic_students": self.fcm_topic_students,
            "fcm_topic_staff": self.fcm_topic_staff,
            "fcm_topic_families": self.fcm_topic_families,
            "lan_port": self.lan_port_estudiante,
            "lan_port_estudiante": self.lan_port_estudiante,
            "lan_port_personal": self.lan_port_personal,
            "lan_port_familiar": self.lan_port_familiar,
            "broadcast_address": self.broadcast_address,
            "lan_retries": self.lan_retries,
            "lan_retry_delay_ms": self.lan_retry_delay_ms,
            "lan_secret_key": self.lan_secret_key,
            "firebase_credentials_path": self.firebase_credentials_path,
            "default_event_id": self.default_event_id,
            "default_title": self.default_title,
            "default_message": self.default_message,
            "enable_lan": self.enable_lan,
            "enable_fcm": self.enable_fcm,
            "low_resource_mode": self.low_resource_mode,
            "api_base_url": self.api_base_url,
            "trigger_auth_token": self.trigger_auth_token,
            "max_devices_per_user": self.max_devices_per_user,
            "version": self.version,
        }


def load_config(path: str) -> AppConfig:
    config_path = Path(path)
    data = {}
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}

    # Allow environment overrides without editing files
    env_credentials = os.getenv("SAE_FIREBASE_CREDENTIALS")
    env_topic = os.getenv("SAE_FCM_TOPIC")
    env_topic_students = os.getenv("SAE_FCM_TOPIC_STUDENTS")
    env_topic_staff = os.getenv("SAE_FCM_TOPIC_STAFF")
    env_topic_families = os.getenv("SAE_FCM_TOPIC_FAMILIES")
    env_lan_port = os.getenv("SAE_LAN_PORT")
    env_lan_port_estudiante = os.getenv("SAE_LAN_PORT_ESTUDIANTE")
    env_lan_port_personal = os.getenv("SAE_LAN_PORT_PERSONAL")
    env_lan_port_familiar = os.getenv("SAE_LAN_PORT_FAMILIAR")
    env_broadcast = os.getenv("SAE_BROADCAST_ADDRESS")
    env_api_base_url = os.getenv("SAE_API_BASE_URL")
    env_low_resource_mode = os.getenv("SAE_LOW_RESOURCE_MODE")

    if env_credentials:
        data["firebase_credentials_path"] = env_credentials
    if env_topic:
        data["fcm_topic"] = env_topic
    if env_topic_students:
        data["fcm_topic_students"] = env_topic_students
    if env_topic_staff:
        data["fcm_topic_staff"] = env_topic_staff
    if env_topic_families:
        data["fcm_topic_families"] = env_topic_families
    if env_lan_port and env_lan_port.isdigit():
        data["lan_port"] = int(env_lan_port)
    if env_lan_port_estudiante and env_lan_port_estudiante.isdigit():
        data["lan_port_estudiante"] = int(env_lan_port_estudiante)
    if env_lan_port_personal and env_lan_port_personal.isdigit():
        data["lan_port_personal"] = int(env_lan_port_personal)
    if env_lan_port_familiar and env_lan_port_familiar.isdigit():
        data["lan_port_familiar"] = int(env_lan_port_familiar)
    if env_broadcast:
        data["broadcast_address"] = env_broadcast
    if env_api_base_url:
        data["api_base_url"] = env_api_base_url
    if env_low_resource_mode is not None:
        data["low_resource_mode"] = env_low_resource_mode.strip().lower() in {
            "1",
            "true",
            "yes",
            "y",
            "on",
        }

    return AppConfig.from_dict(data)


def save_config(config: AppConfig, path: str) -> None:
    config_path = Path(path)
    config_path.write_text(
        json.dumps(config.to_dict(), indent=2, ensure_ascii=True),
        encoding="utf-8",
    )
