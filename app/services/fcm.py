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

    @classmethod
    def cleanup_user_topics(
        cls,
        credentials_path: str,
        tokens: list[str],
        topics_to_remove: list[str],
        topic_to_keep: str | None = None
    ) -> dict[str, object]:
        """
        Desuscribe en masa una lista de tokens FCM de tópicos erróneos/antiguos y asegura la suscripción al tópico oficial.
        """
        clean_tokens = [token.strip() for token in tokens if token and token.strip()]
        if not clean_tokens:
            return {
                "unsubscribed": 0,
                "subscribed": 0,
                "failed": 0,
                "success": False,
                "detail": "No hay tokens para procesar",
            }
        clean_topics_to_remove = [
            topic.strip() for topic in topics_to_remove if topic and topic.strip()
        ]
        clean_topic_to_keep = (topic_to_keep or "").strip()
        if not clean_topics_to_remove and not clean_topic_to_keep:
            return {
                "unsubscribed": 0,
                "subscribed": 0,
                "failed": 0,
                "success": False,
                "detail": "No se indicó ninguna operación de tópicos",
            }
        if not is_available():
            return {
                "unsubscribed": 0,
                "subscribed": 0,
                "failed": len(clean_tokens),
                "success": False,
                "detail": "Firebase Admin SDK no disponible",
            }

        _initialize_firebase_registry(credentials_path)
        app = get_firebase_app(credentials_path)
        messaging = get_messaging_module()

        unsubscribed_count = 0
        subscribed_count = 0
        failed_count = 0

        for clean_top in clean_topics_to_remove:
            try:
                for i in range(0, len(clean_tokens), 500):
                    batch = clean_tokens[i:i + 500]
                    res = messaging.unsubscribe_from_topic(batch, clean_top, app=app)
                    unsubscribed_count += res.success_count
                    failed_count += res.failure_count
                    logger.info(
                        "FCM Cleanup: Desuscritos %d tokens del tópico '%s'",
                        res.success_count,
                        clean_top,
                    )
            except Exception as e:
                failed_count += len(clean_tokens)
                logger.warning("Error desuscribiendo del tópico '%s': %s", clean_top, e)

        if clean_topic_to_keep:
            try:
                for i in range(0, len(clean_tokens), 500):
                    batch = clean_tokens[i:i + 500]
                    res = messaging.subscribe_to_topic(
                        batch,
                        clean_topic_to_keep,
                        app=app,
                    )
                    subscribed_count += res.success_count
                    failed_count += res.failure_count
                    logger.info(
                        "FCM Cleanup: Suscritos %d tokens al tópico oficial '%s'",
                        res.success_count,
                        clean_topic_to_keep,
                    )
            except Exception as e:
                failed_count += len(clean_tokens)
                logger.warning(
                    "Error suscribiendo al tópico oficial '%s': %s",
                    clean_topic_to_keep,
                    e,
                )

        return {
            "unsubscribed": unsubscribed_count,
            "subscribed": subscribed_count,
            "failed": failed_count,
            "success": failed_count == 0,
        }
