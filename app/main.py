from __future__ import annotations

import logging
from datetime import timezone

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app import crud, fcm, lan, models, schemas
from app.utils import api_response, isoformat_z, load_settings, utcnow

logger = logging.getLogger(__name__)

settings = load_settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

app = FastAPI(title="Angel Guardian API", version="1.0.0")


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


@app.on_event("startup")
def on_startup() -> None:
    models.Base.metadata.create_all(bind=engine)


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

    activation = crud.create_activation(db, user_id)
    qr_data = f"angelguardian://activate?user={user_id}&code={activation.code}"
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
    user = crud.get_user(db, payload.user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    activation = crud.get_activation(db, payload.user_id, payload.code)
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
    device = crud.upsert_device(db, payload.user_id, payload.device_uuid, payload.fcm_token)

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
    message = crud.create_message(db, payload.title, payload.body, settings.default_source)

    clean_topics = _clean_topics(payload.topics)
    if not clean_topics:
        clean_topics = [settings.fcm_topic_students]

    lan_result = {"status": "skipped", "detail": "sendLAN false"}
    if payload.send_lan:
        if settings.enable_lan:
            lan_payload = {
                "messageId": message.message_id,
                "title": payload.title,
                "body": payload.body,
                "source": settings.default_source,
            }
            lan_results = []
            ports = _lan_ports_for_topics(clean_topics)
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

    fcm_result = None
    if settings.enable_fcm:
        try:
            fcm_result = fcm.send_notification_to_topics(
                payload.title,
                payload.body,
                message.message_id,
                settings.default_source,
                clean_topics,
                settings.firebase_credentials_path,
            )
        except Exception as exc:  # pragma: no cover - external dependency
            fcm_result = {"status": "error", "detail": str(exc)}
    else:
        fcm_result = {"status": "skipped", "detail": "FCM disabled"}

    status = "success"
    if lan_result and lan_result.get("status") in {"error", "partial"}:
        status = "partial"
    if fcm_result and fcm_result.get("status") == "error":
        status = "partial"

    return api_response(
        status,
        "Notificacion procesada",
        {
            "message_id": message.message_id,
            "lan": lan_result,
            "fcm": fcm_result,
        },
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
