from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Optional
import uuid
from sqlalchemy import func, or_, and_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app import models
from app.utils import activation_expires_at, generate_activation_code, generate_message_id, parse_flexible_date, utcnow


def safe_commit(db: Session) -> None:
    """Ejecuta db.commit() con rollback automático ante excepciones para evitar sesiones corruptas."""
    try:
        db.commit()
    except Exception as e:
        db.rollback()
        raise e


def create_user(
    db: Session,
    dni: str,
    first_name: str,
    last_name: str,
    role: str,
    initial_grade: Optional[str],
    uid: Optional[str] = None,
    rank: Optional[str] = None,
) -> models.User:
    full_name = f"{first_name} {last_name}".strip()
    if not uid:
        uid = str(uuid.uuid4())
    user = models.User(
        dni=dni,
        uid=uid,
        first_name=first_name,
        last_name=last_name,
        name=full_name,
        role=role,
        rank=rank,
        initial_grade=initial_grade,
        active=True,
    )
    db.add(user)
    safe_commit(db)
    db.refresh(user)
    return user


def get_user(db: Session, user_id: int) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.id == user_id).one_or_none()


def get_user_by_dni(db: Session, dni: str) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.dni == dni).one_or_none()


def get_user_by_uid(db: Session, uid: str) -> Optional[models.User]:
    return db.query(models.User).filter(models.User.uid == uid).one_or_none()


def get_user_by_device_uuid(db: Session, device_uuid: str) -> Optional[models.User]:
    return (
        db.query(models.User)
        .join(models.Device, models.Device.user_id == models.User.id)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )


def create_activation(db: Session, user_id: int, ttl_minutes: Optional[int] = None) -> models.Activation:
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

    if ttl_minutes is not None and ttl_minutes > 0:
        expires = utcnow() + timedelta(minutes=ttl_minutes)
    elif ttl_minutes == 0:
        expires = utcnow() + timedelta(days=3650)
    else:
        expires = activation_expires_at(seconds=1440 * 60)

    activation = models.Activation(
        user_id=user_id,
        code=code,
        expires_at=expires,
        used=False,
    )
    db.add(activation)
    safe_commit(db)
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
    safe_commit(db)
    db.refresh(activation)
    return activation


def upsert_device(
    db: Session, user_id: int, device_uuid: str, fcm_token: str | None = None, device_name: str | None = None
) -> models.Device:
    user = db.query(models.User).filter(models.User.id == user_id).one_or_none()
    is_gatillador = user.is_gatillador if user else False

    device = (
        db.query(models.Device)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )
    if device:
        device.user_id = user_id
        if fcm_token is not None:
            device.fcm_token = fcm_token
        if device_name:
            device.device_name = device_name
        device.activated_at = datetime.now(timezone.utc)
        if is_gatillador:
            device.is_authorized_gatillador = True
        db.add(device)
        safe_commit(db)
        db.refresh(device)
        return device

    device = models.Device(
        user_id=user_id,
        device_uuid=device_uuid,
        fcm_token=fcm_token or "",
        device_name=device_name,
        is_authorized_gatillador=is_gatillador,
        activated_at=datetime.now(timezone.utc)
    )
    db.add(device)
    safe_commit(db)
    db.refresh(device)
    return device


def count_user_devices(db: Session, user_id: int) -> int:
    return (
        db.query(models.Device)
        .filter(models.Device.user_id == user_id)
        .count()
    )


def get_user_device_snapshot(db: Session, user_ids: list[int]) -> dict[int, dict]:
    clean_user_ids = sorted({int(user_id) for user_id in user_ids if user_id is not None})
    if not clean_user_ids:
        return {}

    latest_devices_subquery = (
        db.query(
            models.Device.user_id.label("user_id"),
            models.Device.id.label("device_id"),
            models.Device.device_name.label("device_name"),
            models.Device.activated_at.label("activated_at"),
            models.Device.fcm_enabled.label("fcm_enabled"),
            models.Device.is_authorized_gatillador.label("is_authorized_gatillador"),
            models.Device.fcm_updated_at.label("fcm_updated_at"),
            models.Device.fcm_last_error.label("fcm_last_error"),
            func.row_number()
            .over(
                partition_by=models.Device.user_id,
                order_by=(models.Device.activated_at.desc(), models.Device.id.desc()),
            )
            .label("row_num"),
        )
        .filter(models.Device.user_id.in_(clean_user_ids))
        .subquery()
    )

    latest_rows = (
        db.query(latest_devices_subquery)
        .filter(latest_devices_subquery.c.row_num == 1)
        .all()
    )
    device_counts = (
        db.query(models.Device.user_id, func.count(models.Device.id))
        .filter(models.Device.user_id.in_(clean_user_ids))
        .group_by(models.Device.user_id)
        .all()
    )

    snapshot: dict[int, dict] = {
        int(user_id): {"device_count": int(device_count), "device": None}
        for user_id, device_count in device_counts
    }
    for row in latest_rows:
        user_id = int(row.user_id)
        entry = snapshot.setdefault(user_id, {"device_count": 0, "device": None})
        entry["device"] = {
            "id": row.device_id,
            "device_name": row.device_name,
            "activated_at": row.activated_at,
            "fcm_enabled": row.fcm_enabled,
            "is_authorized_gatillador": row.is_authorized_gatillador,
            "fcm_updated_at": row.fcm_updated_at,
            "fcm_last_error": row.fcm_last_error,
        }
    return snapshot


