from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app import crud, fcm, lan, models, schemas
from app.utils import api_response, isoformat_z, load_settings, utcnow, validate_topics

logger = logging.getLogger(__name__)

settings = load_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

app = FastAPI(title="Angel Guardian API", version="1.0.0")

_scheduler_thread: threading.Thread | None = None
_scheduler_stop_event: threading.Event | None = None


def _clean_topics(topics: list[str]) -> list[str]:
    clean = [topic.strip() for topic in topics if topic and topic.strip()]
    unique = []
    seen = set()
    for topic in clean:
        if topic not in seen:
            unique.append(topic)
            seen.add(topic)
    return unique


def _topic_for_role(role: str) -> str:
    normalized = (role or "").strip().lower()
    if normalized == "student":
        return settings.fcm_topic_students
    if normalized == "staff":
        return settings.fcm_topic_staff
    if normalized in {"familias", "family", "families"}:
        return settings.fcm_topic_families
    return settings.fcm_topic_students


def _validate_role_initial_grade(role: str, initial_grade: int | None) -> int | None:
    normalized = (role or "").strip().lower()
    if normalized == "student":
        if initial_grade is None:
            raise HTTPException(status_code=400, detail="El grado inicial es obligatorio para estudiantes")
        return initial_grade
    return None


def _lan_ports_for_topics(topics: list[str]) -> list[int]:
    mapping = {
        settings.fcm_topic_students: settings.lan_port_students,
        settings.fcm_topic_staff: settings.lan_port_staff,
        settings.fcm_topic_families: settings.lan_port_families,
    }
    ports: list[int] = []
    for topic in topics:
        port = mapping.get(topic, settings.lan_port_students)
        if port not in ports:
            ports.append(port)
    return ports


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _clean_lan_ports(ports: list[int]) -> list[int]:
    unique: list[int] = []
    for port in ports:
        try:
            value = int(port)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Puerto LAN invalido")
        if value < 1 or value > 65535:
            raise HTTPException(status_code=400, detail="Puerto LAN fuera de rango")
        if value not in unique:
            unique.append(value)
    return unique


def _normalize_targets(targets: list[str]) -> list[str]:
    aliases = {
        "students": "students",
        "student": "students",
        "staff": "staff",
        "families": "families",
        "family": "families",
        "familia": "families",
        "familias": "families",
    }
    unique: list[str] = []
    for target in targets or []:
        normalized = (target or "").strip().lower()
        if not normalized:
            continue
        canonical = aliases.get(normalized)
        if not canonical:
            raise HTTPException(status_code=400, detail=f"Target invalido: {target}")
        if canonical not in unique:
            unique.append(canonical)
    if not unique:
        raise HTTPException(status_code=400, detail="Targets vacios o invalidos")
    return unique


def _normalize_modes(modes: list[str]) -> set[str]:
    aliases = {"lan": "lan", "fcm": "fcm"}
    normalized_modes: set[str] = set()
    for mode in modes or []:
        normalized = (mode or "").strip().lower()
        if not normalized:
            continue
        canonical = aliases.get(normalized)
        if not canonical:
            raise HTTPException(status_code=400, detail=f"Modo invalido: {mode}")
        normalized_modes.add(canonical)
    if not normalized_modes:
        raise HTTPException(status_code=400, detail="Modos vacios o invalidos")
    return normalized_modes


def _resolve_gateway_channels(
    targets: list[str],
    modes: set[str],
) -> tuple[list[str], list[int], bool, bool]:
    send_lan = "lan" in modes
    send_fcm = "fcm" in modes
    if not send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")

    mapping = {
        "students": (settings.fcm_topic_students, settings.lan_port_students),
        "staff": (settings.fcm_topic_staff, settings.lan_port_staff),
        "families": (settings.fcm_topic_families, settings.lan_port_families),
    }
    topics: list[str] = []
    ports: list[int] = []
    for target in targets:
        topic, port = mapping.get(target, (settings.fcm_topic_students, settings.lan_port_students))
        if send_fcm and topic not in topics:
            topics.append(topic)
        if send_lan and port not in ports:
            ports.append(port)

    if send_fcm:
        try:
            topics = validate_topics(topics)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if send_lan:
        ports = _clean_lan_ports(ports)

    return topics, ports, send_lan, send_fcm


