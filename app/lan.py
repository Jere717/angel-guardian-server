from __future__ import annotations

import hmac
import hashlib
import json
import logging

from app.lan_transport import resolve_retry_delay_ms, send_udp_bytes, send_udp_bytes_to_ports
from app.utils import isoformat_z, resolve_broadcast_address_with_source, utcnow
logger = logging.getLogger(__name__)


def build_signed_packet_dict(payload: dict, secret_key: str) -> dict:
    payload_to_sign = dict(payload or {})
    payload_to_sign.setdefault("timestamp", isoformat_z(utcnow()))

    data_json = json.dumps(payload_to_sign, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    signature = hmac.new(
        secret_key.encode(),
        data_json.encode(),
        hashlib.sha256,
    ).hexdigest()

    return {
        "data": payload_to_sign,
        "signature": signature,
    }


def build_signed_packet(payload: dict, secret_key: str) -> bytes:
    secure_packet = build_signed_packet_dict(payload, secret_key)
    return json.dumps(secure_packet, ensure_ascii=False).encode("utf-8")


def build_flat_signed_packet(payload: dict, secret_key: str) -> bytes:
    payload_to_sign = dict(payload or {})
    payload_to_sign.setdefault("sent_time", isoformat_z(utcnow()))
    payload_json = json.dumps(payload_to_sign, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    signature = hmac.new(
        secret_key.encode(),
        payload_json.encode(),
        hashlib.sha256,
    ).hexdigest()
    packet = dict(payload_to_sign)
    packet["signature"] = signature
    return json.dumps(packet, ensure_ascii=False).encode("utf-8")


def _build_signed_packet(payload: dict, secret_key: str) -> bytes:
    return build_flat_signed_packet(payload, secret_key)


def _log_retry(port: int, attempt: int, retry_total: int) -> None:
    logger.info("LAN: Reintentando broadcast seguro en puerto %s (%s/%s)...", port, attempt, retry_total)


def _log_success(port: int, attempts: int, resolved_address: str, source: str) -> None:
    logger.info(
        "LAN: Broadcast seguro enviado por puerto %s (%s intentos) a %s (%s).",
        port,
        attempts,
        resolved_address,
        source,
    )


def send_broadcast(
    payload: dict,
    broadcast_address: str,
    port: int,
    retries: int = 1,
    retry_delay_ms: int = 150,
    secret_key: str = "TU_CLAVE_SUPER_SECRETA_LAN",
    resolved_address: str | None = None,
    address_source: str | None = None,
    low_resource_mode: bool = False,
) -> dict:
    message_bytes = _build_signed_packet(payload, secret_key)
    if resolved_address is None or address_source is None:
        resolved_address, address_source = resolve_broadcast_address_with_source(broadcast_address)
    retry_delay_ms = resolve_retry_delay_ms(
        retry_delay_ms,
        low_resource_mode=low_resource_mode,
    )
    return send_udp_bytes(
        message_bytes,
        resolved_address,
        port,
        retries=max(0, int(retries)),
        retry_delay_ms=retry_delay_ms,
        address_source=address_source,
        on_retry=_log_retry,
        on_success=_log_success,
    )


def send_broadcast_to_ports(
    payload: dict,
    broadcast_address: str,
    ports: list[int],
    retries: int = 1,
    retry_delay_ms: int = 150,
    secret_key: str = "TU_CLAVE_SUPER_SECRETA_LAN",
    low_resource_mode: bool = False,
) -> list[dict]:
    if not ports:
        return []

    message_bytes = _build_signed_packet(payload, secret_key)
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
        max_workers=min(3, len(ports)),
        on_retry=_log_retry,
        on_success=_log_success,
    )
