import unittest
from unittest.mock import MagicMock

from app.config import AppConfig
from app.ui.gui import AlertGui


class GuiConfigReloadTests(unittest.TestCase):
    def test_imported_config_updates_visible_controls_without_rebuilding_gui(self):
        gui = AlertGui.__new__(AlertGui)
        gui.config = AppConfig.from_dict(
            {
                "default_title": "Configuración importada",
                "default_message": "Mensaje actualizado",
                "fcm_topic_students": "escuela_estudiantes",
                "fcm_topic_staff": "escuela_personal",
                "fcm_topic_families": "escuela_familias",
                "lan_port_estudiante": 5105,
                "lan_port_personal": 5106,
                "lan_port_familiar": 5107,
                "broadcast_address": "192.168.1.255",
                "firebase_credentials_path": "/secure/firebase.json",
                "api_base_url": "http://127.0.0.1:8000",
                "enable_lan": False,
                "enable_fcm": True,
                "low_resource_mode": True,
                "use_default_title": False,
            }
        )
        gui.api_base_url_default = "http://127.0.0.1:8000"
        for variable_name in (
            "title_var",
            "topic_students_var",
            "topic_staff_var",
            "topic_families_var",
            "lan_port_estudiante_var",
            "lan_port_personal_var",
            "lan_port_familiar_var",
            "broadcast_var",
            "credentials_var",
            "api_base_url_var",
            "enable_lan_var",
            "enable_fcm_var",
            "low_resource_var",
            "use_default_title_var",
        ):
            setattr(gui, variable_name, MagicMock())
        gui.message_text = MagicMock()
        gui._get_message_text = MagicMock(return_value="Mensaje actualizado")
        for method_name in (
            "_update_payload_bytes",
            "_toggle_lan",
            "_toggle_fcm",
            "_toggle_title",
            "_sync_category_buttons",
            "_refresh_quick_messages_combo",
        ):
            setattr(gui, method_name, MagicMock())

        gui._populate_from_config()

        self.assertEqual(gui.title_var.set.call_args.args[0], "Configuración importada")
        self.assertEqual(
            gui.topic_students_var.set.call_args.args[0], "escuela_estudiantes"
        )
        self.assertEqual(gui.lan_port_estudiante_var.set.call_args.args[0], "5105")
        self.assertEqual(gui.enable_lan_var.set.call_args.args[0], False)
        self.assertEqual(gui.low_resource_var.set.call_args.args[0], True)
        gui.message_text.delete.assert_called_once_with("1.0", "end")
        gui.message_text.insert.assert_called_once_with("1.0", "Mensaje actualizado")
        gui._refresh_quick_messages_combo.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
