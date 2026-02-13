from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os


DEFAULT_CONFIG = {
    "fcm_topic": "school_alerts",
    "lan_port": 5005,
    "broadcast_address": "<broadcast>",
    "lan_retries": 1,
    "lan_retry_delay_ms": 150,
    "firebase_credentials_path": "firebase/serviceAccountKey.json",
    "default_event_id": "evento-12345",
    "default_title": "Alerta General",
    "default_message": "Se requiere atención inmediata en el punto de encuentro.",
    "enable_lan": True,
    "enable_fcm": True,
}


@dataclass
class AppConfig:
    fcm_topic: str
    lan_port: int
    broadcast_address: str
    lan_retries: int
    lan_retry_delay_ms: int
    firebase_credentials_path: str
    default_event_id: str
    default_title: str
    default_message: str
    enable_lan: bool
    enable_fcm: bool

    @classmethod
    def from_dict(cls, data: dict) -> "AppConfig":
        merged = {**DEFAULT_CONFIG, **(data or {})}
        return cls(
            fcm_topic=str(merged["fcm_topic"]),
            lan_port=int(merged["lan_port"]),
            broadcast_address=str(merged["broadcast_address"]),
            lan_retries=int(merged["lan_retries"]),
            lan_retry_delay_ms=int(merged["lan_retry_delay_ms"]),
            firebase_credentials_path=str(merged["firebase_credentials_path"]),
            default_event_id=str(merged["default_event_id"]),
            default_title=str(merged["default_title"]),
            default_message=str(merged["default_message"]),
            enable_lan=bool(merged["enable_lan"]),
            enable_fcm=bool(merged["enable_fcm"]),
        )

    def to_dict(self) -> dict:
        return {
            "fcm_topic": self.fcm_topic,
            "lan_port": self.lan_port,
            "broadcast_address": self.broadcast_address,
            "lan_retries": self.lan_retries,
            "lan_retry_delay_ms": self.lan_retry_delay_ms,
            "firebase_credentials_path": self.firebase_credentials_path,
            "default_event_id": self.default_event_id,
            "default_title": self.default_title,
            "default_message": self.default_message,
            "enable_lan": self.enable_lan,
            "enable_fcm": self.enable_fcm,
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
    env_lan_port = os.getenv("SAE_LAN_PORT")
    env_broadcast = os.getenv("SAE_BROADCAST_ADDRESS")

    if env_credentials:
        data["firebase_credentials_path"] = env_credentials
    if env_topic:
        data["fcm_topic"] = env_topic
    if env_lan_port and env_lan_port.isdigit():
        data["lan_port"] = int(env_lan_port)
    if env_broadcast:
        data["broadcast_address"] = env_broadcast

    return AppConfig.from_dict(data)


def save_config(config: AppConfig, path: str) -> None:
    config_path = Path(path)
    config_path.write_text(
        json.dumps(config.to_dict(), indent=2, ensure_ascii=True),
        encoding="utf-8",
    )
