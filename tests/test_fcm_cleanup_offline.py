import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.fcm import FcmSender


class FcmCleanupOfflineTests(unittest.TestCase):
    @patch("app.services.fcm._initialize_firebase_registry")
    @patch("app.services.fcm.is_available", return_value=True)
    def test_empty_operation_does_not_initialize_firebase(
        self,
        _is_available,
        initialize,
    ):
        result = FcmSender.cleanup_user_topics(
            "credentials.json",
            ["token"],
            [],
        )

        self.assertFalse(result["success"])
        self.assertEqual(result["detail"], "No se indicó ninguna operación de tópicos")
        initialize.assert_not_called()

    @patch("app.services.fcm.get_messaging_module")
    @patch("app.services.fcm.get_firebase_app", return_value=object())
    @patch("app.services.fcm._initialize_firebase_registry")
    @patch("app.services.fcm.is_available", return_value=True)
    def test_partial_firebase_failure_is_reported(
        self,
        _is_available,
        _initialize,
        _get_app,
        get_messaging,
    ):
        messaging = SimpleNamespace(
            unsubscribe_from_topic=lambda *_args, **_kwargs: SimpleNamespace(
                success_count=1,
                failure_count=1,
            ),
            subscribe_to_topic=lambda *_args, **_kwargs: SimpleNamespace(
                success_count=2,
                failure_count=0,
            ),
        )
        get_messaging.return_value = messaging

        result = FcmSender.cleanup_user_topics(
            "credentials.json",
            ["token-1", "token-2"],
            ["legacy"],
            "official",
        )

        self.assertEqual(result["unsubscribed"], 1)
        self.assertEqual(result["subscribed"], 2)
        self.assertEqual(result["failed"], 1)
        self.assertFalse(result["success"])


if __name__ == "__main__":
    unittest.main()
