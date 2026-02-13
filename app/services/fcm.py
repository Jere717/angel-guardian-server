from __future__ import annotations

import logging
from pathlib import Path

from app.models import AlertPayload, build_channel_event_id

logger = logging.getLogger(__name__)

try:
    import firebase_admin
    from firebase_admin import credentials, messaging
except Exception:  # pragma: no cover - depende del entorno
    firebase_admin = None
    credentials = None
    messaging = None


class FcmSender:
    def __init__(self, credentials_path: str, topic: str) -> None:
        self.credentials_path = credentials_path
        self.topic = topic

    def is_available(self) -> bool:
        return firebase_admin is not None and messaging is not None

    def _initialize(self) -> None:
        if not self.is_available():
            raise RuntimeError("Firebase Admin SDK no esta disponible en el entorno.")
        if not firebase_admin._apps:
            cred_path = Path(self.credentials_path)
            if not cred_path.exists():
                raise FileNotFoundError(
                    f"No se encontro el archivo de credenciales: {self.credentials_path}"
                )
            cred = credentials.Certificate(str(cred_path))
            firebase_admin.initialize_app(cred)
            logger.info("Firebase App inicializada.")

    def send(self, alert: AlertPayload) -> str:
        self._initialize()
        payload = alert.with_channel_suffix("FCM")
        notification_content = messaging.Notification(
            title=payload.title,
            body=payload.message or "Contenido no disponible",
        )
        channel_event_id = build_channel_event_id(alert.event_id, "fcm")
        message = messaging.Message(
            notification=notification_content,
            data={"eventId": str(payload.event_id)},
            topic=self.topic,
        )
        message.data["eventId"] = str(channel_event_id)
        message.data["correlationId"] = str(alert.event_id)
        message.data["channel"] = "FCM"
        response = messaging.send(message)
        logger.info("FCM: Notificacion enviada exitosamente (ID: %s)", response)
        return response
