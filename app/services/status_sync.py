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
    endpoint = f"{base_url}/api/angel_guardian/users/status"
    headers = {"Content-Type": "application/json"}
    if settings.hosting_api_key:
        headers["X-API-Key"] = settings.hosting_api_key
    device = crud.get_latest_device(db, user.id)
    fcm_state = resolve_fcm_state(user, device, settings)

    payload = {
        "dni": user.dni,
        "role": user.role,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "device_id": device.id if device else None,
        "active": bool(user.active),
        "fcm_state": fcm_state,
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
        return True
    except Exception as exc:
        if log_errors:
            logger.warning("Hosting user status sync error: %s", exc)
        return False

def delete_user_from_hosting(dni: str, settings) -> bool:
    """Borra un usuario de la nube."""
    if not settings.hosting_sync_enabled or not settings.hosting_base_url: return True
    try:
        base_url = settings.hosting_base_url.rstrip("/")
        endpoint = f"{base_url}/api/angel_guardian/users/status?dni={dni}"
        headers = {"X-API-Key": settings.hosting_api_key} if settings.hosting_api_key else {}
        response = requests.delete(endpoint, headers=headers, timeout=15)
        return response.status_code < 400
    except Exception:
        return False