def upsert_device_with_limit(
    db: Session,
    user_id: int,
    device_uuid: str,
    fcm_token: str,
    max_devices: int,
    device_name: str | None = None,
) -> tuple[models.Device, list[str]]:
    """
    Registra un dispositivo y asegura que el usuario no supere el limite.
    Retorna (dispositivo_creado, lista_de_device_uuids_eliminados).
    """
    user = db.query(models.User).filter(models.User.id == user_id).one_or_none()
    is_gatillador = user.is_gatillador if user else False

    device = (
        db.query(models.Device)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )
    if device:
        device.user_id = user_id
        device.fcm_token = fcm_token
        if device_name:
            device.device_name = device_name
        device.activated_at = datetime.now(timezone.utc)
        if is_gatillador:
            device.is_authorized_gatillador = True
        db.add(device)
    else:
        device = models.Device(
            user_id=user_id,
            device_uuid=device_uuid,
            fcm_token=fcm_token,
            device_name=device_name,
            is_authorized_gatillador=is_gatillador,
            activated_at=datetime.now(timezone.utc)
        )
        db.add(device)

    db.flush()

    removed_uuids: list[str] = []
    if max_devices and max_devices > 0:
        devices = (
            db.query(models.Device)
            .filter(models.Device.user_id == user_id)
            .order_by(models.Device.activated_at.desc(), models.Device.id.desc())
            .all()
        )
        keep_ids = {device.id}
        for item in devices:
            if item.id in keep_ids:
                continue
            if len(keep_ids) >= max_devices:
                break
            keep_ids.add(item.id)

        to_remove = [item for item in devices if item.id not in keep_ids]
        if to_remove:
            removed_uuids = [item.device_uuid for item in to_remove]
            for item in to_remove:
                db.delete(item)

    db.commit()
    db.refresh(device)
    return device, removed_uuids


def update_device_fcm_status(
    db: Session,
    device_uuid: str,
    fcm_enabled: bool,
    fcm_token: str | None = None,
    last_error: str | None = None,
    device_name: str | None = None, # v7.9.6: Reparación de identidad
) -> Optional[models.Device]:
    device = (
        db.query(models.Device)
        .filter(models.Device.device_uuid == device_uuid)
        .one_or_none()
    )
    if not device:
        return None

    if fcm_token:
        device.fcm_token = fcm_token
    if device_name:
        device.device_name = device_name # Actualizamos si viene el dato
    device.fcm_enabled = bool(fcm_enabled)
    device.fcm_updated_at = datetime.now(timezone.utc)
    if last_error is not None:
        device.fcm_last_error = last_error
    elif fcm_enabled:
        device.fcm_last_error = None

    db.add(device)
    db.commit()
    db.refresh(device)
    return device


