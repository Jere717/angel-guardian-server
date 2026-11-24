import logging
import requests
from sqlalchemy.orm import Session
from app import crud, models, utils

logger = logging.getLogger(__name__)

def resolve_fcm_state(user: models.User, device: models.Device | None, settings) -> str:
    if not settings.enable_fcm or not user.active:
        return "blocked"
    if device and device.fcm_enabled is True:
        return "active"
    return "pending"

def sync_all_statuses_bulk(db: Session, settings) -> tuple[bool, int | None]:
    """
    Sincroniza TODOS los usuarios y sus estados en 1 SOLA PETICIÓN BATCH HTTP (Reducción 98% tráfico).
    """
    if not settings.hosting_sync_enabled or not settings.hosting_base_url:
        return True, None

    try:
        users = db.query(models.User).all()
        if not users:
            return True, None

        base_url = settings.hosting_base_url.rstrip("/")
        endpoint = f"{base_url}/users/status/bulk" if "/api/" in base_url else f"{base_url}/api/angel_guardian_v2/users/status/bulk"

        headers = {"Content-Type": "application/json"}
        if settings.hosting_api_key:
            headers["X-API-Key"] = settings.hosting_api_key

        users_payload = []
        for u in users:
            if not u.uid: continue
            device = crud.get_latest_device(db, u.id)
            fcm_state = resolve_fcm_state(u, device, settings)
            users_payload.append({
                "uid": u.uid,
                "role": u.role,
                "first_name": u.first_name or "",
                "last_name": u.last_name or "",
                "initial_grade": u.initial_grade or "",
                "rank": u.rank,
                "active": bool(u.active),
                "fcm_state": fcm_state,
                "is_gatillador": bool(u.is_gatillador),
                "password_hash": u.password_hash if u.is_gatillador else None
            })

        response = requests.post(endpoint, json={"users": users_payload}, headers=headers, timeout=(2.0, 4.0))
        if response.status_code >= 400:
            logger.warning(
                "Hosting bulk user status sync respondió HTTP %s",
                response.status_code,
            )
            retry_after = (
                utils.parse_retry_after_seconds(response.headers.get("Retry-After"))
                if response.status_code in (429, 503)
                else None
            )
            return False, retry_after
        return True, None
    except Exception as e:
        logger.warning(
            "Hosting bulk user status sync falló (%s): %s",
            type(e).__name__,
            e,
        )
        return False, None

def sync_user_status_to_hosting(
    user: models.User,
    db: Session,
    settings,
    session: requests.Session | None = None,
    log_errors: bool = True,
) -> bool:
    if not settings.hosting_sync_enabled:
        return True
    if not settings.hosting_base_url:
        return True
    if not user.dni:
        return True

    device = crud.get_latest_device(db, user.id)
    fcm_state = resolve_fcm_state(user, device, settings)
    base_url = settings.hosting_base_url.rstrip("/")
    # Lógica de Endpoint inteligente
    if "/api/" in base_url:
        endpoint = f"{base_url}/users/status"
    else:
        endpoint = f"{base_url}/api/angel_guardian_v2/users/status"

    headers = {"Content-Type": "application/json"}
    if settings.hosting_api_key:
        headers["X-API-Key"] = settings.hosting_api_key
    device = crud.get_latest_device(db, user.id)
    fcm_state = resolve_fcm_state(user, device, settings)

    payload = {
        "uid": user.uid,
        "role": user.role,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "initial_grade": user.initial_grade,
        "rank": user.rank, # v7.1.3: Sincronización de cargo
        "device_id": device.id if device else None,
        "device_name": device.device_name if device else None,
        "active": bool(user.active),
        "fcm_state": fcm_state,
        "is_gatillador": bool(user.is_gatillador),
        "password_hash": user.password_hash if user.is_gatillador else None,
    }
    try:
        client = session or requests
        response = client.post(endpoint, json=payload, headers=headers, timeout=15)
        if response.status_code >= 400:
            if log_errors:
                logger.warning(
                    "Hosting user status sync fallo (%s): %s",
                    response.status_code,
                    response.text.strip() or "sin detalle",
                )
            return False

        # NUEVO: Sincronizar todos los dispositivos de este usuario
        sync_user_devices_to_hosting(user, db, settings, session=session)

        return True
    except Exception as exc:
        if log_errors:
            logger.warning("Hosting user status sync error: %s", exc)
        return False

