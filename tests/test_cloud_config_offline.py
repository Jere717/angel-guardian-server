import unittest
from types import SimpleNamespace

from app.ui.gui import AlertGui


class CloudConfigOfflineTests(unittest.TestCase):
    def test_missing_hosting_key_fails_instead_of_using_a_default(self):
        gui = AlertGui.__new__(AlertGui)
        gui.config = SimpleNamespace(hosting_api_key=" ")

        with self.assertRaisesRegex(RuntimeError, "HOSTING_API_KEY"):
            gui._get_cloud_api_key()

    def test_configured_hosting_key_is_trimmed(self):
        gui = AlertGui.__new__(AlertGui)
        gui.config = SimpleNamespace(hosting_api_key=" key-from-config ")

        self.assertEqual(gui._get_cloud_api_key(), "key-from-config")


if __name__ == "__main__":
    unittest.main()
