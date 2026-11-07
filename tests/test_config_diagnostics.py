import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.utils import get_default_config_path, load_settings


class ConfigDiagnosticsTests(unittest.TestCase):
    def test_frozen_config_uses_user_data_and_keeps_adjacent_legacy_config(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            executable_dir = root / "app"
            executable_dir.mkdir()
            local_app_data = root / "user-data"
            with (
                patch("app.utils.sys.frozen", True, create=True),
                patch("app.utils.sys.executable", str(executable_dir / "server.exe")),
                patch("app.utils.sys.platform", "win32"),
                patch.dict(os.environ, {"LOCALAPPDATA": str(local_app_data)}, clear=True),
            ):
                self.assertEqual(
                    Path(get_default_config_path()),
                    local_app_data / "AngelGuardian" / "Servidor" / "config.json",
                )
                legacy_config = executable_dir / "config.json"
                legacy_config.write_text("{}", encoding="utf-8")
                self.assertEqual(Path(get_default_config_path()), legacy_config)

    def test_malformed_config_reports_file_and_location(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text('{"enable_lan": true,,}', encoding="utf-8")
            with patch.dict(
                os.environ,
                {"AG_CONFIG_PATH": str(config_path)},
                clear=True,
            ):
                with self.assertRaisesRegex(RuntimeError, r"línea 1, columna"):
                    load_settings()

    def test_invalid_integer_setting_fails_with_name_and_range(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(json.dumps({"lan_retries": "many"}), encoding="utf-8")
            with patch.dict(
                os.environ,
                {"AG_CONFIG_PATH": str(config_path)},
                clear=True,
            ):
                with self.assertRaisesRegex(RuntimeError, "LAN_RETRIES"):
                    load_settings()

    def test_invalid_boolean_string_is_not_silently_treated_as_false(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "config.json"
            config_path.write_text(
                json.dumps({"enable_lan": "sometimes"}),
                encoding="utf-8",
            )
            with patch.dict(
                os.environ,
                {"AG_CONFIG_PATH": str(config_path)},
                clear=True,
            ):
                with self.assertRaisesRegex(RuntimeError, "ENABLE_LAN"):
                    load_settings()


if __name__ == "__main__":
    unittest.main()
