from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import zipfile

from app.config import AppConfig, DEFAULT_QUICK_MESSAGES, DEFAULT_TEST_QUICK_MESSAGES, load_config

_CONFIG_FILES = (
    "config.json",
    "quick_messages.json",
    "test_quick_messages.json",
)
_MAX_CONFIG_FILE_SIZE = 2 * 1024 * 1024


def export_config_bundle(config_path: str | Path, destination: str | Path) -> Path:
    source_path = Path(config_path).expanduser().resolve()
    destination_path = Path(destination).expanduser().resolve()
    if not source_path.is_file():
        raise FileNotFoundError(f"No se encontró la configuración: {source_path}")

    source_dir = source_path.parent
    files = {
        "config.json": source_path.read_bytes(),
        "quick_messages.json": _read_or_default(
            source_dir / "quick_messages.json", DEFAULT_QUICK_MESSAGES
        ),
        "test_quick_messages.json": _read_or_default(
            source_dir / "test_quick_messages.json", DEFAULT_TEST_QUICK_MESSAGES
        ),
    }
    _validate_config_files(files)

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination_path.with_name(f".{destination_path.name}.tmp")
    try:
        with zipfile.ZipFile(temporary_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name, content in files.items():
                bundle.writestr(name, content)
        os.replace(temporary_path, destination_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return destination_path


def import_config_bundle(bundle_path: str | Path, destination_dir: str | Path) -> Path:
    bundle_path = Path(bundle_path).expanduser().resolve()
    destination_path = Path(destination_dir).expanduser().resolve()
    if not bundle_path.is_file():
        raise FileNotFoundError(f"No se encontró el paquete: {bundle_path}")

    try:
        with zipfile.ZipFile(bundle_path, "r") as bundle:
            names = bundle.namelist()
            if len(names) != len(_CONFIG_FILES) or set(names) != set(_CONFIG_FILES):
                raise ValueError(
                    "El paquete debe contener únicamente config.json, quick_messages.json "
                    "y test_quick_messages.json."
                )
            files = {}
            for name in _CONFIG_FILES:
                info = bundle.getinfo(name)
                if info.file_size > _MAX_CONFIG_FILE_SIZE:
                    raise ValueError(f"{name} supera el tamaño permitido.")
                files[name] = bundle.read(name)
    except zipfile.BadZipFile as exc:
        raise ValueError("El archivo seleccionado no es un paquete ZIP válido.") from exc

    _validate_config_files(files)
    destination_path.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination_path) as temporary_dir:
        staged_dir = Path(temporary_dir)
        for name, content in files.items():
            (staged_dir / name).write_bytes(content)
        load_config(str(staged_dir / "config.json"))

        targets = {name: destination_path / name for name in _CONFIG_FILES}
        previous = {
            target: target.read_bytes() if target.exists() else None
            for target in targets.values()
        }
        staged = {}
        try:
            for name, target in targets.items():
                staged_path = staged_dir / f"{name}.new"
                staged_path.write_bytes(files[name])
                staged[name] = staged_path
            for name, target in targets.items():
                os.replace(staged[name], target)
        except OSError:
            for target, content in previous.items():
                if content is None:
                    target.unlink(missing_ok=True)
                else:
                    _atomic_write(target, content)
            raise

    return destination_path / "config.json"


def _read_or_default(path: Path, default: dict) -> bytes:
    if path.is_file():
        return path.read_bytes()
    return json.dumps(default, indent=2, ensure_ascii=False).encode("utf-8")


def _validate_config_files(files: dict[str, bytes]) -> None:
    parsed = {}
    for name in _CONFIG_FILES:
        content = files[name]
        if len(content) > _MAX_CONFIG_FILE_SIZE:
            raise ValueError(f"{name} supera el tamaño permitido.")
        try:
            value = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{name} no contiene JSON UTF-8 válido.") from exc
        if not isinstance(value, dict):
            raise ValueError(f"{name} debe contener un objeto JSON.")
        parsed[name] = value
    AppConfig.from_dict(parsed["config.json"])


def _atomic_write(path: Path, content: bytes) -> None:
    temporary_path = path.with_name(f".{path.name}.restore")
    try:
        temporary_path.write_bytes(content)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