def _extract_auth_token(request: Request, payload: schemas.TriggerAlertRequest) -> str | None:
    header_token = request.headers.get("x-auth-token") or request.headers.get("x-gatillador-token")
    auth_header = request.headers.get("authorization")
    token = payload.auth_token or header_token
    if not token and auth_header:
        scheme, _, value = auth_header.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            token = value.strip()
    return token


def _require_trigger_auth(token: str | None) -> str:
    configured = (settings.trigger_auth_token or "").strip()
    if not configured:
        raise HTTPException(
            status_code=503,
            detail="Token de autenticacion no configurado",
        )
    if not token or token.strip() != configured:
        raise HTTPException(status_code=401, detail="Credenciales invalidas")
    return token.strip()


def _schedule_to_dict(schedule: models.ScheduledNotification) -> dict:
    return {
        "schedule_id": schedule.id,
        "status": schedule.status,
        "title": schedule.title,
        "body": schedule.body,
        "topics": schedule.topics or [],
        "lan_ports": schedule.lan_ports or [],
        "send_lan": schedule.send_lan,
        "send_fcm": schedule.send_fcm,
        "send_at": isoformat_z(schedule.scheduled_for),
        "expires_at": isoformat_z(schedule.expires_at) if schedule.expires_at else None,
        "created_at": isoformat_z(schedule.created_at),
        "sending_started_at": isoformat_z(schedule.sending_started_at)
        if schedule.sending_started_at
        else None,
        "sent_at": isoformat_z(schedule.sent_at) if schedule.sent_at else None,
        "expired_at": isoformat_z(schedule.expired_at) if schedule.expired_at else None,
        "cancelled_at": isoformat_z(schedule.cancelled_at) if schedule.cancelled_at else None,
        "message_id": schedule.message_id,
        "last_error": schedule.last_error,
        "result": schedule.result,
    }


def _send_notification(
    db: Session,
    title: str,
    body: str,
    topics: list[str],
    send_lan: bool,
    send_fcm: bool,
    lan_ports: list[int] | None = None,
    event_id: str | None = None,
) -> dict:
    if not send_lan and not send_fcm:
        return {"status": "error", "detail": "No hay canales habilitados para el envio"}

    message = crud.create_message(db, title, body, settings.default_source)

    clean_topics = _clean_topics(topics)
    if not clean_topics:
        clean_topics = [settings.fcm_topic_students]

    lan_result = {"status": "skipped", "detail": "sendLAN false"}
    if send_lan:
        if settings.enable_lan:
            lan_payload = {
                "messageId": message.message_id,
                "title": title,
                "body": body,
                "source": settings.default_source,
            }
            if event_id:
                lan_payload["eventId"] = models.build_channel_event_id(event_id, "lan")
                lan_payload["correlationId"] = event_id
                lan_payload["channel"] = "LAN"
            lan_results = []
            ports = _clean_lan_ports(lan_ports or []) if lan_ports else _lan_ports_for_topics(clean_topics)
            for port in ports:
                try:
                    result = lan.send_broadcast(
                        lan_payload,
                        settings.broadcast_address,
                        port,
                        settings.lan_retries,
                        settings.lan_retry_delay_ms,
                    )
                except Exception as exc:
                    result = {"status": "error", "detail": str(exc), "port": port}
                lan_results.append(result)
            if lan_results:
                has_error = any(item.get("status") == "error" for item in lan_results)
                has_success = any(item.get("status") == "success" for item in lan_results)
                status = "success"
                if has_error and has_success:
                    status = "partial"
                elif has_error and not has_success:
                    status = "error"
                lan_result = {"status": status, "targets": lan_results}
                if len(lan_results) == 1:
                    lan_result.update(lan_results[0])
            else:
                lan_result = {"status": "skipped", "detail": "No LAN ports resolved"}
        else:
            lan_result = {"status": "skipped", "detail": "LAN disabled"}

    if not send_fcm:
        fcm_result = {"status": "skipped", "detail": "sendFCM false"}
    elif settings.enable_fcm:
        try:
            extra_data = None
            if event_id:
                extra_data = {
                    "eventId": models.build_channel_event_id(event_id, "fcm"),
                    "correlationId": event_id,
                    "channel": "FCM",
                }
            fcm_result = fcm.send_notification_to_topics(
                title,
                body,
                message.message_id,
                settings.default_source,
                clean_topics,
                settings.firebase_credentials_path,
                extra_data=extra_data,
            )
        except Exception as exc:  # pragma: no cover - external dependency
            fcm_result = {"status": "error", "detail": str(exc)}
    else:
        fcm_result = {"status": "skipped", "detail": "FCM disabled"}

    errors = 0
    success = 0
    lan_status = lan_result.get("status") if lan_result else None
    if lan_status == "success":
        success += 1
    elif lan_status == "partial":
        success += 1
        errors += 1
    elif lan_status == "error":
        errors += 1

    fcm_status = fcm_result.get("status") if fcm_result else None
    if fcm_status == "success":
        success += 1
    elif fcm_status == "error":
        errors += 1

    if errors and success:
        status = "partial"
    elif errors and not success:
        status = "error"
    else:
        status = "success"

    detail = None
    if status == "error":
        detail = "Envio fallido en todos los canales"

    response = {
        "status": status,
        "message_id": message.message_id,
        "lan": lan_result,
        "fcm": fcm_result,
    }
    if detail:
        response["detail"] = detail
    return response


