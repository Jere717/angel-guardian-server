from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import socket
import time
from typing import Callable


RetryLogger = Callable[[int, int, int], None]
SuccessLogger = Callable[[int, int, str, str], None]


def resolve_retry_delay_ms(retry_delay_ms: int, low_resource_mode: bool = False) -> int:
    effective_delay = max(0, int(retry_delay_ms))
    if low_resource_mode:
        return min(effective_delay, 50)
    return effective_delay


def send_udp_bytes(
    message_bytes: bytes,
    resolved_address: str,
    port: int,
    retries: int = 1,
    retry_delay_ms: int = 150,
    address_source: str = "manual",
    on_retry: RetryLogger | None = None,
    on_success: SuccessLogger | None = None,
) -> dict:
    udp_socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_socket.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)

    attempts = max(1, int(retries) + 1)
    delay_ms = max(0, int(retry_delay_ms))
    sent = 0
    try:
        for attempt in range(attempts):
            udp_socket.sendto(message_bytes, (resolved_address, port))
            sent += 1
            if attempt < attempts - 1:
                if on_retry is not None:
                    on_retry(port, attempt + 1, attempts - 1)
                if delay_ms:
                    time.sleep(delay_ms / 1000.0)
    finally:
        udp_socket.close()

    if on_success is not None:
        on_success(port, sent, resolved_address, address_source)

    return {
        "status": "success",
        "attempts": sent,
        "address": resolved_address,
        "address_source": address_source,
        "port": port,
    }


def send_udp_bytes_to_ports(
    message_bytes: bytes,
    resolved_address: str,
    ports: list[int],
    retries: int = 1,
    retry_delay_ms: int = 150,
    address_source: str = "manual",
    max_workers: int = 3,
    on_retry: RetryLogger | None = None,
    on_success: SuccessLogger | None = None,
) -> list[dict]:
    if not ports:
        return []

    if len(ports) == 1:
        return [
            send_udp_bytes(
                message_bytes,
                resolved_address,
                ports[0],
                retries=retries,
                retry_delay_ms=retry_delay_ms,
                address_source=address_source,
                on_retry=on_retry,
                on_success=on_success,
            )
        ]

    worker_count = max(1, min(int(max_workers), len(ports)))
    results: list[dict | None] = [None] * len(ports)

    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="lan-send") as executor:
        future_map = {
            executor.submit(
                send_udp_bytes,
                message_bytes,
                resolved_address,
                port,
                retries,
                retry_delay_ms,
                address_source,
                on_retry,
                on_success,
            ): index
            for index, port in enumerate(ports)
        }
        for future, index in future_map.items():
            port = ports[index]
            try:
                results[index] = future.result()
            except Exception as exc:
                results[index] = {"status": "error", "detail": str(exc), "port": port}

    return [item for item in results if item is not None]
