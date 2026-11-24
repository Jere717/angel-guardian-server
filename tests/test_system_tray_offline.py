import unittest
from unittest.mock import Mock, patch

from app.ui.system_tray import SystemTray
from app.ui.gui import AlertGui


class SystemTrayOfflineTests(unittest.TestCase):
    def test_tray_action_is_queued_on_tk_thread(self):
        root = Mock()
        callback = Mock()
        tray = SystemTray.__new__(SystemTray)
        tray.root = root

        action = tray._dispatch(callback)
        action(None, None)

        root.after.assert_called_once_with(0, callback)
        callback.assert_not_called()

    def test_tray_backend_failure_does_not_prevent_gui_start(self):
        mock_pystray = Mock()
        mock_pystray.Icon.return_value.run_detached.side_effect = RuntimeError("no tray host")
        with patch("app.ui.system_tray.pystray", mock_pystray), patch("app.ui.system_tray.sys.platform", "win32"):
            tray = SystemTray(
                Mock(),
                on_open=Mock(),
                on_compose_alert=Mock(),
                on_exit=Mock(),
            )

        self.assertFalse(tray.available)

    def test_tray_is_unavailable_until_backend_setup_completes(self):
        mock_pystray = Mock()
        with patch("app.ui.system_tray.pystray", mock_pystray), patch("app.ui.system_tray.sys.platform", "win32"):
            tray = SystemTray(
                Mock(),
                on_open=Mock(),
                on_compose_alert=Mock(),
                on_exit=Mock(),
            )

            self.assertFalse(tray.available)
            icon = Mock()
            mock_pystray.Icon.return_value.run_detached.call_args.kwargs["setup"](icon)
            self.assertTrue(icon.visible)
            self.assertTrue(tray.available)

    def test_linux_does_not_start_unverified_tray_backend(self):
        mock_pystray = Mock()
        with patch("app.ui.system_tray.pystray", mock_pystray), patch("app.ui.system_tray.sys.platform", "linux"):
            tray = SystemTray(
                Mock(),
                on_open=Mock(),
                on_compose_alert=Mock(),
                on_exit=Mock(),
            )

        self.assertFalse(tray.available)
        mock_pystray.Icon.assert_not_called()

    def test_close_hides_window_when_tray_is_available(self):
        gui = AlertGui.__new__(AlertGui)
        gui._system_tray = Mock(available=True)
        gui.root = Mock()
        gui._on_close = Mock()

        gui._hide_to_tray()

        gui.root.withdraw.assert_called_once_with()
        gui._on_close.assert_not_called()

    def test_close_exits_normally_without_tray(self):
        gui = AlertGui.__new__(AlertGui)
        gui._system_tray = Mock(available=False)
        gui.root = Mock()
        gui._on_close = Mock()

        gui._hide_to_tray()

        gui.root.withdraw.assert_not_called()
        gui._on_close.assert_called_once_with()

    def test_prepare_alert_from_tray_only_opens_composer(self):
        gui = AlertGui.__new__(AlertGui)
        gui._closing = False
        gui.root = Mock()
        gui._restore_from_tray = Mock()
        gui._show_view = Mock()

        gui._open_alert_composer_from_tray()

        gui._restore_from_tray.assert_called_once_with()
        gui.root.after.assert_called_once()
        self.assertEqual(gui.root.after.call_args.args[0], 100)
        gui.root.after.call_args.args[1]()
        gui._show_view.assert_called_once_with("send")

if __name__ == "__main__":
    unittest.main()
