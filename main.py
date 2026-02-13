from __future__ import annotations

import argparse
import logging

from app.config import AppConfig, load_config
from app.dispatcher import dispatch_alert
from app.logging_utils import configure_logging
from app.models import AlertPayload, generate_event_id
from app.ui.gui import run_gui


def build_alert(args: argparse.Namespace, config: AppConfig) -> AlertPayload:
    if args.event_id:
        event_id = args.event_id.strip()
    else:
        event_id = generate_event_id()
    title = (args.title or config.default_title or "Alerta Escolar").strip()
    message = args.message if args.message is not None else config.default_message
    return AlertPayload(event_id=event_id, title=title, message=message)


def build_runtime_config(args: argparse.Namespace, base: AppConfig) -> AppConfig:
    data = base.to_dict()
    if args.topic:
        data["fcm_topic"] = args.topic
    if args.lan_port is not None:
        data["lan_port"] = args.lan_port
    if args.broadcast:
        data["broadcast_address"] = args.broadcast
    if args.credentials:
        data["firebase_credentials_path"] = args.credentials
    return AppConfig.from_dict(data)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sistema de Alertas Escolares")
    parser.add_argument("--config", default="config.json", help="Ruta del archivo de configuracion")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--gui", action="store_true", help="Abrir interfaz grafica")
    mode_group.add_argument("--cli", action="store_true", help="Ejecutar en modo linea de comandos")

    parser.add_argument("--event-id", dest="event_id", help="Event ID para la alerta")
    parser.add_argument("--title", help="Titulo de la alerta")
    parser.add_argument("--message", help="Mensaje de la alerta")

    parser.add_argument("--topic", help="Topic FCM")
    parser.add_argument("--lan-port", type=int, help="Puerto LAN")
    parser.add_argument("--broadcast", help="Direccion broadcast")
    parser.add_argument("--credentials", help="Ruta del JSON de credenciales")

    channel_group = parser.add_mutually_exclusive_group()
    channel_group.add_argument("--lan-only", action="store_true", help="Enviar solo por LAN")
    channel_group.add_argument("--fcm-only", action="store_true", help="Enviar solo por FCM")
    parser.add_argument("--no-lan", action="store_true", help="No enviar por LAN")
    parser.add_argument("--no-fcm", action="store_true", help="No enviar por FCM")

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = load_config(args.config)

    has_cli_inputs = any(
        [
            args.event_id,
            args.title,
            args.message is not None,
            args.topic,
            args.lan_port is not None,
            args.broadcast,
            args.credentials,
            args.lan_only,
            args.fcm_only,
            args.no_lan,
            args.no_fcm,
        ]
    )

    if args.gui or (not args.cli and not has_cli_inputs):
        run_gui(config, args.config)
        return

    configure_logging()
    runtime_config = build_runtime_config(args, config)
    alert = build_alert(args, runtime_config)

    send_lan = runtime_config.enable_lan and not args.no_lan
    send_fcm = runtime_config.enable_fcm and not args.no_fcm

    if args.lan_only:
        send_fcm = False
    if args.fcm_only:
        send_lan = False

    logging.getLogger(__name__).info("--- INICIANDO ENVIO DE ALERTAS ---")
    results = dispatch_alert(alert, runtime_config, send_lan=send_lan, send_fcm=send_fcm)
    logging.getLogger(__name__).info("Resultado final: %s", results)
    logging.getLogger(__name__).info("--- PROCESO FINALIZADO ---")


if __name__ == "__main__":
    main()
