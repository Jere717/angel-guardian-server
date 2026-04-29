import logging
from typing import Dict, List, Optional

from app.config import AppConfig
from app.models import AlertPayload
from app.services.fcm import FcmSender
from app.services.lan import LanSender
from app.utils import validate_topics

logger = logging.getLogger(__name__)


def dispatch_alert(
    alert: AlertPayload,
    config: AppConfig,
    send_lan: bool = True,
    send_fcm: bool = True,
    topics: Optional[List[str]] = None,
    lan_ports: Optional[List[int]] = None,
) -> Dict[str, object]:
    results: Dict[str, object] = {}

    clean_topics: List[str] = []
    if topics is not None:
        try:
            clean_topics = validate_topics(topics)
        except ValueError as exc:
            logger.warning("FCM: Topics invalidos: %s", exc)
            results["fcm"] = f"error: {exc}"
            send_fcm = False

    if send_lan:
        ports = lan_ports or [config.lan_port_estudiante]
        unique_ports = []
        for port in ports:
            if port not in unique_ports:
                unique_ports.append(port)
        try:
            lan_results = LanSender.send_many(
                alert,
                unique_ports,
                config.broadcast_address,
                retries=config.lan_retries,
                retry_delay_ms=config.lan_retry_delay_ms,
                low_resource_mode=config.low_resource_mode,
            )
            if not lan_results:
                results["lan"] = {"status": "skipped", "detail": "No LAN ports resolved"}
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
        topics_to_send = clean_topics or [config.fcm_topic_students]
        sender = FcmSender(config.firebase_credentials_path, topics_to_send[0])
        if not sender.is_available():
            logger.warning("FCM: Firebase Admin SDK no esta instalado.")
            results["fcm"] = "no disponible"
        else:
            try:
                fcm_results = []
                for topic in topics_to_send:
                    topic_sender = sender if topic == topics_to_send[0] else FcmSender(
                        config.firebase_credentials_path,
                        topic,
                    )
                    topic_sender.send(alert)
                    fcm_results.append({"status": "success", "topic": topic})
                results["fcm"] = {"status": "success", "targets": fcm_results}
            except Exception as exc:
                logger.exception("FCM: Error al enviar la alerta: %s", exc)
                results["fcm"] = f"error: {exc}"

    return results
