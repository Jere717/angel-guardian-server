from __future__ import annotations
from datetime import timedelta

from app.utils import validate_topics
from app.firebase_registry import (
    get_firebase_app,
    get_messaging_module,
    initialize_firebase as _initialize_firebase_registry,
    is_available,
)


def initialize_firebase(credentials_path: str) -> None:
    _initialize_firebase_registry(credentials_path)


def verify_topics(topics: list[str]) -> list[str]:
    return validate_topics(topics)


def subscribe_token_to_topics(
    token: str, topics: list[str], credentials_path: str
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    app = get_firebase_app(credentials_path)
    messaging = get_messaging_module()

    results = []
    for topic in clean_topics:
        response = messaging.subscribe_to_topic([token], topic, app=app)
        results.append({"topic": topic, "success": response.success_count})
    return {"status": "success", "results": results}


def unsubscribe_token_from_topics(
    token: str, topics: list[str], credentials_path: str
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    app = get_firebase_app(credentials_path)
    messaging = get_messaging_module()

    results = []
    for topic in clean_topics:
        response = messaging.unsubscribe_from_topic([token], topic, app=app)
        results.append({"topic": topic, "success": response.success_count})
    return {"status": "success", "results": results}


def send_notification_to_topics(
    title: str,
    body: str,
    message_id: str,
    source: str,
    topics: list[str],
    credentials_path: str,
    extra_data: dict | None = None,
) -> dict:
    clean_topics = verify_topics(topics)
    if not clean_topics:
        return {"status": "skipped", "detail": "No topics provided"}

    app = get_firebase_app(credentials_path)
    messaging = get_messaging_module()

    responses = []
    for topic in clean_topics:
        data_payload = {
            "message_id": str(message_id),
            "sent_time": "",
            "sender_name": "",
            "sender_role": "",
            "category": "",
            "type": "",
            "reference_id": "",
            "title": str(title),
            "message": str(body),
        }
        if extra_data:
            for key, value in extra_data.items():
                if value is None:
                    continue
                data_payload[str(key)] = str(value)
        data_payload = {
            str(k): str(v) for k, v in data_payload.items() if v is not None
        }
        category_clean = str(data_payload.get("category", "")).strip().upper()
        ttl_seconds = 172800 if category_clean in ["OPERATIONAL", "AVISO"] else 86400

        message = messaging.Message(
            data=data_payload,
            topic=topic,
            android=messaging.AndroidConfig(
                priority="high",
                ttl=timedelta(seconds=ttl_seconds),
            ),
        )
        response_id = messaging.send(message, app=app)
        responses.append({"topic": topic, "message_id": response_id})

    return {"status": "success", "results": responses}


def send_notification_to_token(
    token: str,
    title: str,
    body: str,
    message_id: str,
    source: str,
    credentials_path: str,
    extra_data: dict | None = None,
) -> dict:
    if not token:
        return {"status": "skipped", "detail": "No token provided"}

    app = get_firebase_app(credentials_path)
    messaging = get_messaging_module()

    data_payload = {
        "message_id": str(message_id),
        "sent_time": "",
        "sender_name": "",
        "sender_role": "",
        "category": "",
        "title": str(title),
        "message": str(body),
    }
    if extra_data:
        for key, value in extra_data.items():
            if value is None:
                continue
            data_payload[str(key)] = str(value)

    # Asegurar que las llaves básicas siempre estén presentes como strings
    for key in [
        "message_id",
        "sent_time",
        "sender_name",
        "sender_role",
        "category",
        "title",
        "message",
    ]:
        if key not in data_payload:
            data_payload[key] = ""
        else:
            data_payload[key] = str(data_payload[key])

    category_clean = str(data_payload.get("category", "")).strip().upper()
    ttl_seconds = 172800 if category_clean in ["OPERATIONAL", "AVISO"] else 86400

    message = messaging.Message(
        data=data_payload,
        token=token,
        android=messaging.AndroidConfig(
            priority="high",
            ttl=timedelta(seconds=ttl_seconds),
        ),
    )
    response_id = messaging.send(message, app=app)

    return {"status": "success", "message_id": response_id}
