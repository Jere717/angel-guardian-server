from __future__ import annotations

import hmac
import hashlib
import json
import logging
import socket
import time

from app.utils import resolve_broadcast_address_with_source
logger = logging.getLogger(__name__)


def send_broadcast(
    payload: dict,
    broadcast_address: str,
    port: int,
    retries: int = 1,
    retry_delay_ms: int = 150,
    secret_key: str = "TU_CLAVE_SUPER_SECRETA_LAN",
) -> dict:
    # Generar la firma HMAC-SHA256 para el payload
    data_json = json.dumps(payload, separators=(',', ':'), ensure_ascii=True)
    signature = hmac.new(
        secret_key.encode(),
        data_json.encode(),
        hashlib.sha256
    ).hexdigest()
    
    # Crear el paquete seguro con data y signature
    secure_packet = {
        "data": payload,
        "signature": signature
    }
    
    message_bytes = json.dumps(secure_packet, ensure_ascii=True).encode("utf-8")
    resolved_address, source = resolve_broadcast_address_with_source(broadcast_address)
    udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    attempts = max(1, retries + 1)
    sent = 0
    try:
        for attempt in range(attempts):
            udp_socket.sendto(message_bytes, (resolved_address, port))
            sent += 1
            if attempt < attempts - 1:
                time.sleep(max(0, retry_delay_ms) / 1000.0)
        logger.info(
            "LAN: Broadcast seguro enviado (%s intentos) a %s (%s).",
            sent,
            resolved_address,
            source,
        )
    finally:
        udp_socket.close()

    return {
        "status": "success",
        "attempts": sent,
        "address": resolved_address,
        "address_source": source,
        "port": port,
    }
