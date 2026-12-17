from __future__ import annotations

import logging
import subprocess
import sys
from typing import Dict, List

logger = logging.getLogger(__name__)


def ensure_dependencies() -> None:
    """Verifica dinámicamente e instala librerías faltantes vía pip en tiempo de ejecución.
    - Soporta paquetes de plataforma (ej. pywin32 en Windows).
    - Evita cierres por ImportError al ejecutar en diferentes sistemas (Linux/Windows).
    """
    required_packages: Dict[str, str] = {
        "fastapi": "fastapi",
        "uvicorn": "uvicorn",
        "sqlalchemy": "sqlalchemy",
        "psycopg2": "psycopg2-binary",
        "pydantic": "pydantic",
        "firebase_admin": "firebase-admin",
        "psutil": "psutil",
        "requests": "requests",
        "shapely": "shapely",
        "pystray": "pystray",
        "PIL": "pillow",
    }

    if sys.platform == "win32":
        required_packages["win32gui"] = "pywin32"

    missing_pip_packages: List[str] = []

    for module_name, pip_name in required_packages.items():
        try:
            __import__(module_name)
        except ImportError:
            missing_pip_packages.append(pip_name)

    if not missing_pip_packages:
        return

    logger.warning(
        "[AUTODIAGNOSTICO] Detectadas librerías faltantes: %s. Instalando automáticamente con pip...",
        missing_pip_packages,
    )

    try:
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "install",
            *missing_pip_packages,
            "--disable-pip-version-check",
            "--quiet",
        ]
        subprocess.check_call(cmd)
        logger.info("[AUTODIAGNOSTICO] Librerías instaladas exitosamente: %s", missing_pip_packages)
    except Exception as exc:
        logger.error(
            "[AUTODIAGNOSTICO] No se pudieron auto-instalar algunas librerías (%s): %s",
            missing_pip_packages,
            exc,
        )
