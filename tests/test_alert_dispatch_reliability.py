import socket
import unittest
from datetime import datetime, timedelta, timezone
import os
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

with patch.dict(
    os.environ,
    {
        "TRIGGER_AUTH_TOKEN": "isolated-test-trigger-token-0123456789",
        "WEB_ADMIN_TOKEN": "isolated-test-web-admin-token-0123456789",
        "HOSTING_API_KEY": "isolated-test-hosting-api-key-0123456789",
    },
):
    from app import crud, main, models, schemas

from app.services.activation_service import ActivationService
from app.ui.gui import (
    AlertGui,
    _dashboard_error_action,
    _hosting_sync_action,
    _normalize_dispatch_outcome,
)


class _Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class DispatchOutcomeTests(unittest.TestCase):
    def test_dashboard_network_diagnostic_includes_operator_action(self):
        diagnosis = _dashboard_error_action("API", "ConnectionRefusedError")
        self.assertIn("API esté iniciada", diagnosis)
        self.assertIn("Firewall", diagnosis)

    def test_hosting_sync_diagnostic_keeps_retryable_work_visible(self):
        diagnosis = _hosting_sync_action({"state": "degraded"})
        self.assertIn("reintento automático", diagnosis)
        self.assertIn("certificado HTTPS", diagnosis)

    def test_api_error_is_not_treated_as_success(self):
        result = _normalize_dispatch_outcome(
            {
                "status": "error",
                "message": "No se pudo enviar",
                "data": {
                    "lan": {"status": "skipped"},
                    "fcm": {"status": "error", "detail": "FCM apagado"},
                },
            },
            send_lan=False,
            send_fcm=True,
        )
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["channels"]["FCM"]["detail"], "FCM apagado")

    def test_channel_partial_is_preserved(self):
        result = _normalize_dispatch_outcome(
            {
                "status": "partial",
                "data": {
                    "lan": {"status": "success"},
                    "fcm": {"status": "error", "detail": "No disponible"},
                },
            },
            send_lan=True,
            send_fcm=True,
        )
        self.assertEqual(result["status"], "partial")

    def test_missing_requested_channel_is_an_error(self):
        result = _normalize_dispatch_outcome(
            {"status": "success", "data": {"lan": {"status": "skipped"}}},
            send_lan=False,
            send_fcm=True,
        )
        self.assertEqual(result["status"], "error")


class ActivationRequestValidationTests(unittest.TestCase):
    def test_activation_options_preserve_explicit_false(self):
        options = schemas.ActivationCodeOptions.model_validate(
            {"ttl_minutes": 45, "auto_approve": False}
        )
        self.assertEqual(options.ttl_minutes, 45)
        self.assertFalse(options.auto_approve)

    def test_activation_options_reject_coercion_and_out_of_range_values(self):
        invalid_values = (
            {"auto_approve": "false"},
            {"ttl_minutes": -1},
            {"ttl_minutes": 525601},
            {"unexpected": True},
        )
        for value in invalid_values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                schemas.ActivationCodeOptions.model_validate(value)

    def test_empty_auth_configuration_never_authenticates(self):
        self.assertFalse(main._token_matches("", ""))
        self.assertTrue(main._token_matches("configured-token", "configured-token"))
        self.assertFalse(main._token_matches("wrong-token", "configured-token"))


