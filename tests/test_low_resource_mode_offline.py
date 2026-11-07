import unittest

from app.lan_transport import resolve_retry_delay_ms


class LowResourceModeOfflineTests(unittest.TestCase):
    def test_low_resource_mode_does_not_shorten_lan_retry_delay(self):
        self.assertEqual(resolve_retry_delay_ms(150, low_resource_mode=True), 150)

    def test_retry_delay_remains_non_negative(self):
        self.assertEqual(resolve_retry_delay_ms(-10, low_resource_mode=True), 0)


if __name__ == "__main__":
    unittest.main()
