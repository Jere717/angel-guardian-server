from __future__ import annotations

import argparse
import logging
import os
import threading
import tkinter as tk
from tkinter import messagebox
from typing import Tuple

import uvicorn

from app.config import load_config
from app.logging_utils import configure_logging
from app.utils import get_default_config_path, get_ip_local


logger = logging.getLogger(__name__)


def _load_gui_config_or_report(path: str):
    try:
        return load_config(path)
    except RuntimeError as exc:
        logger.critical("Configuración inválida: %s", exc)
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "No se puede iniciar Ángel Guardián",
                f"{exc}\n\nNo se iniciaron los servicios. Corrige la configuración y vuelve a abrir el programa.",
                parent=root,
            )
            root.destroy()
        except tk.TclError:
            pass
        raise SystemExit(2) from None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Angel Guardian - GUI y API")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--gui", action="store_true", help="Abrir solo la interfaz grafica")
    mode.add_argument("--api", action="store_true", help="Ejecutar solo la API")
    mode.add_argument("--both", action="store_true", help="Ejecutar GUI + API")

    parser.add_argument(
        "--config",
        default=get_default_config_path(),
        help="Ruta de configuracion",
    )
    parser.add_argument("--minimized", action="store_true", help="Iniciar minimizado en la bandeja de entrada")
    parser.add_argument("--host", default=os.getenv("HOST", "0.0.0.0"), help="Host API")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8717")), help="Puerto API")

    return parser.parse_args()


def _is_api_already_running(host: str, port: int) -> bool:
    try:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", port)) == 0
    except Exception:
        return False


def _run_api(host: str, port: int) -> None:
    uvicorn.run(
        "app.main:app",
        host=host,
        port=port,
        reload=False,
        log_config=None,
    )


def _start_api_thread(host: str, port: int) -> Tuple[uvicorn.Server, threading.Thread]:
    config = uvicorn.Config(
        "app.main:app",
        host=host,
        port=port,
        log_level="info",
        log_config=None,
    )
    server = uvicorn.Server(config)

    def run_server() -> None:
        try:
            server.run()
        except Exception:
            logger.exception(
                "La API no pudo iniciar. Revisa la configuración, PostgreSQL y el registro "
                "de errores; el panel no realizará despachos hasta que la API responda."
            )

    thread = threading.Thread(target=run_server, name="angel-guardian-api", daemon=True)
    thread.start()
    return server, thread


def _resolve_api_base_url(host: str, port: int) -> str:
    normalized = host.strip()
    if normalized in {"0.0.0.0", "::"}:
        actual_ip = get_ip_local()
        normalized = actual_ip if actual_ip else "127.0.0.1"
    return f"http://{normalized}:{port}"


def main() -> None:
    args = parse_args()
    try:
        configure_logging()
    except OSError as exc:
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "No se puede iniciar Ángel Guardián",
                f"No se pudo crear el registro de diagnóstico ({type(exc).__name__}). "
                "Comprueba los permisos de la carpeta de datos local del usuario.",
                parent=root,
            )
            root.destroy()
        except tk.TclError:
            pass
        raise SystemExit(2) from None

    try:
        from app.dependency_guard import ensure_dependencies
        ensure_dependencies()
    except Exception as exc:
        logger.warning("Auto-diagnóstico de dependencias omitido por error: %s", exc)

    run_gui_only = args.gui
    run_api_only = args.api

    if run_api_only:
        _run_api(args.host, args.port)
        return

    from app.ui.gui import run_gui

    # Si la API ya está viva en el puerto (p.ej. servicio NSSM de fondo), conectarse directamente
    api_alive = _is_api_already_running(args.host, args.port)
    if run_gui_only or api_alive:
        config = _load_gui_config_or_report(args.config)
        run_gui(config, args.config, api_base_url=_resolve_api_base_url(args.host, args.port), start_minimized=args.minimized)
        return

    # GUI + API en primer arranque
    config = _load_gui_config_or_report(args.config)
    logger.info("Iniciando API en http://%s:%s", args.host, args.port)
    server, thread = _start_api_thread(args.host, args.port)

    run_gui(config, args.config, api_base_url=_resolve_api_base_url(args.host, args.port), start_minimized=args.minimized)

    logger.info("Cerrando API...")
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    main()
