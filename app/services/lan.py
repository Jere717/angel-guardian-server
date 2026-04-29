from __future__ import annotations

import json
import logging

from app.lan_transport import resolve_retry_delay_ms, send_udp_bytes, send_udp_bytes_to_ports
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

    @staticmethod
    def _build_message_bytes(alert: AlertPayload) -> bytes:
        payload = alert.with_channel_suffix("LAN").to_dict()
        payload["eventId"] = build_channel_event_id(alert.event_id, "lan")
        payload["correlationId"] = alert.event_id
        payload["channel"] = "LAN"
        return json.dumps(payload, ensure_ascii=True).encode("utf-8")

    @staticmethod
    def _log_retry(port: int, attempt: int, retry_total: int) -> None:
        logger.info("LAN: Reintentando envio en puerto %s (%s/%s)...", port, attempt, retry_total)

    @staticmethod
    def _log_success(port: int, attempts: int, resolved_address: str, source: str) -> None:
        logger.info(
            "LAN: Paquete enviado exitosamente al puerto %s (%s intentos) a %s (%s).",
            port,
            attempts,
            resolved_address,
            source,
        )

    def send(self, alert: AlertPayload, *, low_resource_mode: bool = False) -> None:
        message_bytes = self._build_message_bytes(alert)
        resolved_address, source = resolve_broadcast_address_with_source(self.broadcast_address)
        retry_delay_ms = resolve_retry_delay_ms(
            self.retry_delay_ms,
            low_resource_mode=low_resource_mode,
        )

        logger.info("LAN: Enviando alerta al puerto %s", self.port)
        send_udp_bytes(
            message_bytes,
            resolved_address,
            self.port,
            retries=self.retries,
            retry_delay_ms=retry_delay_ms,
            address_source=source,
            on_retry=self._log_retry,
            on_success=self._log_success,
        )

    @classmethod
    def send_many(
        cls,
        alert: AlertPayload,
        ports: list[int],
        broadcast_address: str = "<broadcast>",
        retries: int = 1,
        retry_delay_ms: int = 150,
        low_resource_mode: bool = False,
    ) -> list[dict]:
        message_bytes = cls._build_message_bytes(alert)
        resolved_address, source = resolve_broadcast_address_with_source(broadcast_address)
        effective_delay_ms = resolve_retry_delay_ms(
            retry_delay_ms,
            low_resource_mode=low_resource_mode,
        )
        return send_udp_bytes_to_ports(
            message_bytes,
            resolved_address,
            ports,
            retries=max(0, int(retries)),
            retry_delay_ms=effective_delay_ms,
            address_source=source,
            max_workers=min(3, len(ports)) if ports else 1,
            on_retry=cls._log_retry,
            on_success=cls._log_success,
        )
