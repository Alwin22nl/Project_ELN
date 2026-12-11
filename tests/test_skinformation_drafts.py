import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from models.skinformation import SkinformationResult
from repositories.skinformation_repository import SkinformationRepository
from services.skinformation_service import SkinformationService
from tests.auth_test_helpers import mock_active_user_access


class SkinformationDraftServiceTests(unittest.TestCase):
    def test_saving_draft_normalizes_partial_rows_and_drops_blank_rows(self):
        repository = _DraftRecordingRepository()
        service = SkinformationService(repository)

        service.save_draft(
            "31",
            [
                {},
                {
                    "sample_id": "42",
                    "afterstorage_id": None,
                    "display_name": "B-42 AS — Product A",
                    "tack_free_time": "12.5",
                    "remark": "Check after the break."
                }
            ],
            17
        )

        self.assertEqual(repository.saved_draft[0:2], (31, 17))
        rows = repository.saved_draft[2]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sample_id"], "42")
        self.assertEqual(rows[0]["afterstorage_id"], "")
        self.assertEqual(rows[0]["display_name"], "B-42 AS — Product A")
        self.assertEqual(rows[0]["tack_free_time"], "12.5")
        self.assertEqual(rows[0]["remark"], "Check after the break.")
        self.assertEqual(rows[0]["skinformation_time"], "")

    def test_saving_draft_rejects_malformed_rows(self):
        repository = _DraftRecordingRepository()
        service = SkinformationService(repository)

        with self.assertRaisesRegex(ValueError, "ongeldig formaat"):
            service.save_draft(
                31,
                [{"sample_id": "42", "unexpected": "value"}],
                17
            )

        with self.assertRaisesRegex(ValueError, "batch is ongeldig"):
            service.save_draft(
                31,
                [{"sample_id": "not-an-id"}],
                17
            )

        self.assertIsNone(repository.saved_draft)

    def test_final_submit_deletes_draft_only_after_results_are_added(self):
        repository = _DraftRecordingRepository()
        repository.available_samples = [
            {"sample_id": 42, "afterstorage_id": None}
        ]
        service = SkinformationService(repository)
        form = _Form({
            "sample_id[]": ["42"],
            "afterstorage_id[]": [""],
            "remark[]": ["note"],
            "skinformation_time[]": ["20"],
            "temp_skinformation_time[]": ["23"],
            "rh_skinformation_time[]": ["50"],
            "tack_free_time[]": ["15"],
            "temp_tack_free_time[]": ["23"],
            "rh_tack_free_time[]": ["50"]
        })

        with patch(
            "services.skinformation_service.get_limit_processing_service",
            return_value=Mock()
        ):
            service.submit_result(form, operator_id=17, draft_id="31")

        self.assertEqual(repository.operations, ["add_results"])
        self.assertEqual(repository.add_results_draft, (31, 17))

    def test_ineligible_draft_batch_is_rejected_and_draft_is_preserved(self):
        repository = _DraftRecordingRepository()
        service = SkinformationService(repository)
        form = _Form({
            "sample_id[]": ["42"],
            "afterstorage_id[]": [""],
            "remark[]": [""],
            "skinformation_time[]": ["20"],
            "temp_skinformation_time[]": ["23"],
            "rh_skinformation_time[]": ["50"],
            "tack_free_time[]": ["15"],
            "temp_tack_free_time[]": ["23"],
            "rh_tack_free_time[]": ["50"]
        })

        with self.assertRaisesRegex(ValueError, "niet meer beschikbaar"):
            service.submit_result(form, operator_id=17, draft_id="31")

        self.assertEqual(repository.operations, [])
        self.assertIsNone(repository.add_results_draft)


class SkinformationDraftRepositoryTests(unittest.TestCase):
    def test_final_result_and_draft_deletion_share_one_transaction(self):
        connection = _RecordingConnection()
        result = SkinformationResult(
            sample_id="42",
            afterstorage_id=None,
            operator_id=17,
            remark="note",
            skinformation_time="20",
            temp_skinformation_time="23",
            rh_skinformation_time="50",
            tack_free_time="15",
            temp_tack_free_time="23",
            rh_tack_free_time="50"
        )

        with patch(
            "repositories.skinformation_repository.get_connection",
            return_value=connection
        ):
            SkinformationRepository().add_results(
                [result],
                draft_id=31,
                operator_id=17
            )

        queries = [
            query.lower()
            for query, _ in connection.cursor_value.executed
        ]
        self.assertIn("insert into skinformation", queries[0])
        self.assertIn("delete from skinformation_draft", queries[1])
        self.assertTrue(connection.committed)

    def test_stopping_timer_uses_server_elapsed_time_and_owner_lock(self):
        started_at = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        server_now = datetime(2026, 12, 11, 12, 2, tzinfo=timezone.utc)
        connection = _TimerConnection(
            (30, started_at),
            (150, None, server_now)
        )

        with patch(
            "repositories.skinformation_repository.get_connection",
            return_value=connection
        ):
            state = SkinformationRepository().update_draft_timer(
                31,
                17,
                "stop"
            )

        self.assertEqual(state["timer_elapsed_seconds"], 150)
        self.assertIsNone(state["timer_started_at"])
        self.assertEqual(state["server_now"], server_now)
        first_query, first_params = connection.cursor_value.executed[0]
        self.assertIn("FOR UPDATE", first_query)
        self.assertIn("AND operator_id = %s", first_query)
        self.assertEqual(first_params, (31, 17))
        update_query = connection.cursor_value.executed[1][0]
        self.assertIn("clock_timestamp() - timer_started_at", update_query)
        self.assertTrue(connection.committed)

    def test_draft_migration_enforces_one_draft_per_owner_and_timer_integrity(self):
        migration_path = (
            Path(__file__).resolve().parents[1]
            / "Database"
            / "migrations"
            / "014_skinformation_drafts.sql"
        )
        migration_sql = " ".join(
            migration_path.read_text(encoding="utf-8").lower().split()
        )

        self.assertIn(
            "operator_id integer not null unique",
            migration_sql
        )
        self.assertIn(
            "draft_data jsonb not null default '[]'::jsonb",
            migration_sql
        )
        self.assertIn(
            "check (jsonb_typeof(draft_data) = 'array')",
            migration_sql
        )
        self.assertIn(
            "timer_elapsed_seconds integer not null default 0",
            migration_sql
        )
        self.assertIn("timer_started_at timestamp with time zone", migration_sql)


