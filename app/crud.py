from __future__ import annotations

from typing import Optional
from sqlalchemy.orm import Session

from app import models
from app.utils import activation_expires_at, generate_activation_code, generate_message_id


def create_user(
    db: Session,
    dni: str,
    first_name: str,
    last_name: str,
    role: str,
    initial_grade: Optional[int],
) -> models.User:
    full_name = f"{first_name} {last_name}".strip()
    user = models.User(
        dni=dni,
        first_name=first_name,
        last_name=last_name,
        name=full_name,
        role=role,
        initial_grade=initial_grade,
        active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def get_user(db: Session, user_id: int) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.id == user_id).one_or_none()


def get_user_by_dni(db: Session, dni: str) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.dni == dni).one_or_none()


def get_user_by_device_uuid(db: Session, device_uuid: str) -> Optional[models.User]:
    return (
        db.query(models.User)
        .join(models.Device, models.Device.user_id == models.User.id)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )


def create_activation(db: Session, user_id: int) -> models.Activation:
    code = None
    for _ in range(5):
        candidate = generate_activation_code()
        exists = (
            db.query(models.Activation)
            .filter(models.Activation.code == candidate)
            .one_or_none()
        )
        if not exists:
            code = candidate
            break
    if code is None:
        code = generate_activation_code()

    activation = models.Activation(
        user_id=user_id,
        code=code,
        expires_at=activation_expires_at(24),
        used=False,
    )
    db.add(activation)
    db.commit()
    db.refresh(activation)
    return activation


def get_activation(db: Session, user_id: int, code: str) -> Optional[models.Activation]:
    return (
        db.query(models.Activation)
        .filter(models.Activation.user_id == user_id, models.Activation.code == code)
        .one_or_none()
    )


def get_latest_device(db: Session, user_id: int) -> Optional[models.Device]:
    return (
        db.query(models.Device)
        .filter(models.Device.user_id == user_id)
        .order_by(models.Device.activated_at.desc(), models.Device.id.desc())
        .first()
    )


def mark_activation_used(db: Session, activation: models.Activation) -> models.Activation:
    activation.used = True
    db.add(activation)
    db.commit()
    db.refresh(activation)
    return activation


def upsert_device(
    db: Session, user_id: int, device_uuid: str, fcm_token: str
) -> models.Device:
    device = (
        db.query(models.Device)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )
    if device:
        device.user_id = user_id
        device.fcm_token = fcm_token
        db.add(device)
        db.commit()
        db.refresh(device)
        return device

    device = models.Device(user_id=user_id, device_uuid=device_uuid, fcm_token=fcm_token)
    db.add(device)
    db.commit()
    db.refresh(device)
    return device


def create_message(db: Session, title: str, body: str, source: str) -> models.Message:
    message_id = None
    for _ in range(5):
        candidate = generate_message_id()
        exists = (
            db.query(models.Message)
            .filter(models.Message.message_id == candidate)
            .one_or_none()
        )
        if not exists:
            message_id = candidate
            break
    if message_id is None:
        message_id = generate_message_id()

    message = models.Message(message_id=message_id, title=title, body=body, source=source)
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def record_read(db: Session, user_id: int, message_id: str) -> models.Read:
    record = models.Read(user_id=user_id, message_id=message_id)
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def list_users(db: Session, include_inactive: bool = True) -> list[models.User]:
    query = db.query(models.User)
    if not include_inactive:
        query = query.filter(models.User.active.is_(True))
    return query.order_by(models.User.id.desc()).all()


def update_user(
    db: Session,
    user: models.User,
    dni: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    role: Optional[str] = None,
    initial_grade: Optional[int] = None,
    active: Optional[bool] = None,
    force_grade: bool = False,
) -> models.User:
    if dni is not None:
        user.dni = dni
    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if role is not None:
        user.role = role
    if force_grade or initial_grade is not None:
        user.initial_grade = initial_grade
    if active is not None:
        user.active = active

    if first_name is not None or last_name is not None:
        fname = first_name if first_name is not None else user.first_name or ""
        lname = last_name if last_name is not None else user.last_name or ""
        user.name = f"{fname} {lname}".strip()

    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def deactivate_user(db: Session, user: models.User) -> models.User:
    user.active = False
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
