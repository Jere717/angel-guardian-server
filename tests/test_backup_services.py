import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from app.config import AppConfig
from app.services import config_backup, database_backup


class DatabaseBackupTests(unittest.TestCase):
    def test_export_creates_and_validates_custom_archive(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "database.dump"
            commands = []

            def run(arguments, _environment, _operation):
                commands.append(arguments)
                if "--file" in arguments:
                    Path(arguments[arguments.index("--file") + 1]).write_bytes(b"dump")

            with (
                patch.object(database_backup, "_require_tool", side_effect=lambda name: name),
                patch.object(database_backup, "_run", side_effect=run),
            ):
                result = database_backup.export_database(
                    "postgresql+psycopg2://operator:secret@localhost/school",
                    destination,
                )

            self.assertEqual(result, destination.resolve())
            self.assertEqual(destination.read_bytes(), b"dump")
            self.assertIn("--format=custom", commands[0])
            self.assertIn("--no-owner", commands[0])
            self.assertIn("--no-privileges", commands[0])
            self.assertEqual(commands[1][1], "--list")
            self.assertNotIn("secret", " ".join(commands[0]))

    def test_export_passes_password_only_in_process_environment(self):
        observed = {}

        def run(arguments, environment, _operation):
            if "--file" in arguments:
                observed["arguments"] = arguments
                observed["password"] = environment.get("PGPASSWORD")
                Path(arguments[arguments.index("--file") + 1]).write_bytes(b"dump")

        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.object(database_backup, "_require_tool", side_effect=lambda name: name),
                patch.object(database_backup, "_run", side_effect=run),
            ):
                database_backup.export_database(
                    "postgresql://operator:secret@localhost/school",
                    Path(temp_dir) / "database.dump",
                )

        self.assertEqual(observed["password"], "secret")
        self.assertNotIn("secret", " ".join(observed["arguments"]))

    def test_import_saves_safety_backup_and_uses_transactional_clean_restore(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / "source.dump"
            archive.write_bytes(b"archive")
            safety_backup = Path(temp_dir) / "before.dump"
            commands = []

            def run(arguments, _environment, _operation):
                commands.append(arguments)
                if "--file" in arguments:
                    Path(arguments[arguments.index("--file") + 1]).write_bytes(b"backup")

            with (
                patch.object(database_backup, "_require_tool", side_effect=lambda name: name),
                patch.object(database_backup, "_run", side_effect=run),
            ):
                result = database_backup.import_database(
                    "postgresql://operator@localhost/school", archive, safety_backup
                )

            self.assertEqual(result, safety_backup.resolve())
            self.assertEqual(safety_backup.read_bytes(), b"backup")
            restore_command = commands[-1]
            self.assertIn("--clean", restore_command)
            self.assertIn("--if-exists", restore_command)
            self.assertIn("--no-privileges", restore_command)
            self.assertIn("--single-transaction", restore_command)
            self.assertEqual(restore_command[-1], str(archive.resolve()))

    def test_non_postgresql_url_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "requieren una URL PostgreSQL"):
            database_backup._connection_arguments("sqlite:///school.db")

    def test_failed_restore_reports_location_of_safety_backup(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / "source.dump"
            archive.write_bytes(b"archive")
            safety_backup = Path(temp_dir) / "before.dump"

            def run(arguments, _environment, operation):
                if "--file" in arguments:
                    Path(arguments[arguments.index("--file") + 1]).write_bytes(b"backup")
                elif operation == "Importación PostgreSQL":
                    raise RuntimeError("Importación PostgreSQL falló.")

            with (
                patch.object(database_backup, "_require_tool", side_effect=lambda name: name),
                patch.object(database_backup, "_run", side_effect=run),
            ):
                with self.assertRaisesRegex(RuntimeError, str(safety_backup)):
                    database_backup.import_database(
                        "postgresql://operator@localhost/school", archive, safety_backup
                    )

            self.assertTrue(safety_backup.is_file())


class ConfigBackupTests(unittest.TestCase):
    def test_bundle_round_trip_includes_both_message_template_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source"
            destination = Path(temp_dir) / "destination"
            source.mkdir()
            destination.mkdir()
            config_path = source / "config.json"
            config_path.write_text(
                json.dumps(AppConfig.from_dict({}).to_dict()),
                encoding="utf-8",
            )
            quick_messages = {"EMERGENCY": [{"title": "Custom", "body": "Body"}]}
            test_messages = {"SIMULACRO": [{"title": "Test", "body": "Body"}]}
            (source / "quick_messages.json").write_text(
                json.dumps(quick_messages), encoding="utf-8"
            )
            (source / "test_quick_messages.json").write_text(
                json.dumps(test_messages), encoding="utf-8"
            )
            bundle_path = Path(temp_dir) / "configuration.zip"

            config_backup.export_config_bundle(config_path, bundle_path)
            with zipfile.ZipFile(bundle_path) as bundle:
                self.assertEqual(
                    set(bundle.namelist()),
                    {"config.json", "quick_messages.json", "test_quick_messages.json"},
                )

            imported_path = config_backup.import_config_bundle(bundle_path, destination)

            self.assertEqual(imported_path, destination / "config.json")
            self.assertEqual(
                json.loads((destination / "quick_messages.json").read_text(encoding="utf-8")),
                quick_messages,
            )
            self.assertEqual(
                json.loads(
                    (destination / "test_quick_messages.json").read_text(encoding="utf-8")
                ),
                test_messages,
            )

    def test_invalid_archive_does_not_change_existing_configuration(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            destination = root / "destination"
            destination.mkdir()
            config_path = destination / "config.json"
            config_path.write_text('{"existing": true}', encoding="utf-8")
            archive = root / "invalid.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("../config.json", "{}")

            with self.assertRaisesRegex(ValueError, "debe contener únicamente"):
                config_backup.import_config_bundle(archive, destination)

            self.assertEqual(config_path.read_text(encoding="utf-8"), '{"existing": true}')


if __name__ == "__main__":
    unittest.main()