class SkinformationDraftRouteTests(unittest.TestCase):
    def test_skinformation_page_restores_draft_rows_and_running_timer(self):
        import app as app_module

        server_now = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
        started_at = datetime(2026, 12, 11, 11, 59, tzinfo=timezone.utc)
        draft = {
            "skinformation_draft_id": 31,
            "draft_data": [{
                "sample_id": "42",
                "afterstorage_id": "",
                "display_name": "B-42 — Product A",
                "tack_free_time": "15",
                "temp_tack_free_time": "23",
                "rh_tack_free_time": "50",
                "skinformation_time": "20",
                "temp_skinformation_time": "23",
                "rh_skinformation_time": "50",
                "remark": "Keep checking"
            }],
            "timer_elapsed_seconds": 30,
            "timer_started_at": started_at,
            "server_now": server_now
        }

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.skinformation.service.get_available_samples",
            return_value=[]
        ), patch(
            "routes.skinformation.service.get_or_create_draft",
            return_value=draft
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "lab"

            response = client.get("/test/skinformation")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="draft_id"', response.data)
        self.assertIn(b'value="31"', response.data)
        self.assertIn(b'"tack_free_time": "15"', response.data)
        self.assertIn(b'"remark": "Keep checking"', response.data)
        self.assertIn(b'data-elapsed-seconds="30"', response.data)
        self.assertIn(b'data-started-at="2026-12-11T11:59:00+00:00"', response.data)

    def test_autosave_route_is_scoped_to_the_authenticated_technician(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.skinformation.service.save_draft",
            return_value=31
        ) as save_draft:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "lab"

            response = client.post(
                "/test/skinformation/draft",
                json={
                    "draft_id": 31,
                    "rows": [{"sample_id": "42"}]
                }
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["draft_id"], 31)
        save_draft.assert_called_once_with(31, [{"sample_id": "42"}], 17)

    def test_timer_route_returns_persisted_server_timer_state(self):
        import app as app_module

        state = {
            "timer_elapsed_seconds": 84,
            "timer_started_at": datetime(
                2026, 12, 11, 12, 1, tzinfo=timezone.utc
            ),
            "server_now": datetime(
                2026, 12, 11, 12, 1, 15, tzinfo=timezone.utc
            )
        }
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.skinformation.service.update_draft_timer",
            return_value=state
        ) as update_timer:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "lab"

            response = client.post(
                "/test/skinformation/draft/timer",
                json={"draft_id": 31, "action": "start"}
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["timer_elapsed_seconds"], 84)
        self.assertEqual(
            response.json["timer_started_at"],
            "2026-12-11T12:01:00+00:00"
        )
        update_timer.assert_called_once_with(31, "start", 17)

    def test_dashboard_shows_resume_link_only_when_authorized_draft_exists(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={}
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft",
            return_value=True
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/test/skinformation"', response.data)
        self.assertIn(b"Verdergaan met opgeslagen huidvorming", response.data)

    def test_dashboard_does_not_query_or_show_draft_without_test_permission(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={}
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft"
        ) as has_draft:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "dashboard-only"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"Verdergaan met opgeslagen huidvorming", response.data)
        has_draft.assert_not_called()


class _RecordingCursor:
    def __init__(self):
        self.executed = []

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchone(self):
        return (31,)

    def close(self):
        pass


class _RecordingConnection:
    def __init__(self):
        self.cursor_value = _RecordingCursor()
        self.committed = False

    def cursor(self):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class _TimerConnection:
    def __init__(self, locked_state, updated_state):
        self.cursor_value = _TimerCursor(locked_state, updated_state)
        self.committed = False

    def cursor(self):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        pass

    def close(self):
        pass


class _TimerCursor(_RecordingCursor):
    def __init__(self, locked_state, updated_state):
        super().__init__()
        self.locked_state = locked_state
        self.updated_state = updated_state

    def execute(self, query, params=None):
        super().execute(query, params)
        if "FOR UPDATE" in query:
            self.result = self.locked_state
        elif "SELECT" in query and "clock_timestamp()" in query:
            self.result = self.updated_state

    def fetchone(self):
        return self.result


class _DraftRecordingRepository:
    def __init__(self):
        self.saved_draft = None
        self.operations = []
        self.available_samples = []
        self.result_exists = False
        self.add_results_draft = None

    def save_draft(self, draft_id, operator_id, rows):
        self.saved_draft = (draft_id, operator_id, rows)
        return draft_id

    def get_available_samples(self):
        return self.available_samples

    def skinformation_exists(self, sample_id, afterstorage_id):
        return self.result_exists

    def add_results(self, results, draft_id=None, operator_id=None):
        self.operations.append("add_results")
        if draft_id is not None:
            self.add_results_draft = (draft_id, operator_id)


class _Form:
    def __init__(self, values):
        self.values = values

    def getlist(self, name):
        return self.values.get(name, [])

    def get(self, name, default=None):
        return self.values.get(name, default)


if __name__ == "__main__":
    unittest.main()
