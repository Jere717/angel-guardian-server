from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import uuid

from sqlalchemy.engine import make_url


def _connection_arguments(database_url: str) -> tuple[list[str], dict[str, str]]:
    try:
        url = make_url(database_url)
    except Exception as exc:
        raise ValueError("La URL de PostgreSQL configurada no es válida.") from exc

    if not url.drivername.startswith("postgresql"):
        raise ValueError("El respaldo y la restauración requieren una URL PostgreSQL.")
    if not url.database:
        raise ValueError("La URL de PostgreSQL no especifica el nombre de la base.")

    host = url.host or "127.0.0.1"
    port = str(url.port or 5432)
    username = url.username or "angel_guardian_user"
    dbname = url.database

    arguments = [
        "--host", host,
        "--port", port,
        "--username", username,
        "--dbname", dbname,
    ]

    environment = os.environ.copy()
    if url.password:
        environment["PGPASSWORD"] = url.password
    return arguments, environment


def _require_tool(name: str) -> str:
    executable = shutil.which(name)
    if executable is None:
        raise RuntimeError(
            f"No se encontró {name}. Instala las herramientas cliente de PostgreSQL "
            "y vuelve a intentarlo."
        )
    return executable


def _run(arguments: list[str], environment: dict[str, str], operation: str) -> None:
    try:
        result = subprocess.run(
            arguments,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=environment,
            timeout=3600,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{operation}: se agotó el tiempo de espera de PostgreSQL.") from exc
    except OSError as exc:
        raise RuntimeError(f"{operation}: no se pudo ejecutar la herramienta PostgreSQL.") from exc

    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        if len(detail) > 2000:
            detail = detail[-2000:]
        raise RuntimeError(
            f"{operation} falló (código {result.returncode})."
            + (f"\n{detail}" if detail else "")
        )


def _validate_archive(archive_path: Path, environment: dict[str, str]) -> None:
    if not archive_path.is_file() or archive_path.stat().st_size == 0:
        raise ValueError("El archivo de respaldo no existe o está vacío.")
    _run(
        [_require_tool("pg_restore"), "--list", str(archive_path)],
        environment,
        "Validación del respaldo",
    )


def export_database(database_url: str, destination: str | Path) -> Path:
    destination_path = Path(destination).expanduser().resolve()
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination_path.with_name(
        f".{destination_path.name}.{uuid.uuid4().hex}.tmp"
    )
    connection_arguments, environment = _connection_arguments(database_url)

    try:
        _run(
            [
                _require_tool("pg_dump"),
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                *connection_arguments,
                "--file",
                str(temporary_path),
            ],
            environment,
            "Exportación PostgreSQL",
        )
        _validate_archive(temporary_path, environment)
        os.replace(temporary_path, destination_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    return destination_path


def import_database(
    database_url: str,
    archive: str | Path,
    safety_backup: str | Path,
) -> Path:
    archive_path = Path(archive).expanduser().resolve()
    _, environment = _connection_arguments(database_url)
    _validate_archive(archive_path, environment)

    safety_backup_path = export_database(database_url, safety_backup)
    connection_arguments, environment = _connection_arguments(database_url)
    try:
        _run(
            [
                _require_tool("pg_restore"),
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                "--single-transaction",
                *connection_arguments,
                str(archive_path),
            ],
            environment,
            "Importación PostgreSQL",
        )
    except Exception as exc:
        raise RuntimeError(
            f"{exc}\nEl respaldo de seguridad anterior a la importación está en: "
            f"{safety_backup_path}"
        ) from exc
    return safety_backup_path