class GuiDispatchTests(unittest.TestCase):
    def test_api_request_uses_configured_bearer_token(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b'{"status":"success"}'
        gui = SimpleNamespace(
            config=SimpleNamespace(trigger_auth_token="test-token"),
            _get_api_base_url=lambda: "http://api.invalid",
            api_base_url_var=MagicMock(),
        )

        with patch("app.ui.gui.urlopen", return_value=response) as urlopen:
            result = AlertGui._api_request(gui, "GET", "/api/test")

        self.assertEqual(result["status"], "success")
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer test-token")

    def test_dispatch_request_does_not_silently_retry_local_api(self):
        gui = SimpleNamespace(
            config=SimpleNamespace(trigger_auth_token="test-token"),
            _get_api_base_url=lambda: "http://api.invalid",
            api_base_url_var=MagicMock(),
        )
        refused = URLError(ConnectionRefusedError(111, "Connection refused"))

        with patch("app.ui.gui.urlopen", side_effect=refused) as urlopen:
            with self.assertRaises(ConnectionError):
                AlertGui._api_request(
                    gui,
                    "POST",
                    "/api/send",
                    {},
                    base_url="http://api.invalid",
                    update_base_url=False,
                )

        urlopen.assert_called_once()

    def test_timeout_remains_an_uncertain_result(self):
        gui = SimpleNamespace(
            config=SimpleNamespace(trigger_auth_token="test-token"),
            _get_api_base_url=lambda: "http://api.invalid",
            api_base_url_var=MagicMock(),
        )
        with patch("app.ui.gui.urlopen", side_effect=socket.timeout):
            with self.assertRaisesRegex(RuntimeError, "TIMEOUT_ERROR"):
                AlertGui._api_request(gui, "POST", "/api/send", {})

    def test_everyone_role_resolves_all_three_groups(self):
        config = SimpleNamespace(
            fcm_topic_students="students",
            fcm_topic_staff="staff",
            fcm_topic_families="families",
            lan_port_estudiante=5001,
            lan_port_personal=5002,
            lan_port_familiar=5003,
        )
        gui = SimpleNamespace(
            _action_in_progress=False,
            _build_current_config=lambda: config,
            _ensure_operational_credit_available=lambda: True,
            _build_alert=lambda: SimpleNamespace(
                title="Prueba aislada", message="No se envía", event_id="event-1"
            ),
            enable_lan_var=_Value(True),
            enable_fcm_var=_Value(True),
            alert_category_var=_Value("EMERGENCY"),
            _build_alert_metadata=lambda: {"category": "EMERGENCY"},
            _dispatch_alert_with_api=MagicMock(),
            root=object(),
        )

        with patch("app.ui.gui.messagebox.askyesno", return_value=True):
            AlertGui._send_alert_to_role(gui, "todos")

        call = gui._dispatch_alert_with_api.call_args.kwargs
        self.assertEqual(call["label"], "Toda la institución")
        self.assertEqual(call["topics"], ["students", "staff", "families"])
        self.assertEqual(call["lan_ports"], [5001, 5002, 5003])

    def test_background_error_never_calls_success_callback(self):
        busy_states = []
        success = MagicMock()
        gui = SimpleNamespace(
            _action_in_progress=False,
            root=object(),
            _set_action_busy=lambda value: busy_states.append(value),
        )

        def submit(_label, _worker, **callbacks):
            callbacks["on_error"](RuntimeError("denied"))
            return True

        gui._submit_ui_task = submit
        with patch("app.ui.gui.messagebox.showerror"):
            AlertGui._run_action_in_background(
                gui, "dispatch", lambda: None, on_done=success
            )

        success.assert_not_called()
        self.assertEqual(busy_states, [True, False])


class ServerDispatchTests(unittest.TestCase):
    def test_schema_compatibility_failure_prevents_startup(self):
        connection = MagicMock()
        connection.execute.side_effect = OSError("schema update failed")
        transaction = MagicMock()
        transaction.__enter__.return_value = connection

        with (
            patch.object(main, "engine") as engine,
            patch.object(main.logger, "exception") as log_exception,
        ):
            engine.begin.return_value = transaction
            with self.assertRaisesRegex(RuntimeError, "El servidor no iniciará"):
                main._ensure_schema_compatibility()

        log_exception.assert_called_once()

    def test_geo_import_route_is_registered_once(self):
        matching_routes = [
            route
            for route in main.app.routes
            if getattr(route, "path", None) == "/api/v1/geo/import"
            and "POST" in getattr(route, "methods", set())
        ]

        self.assertEqual(len(matching_routes), 1)
        self.assertEqual(matching_routes[0].endpoint.__name__, "import_geo_config")

    def test_remote_activation_without_local_user_is_not_retryable(self):
        with (
            patch("app.services.activation_service.utils.load_settings"),
            patch("app.services.activation_service.crud.get_user_by_uid", return_value=None),
            patch("app.services.activation_service.crud.get_user_by_dni", return_value=None),
        ):
            result = ActivationService.process_activation(
                MagicMock(),
                "uid-not-synced-yet",
                "code",
                "device-uuid",
                "fcm-token",
                "estudiante",
                is_remote_sync=True,
            )

        self.assertEqual(result["status"], "error")
        self.assertFalse(result["retryable"])

    def test_database_connection_failure_does_not_switch_to_another_database(self):
        failed_engine = MagicMock()
        failed_engine.connect.side_effect = OSError("database unavailable")

        with patch.object(main, "create_engine", return_value=failed_engine) as create:
            with self.assertRaisesRegex(RuntimeError, "no iniciará"):
                main._create_database_engine("postgresql://configured")

        create.assert_called_once_with(
            "postgresql://configured",
            pool_pre_ping=True,
        )
        failed_engine.dispose.assert_called_once()

    def test_schedule_rejects_past_send_time(self):
        now = datetime.now(timezone.utc)
        payload = schemas.ScheduleNotification(
            title="Isolated test",
            body="Never dispatched",
            sendAt=now - timedelta(seconds=1),
            sendLAN=False,
            sendFCM=True,
            topics=["students"],
        )

        with (
            patch.object(main, "utcnow", return_value=now),
            patch.object(main, "_normalize_trigger_alert_metadata", return_value={}),
            patch.object(main, "_force_server_sender", return_value={}),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_schedule(payload, MagicMock(), "admin-token")

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("futura", raised.exception.detail)

    def test_schedule_requires_explicit_fcm_audience(self):
        now = datetime.now(timezone.utc)
        payload = schemas.ScheduleNotification(
            title="Isolated test",
            body="Never dispatched",
            sendAt=now + timedelta(minutes=5),
            sendLAN=False,
            sendFCM=True,
            topics=[],
        )
        settings = SimpleNamespace(
            schedule_grace_seconds=60,
            schedule_poll_seconds=5,
        )

        with (
            patch.object(main, "utcnow", return_value=now),
            patch.object(main, "settings", settings),
            patch.object(main, "_normalize_trigger_alert_metadata", return_value={}),
            patch.object(main, "_force_server_sender", return_value={}),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                main.create_schedule(payload, MagicMock(), "admin-token")

        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("destinatario FCM", raised.exception.detail)

    def test_missing_fcm_audience_does_not_default_to_students(self):
        db = MagicMock()
        settings = SimpleNamespace(enable_lan=False, enable_fcm=True)
        with (
            patch.object(main, "settings", settings),
            patch.object(main.crud, "create_message") as create_message,
        ):
            result = main._send_notification(
                db, "title", "body", [], False, True
            )

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["fcm"]["status"], "error")
        create_message.assert_not_called()

    def test_partial_transport_result_is_reported_as_partial(self):
        db = MagicMock()
        settings = SimpleNamespace(
            enable_lan=True,
            enable_fcm=True,
            default_source="server",
            hosting_sync_enabled=False,
            broadcast_address="255.255.255.255",
            lan_retries=1,
            lan_retry_delay_ms=1,
            lan_secret_key="",
            low_resource_mode=True,
            firebase_credentials_path="unused.json",
        )
        message = SimpleNamespace(id=1, message_id="test-message")
        with (
            patch.object(main, "settings", settings),
            patch.object(main.crud, "create_message", return_value=message),
            patch.object(main.crud, "upsert_message_audience"),
            patch.object(main, "_resolve_targets_for_delivery", return_value=["estudiantes"]),
            patch.object(
                main.lan,
                "send_broadcast_to_ports",
                return_value=[{"status": "success", "port": 5001}],
            ),
            patch.object(
                main.fcm,
                "send_notification_to_topics",
                return_value={"status": "error", "detail": "mock failure"},
            ),
        ):
            result = main._send_notification(
                db,
                "title",
                "body",
                ["students"],
                True,
                True,
                [5001],
                message_id="test-message",
            )

        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["lan"]["status"], "success")
        self.assertEqual(result["fcm"]["status"], "error")

    def test_per_alert_close_keeps_original_lane_only_audience(self):
        original = SimpleNamespace(
            message_id="incident-1234",
            category="EMERGENCY",
            title="Emergencia",
            body="Mensaje",
        )
        audience = SimpleNamespace(
            targets=["personal"],
            topics=[],
            lan_ports=[5002],
        )
        original_query = MagicMock()
        original_query.filter.return_value.first.return_value = original
        audience_query = MagicMock()
        audience_query.filter.return_value.first.return_value = audience
        existing_query = MagicMock()
        existing_query.filter.return_value.first.return_value = None
        finalized_query = MagicMock()
        finalized_query.filter.return_value.first.return_value = None
        db = MagicMock()
        db.query.side_effect = [
            original_query,
            audience_query,
            existing_query,
            finalized_query,
        ]

        with patch.object(
            main,
            "_send_notification",
            return_value={
                "status": "success",
                "message_id": "close-message",
                "lan": {"status": "success"},
                "fcm": {"status": "skipped"},
            },
        ) as send:
            response = main.trigger_all_clear("incident-1234", db, "admin-token")

        args = send.call_args.args
        self.assertEqual(args[3], [])
        self.assertTrue(args[4])
        self.assertFalse(args[5])
        self.assertEqual(args[6], [5002])
        self.assertEqual(response["status"], "success")
        self.assertFalse(send.call_args.kwargs["allow_existing_message"])
        self.assertEqual(
            send.call_args.kwargs["persist_message_type"], "ALL_CLEAR_PENDING"
        )

    def test_incomplete_all_clear_can_retry_with_the_same_message_id(self):
        original = SimpleNamespace(
            message_id="incident-1234",
            category="EMERGENCY",
            title="Emergencia",
            body="Mensaje",
        )
        audience = SimpleNamespace(targets=["personal"], topics=[], lan_ports=[5002])
        close_message = SimpleNamespace(
            message_id=main._all_clear_message_id(original.message_id),
            message_type=None,
        )

        def result_query(value):
            query = MagicMock()
            query.filter.return_value.first.return_value = value
            return query

        db = MagicMock()
        db.query.side_effect = [
            result_query(original),
            result_query(audience),
            result_query(None),
            result_query(close_message),
            result_query(original),
            result_query(audience),
            result_query(close_message),
            result_query(close_message),
        ]
        results = [
            {"status": "partial", "message_id": close_message.message_id},
            {"status": "success", "message_id": close_message.message_id},
        ]

        def send_mock(*_args, **kwargs):
            close_message.message_type = kwargs["persist_message_type"]
            return results.pop(0)

        with patch.object(main, "_send_notification", side_effect=send_mock) as send:
            first_response = main.trigger_all_clear("incident-1234", db, "admin-token")
            self.assertEqual(close_message.message_type, "ALL_CLEAR_PARTIAL")
            retry_response = main.trigger_all_clear("incident-1234", db, "admin-token")

        self.assertEqual(first_response["status"], "partial")
        self.assertEqual(retry_response["status"], "success")
        self.assertEqual(close_message.message_type, "ALL_CLEAR")
        first_call, retry_call = send.call_args_list
        self.assertEqual(
            first_call.kwargs["message_id"], retry_call.kwargs["message_id"]
        )
        self.assertFalse(first_call.kwargs["allow_existing_message"])
        self.assertTrue(retry_call.kwargs["allow_existing_message"])

    def test_retry_reuses_existing_incomplete_close_message(self):
        close_message = SimpleNamespace(
            id=5,
            message_id="close-id",
            message_type="ALL_CLEAR_PARTIAL",
        )
        query = MagicMock()
        query.filter.return_value.first.return_value = close_message
        db = MagicMock()
        db.query.return_value = query
        settings = SimpleNamespace(
            enable_lan=True,
            enable_fcm=True,
            default_source="server",
            hosting_sync_enabled=False,
            broadcast_address="255.255.255.255",
            lan_retries=1,
            lan_retry_delay_ms=1,
            lan_secret_key="",
            low_resource_mode=True,
            firebase_credentials_path="unused.json",
        )
        with (
            patch.object(main, "settings", settings),
            patch.object(main.crud, "create_message") as create_message,
            patch.object(main.crud, "upsert_message_audience"),
            patch.object(main, "_resolve_targets_for_delivery", return_value=["personal"]),
            patch.object(
                main.lan,
                "send_broadcast_to_ports",
                return_value=[{"status": "success", "port": 5002}],
            ),
        ):
            result = main._send_notification(
                db,
                "Cierre",
                "Mensaje",
                [],
                True,
                False,
                [5002],
                message_id="close-id",
                alert_metadata={"category": "SYSTEM", "type": "ALL_CLEAR"},
                allow_existing_message=True,
                persist_message_type="ALL_CLEAR_PENDING",
            )

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["message_id"], "close-id")
        self.assertEqual(close_message.message_type, "ALL_CLEAR_PENDING")
        create_message.assert_not_called()
        db.commit.assert_called_once()

    def test_rejected_concurrent_retry_does_not_change_pending_close(self):
        close_message = SimpleNamespace(message_type="ALL_CLEAR_PENDING")
        query = MagicMock()
        query.filter.return_value.first.return_value = close_message
        db = MagicMock()
        db.query.return_value = query

        main._finalize_all_clear_message(
            db,
            "close-id",
            {"status": "error", "retry_rejected": True},
        )

        self.assertEqual(close_message.message_type, "ALL_CLEAR_PENDING")
        db.commit.assert_not_called()

    def test_global_close_without_active_crisis_does_not_dispatch(self):
        with (
            patch.object(main, "_is_crisis_active_now", return_value=False),
            patch.object(main, "_send_notification") as send,
        ):
            with self.assertRaises(main.HTTPException) as raised:
                main.trigger_global_all_clear(MagicMock(), "admin-token")

        self.assertEqual(raised.exception.status_code, 409)
        send.assert_not_called()

    def test_partial_scheduled_dispatch_is_not_marked_sent(self):
        schedule = SimpleNamespace(
            status=models.SCHEDULE_STATUS_SENDING,
            category="SIMULACRO",
            sender_name=None,
            sender_role=None,
            title="Simulacro",
            body="Mensaje",
            topics=["students"],
            send_lan=False,
            send_fcm=True,
            lan_ports=[],
        )
        db_context = MagicMock()
        db_context.__enter__.return_value = MagicMock()
        with (
            patch.object(main, "SessionLocal", return_value=db_context),
            patch.object(main.crud, "get_scheduled_notification", return_value=schedule),
            patch.object(
                main,
                "_send_notification",
                return_value={
                    "status": "partial",
                    "message_id": "scheduled-message",
                    "lan": {"status": "skipped"},
                    "fcm": {"status": "success"},
                },
            ),
            patch.object(main.crud, "mark_schedule_partial") as mark_partial,
            patch.object(main.crud, "mark_schedule_sent") as mark_sent,
        ):
            main._process_scheduled_notification(42)

        mark_partial.assert_called_once()
        mark_sent.assert_not_called()


