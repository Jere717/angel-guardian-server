import os
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

with patch.dict(
    os.environ,
    {
        "TRIGGER_AUTH_TOKEN": "isolated-test-trigger-token-0123456789",
        "WEB_ADMIN_TOKEN": "isolated-test-web-admin-token-0123456789",
        "HOSTING_API_KEY": "isolated-test-hosting-api-key-0123456789",
        "DATABASE_URL": "sqlite://",
    },
):
    from app import main


class SchemaContractTests(unittest.TestCase):
    def test_postgresql_compatibility_adds_columns_used_by_current_models(self):
        connection = MagicMock()
        transaction = MagicMock()
        transaction.__enter__.return_value = connection

        with patch.object(main, "engine") as engine:
            engine.begin.return_value = transaction
            main._ensure_schema_compatibility()

        statements = [str(call.args[0]) for call in connection.execute.call_args_list]
        migration = "\n".join(statements)
        expected = (
            "devices ADD COLUMN IF NOT EXISTS fcm_enabled",
            "devices ADD COLUMN IF NOT EXISTS fcm_updated_at",
            "devices ADD COLUMN IF NOT EXISTS fcm_last_error",
            "messages ADD COLUMN IF NOT EXISTS source",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS expires_at",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS sending_started_at",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS sent_at",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS expired_at",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS cancelled_at",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS message_id",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS last_error",
            "scheduled_notifications ADD COLUMN IF NOT EXISTS result",
            "operational_alert_credits ADD COLUMN IF NOT EXISTS source_id",
            "CREATE INDEX IF NOT EXISTS ix_operational_alert_credits_sender_key",
        )
        for fragment in expected:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, migration)

    def test_mysql_purge_uses_alert_column_defined_by_schema(self):
        repository_root = Path(__file__).resolve().parents[1]
        schema = (repository_root / "api_hosting_php" / "database.sql").read_text(
            encoding="utf-8"
        )
        api = (repository_root / "api_hosting_php" / "api.php").read_text(
            encoding="utf-8"
        )

        self.assertIn("processed BOOLEAN DEFAULT FALSE", schema)
        self.assertNotIn("synced", schema)
        self.assertIn("DELETE FROM tb_alerts WHERE processed = TRUE", api)
        self.assertNotIn("DELETE FROM tb_alerts WHERE synced = TRUE", api)

    def test_php_runtime_schedule_table_has_schema_index(self):
        repository_root = Path(__file__).resolve().parents[1]
        schema = (repository_root / "api_hosting_php" / "database.sql").read_text(
            encoding="utf-8"
        )
        api = (repository_root / "api_hosting_php" / "api.php").read_text(
            encoding="utf-8"
        )

        self.assertIn("INDEX idx_send_processed (processed, send_at)", schema)
        self.assertEqual(api.count("INDEX idx_send_processed (processed, send_at)"), 2)


if __name__ == "__main__":
    unittest.main()
