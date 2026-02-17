from __future__ import annotations

import logging
from pathlib import Path

from app.utils import validate_topics

logger = logging.getLogger(__name__)

try:
    import firebase_admin
    from firebase_admin import credentials, messaging
except Exception:  # pragma: no cover - depends on env
    firebase_admin = None
    credentials = None
    messaging = None


def is_available() -> bool:
    return firebase_admin is not None and messaging is not None


def initialize_firebase(credentials_path: str) -> None:
    if not is_available():
        raise RuntimeError("Firebase Admin SDK no esta disponible en el entorno.")
    if not firebase_admin._apps:
        cred_path = Path(credentials_path)
        if not cred_path.exists():
            raise FileNotFoundError(
                f"No se encontro el archivo de credenciales: {credentials_path}"
            )
        cred = credentials.Certificate(str(cred_path))
        firebase_admin.initialize_app(cred)
        logger.info("Firebase App inicializada.")


def verify_topics(topics: list[str]) -> list[str]:
    return validate_topics(topics)


def subscribe_token_to_topics(
    token: str, topics: list[str], credentials_path: str
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    initialize_firebase(credentials_path)

    results = []
    for topic in clean_topics:
        response = messaging.subscribe_to_topic([token], topic)
        results.append({"topic": topic, "success": response.success_count})
    return {"status": "success", "results": results}


def unsubscribe_token_from_topics(
    token: str, topics: list[str], credentials_path: str
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    initialize_firebase(credentials_path)

    results = []
    for topic in clean_topics:
        response = messaging.unsubscribe_from_topic([token], topic)
        results.append({"topic": topic, "success": response.success_count})
    return {"status": "success", "results": results}


def send_notification_to_topics(
    title: str,
    body: str,
    message_id: str,
    source: str,
    topics: list[str],
    credentials_path: str,
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    initialize_firebase(credentials_path)

    responses = []
    for topic in clean_topics:
        message = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data={"messageId": message_id, "source": source},
            topic=topic,
        )
        response_id = messaging.send(message)
        responses.append({"topic": topic, "message_id": response_id})

    return {"status": "success", "results": responses}