def _scheduler_loop(stop_event: threading.Event) -> None:
    logger.info(
        "Scheduler activo. Poll=%ss Grace=%ss Batch=%s",
        settings.schedule_poll_seconds,
        settings.schedule_grace_seconds,
        settings.schedule_max_batch,
    )
    while not stop_event.is_set():
        try:
            now = utcnow()
            with SessionLocal() as db:
                stale_after = max(
                    settings.schedule_grace_seconds,
                    settings.schedule_poll_seconds * 4,
                )
                crud.recover_stale_schedules(db, now, stale_after)
                crud.expire_overdue_schedules(db, now)
                due_ids = crud.claim_due_schedules(db, now, settings.schedule_max_batch)
            for schedule_id in due_ids:
                _process_scheduled_notification(schedule_id)
        except Exception:
            logger.exception("Error en scheduler de envios programados")
        stop_event.wait(settings.schedule_poll_seconds)


def _process_scheduled_notification(schedule_id: int) -> None:
    with SessionLocal() as db:
        schedule = crud.get_scheduled_notification(db, schedule_id)
        if not schedule:
            return
        if schedule.status != models.SCHEDULE_STATUS_SENDING:
            return

        try:
            result = _send_notification(
                db,
                schedule.title,
                schedule.body,
                schedule.topics or [],
                schedule.send_lan,
                schedule.send_fcm,
                schedule.lan_ports or [],
            )
            status = result.get("status")
            if status == "error":
                crud.mark_schedule_failed(
                    db,
                    schedule,
                    result.get("detail", "Error al enviar notificacion"),
                    result,
                )
            else:
                crud.mark_schedule_sent(
                    db,
                    schedule,
                    result["message_id"],
                    result,
                    utcnow(),
                )
        except Exception as exc:  # pragma: no cover - external dependency
            crud.mark_schedule_failed(db, schedule, str(exc))


def _start_scheduler() -> None:
    global _scheduler_thread, _scheduler_stop_event
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _scheduler_stop_event = threading.Event()
    _scheduler_thread = threading.Thread(
        target=_scheduler_loop,
        args=(_scheduler_stop_event,),
        name="schedule-worker",
        daemon=True,
    )
    _scheduler_thread.start()


def _stop_scheduler() -> None:
    global _scheduler_thread, _scheduler_stop_event
    if _scheduler_stop_event:
        _scheduler_stop_event.set()
    if _scheduler_thread:
        _scheduler_thread.join(timeout=5)


@app.on_event("startup")
def on_startup() -> None:
    models.Base.metadata.create_all(bind=engine)
    _start_scheduler()


@app.on_event("shutdown")
def on_shutdown() -> None:
    _stop_scheduler()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.exception_handler(HTTPException)
