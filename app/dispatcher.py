import logging
from typing import Dict, List, Optional

from app import fcm, lan
from app.config import AppConfig
from app.models import AlertPayload
from app.utils import isoformat_z, utcnow, validate_topics

logger = logging.getLogger(__name__)


def dispatch_alert(
    alert: AlertPayload,
    config: AppConfig,
    send_lan: bool = True,
    send_fcm: bool = True,
    topics: Optional[List[str]] = None,
    lan_ports: Optional[List[int]] = None,
    alert_metadata: Optional[Dict[str, str]] = None,
) -> Dict[str, object]:
    results: Dict[str, object] = {}
    clean_metadata = {
        str(key): str(value)
        for key, value in (alert_metadata or {}).items()
        if value is not None and str(value).strip()
    }

    clean_topics: List[str] = []
    if topics is not None:
        try:
            clean_topics = validate_topics(topics)
        except ValueError as exc:
            logger.warning("FCM: Topics invalidos: %s", exc)
            results["fcm"] = f"error: {exc}"
            send_fcm = False

    if send_lan:
        ports = lan_ports or []
        unique_ports = []
        for port in ports:
            if port not in unique_ports:
                unique_ports.append(port)
        if not unique_ports:
            results["lan"] = {
                "status": "error",
                "detail": "No hay puertos LAN destinatarios.",
            }
        else:
            try:
                sent_time = isoformat_z(utcnow())
                lan_payload = {
                    "message_id": alert.event_id,
                    "sent_time": sent_time,
                    "sender_name": clean_metadata.get("sender_name", ""),
                    "sender_role": clean_metadata.get("sender_role", ""),
                    "category": clean_metadata.get("category", ""),
                    "title": alert.title,
                    "message": alert.message,
                }
                lan_results = lan.send_broadcast_to_ports(
                    lan_payload,
                    config.broadcast_address,
                    unique_ports,
                    retries=config.lan_retries,
                    retry_delay_ms=config.lan_retry_delay_ms,
                    secret_key=config.lan_secret_key,
                    low_resource_mode=config.low_resource_mode,
                )
                if not lan_results:
                    results["lan"] = {
                        "status": "error",
                        "detail": "LAN no confirmó ningún puerto destinatario.",
                    }
                else:
                    has_error = any(item["status"] == "error" for item in lan_results)
                    has_success = any(item["status"] == "success" for item in lan_results)
                    lan_status = "success"
                    if has_error and has_success:
                        lan_status = "partial"
                    elif has_error and not has_success:
                        lan_status = "error"
                    results["lan"] = {"status": lan_status, "targets": lan_results}
            except Exception as exc:
                logger.exception("LAN: Error al enviar la alerta: %s", exc)
                results["lan"] = {"status": "error", "detail": str(exc)}

    if send_fcm:
        if not clean_topics:
            results["fcm"] = {
                "status": "error",
                "detail": "No hay topics FCM destinatarios.",
            }
        elif not fcm.is_available():
            logger.warning("FCM: Firebase Admin SDK no esta instalado.")
            results["fcm"] = {"status": "error", "detail": "FCM no disponible"}
        else:
            try:
                extra_data = {
                    "message_id": alert.event_id,
                    "sent_time": isoformat_z(utcnow()),
                    "sender_name": clean_metadata.get("sender_name", ""),
                    "sender_role": clean_metadata.get("sender_role", ""),
                    "category": clean_metadata.get("category", ""),
                    "title": alert.title,
                    "message": alert.message,
                }
                results["fcm"] = fcm.send_notification_to_topics(
                    alert.title,
                    alert.message,
                    alert.event_id,
                    "server",
                    clean_topics,
                    config.firebase_credentials_path,
                    extra_data=extra_data,
                )
            except Exception as exc:
                logger.exception("FCM: Error al enviar la alerta: %s", exc)
                results["fcm"] = f"error: {exc}"

    return results
