from __future__ import annotations

import logging
import socket
import threading
from typing import Callable, List, Optional

logger = logging.getLogger(__name__)

PING_MSG = "ANGEL_GUARDIAN_PING"
ACK_MSG = "ANGEL_GUARDIAN_ACK"


class SingleInstanceGuard:
    """Garantiza la ejecución de una única instancia de la GUI del Servidor con Handshake PING/ACK.
    - Realiza apretón de manos para confirmar que la instancia activa es Ángel Guardián.
    - Si se confirma instancia previa, envía orden FOCUS a la ventana primaria y finaliza la secundaria.
    - Si el puerto está ocupado por una aplicación ajena (sin respuesta ACK), intenta el puerto secundario de respaldo.
    """

    def __init__(self, primary_port: int, fallback_port: Optional[int] = None, on_focus_callback: Optional[Callable[[], None]] = None) -> None:
        self.ports: List[int] = [primary_port]
        if fallback_port and fallback_port != primary_port:
            self.ports.append(fallback_port)
        self.on_focus_callback = on_focus_callback
        self.server_socket: Optional[socket.socket] = None
        self.bound_port: Optional[int] = None
        self.is_owner = False
        self._running = False

    def acquire_or_focus(self) -> bool:
        """Intenta adquirir el puerto o enfocar la instancia primaria existente."""
        for p in self.ports:
            if self._try_focus_existing_instance(p):
                logger.info("Instancia previa de GUI Servidor enfocada en puerto %d.", p)
                return False

            if self._try_bind_port(p):
                self.bound_port = p
                self.is_owner = True
                self._start_listener()
                logger.info("GUI de Servidor iniciada como primaria en puerto %d.", p)
                return True

        logger.warning("No se pudo enlazar socket de control único de GUI. Iniciando normalmente...")
        return True

    def _try_focus_existing_instance(self, port: int) -> bool:
        try:
            client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            client.settimeout(1.5)
            client.connect(("127.0.0.1", port))
            client.sendall(f"{PING_MSG}\nFOCUS\n".encode("utf-8"))
            response = client.recv(1024).decode("utf-8", errors="ignore")
            client.close()
            return ACK_MSG in response
        except Exception:
            return False

    def _try_bind_port(self, port: int) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(2)
            self.server_socket = sock
            return True
        except (socket.error, OSError):
            return False

    def _start_listener(self) -> None:
        self._running = True
        if self.server_socket:
            self.server_socket.settimeout(1.0)

        def _listen() -> None:
            while self._running and self.server_socket:
                try:
                    conn, _ = self.server_socket.accept()
                except (socket.timeout, OSError):
                    continue
                except Exception:
                    break

                try:
                    conn.settimeout(1.0)
                    data = conn.recv(1024).decode("utf-8", errors="ignore")
                    if PING_MSG in data:
                        conn.sendall(f"{ACK_MSG}\n".encode("utf-8"))
                    conn.close()
                    if "FOCUS" in data and self.on_focus_callback:
                        self.on_focus_callback()
                except Exception:
                    try:
                        conn.close()
                    except Exception:
                        pass

        t = threading.Thread(target=_listen, daemon=True)
        t.start()

    def release(self) -> None:
        self._running = False
        if self.server_socket:
            try:
                self.server_socket.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                self.server_socket.close()
            except Exception:
                pass
            self.server_socket = None
