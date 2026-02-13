import logging
from typing import Dict

from app.config import AppConfig
from app.models import AlertPayload
from app.services.fcm import FcmSender
from app.services.lan import LanSender

logger = logging.getLogger(__name__)


def dispatch_alert(
    alert: AlertPayload,
    config: AppConfig,
    send_lan: bool = True,
    send_fcm: bool = True,
) -> Dict[str, str]:
    results: Dict[str, str] = {}

    if send_lan:
        try:
            LanSender(
                config.lan_port,
                config.broadcast_address,
                retries=config.lan_retries,
                retry_delay_ms=config.lan_retry_delay_ms,
            ).send(alert)
            results["lan"] = "ok"
        except Exception as exc:
            logger.exception("LAN: Error al enviar la alerta: %s", exc)
            results["lan"] = f"error: {exc}"

    if send_fcm:
        sender = FcmSender(config.firebase_credentials_path, config.fcm_topic)
        if not sender.is_available():
            logger.warning("FCM: Firebase Admin SDK no esta instalado.")
            results["fcm"] = "no disponible"
        else:
            try:
                sender.send(alert)
                results["fcm"] = "ok"
            except Exception as exc:
                logger.exception("FCM: Error al enviar la alerta: %s", exc)
                results["fcm"] = f"error: {exc}"

    return results