def sync_user_devices_to_hosting(user: models.User, db: Session, settings, session=None) -> None:
    """Sincroniza la lista de dispositivos del usuario con la nube."""
    if not settings.hosting_sync_enabled or not settings.hosting_base_url: return

    devices = db.query(models.Device).filter(models.Device.user_id == user.id).all()
    base_url = settings.hosting_base_url.rstrip("/")
    endpoint = f"{base_url}/devices/status" if "/api/" in base_url else f"{base_url}/api/angel_guardian_v2/devices/status"

    headers = {"Content-Type": "application/json"}
    if settings.hosting_api_key: headers["X-API-Key"] = settings.hosting_api_key

    client = session or requests
    for d in devices:
        payload = {
            "uid": user.uid,
            "device_uuid": d.device_uuid,
            "device_name": d.device_name,
            "active": True, # Si está en local, está activo
            "is_authorized": d.is_authorized_gatillador
        }
        try:
            client.post(endpoint, json=payload, headers=headers, timeout=5)
        except Exception: pass

def fetch_single_user_from_hosting(db: Session, uid: str, settings) -> models.User | None:
    """
    Consulta a la Nube PHP por un UID específico de usuario y lo crea/actualiza localmente en app.db.
    """
    if not settings.hosting_sync_enabled or not settings.hosting_base_url or not uid:
        return None

    try:
        base_url = settings.hosting_base_url.rstrip("/")
        endpoint = f"{base_url}/users/status?uid={uid}" if "/api/" in base_url else f"{base_url}/api/angel_guardian_v2/users/status?uid={uid}"
        headers = {}
        if settings.hosting_api_key:
            headers["X-API-Key"] = settings.hosting_api_key

        res = requests.get(endpoint, headers=headers, timeout=4)
        if res.status_code == 200:
            data = res.json().get("data", {})
            if data and data.get("active") and data.get("uid"):
                user_role = data.get("role") or "estudiante"
                user_name = f"{data.get('first_name', '')} {data.get('last_name', '')}".strip() or data.get("uid")
                user = crud.create_user(
                    db,
                    name=user_name,
                    role=user_role,
                    first_name=data.get("first_name"),
                    last_name=data.get("last_name"),
                    initial_grade=data.get("initial_grade"),
                    rank=data.get("rank"),
                    is_gatillador=bool(data.get("is_gatillador"))
                )
                if user and not user.uid:
                    user.uid = uid
                    db.commit()
                    db.refresh(user)
                return user
    except Exception as e:
        logger.warning(f"Error auto-recuperando usuario {uid} desde hosting: {e}")
    return None

def sync_alert_to_hosting(detail: models.Message, targets: list[str], settings) -> bool:
    """v7.5.1: Sincroniza el contenido y los destinatarios de la alerta con el hosting."""
    if not settings.hosting_sync_enabled or not settings.hosting_base_url:
        return True

    base_url = settings.hosting_base_url.rstrip("/")
    endpoint = f"{base_url}/alerts/sync" if "/api/" in base_url else f"{base_url}/api/angel_guardian_v2/alerts/sync"

    payload = {
        "alert": {
            "message_id": detail.message_id,
            "title": detail.title,
            "body": detail.body,
            "category": getattr(detail, 'category', 'EMERGENCY'),
            "type": getattr(detail, 'message_type', None), # v7.5.3: Sincronización de cierres
            "sender_name": getattr(detail, 'sender_name', None),
            "sender_role": getattr(detail, 'sender_role', None),
        },
        "targets": targets # v7.5.1 Memoria de audiencia
    }

    headers = {"Content-Type": "application/json"}
    if settings.hosting_api_key:
        headers["X-API-Key"] = settings.hosting_api_key

    try:
        response = requests.post(endpoint, json=payload, headers=headers, timeout=10)
        return response.status_code < 400
    except Exception:
        return False

def delete_device_from_hosting(device_uuid: str, settings) -> bool:
    """Borra un dispositivo específico de la nube."""
    if not settings.hosting_sync_enabled or not settings.hosting_base_url: return True
    try:
        base_url = settings.hosting_base_url.rstrip("/")
        endpoint = f"{base_url}/devices/status?device_uuid={device_uuid}" if "/api/" in base_url else f"{base_url}/api/angel_guardian_v2/devices/status?device_uuid={device_uuid}"
        headers = {"X-API-Key": settings.hosting_api_key} if settings.hosting_api_key else {}
        response = requests.delete(endpoint, headers=headers, timeout=10)
        return response.status_code < 400
    except Exception: return False

def delete_user_from_hosting(uid: str, settings) -> bool:
    """Borra un usuario de la nube usando su UID."""
    if not settings.hosting_sync_enabled or not settings.hosting_base_url: return True
    try:
        base_url = settings.hosting_base_url.rstrip("/")
        if "/api/" in base_url:
            endpoint = f"{base_url}/users/status?uid={uid}"
        else:
            endpoint = f"{base_url}/api/angel_guardian_v2/users/status?uid={uid}"

        headers = {"X-API-Key": settings.hosting_api_key} if settings.hosting_api_key else {}
        response = requests.delete(endpoint, headers=headers, timeout=15)
        return response.status_code < 400
    except Exception:
        return False
