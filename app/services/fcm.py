from __future__ import annotations

import logging

from app.firebase_registry import (
    get_firebase_app,
    get_messaging_module,
    initialize_firebase as _initialize_firebase_registry,
    is_available,
)
from app.models import AlertPayload, build_channel_event_id

logger = logging.getLogger(__name__)


class FcmSender:
    def __init__(self, credentials_path: str, topic: str) -> None:
        self.credentials_path = credentials_path
        self.topic = topic

    def is_available(self) -> bool:
        return is_available()

    def _initialize(self) -> None:
        _initialize_firebase_registry(self.credentials_path)

    def send(self, alert: AlertPayload) -> str:
        self._initialize()
        app = get_firebase_app(self.credentials_path)
        messaging = get_messaging_module()
        payload = alert.with_channel_suffix("FCM")
        body = payload.message or "Contenido no disponible"
        channel_event_id = build_channel_event_id(alert.event_id, "fcm")
        data_payload = {
            "title": str(payload.title),
            "body": str(body),
            "eventId": str(channel_event_id),
            "correlationId": str(alert.event_id),
            "channel": "FCM",
        }
        message = messaging.Message(
            data=data_payload,
            topic=self.topic,
            android=messaging.AndroidConfig(priority="high"),
        )
        response = messaging.send(message, app=app)
        logger.info("FCM: Notificacion enviada exitosamente (ID: %s)", response)
        return response