async def http_exception_handler(_, exc: HTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        message = str(exc.detail.get("message", "Error"))
    else:
        message = str(exc.detail)
    return JSONResponse(
        status_code=exc.status_code,
        content=api_response("error", message),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error: %s", exc)
    return JSONResponse(
        status_code=500,
        content=api_response("error", "Error interno del servidor"),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=api_response("error", "Validacion fallida", {"errors": exc.errors()}),
    )


@app.get("/api/v1/status")
def gateway_status() -> dict:
    return api_response(
        "success",
        "Servidor en linea",
        {"server_time": isoformat_z(utcnow()), "version": app.version},
    )


@app.post("/api/v1/trigger_alert")
def trigger_alert(
    payload: schemas.TriggerAlertRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict:
    token = _extract_auth_token(request, payload)
    token = _require_trigger_auth(token)
    trigger_user = (
        request.headers.get("x-trigger-user")
        or request.headers.get("x-gatillador-user")
        or token
    )

    event_id = (payload.alert.event_id or "").strip()
    if not event_id:
        event_id = models.generate_event_id()

    title = payload.alert.title.strip()
    body = payload.alert.message.strip()
    if not title:
        raise HTTPException(status_code=400, detail="Titulo invalido")
    if not body:
        raise HTTPException(status_code=400, detail="Mensaje invalido")

    targets = _normalize_targets(payload.targets)
    modes = _normalize_modes(payload.modes)
    topics, lan_ports, send_lan, send_fcm = _resolve_gateway_channels(targets, modes)

    result = _send_notification(
        db,
        title,
        body,
        topics,
        send_lan,
        send_fcm,
        lan_ports,
        event_id=event_id,
    )

    timestamp = isoformat_z(utcnow())
    lan_status = result.get("lan", {}).get("status")
    fcm_status = result.get("fcm", {}).get("status")
    logger.info(
        "Gatillador=%s Evento=%s Hora=%s Targets=%s Modos=%s LAN=%s FCM=%s",
        trigger_user,
        event_id,
        timestamp,
        targets,
        sorted([mode.upper() for mode in modes]),
        lan_status,
        fcm_status,
    )

    return api_response(
        result["status"],
        "Alerta procesada",
        {
            "event_id": event_id,
            "message_id": result.get("message_id"),
            "targets": targets,
            "modes": sorted([mode.upper() for mode in modes]),
            "lan_ports": lan_ports if send_lan else [],
            "topics": topics if send_fcm else [],
            "lan": result.get("lan"),
            "fcm": result.get("fcm"),
        },
    )


@app.post("/api/users")
def create_user(payload: schemas.UserCreate, db: Session = Depends(get_db)) -> dict:
    if crud.get_user_by_dni(db, payload.dni):
        raise HTTPException(status_code=400, detail="DNI ya registrado")

    initial_grade = _validate_role_initial_grade(payload.role.value, payload.initial_grade)
    user = crud.create_user(
        db,
        payload.dni,
        payload.first_name.strip(),
        payload.last_name.strip(),
        payload.role.value,
        initial_grade,
    )
    return api_response(
        "success",
        "Usuario creado",
        {"user_id": user.id},
    )




@app.get("/api/users")
def list_users(include_inactive: bool = True, db: Session = Depends(get_db)) -> dict:
    users = crud.list_users(db, include_inactive)
    items = []
    for user in users:
        device = crud.get_latest_device(db, user.id)
        activated = device is not None
        activated_at = isoformat_z(device.activated_at) if device else None
        items.append(
            {
                "user_id": user.id,
                "dni": user.dni,
                "first_name": user.first_name,
                "last_name": user.last_name,
                "name": user.name,
                "role": user.role,
                "initial_grade": user.initial_grade,
                "active": user.active,
                "created_at": isoformat_z(user.created_at),
                "activated": activated,
                "device_id": device.id if device else None,
                "activated_at": activated_at,
            }
        )
    return api_response("success", "Usuarios", {"items": items})


@app.patch("/api/users/{user_id}")
def update_user(user_id: int, payload: schemas.UserUpdate, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    if payload.dni and payload.dni != user.dni:
        if crud.get_user_by_dni(db, payload.dni):
            raise HTTPException(status_code=400, detail="DNI ya registrado")

    role_value = payload.role.value if payload.role else user.role
    initial_grade_value = payload.initial_grade if payload.initial_grade is not None else user.initial_grade
    if role_value == "student" and initial_grade_value is None:
        raise HTTPException(status_code=400, detail="El grado inicial es obligatorio para estudiantes")

    force_grade = False
    initial_grade_param = None
    if payload.initial_grade is not None:
        initial_grade_param = payload.initial_grade
    elif role_value != "student" and payload.role is not None:
        force_grade = True
        initial_grade_param = None

    updated = crud.update_user(
        db,
        user,
        dni=payload.dni,
        first_name=payload.first_name,
        last_name=payload.last_name,
        role=payload.role.value if payload.role else None,
        initial_grade=initial_grade_param,
        active=payload.active,
        force_grade=force_grade,
    )
    device = crud.get_latest_device(db, user_id)
    activated = device is not None
    activated_at = isoformat_z(device.activated_at) if device else None

    return api_response(
        "success",
        "Usuario actualizado",
        {
            "user_id": updated.id,
            "dni": updated.dni,
            "first_name": updated.first_name,
            "last_name": updated.last_name,
            "name": updated.name,
            "role": updated.role,
            "initial_grade": updated.initial_grade,
            "active": updated.active,
            "created_at": isoformat_z(updated.created_at),
            "activated": activated,
            "device_id": device.id if device else None,
            "activated_at": activated_at,
        },
    )


@app.delete("/api/users/{user_id}")
def deactivate_user(user_id: int, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    crud.deactivate_user(db, user)
    return api_response("success", "Usuario desactivado", {"user_id": user.id})

@app.post("/api/users/{user_id}/activation")
def create_activation(user_id: int, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if not user.dni:
        raise HTTPException(status_code=400, detail="Usuario sin DNI")

    activation = crud.create_activation(db, user_id)
    qr_data = f"angelguardian://activate?dni={user.dni}&code={activation.code}"
    return api_response(
        "success",
        "Codigo de activacion generado",
        {
            "code": activation.code,
            "expires_at": isoformat_z(activation.expires_at),
            "qr_data": qr_data,
        },
    )


@app.get("/api/users/{user_id}")
def get_user_status(user_id: int, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    device = crud.get_latest_device(db, user_id)
    activated = device is not None
    activated_at = isoformat_z(device.activated_at) if device else None

    return api_response(
        "success",
        "Usuario encontrado",
        {
            "user_id": user.id,
            "dni": user.dni,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "name": user.name,
            "role": user.role,
            "initial_grade": user.initial_grade,
            "active": user.active,
            "created_at": isoformat_z(user.created_at),
            "activated": activated,
            "device_id": device.id if device else None,
            "activated_at": activated_at,
        },
    )


@app.post("/api/activate")
def activate_device(payload: schemas.ActivationRequest, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user_by_dni(db, payload.dni)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    activation = crud.get_activation(db, user.id, payload.code)
    if not activation:
        raise HTTPException(status_code=400, detail="Codigo de activacion invalido")
    if activation.used:
        raise HTTPException(status_code=400, detail="Codigo de activacion ya utilizado")
    expires_at = activation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < utcnow():
        raise HTTPException(status_code=400, detail="Codigo de activacion expirado")

    crud.mark_activation_used(db, activation)
    device = crud.upsert_device(db, user.id, payload.device_uuid, payload.fcm_token)

    topics = [_topic_for_role(user.role)]
    cleanup_topics = [
        settings.fcm_topic_students,
        settings.fcm_topic_staff,
        settings.fcm_topic_families,
    ]
    subscription_result = {"status": "skipped", "detail": "FCM disabled"}
    if settings.enable_fcm:
        token_tail = payload.fcm_token[-8:] if payload.fcm_token else "n/a"
        try:
            fcm.unsubscribe_token_from_topics(
                payload.fcm_token,
                cleanup_topics,
                settings.firebase_credentials_path,
            )
            logger.info("FCM: token ..%s desuscripto de topics %s", token_tail, cleanup_topics)
        except Exception as exc:  # pragma: no cover - external dependency
            logger.warning("FCM: error al desuscribir token ..%s: %s", token_tail, exc)
        try:
            subscription_result = fcm.subscribe_token_to_topics(
                payload.fcm_token,
                topics,
                settings.firebase_credentials_path,
            )
            logger.info("FCM: token ..%s suscripto a topics %s", token_tail, topics)
        except Exception as exc:  # pragma: no cover - external dependency
            subscription_result = {"status": "error", "detail": str(exc)}

    return api_response(
        "success",
        "Dispositivo activado",
        {
            "device_id": device.id,
            "subscribed_topics": topics,
            "subscription": subscription_result,
        },
    )


@app.post("/api/send")
def send_notification(payload: schemas.SendNotification, db: Session = Depends(get_db)) -> dict:
    send_fcm = True if payload.send_fcm is None else bool(payload.send_fcm)
    if not payload.send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")

    result = _send_notification(
        db,
        payload.title,
        payload.body,
        payload.topics,
        payload.send_lan,
        send_fcm,
        payload.lan_ports,
    )

    return api_response(
        result["status"],
        "Notificacion procesada",
        {
            "message_id": result["message_id"],
            "lan": result["lan"],
            "fcm": result["fcm"],
        },
    )


@app.post("/api/schedules")
def create_schedule(payload: schemas.ScheduleNotification, db: Session = Depends(get_db)) -> dict:
    send_fcm = True if payload.send_fcm is None else bool(payload.send_fcm)
    if not payload.send_lan and not send_fcm:
        raise HTTPException(status_code=400, detail="Debe habilitar LAN, FCM o ambos")

    scheduled_for = _ensure_utc(payload.send_at)
    grace_seconds = max(
        settings.schedule_grace_seconds,
        settings.schedule_poll_seconds * 2,
    )
    expires_at = scheduled_for + timedelta(seconds=grace_seconds)

    if payload.send_all:
        topics = [
            settings.fcm_topic_students,
            settings.fcm_topic_staff,
            settings.fcm_topic_families,
        ]
        lan_ports = [
            settings.lan_port_students,
            settings.lan_port_staff,
            settings.lan_port_families,
        ]
    else:
        topics = _clean_topics(payload.topics)
        if not topics:
            topics = [settings.fcm_topic_students]
        if send_fcm:
            try:
                topics = validate_topics(topics)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))
        lan_ports = _clean_lan_ports(payload.lan_ports)
        if payload.send_lan and not lan_ports:
            lan_ports = _lan_ports_for_topics(topics)

    schedule = crud.create_scheduled_notification(
        db,
        payload.title.strip(),
        payload.body.strip(),
        scheduled_for,
        expires_at,
        topics,
        lan_ports,
        payload.send_lan,
        send_fcm,
    )
    return api_response(
        "success",
        "Envio programado",
        {"schedule": _schedule_to_dict(schedule)},
    )


@app.get("/api/schedules")
def list_schedules(
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
    db: Session = Depends(get_db),
) -> dict:
    capped_limit = min(max(1, limit), 200)
    items = crud.list_scheduled_notifications(db, status=status, limit=capped_limit, offset=offset)
    return api_response(
        "success",
        "Envios programados",
        {"items": [_schedule_to_dict(item) for item in items]},
    )


@app.get("/api/schedules/{schedule_id}")
def get_schedule(schedule_id: int, db: Session = Depends(get_db)) -> dict:
    schedule = crud.get_scheduled_notification(db, schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Envio programado no encontrado")
    return api_response(
        "success",
        "Envio programado",
        {"schedule": _schedule_to_dict(schedule)},
    )


@app.delete("/api/schedules/{schedule_id}")
def cancel_schedule(schedule_id: int, db: Session = Depends(get_db)) -> dict:
    schedule = crud.get_scheduled_notification(db, schedule_id)
    if not schedule:
        raise HTTPException(status_code=404, detail="Envio programado no encontrado")
    if schedule.status != models.SCHEDULE_STATUS_SCHEDULED:
        raise HTTPException(
            status_code=400,
            detail="Solo se pueden cancelar envios en estado scheduled",
        )
    crud.cancel_schedule(db, schedule, utcnow())
    return api_response(
        "success",
        "Envio programado cancelado",
        {"schedule_id": schedule.id},
    )


@app.post("/api/schedules/cancel")
def cancel_schedules(status: str = models.SCHEDULE_STATUS_SCHEDULED, db: Session = Depends(get_db)) -> dict:
    if status != models.SCHEDULE_STATUS_SCHEDULED:
        raise HTTPException(status_code=400, detail="Solo se permite cancelar envios scheduled")
    count = crud.cancel_schedules_by_status(db, status, utcnow())
    return api_response(
        "success",
        "Envios cancelados",
        {"count": count},
    )


@app.post("/api/read")
def register_read(payload: schemas.ReadRequest, db: Session = Depends(get_db)) -> dict:
    user = crud.get_user_by_device_uuid(db, payload.device_uuid)
    if not user:
        raise HTTPException(status_code=404, detail="Dispositivo no encontrado")

    record = crud.record_read(db, user.id, payload.message_id)
    return api_response(
        "success",
        "Lectura registrada",
        {
            "user_id": user.id,
            "message_id": payload.message_id,
            "read_at": isoformat_z(record.read_at),
        },
    )
