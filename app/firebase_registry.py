from __future__ import annotations

import atexit
import hashlib
import logging
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

try:
    import firebase_admin
    from firebase_admin import credentials, messaging
except Exception:  # pragma: no cover - depends on env
    firebase_admin = None
    credentials = None
    messaging = None

_lock = threading.RLock()
_apps_by_credentials: dict[str, object] = {}


def is_available() -> bool:
    return firebase_admin is not None and credentials is not None and messaging is not None


def _normalize_credentials_path(credentials_path: str) -> tuple[str, Path]:
    cred_path = Path(credentials_path).expanduser()
    return str(cred_path.resolve(strict=False)), cred_path


def _build_app_name(normalized_credentials_path: str) -> str:
    digest = hashlib.sha1(normalized_credentials_path.encode("utf-8")).hexdigest()[:12]
    return f"angel-guardian-{digest}"


def get_messaging_module():
    if messaging is None:
        raise RuntimeError("Firebase Admin SDK no esta disponible en el entorno.")
    return messaging


def get_firebase_app(credentials_path: str):
    if not is_available():
        raise RuntimeError("Firebase Admin SDK no esta disponible en el entorno.")

    normalized_path, cred_path = _normalize_credentials_path(credentials_path)
    if not cred_path.exists():
        raise FileNotFoundError(
            f"No se encontro el archivo de credenciales: {credentials_path}"
        )

    with _lock:
        existing = _apps_by_credentials.get(normalized_path)
        if existing is not None:
            return existing

        app_name = _build_app_name(normalized_path)
        try:
            app = firebase_admin.get_app(app_name)
        except ValueError:
            cred = credentials.Certificate(str(cred_path))
            app = firebase_admin.initialize_app(cred, name=app_name)
            logger.info("Firebase App inicializada para %s.", cred_path)

        _apps_by_credentials[normalized_path] = app
        return app


def initialize_firebase(credentials_path: str) -> None:
    get_firebase_app(credentials_path)


def close_all_apps() -> None:
    if firebase_admin is None:
        return

    with _lock:
        apps = list(_apps_by_credentials.values())
        _apps_by_credentials.clear()

    for app in apps:
        try:
            firebase_admin.delete_app(app)
        except ValueError:
            continue
        except Exception as exc:  # pragma: no cover - defensive cleanup
            logger.debug("No se pudo cerrar Firebase App: %s", exc)


atexit.register(close_all_apps)