class ScheduleRenderTests(unittest.TestCase):
    def test_empty_schedule_result_clears_rows_without_render_error(self):
        tree = MagicMock()
        tree.selection.return_value = ()
        tree.get_children.return_value = ("stale-row",)
        tree.item.return_value = ()

        gui = object.__new__(AlertGui)
        gui._schedule_trees = [tree]
        gui._schedule_summary_vars = []
        gui._schedule_future_texts = []
        gui.schedule_filter_var = _Value("Todos los Estados")

        gui._render_schedule_items([])

        tree.delete.assert_called_once_with("stale-row")


class ScheduleStateTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        models.ScheduledNotification.__table__.create(self.engine)
        self.session_factory = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.db = self.session_factory()
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _add_due_schedule(self):
        schedule = models.ScheduledNotification(
            title="Test fixture",
            body="Never dispatched",
            topics=[],
            lan_ports=[],
            send_lan=False,
            send_fcm=True,
            status=models.SCHEDULE_STATUS_SCHEDULED,
            scheduled_for=self.now - timedelta(seconds=1),
            expires_at=self.now + timedelta(minutes=1),
        )
        self.db.add(schedule)
        self.db.commit()
        self.db.refresh(schedule)
        return schedule

    def test_cancel_then_claim_does_not_dispatch_cancelled_schedule(self):
        schedule = self._add_due_schedule()
        cancelled = crud.cancel_schedule(self.db, schedule, self.now)

        self.assertIsNotNone(cancelled)
        self.assertEqual(cancelled.status, models.SCHEDULE_STATUS_CANCELLED)
        self.assertEqual(crud.claim_due_schedules(self.db, self.now, 1), [])

    def test_claimed_schedule_cannot_be_cancelled_as_pending(self):
        schedule = self._add_due_schedule()
        claimed_ids = crud.claim_due_schedules(self.db, self.now, 1)

        self.assertEqual(claimed_ids, [schedule.id])
        self.db.refresh(schedule)
        self.assertEqual(schedule.status, models.SCHEDULE_STATUS_SENDING)
        self.assertIsNone(crud.cancel_schedule(self.db, schedule, self.now))
        self.db.refresh(schedule)
        self.assertEqual(schedule.status, models.SCHEDULE_STATUS_SENDING)

    def test_schedule_missed_while_server_is_off_does_not_dispatch_late(self):
        schedule = self._add_due_schedule()
        schedule.expires_at = self.now - timedelta(hours=16)
        self.db.add(schedule)
        self.db.commit()

        expired = crud.expire_overdue_schedules(self.db, self.now)

        self.assertEqual([item.id for item in expired], [schedule.id])
        self.assertEqual(schedule.status, models.SCHEDULE_STATUS_EXPIRED)
        self.assertEqual(crud.claim_due_schedules(self.db, self.now, 1), [])


if __name__ == "__main__":
    unittest.main()
