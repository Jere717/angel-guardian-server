from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid
import zipfile

from app.config import DEFAULT_QUICK_MESSAGES, DEFAULT_TEST_QUICK_MESSAGES
from app.services.config_backup import import_config_bundle
from app.services.database_backup import export_database, import_database


def export_full_system_backup(
    config_path: str | Path,
    database_url: str,
    destination: str | Path,
) -> Path:
    """
    Exporta un paquete completo e integral de respaldo (.agbackup / .zip)
    que contiene config.json, plantillas, datos geográficos y el dump completo de la Base de Datos.
    """
    source_config_path = Path(config_path).expanduser().resolve()
    destination_path = Path(destination).expanduser().resolve()

    if not source_config_path.is_file():
        raise FileNotFoundError(f"No se encontró la configuración: {source_config_path}")

    source_dir = source_config_path.parent
    destination_path.parent.mkdir(parents=True, exist_ok=True)

    temp_dir = Path(tempfile.mkdtemp(prefix="ag_backup_"))
    try:
        # 1. Exportar base de datos
        db_dump_file = temp_dir / "database.dump"
        has_db_dump = False
        if database_url and database_url.startswith("postgresql"):
            try:
                export_database(database_url, db_dump_file)
                has_db_dump = True
            except Exception:
                has_db_dump = False

        # 2. Leer archivos de configuración
        config_bytes = source_config_path.read_bytes()
        qm_path = source_dir / "quick_messages.json"
        qm_bytes = qm_path.read_bytes() if qm_path.is_file() else json.dumps(DEFAULT_QUICK_MESSAGES, indent=2, ensure_ascii=False).encode("utf-8")
        test_qm_path = source_dir / "test_quick_messages.json"
        test_qm_bytes = test_qm_path.read_bytes() if test_qm_path.is_file() else json.dumps(DEFAULT_TEST_QUICK_MESSAGES, indent=2, ensure_ascii=False).encode("utf-8")

        metadata = {
            "system": "Ángel Guardián Servidor Central",
            "version": "8.2.0-COMMAND",
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "has_database_dump": has_db_dump,
        }

        # 3. Comprimir paquete completo en archivo temporal
        temporary_zip = destination_path.with_name(f".{destination_path.name}.{uuid.uuid4().hex}.tmp")
        with zipfile.ZipFile(temporary_zip, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("config.json", config_bytes)
            bundle.writestr("quick_messages.json", qm_bytes)
            bundle.writestr("test_quick_messages.json", test_qm_bytes)
            bundle.writestr("metadata.json", json.dumps(metadata, indent=2, ensure_ascii=False).encode("utf-8"))
            if has_db_dump and db_dump_file.exists():
                bundle.write(db_dump_file, arcname="database.dump")

        os.replace(temporary_zip, destination_path)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return destination_path


def import_full_system_backup(
    bundle_path: str | Path,
    config_path: str | Path,
    database_url: str,
    safety_backup_dir: str | Path,
) -> tuple[Path, Path]:
    """
    Restaura de forma integral un paquete de respaldo completo (.agbackup / .zip).
    Crea primero una copia de seguridad automática antes de importar.
    """
    bundle_file = Path(bundle_path).expanduser().resolve()
    target_config_dir = Path(config_path).expanduser().resolve().parent
    safety_dir = Path(safety_backup_dir).expanduser().resolve()
    safety_dir.mkdir(parents=True, exist_ok=True)

    if not bundle_file.is_file():
        raise FileNotFoundError(f"No se encontró el archivo de respaldo: {bundle_file}")

    # 1. Crear respaldo de seguridad pre-restauración
    safety_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    safety_bundle_path = safety_dir / f"pre_restore_safety_{safety_stamp}.agbackup"
    export_full_system_backup(config_path, database_url, safety_bundle_path)

    temp_dir = Path(tempfile.mkdtemp(prefix="ag_restore_"))
    try:
        with zipfile.ZipFile(bundle_file, "r") as bundle:
            bundle.extractall(temp_dir)

        # 2. Restaurar archivos de configuración
        if (temp_dir / "config.json").exists():
            import_config_bundle(bundle_file, target_config_dir)

        # 3. Restaurar Base de Datos si incluye dump
        db_dump_file = temp_dir / "database.dump"
        safety_db = safety_dir / f"pre_restore_db_{safety_stamp}.dump"
        if db_dump_file.exists() and database_url and database_url.startswith("postgresql"):
            import_database(database_url, db_dump_file, safety_db)

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    return safety_bundle_path, bundle_file
