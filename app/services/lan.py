from __future__ import annotations

import json
import logging
import socket
import time

from app.models import AlertPayload, build_channel_event_id
from app.utils import resolve_broadcast_address_with_source

logger = logging.getLogger(__name__)


class LanSender:
    def __init__(
        self,
        port: int,
        broadcast_address: str = "<broadcast>",
        retries: int = 1,
        retry_delay_ms: int = 150,
    ) -> None:
        self.port = port
        self.broadcast_address = broadcast_address
        self.retries = max(0, int(retries))
        self.retry_delay_ms = max(0, int(retry_delay_ms))

    def send(self, alert: AlertPayload) -> None:
        payload = alert.with_channel_suffix("LAN").to_dict()
        payload["eventId"] = build_channel_event_id(alert.event_id, "lan")
        payload["correlationId"] = alert.event_id
        payload["channel"] = "LAN"
        message_bytes = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        resolved_address, source = resolve_broadcast_address_with_source(self.broadcast_address)

        logger.info("LAN: Enviando alerta al puerto %s", self.port)
        udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        try:
            attempts = self.retries + 1
            for attempt in range(attempts):
                udp_socket.sendto(message_bytes, (resolved_address, self.port))
                if attempt < attempts - 1:
                    logger.info("LAN: Reintentando envio (%s/%s)...", attempt + 1, attempts - 1)
                    time.sleep(self.retry_delay_ms / 1000.0)
            logger.info(
                "LAN: Paquete de broadcast enviado exitosamente a %s (%s).",
                resolved_address,
                source,
            )
        finally:
            udp_socket.close()