def create_message(db: Session, title: str, body: str, source: str, message_id: str | None = None, category: str | None = None, message_type: str | None = None) -> models.Message:
    if message_id is None:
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

    message = models.Message(message_id=message_id, title=title, body=body, source=source, category=category, message_type=message_type)
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def create_audit_log(
    db: Session,
    table_name: str,
    record_id: int,
    action: str,
    old_values: dict | None = None,
    new_values: dict | None = None,
    changed_by: str | None = None,
) -> models.AuditLog:
    entry = models.AuditLog(
        table_name=table_name,
        record_id=record_id,
        action=action,
        old_values=old_values,
        new_values=new_values,
        changed_by=changed_by,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


def upsert_message_audience(
    db: Session,
    message_id: str,
    targets: list[str] | None = None,
    topics: list[str] | None = None,
    lan_ports: list[int] | None = None,
) -> models.MessageAudience:
    record = (
        db.query(models.MessageAudience)
        .filter(models.MessageAudience.message_id == message_id)
        .one_or_none()
    )
    if record:
        record.targets = list(targets or [])
        record.topics = list(topics or [])
        record.lan_ports = list(lan_ports or [])
        db.add(record)
        db.commit()
        db.refresh(record)
        return record

    record = models.MessageAudience(
        message_id=message_id,
        targets=list(targets or []),
        topics=list(topics or []),
        lan_ports=list(lan_ports or []),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def get_message_audiences_map(
    db: Session,
    message_ids: list[str],
) -> dict[str, models.MessageAudience]:
    clean_message_ids = [message_id for message_id in message_ids if message_id]
    if not clean_message_ids:
        return {}
    records = (
        db.query(models.MessageAudience)
        .filter(models.MessageAudience.message_id.in_(clean_message_ids))
        .all()
    )
    return {record.message_id: record for record in records}


def get_reading_confirmations_by_message_ids(
    db: Session,
    message_ids: list[str],
) -> dict[str, list[models.ReadingConfirmation]]:
    clean_message_ids = [message_id for message_id in message_ids if message_id]
    if not clean_message_ids:
        return {}

    # Tolerancia y normalización de sufijos de canal (-lan, -fcm)
    extended_ids = set(clean_message_ids)
    for msg_id in clean_message_ids:
        extended_ids.add(f"{msg_id}-lan")
        extended_ids.add(f"{msg_id}-fcm")
        extended_ids.add(f"{msg_id}-LAN")
        extended_ids.add(f"{msg_id}-FCM")

    confirmations = (
        db.query(models.ReadingConfirmation)
        .filter(models.ReadingConfirmation.message_id.in_(extended_ids))
        .order_by(
            models.ReadingConfirmation.message_id.asc(),
            models.ReadingConfirmation.timestamp.asc(),
        )
        .all()
    )

    grouped: dict[str, list[models.ReadingConfirmation]] = {}
    clean_set = set(clean_message_ids)
    for confirmation in confirmations:
        raw_id = confirmation.message_id
        normalized_id = raw_id
        for suf in ["-lan", "-fcm", "-LAN", "-FCM"]:
            if raw_id.endswith(suf):
                normalized_id = raw_id[:-len(suf)]
                break
        target_key = normalized_id if normalized_id in clean_set else raw_id
        grouped.setdefault(target_key, []).append(confirmation)
    return grouped


def get_users_by_ids_or_dnis(
    db: Session,
    user_ids: list[int] | None = None,
    dnis: list[str] | None = None,
) -> tuple[dict[int, models.User], dict[str, models.User]]:
    clean_user_ids = sorted({int(user_id) for user_id in (user_ids or []) if user_id is not None})
    clean_dnis = sorted({dni for dni in (dnis or []) if dni})
    if not clean_user_ids and not clean_dnis:
        return {}, {}

    filters = []
    if clean_user_ids:
        filters.append(models.User.id.in_(clean_user_ids))
    if clean_dnis:
        filters.append(models.User.dni.in_(clean_dnis))

    users = db.query(models.User).filter(or_(*filters)).all()
    return (
        {user.id: user for user in users if user.id is not None},
        {user.dni: user for user in users if user.dni},
    )


def record_read(db: Session, user_id: int, message_id: str, status: int | None = None, location: str | None = None, sector: str | None = None, estudiantes_cargo: int | None = None) -> models.Read:
    record = models.Read(user_id=user_id, message_id=message_id, status=status, location=location, sector=sector, estudiantes_cargo=estudiantes_cargo)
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
    uid: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    role: Optional[str] = None,
    rank: Optional[str] = None,
    initial_grade: Optional[str] = None,
    active: Optional[bool] = None,
    is_gatillador: Optional[bool] = None,
    password: Optional[str] = None,
    force_grade: bool = False,
) -> models.User:
    if dni is not None:
        user.dni = dni
    if uid is not None:
        user.uid = uid
    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if role is not None:
        user.role = role
    if rank is not None:
        user.rank = rank
    if force_grade or initial_grade is not None:
        user.initial_grade = initial_grade
    if active is not None:
        user.active = active
    if is_gatillador is not None:
        user.is_gatillador = is_gatillador
    if password is not None:
        from app.utils import hash_password
        user.password_hash = hash_password(password)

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


def delete_user(db: Session, user: models.User) -> None:
    if not user.id:
        return
    db.query(models.Device).filter(models.Device.user_id == user.id).delete(synchronize_session=False)
    db.query(models.Activation).filter(models.Activation.user_id == user.id).delete(synchronize_session=False)
    db.query(models.Read).filter(models.Read.user_id == user.id).delete(synchronize_session=False)
    db.query(models.ReadingConfirmation).filter(
        models.ReadingConfirmation.user_id == user.id
    ).update({"user_id": None}, synchronize_session=False)
    db.delete(user)
    db.commit()


def create_scheduled_notification(
    db: Session,
    title: str,
    body: str,
    scheduled_for: datetime,
    expires_at: Optional[datetime],
    topics: list[str],
    lan_ports: list[int],
    send_lan: bool,
    send_fcm: bool,
    category: str | None = None,
    sender_name: str | None = None,
    sender_role: str | None = None,
) -> models.ScheduledNotification:
    schedule = models.ScheduledNotification(
        title=title,
        body=body,
        category=category,
        sender_name=sender_name,
        sender_role=sender_role,
        scheduled_for=scheduled_for,
        expires_at=expires_at,
        topics=topics,
        lan_ports=lan_ports,
        send_lan=send_lan,
        send_fcm=send_fcm,
        status=models.SCHEDULE_STATUS_SCHEDULED,
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def count_active_operational_credits(db: Session, credit_date: date, sender_key: str) -> int:
    return (
        db.query(models.OperationalAlertCredit)
        .filter(
            models.OperationalAlertCredit.credit_date == credit_date,
            models.OperationalAlertCredit.sender_key == sender_key,
            models.OperationalAlertCredit.status.in_(
                [
                    models.OPERATIONAL_CREDIT_STATUS_RESERVED,
                    models.OPERATIONAL_CREDIT_STATUS_CONSUMED,
                ]
            ),
        )
        .count()
    )


def get_operational_credit_summary(
    db: Session,
    credit_date: date,
    limit: int,
    sender_key: str,
    sender_label: str,
) -> dict:
    used = count_active_operational_credits(db, credit_date, sender_key)
    return {
        "date": credit_date.isoformat(),
        "limit": int(limit),
        "used": int(used),
        "remaining": max(0, int(limit) - int(used)),
        "sender_key": sender_key,
        "sender_label": sender_label,
    }


def reserve_operational_credit(
    db: Session,
    credit_date: date,
    sender_key: str,
    sender_label: str,
    source_type: str,
    limit: int,
    source_id: str | None = None,
) -> models.OperationalAlertCredit | None:
    used = count_active_operational_credits(db, credit_date, sender_key)
    if used >= int(limit):
        return None
    credit = models.OperationalAlertCredit(
        credit_date=credit_date,
        sender_key=sender_key,
        sender_label=sender_label,
        source_type=source_type,
        source_id=source_id,
        status=models.OPERATIONAL_CREDIT_STATUS_RESERVED,
    )
    db.add(credit)
    db.commit()
    db.refresh(credit)
    return credit


def update_operational_credit(
    db: Session,
    credit: models.OperationalAlertCredit,
    status: str,
    source_id: str | None = None,
) -> models.OperationalAlertCredit:
    if source_id is not None:
        credit.source_id = str(source_id)
    credit.status = status
    db.add(credit)
    db.commit()
    db.refresh(credit)
    return credit


def get_operational_credit_by_source(
    db: Session,
    source_type: str,
    source_id: str,
) -> Optional[models.OperationalAlertCredit]:
    return (
        db.query(models.OperationalAlertCredit)
        .filter(
            models.OperationalAlertCredit.source_type == source_type,
            models.OperationalAlertCredit.source_id == str(source_id),
            models.OperationalAlertCredit.status.in_(
                [
                    models.OPERATIONAL_CREDIT_STATUS_RESERVED,
                    models.OPERATIONAL_CREDIT_STATUS_CONSUMED,
                ]
            ),
        )
        .order_by(models.OperationalAlertCredit.id.desc())
        .first()
    )


def get_scheduled_notification(
    db: Session, schedule_id: int
) -> Optional[models.ScheduledNotification]:
    return (
        db.query(models.ScheduledNotification)
        .filter(models.ScheduledNotification.id == schedule_id)
        .one_or_none()
    )


def list_scheduled_notifications(
    db: Session,
    status: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
) -> list[models.ScheduledNotification]:
    query = db.query(models.ScheduledNotification)
    if status:
        query = query.filter(models.ScheduledNotification.status == status)
    return (
        query.order_by(models.ScheduledNotification.scheduled_for.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


def expire_overdue_schedules(
    db: Session,
    now: datetime,
) -> list[models.ScheduledNotification]:
    overdue = (
        db.query(models.ScheduledNotification)
        .filter(
            models.ScheduledNotification.status == models.SCHEDULE_STATUS_SCHEDULED,
            models.ScheduledNotification.expires_at.is_not(None),
            models.ScheduledNotification.expires_at < now,
        )
        .all()
    )
    if not overdue:
        return []
    for schedule in overdue:
        if (schedule.category or "").strip().upper() == models.ALERT_CATEGORY_OPERATIONAL:
            credit = get_operational_credit_by_source(
                db,
                models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
                str(schedule.id),
            )
            if credit is not None:
                credit.status = models.OPERATIONAL_CREDIT_STATUS_RELEASED
                db.add(credit)
        schedule.status = models.SCHEDULE_STATUS_EXPIRED
        schedule.expired_at = now
        schedule.last_error = "Expirado: fuera de ventana de envio"
        db.add(schedule)
    db.commit()
    return overdue


def recover_stale_schedules(
    db: Session,
    now: datetime,
    stale_after_seconds: int,
) -> list[models.ScheduledNotification]:
    cutoff = now - timedelta(seconds=max(1, int(stale_after_seconds)))
    stuck = (
        db.query(models.ScheduledNotification)
        .filter(
            models.ScheduledNotification.status == models.SCHEDULE_STATUS_SENDING,
            models.ScheduledNotification.sending_started_at.is_not(None),
            models.ScheduledNotification.sending_started_at < cutoff,
        )
        .all()
    )
    if not stuck:
        return []
    for schedule in stuck:
        if schedule.expires_at and schedule.expires_at < now:
            if (schedule.category or "").strip().upper() == models.ALERT_CATEGORY_OPERATIONAL:
                credit = get_operational_credit_by_source(
                    db,
                    models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
                    str(schedule.id),
                )
                if credit is not None:
                    credit.status = models.OPERATIONAL_CREDIT_STATUS_RELEASED
                    db.add(credit)
            schedule.status = models.SCHEDULE_STATUS_EXPIRED
            schedule.expired_at = now
            schedule.last_error = "Expirado: envio interrumpido"
            schedule.sending_started_at = None
        else:
            schedule.status = models.SCHEDULE_STATUS_SCHEDULED
            schedule.sending_started_at = None
        db.add(schedule)
    db.commit()
    return stuck


def claim_due_schedules(
    db: Session,
    now: datetime,
    max_batch: int,
) -> list[int]:
    due = (
        db.query(models.ScheduledNotification)
        .filter(
            models.ScheduledNotification.status == models.SCHEDULE_STATUS_SCHEDULED,
            models.ScheduledNotification.scheduled_for <= now,
            models.ScheduledNotification.expires_at.is_not(None),
            models.ScheduledNotification.expires_at >= now,
        )
        .with_for_update(skip_locked=True)
        .order_by(models.ScheduledNotification.scheduled_for.asc())
        .limit(max_batch)
        .all()
    )
    if not due:
        return []
    ids: list[int] = []
    for schedule in due:
        updated = (
            db.query(models.ScheduledNotification)
            .filter(
                models.ScheduledNotification.id == schedule.id,
                models.ScheduledNotification.status == models.SCHEDULE_STATUS_SCHEDULED,
            )
            .update(
                {
                    models.ScheduledNotification.status: models.SCHEDULE_STATUS_SENDING,
                    models.ScheduledNotification.sending_started_at: now,
                    models.ScheduledNotification.last_error: None,
                },
                synchronize_session=False,
            )
        )
        if updated == 1:
            ids.append(schedule.id)
    db.commit()
    return ids


def mark_schedule_sent(
    db: Session,
    schedule: models.ScheduledNotification,
    message_id: str,
    result: dict,
    sent_at: datetime,
) -> models.ScheduledNotification:
    schedule.status = models.SCHEDULE_STATUS_SENT
    schedule.sending_started_at = None
    schedule.sent_at = sent_at
    schedule.message_id = message_id
    schedule.result = result
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def mark_schedule_partial(
    db: Session,
    schedule: models.ScheduledNotification,
    message_id: str,
    result: dict,
    sent_at: datetime,
) -> models.ScheduledNotification:
    schedule.status = models.SCHEDULE_STATUS_PARTIAL
    schedule.sending_started_at = None
    schedule.sent_at = sent_at
    schedule.message_id = message_id
    schedule.last_error = "Despacho parcial; revisar el resultado por canal antes de actuar."
    schedule.result = result
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def mark_schedule_failed(
    db: Session,
    schedule: models.ScheduledNotification,
    error: str,
    result: Optional[dict] = None,
) -> models.ScheduledNotification:
    schedule.status = models.SCHEDULE_STATUS_FAILED
    schedule.sending_started_at = None
    schedule.last_error = error
    if result is not None:
        schedule.result = result
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def cancel_schedule(
    db: Session,
    schedule: models.ScheduledNotification,
    cancelled_at: datetime,
) -> models.ScheduledNotification | None:
    updated = (
        db.query(models.ScheduledNotification)
        .filter(
            models.ScheduledNotification.id == schedule.id,
            models.ScheduledNotification.status == models.SCHEDULE_STATUS_SCHEDULED,
        )
        .update(
            {
                models.ScheduledNotification.status: models.SCHEDULE_STATUS_CANCELLED,
                models.ScheduledNotification.sending_started_at: None,
                models.ScheduledNotification.cancelled_at: cancelled_at,
            },
            synchronize_session=False,
        )
    )
    if updated != 1:
        db.rollback()
        return None

    if (schedule.category or "").strip().upper() == models.ALERT_CATEGORY_OPERATIONAL:
        credit = get_operational_credit_by_source(
            db,
            models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
            str(schedule.id),
        )
        if credit is not None:
            credit.status = models.OPERATIONAL_CREDIT_STATUS_RELEASED
            db.add(credit)
    db.commit()
    db.refresh(schedule)
    return schedule


def cancel_schedules_by_status(
    db: Session,
    status: str,
    cancelled_at: datetime,
) -> int:
    schedules = (
        db.query(models.ScheduledNotification)
        .filter(models.ScheduledNotification.status == status)
        .all()
    )
    if not schedules:
        return 0
    for schedule in schedules:
        if (schedule.category or "").strip().upper() == models.ALERT_CATEGORY_OPERATIONAL:
            credit = get_operational_credit_by_source(
                db,
                models.OPERATIONAL_CREDIT_SOURCE_SCHEDULE,
                str(schedule.id),
            )
            if credit is not None:
                credit.status = models.OPERATIONAL_CREDIT_STATUS_RELEASED
                db.add(credit)
        schedule.status = models.SCHEDULE_STATUS_CANCELLED
        schedule.cancelled_at = cancelled_at
        schedule.sending_started_at = None
        db.add(schedule)
    db.commit()
    return len(schedules)


# ============================================================================
# READING CONFIRMATIONS - Funciones CRUD para la Arquitectura de Buzón
# ============================================================================


def create_reading_confirmation(
    db: Session,
    message_id: str,
    dni: Optional[str],
    timestamp: datetime,
    communication_method: str,
    user_id: Optional[int] = None,
    uid: Optional[str] = None,
    status: Optional[int] = None,
    location: Optional[str] = None,
    sector: Optional[str] = None,
    estudiantes_cargo: Optional[int] = None,
    battery: Optional[int] = None, # v7.4 Telemetría
) -> models.ReadingConfirmation:
    """
    Crea una nueva confirmación de lectura desde el "buzón".

    La confirmación vinculará el DNI o UID recibido con el user_id si existe en BD.
    """
    confirmation = models.ReadingConfirmation(
        message_id=message_id,
        dni=dni,
        uid=uid,
        user_id=user_id,
        timestamp=timestamp,
        communication_method=communication_method,
        status=status,
        location=location,
        sector=sector,
        estudiantes_cargo=estudiantes_cargo,
        battery=battery, # v7.4
        processed=False,
    )
    db.add(confirmation)
    try:
        db.commit()
        db.refresh(confirmation)
        return confirmation
    except IntegrityError:
        # Duplicate (message_id, dni) or other integrity violation. Rollback
        # to keep the session usable and try to fetch the existing record.
        db.rollback()
        existing = (
            db.query(models.ReadingConfirmation)
            .filter(
                models.ReadingConfirmation.message_id == message_id,
                or_(
                    models.ReadingConfirmation.dni == dni if dni else False,
                    models.ReadingConfirmation.uid == uid if uid else False
                )
            )
            .one_or_none()
        )
        if existing is not None:
            return existing
        raise


def get_unprocessed_confirmations(db: Session) -> list[models.ReadingConfirmation]:
    """Obtiene todas las confirmaciones que aún no han sido procesadas."""
    return (
        db.query(models.ReadingConfirmation)
        .filter(models.ReadingConfirmation.processed == False)
        .order_by(models.ReadingConfirmation.received_at.asc())
        .all()
    )


def process_reading_confirmation(
    db: Session,
    confirmation: models.ReadingConfirmation,
    user_id: Optional[int] = None,
) -> models.ReadingConfirmation:
    """
    Marca una confirmación como procesada.
    
    Si se proporciona user_id, actualiza la vinculación.
    """
    confirmation.processed = True
    confirmation.processed_at = datetime.now(timezone.utc)
    if user_id is not None:
        confirmation.user_id = user_id
    db.add(confirmation)
    db.commit()
    db.refresh(confirmation)
    return confirmation


def get_confirmations_by_message(
    db: Session,
    message_id: str,
    processed_only: bool = False,
) -> list[models.ReadingConfirmation]:
    """Obtiene todas las confirmaciones para un mensaje."""
    query = db.query(models.ReadingConfirmation).filter(
        models.ReadingConfirmation.message_id == message_id
    )
    if processed_only:
        query = query.filter(models.ReadingConfirmation.processed == True)
    return query.order_by(models.ReadingConfirmation.timestamp.asc()).all()


def get_or_create_message_read_statistics(
    db: Session,
    message_id: str,
) -> models.MessageReadStatistics:
    """Obtiene o crea las estadísticas de lectura para un mensaje."""
    stats = (
        db.query(models.MessageReadStatistics)
        .filter(models.MessageReadStatistics.message_id == message_id)
        .one_or_none()
    )
    if stats is None:
        stats = models.MessageReadStatistics(message_id=message_id)
        db.add(stats)
        db.commit()
        db.refresh(stats)
    return stats


def update_message_read_statistics(
    db: Session,
    message_id: str,
) -> models.MessageReadStatistics:
    """
    Actualiza las estadísticas de lectura para un mensaje basado en
    las confirmaciones procesadas.
    """
    confirmations = get_confirmations_by_message(db, message_id, processed_only=True)
    unique_users = set()
    last_read_at = None
    
    for conf in confirmations:
        if conf.user_id is not None:
            unique_users.add(conf.user_id)
        if last_read_at is None or conf.timestamp > last_read_at:
            last_read_at = conf.timestamp
    
    stats = get_or_create_message_read_statistics(db, message_id)
    stats.total_confirmations = len(confirmations)
    stats.total_users_read = len(unique_users)
    stats.last_read_at = last_read_at
    db.add(stats)
    db.commit()
    db.refresh(stats)
    return stats


def get_message_readers_with_details(
    db: Session,
    message_id: str,
) -> tuple[Optional[models.Message], list[dict]]:
    """
    Obtiene un mensaje y lista de usuarios que lo leyeron con sus detalles.
    
    Retorna una tupla (message, readers_list) donde readers_list contiene:
    - user_id, dni, first_name, last_name, read_at, communication_method
    """
    message = (
        db.query(models.Message)
        .filter(models.Message.message_id == message_id)
        .one_or_none()
    )
    
    readers = []
    if message:
        confirmations = get_confirmations_by_message(db, message_id, processed_only=True)
        for conf in confirmations:
            reader_info = {
                "user_id": conf.user_id,
                "dni": conf.dni,
                "uid": conf.uid,
                "first_name": None,
                "last_name": None,
                "read_at": conf.timestamp,
                "communication_method": conf.communication_method,
                "status": conf.status,
                "location": conf.location,
                "sector": conf.sector,
                "estudiantes_cargo": conf.estudiantes_cargo,
            }
            if conf.user:
                reader_info["first_name"] = conf.user.first_name
                reader_info["last_name"] = conf.user.last_name
            readers.append(reader_info)
    
    return message, readers


def delete_old_confirmations(
    db: Session,
    days: int = 180,
) -> int:
    """Elimina confirmaciones más antiguas que X días (incluso si processed es False o processed_at es NULL)."""
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(models.ReadingConfirmation)
        .filter(
            or_(
                models.ReadingConfirmation.processed_at < cutoff_date,
                models.ReadingConfirmation.received_at < cutoff_date,
                models.ReadingConfirmation.timestamp < cutoff_date,
            )
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def delete_old_activations(
    db: Session,
    days: int = 180,
) -> int:
    """Elimina solicitudes de activación en BD local usadas o vencidas más antiguas que X días (180 por defecto)."""
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(models.Activation)
        .filter(
            models.Activation.expires_at < cutoff_date,
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def delete_old_scheduled_notifications(
    db: Session,
    days: int = 180,
) -> int:
    """Elimina notificaciones programadas concluidas (sent, expired, cancelled) más antiguas que X días (180 por defecto)."""
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(models.ScheduledNotification)
        .filter(
            models.ScheduledNotification.status.in_([
                models.SCHEDULE_STATUS_SENT,
                models.SCHEDULE_STATUS_EXPIRED,
                models.SCHEDULE_STATUS_CANCELLED,
            ]),
            or_(
                models.ScheduledNotification.scheduled_for < cutoff_date,
                models.ScheduledNotification.created_at < cutoff_date,
            ),
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    return deleted


def get_forensic_timeline(db: Session, message_id: str | None = None, date_str: str | None = None) -> dict:
    """
    Retorna la línea de tiempo forense completa y peritaje por docente para una alerta o fecha dada.
    """
    query = db.query(models.Message)
    if message_id:
        query = query.filter(models.Message.message_id == message_id)
    elif date_str:
        try:
            target_date = parse_flexible_date(date_str)
            now_local = target_date.astimezone()
            start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
            end_local = start_local + timedelta(days=1)
            query = query.filter(models.Message.created_at >= start_local.astimezone(timezone.utc)).filter(models.Message.created_at < end_local.astimezone(timezone.utc))
        except ValueError:
            pass

    messages = query.order_by(models.Message.created_at.desc()).all()
    if not messages:
        return {"events": [], "teacher_audits": {}, "total_students_initial": 0, "total_students_final": 0}

    m_ids = [m.message_id for m in messages if m.message_id]

    confirmations = (
        db.query(models.ReadingConfirmation)
        .filter(models.ReadingConfirmation.message_id.in_(m_ids))
        .order_by(models.ReadingConfirmation.timestamp.asc())
        .all()
    )

    timeline_events = []
    teacher_history = {}
    initial_students_map = {}
    final_students_map = {}

    for msg in messages:
        msg_time_str = msg.created_at.isoformat() if msg.created_at else ""
        actor_name = getattr(msg, "sender_name", None) or getattr(msg, "source", "Servidor Central")
        actor_role = getattr(msg, "sender_role", None) or ""
        display_actor = f"{actor_role} {actor_name}".strip() if actor_role else actor_name

        timeline_events.append({
            "timestamp": msg_time_str,
            "type": "ALERT_TRIGGER",
            "message_id": msg.message_id,
            "title": msg.title,
            "body": msg.body,
            "category": msg.category or "EMERGENCY",
            "actor": display_actor
        })

    for conf in confirmations:
        user_name = conf.user.name if conf.user else (conf.dni or conf.uid or "Desconocido")
        role = conf.user.role if conf.user else "personal"
        rank = conf.user.rank if conf.user else ""

        status_text = "ESTOY BIEN" if conf.status == 1 else ("NECESITO AYUDA" if conf.status == 2 else ("ESTOY EN RIESGO" if conf.status == 3 else "RECIBIDO"))

        event_item = {
            "timestamp": conf.timestamp.isoformat() if conf.timestamp else (conf.received_at.isoformat() if conf.received_at else ""),
            "type": "TACTICAL_REPORT",
            "message_id": conf.message_id,
            "user_id": conf.user_id,
            "user_name": user_name,
            "role": role,
            "rank": rank,
            "status": conf.status,
            "status_text": status_text,
            "sector": conf.sector or "No especificado",
            "students": conf.estudiantes_cargo or 0,
            "battery": conf.battery or 0,
            "location": conf.location or None
        }
        timeline_events.append(event_item)

        if user_name not in teacher_history:
            teacher_history[user_name] = []
            initial_students_map[user_name] = conf.estudiantes_cargo or 0

        final_students_map[user_name] = conf.estudiantes_cargo or 0
        teacher_history[user_name].append(event_item)

    timeline_events.sort(key=lambda x: x["timestamp"])

    total_initial = sum(initial_students_map.values())
    total_final = sum(final_students_map.values())

    return {
        "events": timeline_events,
        "teacher_audits": teacher_history,
        "total_students_initial": total_initial,
        "total_students_final": total_final
    }


# --- MÓDULO DE VINCULACIÓN FAMILIAR Y DETECCIÓN DE HIJOS ACTIVOS ---

def link_family_student_by_identifiers(db: Session, family_user_id: int, student_identifiers: list[str]) -> list[int]:
    """
    Vincular un usuario Familiar con una lista de estudiantes (usando DNI, UID, ID o coincidencia de Nombre/Apellido).
    """
    linked_ids = []
    for identifier in student_identifiers:
        raw = identifier.strip()
        if not raw:
            continue

        clean_id = raw
        if raw.startswith("[") and "]" in raw:
            clean_id = raw[1:raw.index("]")].strip()
        if clean_id.upper().startswith("ID:"):
            clean_id = clean_id[3:].strip()

        student = (
            db.query(models.User)
            .filter(
                or_(
                    models.User.dni == clean_id,
                    models.User.uid == clean_id,
                    models.User.id == (int(clean_id) if clean_id.isdigit() else -1),
                    func.lower(models.User.name).contains(clean_id.lower()),
                    func.lower(func.concat(models.User.first_name, ' ', models.User.last_name)).contains(clean_id.lower())
                )
            )
            .filter(func.lower(models.User.role).in_(["estudiante", "estudiantes", "alumno"]))
            .first()
        )
        if student:
            existing = (
                db.query(models.FamilyStudentLink)
                .filter(
                    models.FamilyStudentLink.family_user_id == family_user_id,
                    models.FamilyStudentLink.student_user_id == student.id
                )
                .first()
            )
            if not existing:
                link = models.FamilyStudentLink(family_user_id=family_user_id, student_user_id=student.id)
                db.add(link)
                linked_ids.append(student.id)
    if linked_ids:
        db.commit()
    return linked_ids


def get_family_students(db: Session, family_user_id: int) -> list[models.User]:
    """
    Retorna la lista de objetos User de tipo estudiante vinculados a este familiar.
    """
    return (
        db.query(models.User)
        .join(models.FamilyStudentLink, models.FamilyStudentLink.student_user_id == models.User.id)
        .filter(models.FamilyStudentLink.family_user_id == family_user_id)
        .all()
    )


def get_family_active_students_count(db: Session, family_user_id: int) -> tuple[int, int]:
    """
    Retorna una tupla (hijos_activos, total_hijos_vinculados).
    """
    students = get_family_students(db, family_user_id)
    total = len(students)
    active_count = sum(1 for s in students if s.active)
    return active_count, total


def unlink_family_student(db: Session, family_user_id: int, student_user_id: int) -> bool:
    """
    Remueve el vínculo específico entre un familiar y un estudiante.
    """
    deleted = (
        db.query(models.FamilyStudentLink)
        .filter(
            models.FamilyStudentLink.family_user_id == family_user_id,
            models.FamilyStudentLink.student_user_id == student_user_id
        )
        .delete(synchronize_session=False)
    )
    if deleted > 0:
        db.commit()
        return True
    return False


def unlink_all_family_students(db: Session, family_user_id: int) -> int:
    """
    Remueve todos los vínculos de estudiantes para un familiar.
    """
    deleted = (
        db.query(models.FamilyStudentLink)
        .filter(models.FamilyStudentLink.family_user_id == family_user_id)
        .delete(synchronize_session=False)
    )
    if deleted > 0:
        db.commit()
    return deleted

