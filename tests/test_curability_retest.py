import sqlite3
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, call, patch

from werkzeug.datastructures import MultiDict

from config.permissions import PERMISSION_KEYS
from models.curability import CurabilityTest
from repositories.dashboard_repository import DashboardRepository
from repositories.curability_repository import CurabilityRepository
from services.curability_service import CurabilityService
from tests.auth_test_helpers import mock_active_user_access


class CurabilityRetestServiceTests(unittest.TestCase):
    def test_result_saves_server_calculations_not_submitted_conditions(self):
        connection = _FakeConnection(completed_stages=["24h", "7d"])
        form = MultiDict({
            "sample_id[]": "55", "afterstorage_id[]": "", "remark[]": "",
            "day_1[]": "1.5", "temp_day1[]": "999",
            "rh_day1[]": "999", "day_7[]": "2.5",
            "temp_day7[]": "999", "rh_day7[]": "999",
            "conditions_token[]": "preview",
        })
        conditions = {
            "24h": {"count": 2, "temperature": "23.0 ± 2.0", "humidity": "50.0 ± 5.0"},
            "7d": {"count": 2, "temperature": "22.0 ± 0.5", "humidity": "55.0 ± 3.0"},
            "token": "preview",
        }

        with patch(
            "repositories.curability_repository.get_connection", return_value=connection
        ), patch.object(
            CurabilityRepository, "_conditions_for_preparation", return_value=conditions
        ), patch("services.curability_service.get_limit_processing_service") as limits:
            CurabilityService(CurabilityRepository()).submit_test_result(form, 7)

        inserted = next(
            params for query, params in connection.cursor_value.executed
            if "INSERT INTO curability" in query
        )
        self.assertTrue(connection.committed)
        self.assertEqual(inserted[5:7], ("23.0 ± 2.0", "50.0 ± 5.0"))
        self.assertEqual(inserted[8:10], ("22.0 ± 0.5", "55.0 ± 3.0"))
        limits.return_value.process_test.assert_called_once_with(
            sample_id=55, test_key="curability",
            results={"day_1": 1.5, "day_7": 2.5}, test_stage="initial",
        )

    def test_result_rejects_missing_preview_without_saving(self):
        repository = Mock()
        form = MultiDict({
            "sample_id[]": "55", "afterstorage_id[]": "", "remark[]": "",
            "day_1[]": "1", "day_7[]": "2",
        })
        with self.assertRaises(ValueError):
            CurabilityService(repository).submit_test_result(form, 7)
        repository.add_results.assert_not_called()

    def test_repeat_requires_stage_reason_and_manual_start_time(self):
        repository = _RecordingRepeatRepository()
        service = CurabilityService(repository)

        with self.assertRaisesRegex(ValueError, "minimaal één stap"):
            service.repeat_curability_stages(
                12,
                _Form({"reason": "Failed", "prepared_at": "2026-05-01T10:00"}),
                7
            )

        with self.assertRaisesRegex(ValueError, "reden"):
            service.repeat_curability_stages(
                12,
                _Form(
                    {"reason": " ", "prepared_at": "2026-05-01T10:00"},
                    {"stage[]": ["24h"]}
                ),
                7
            )

        with self.assertRaisesRegex(ValueError, "startdatum"):
            service.repeat_curability_stages(
                12,
                _Form({"reason": "Failed"}, {"stage[]": ["24h"]}),
                7
            )

        self.assertIsNone(repository.call)

    def test_repeat_sends_only_selected_stage_and_manual_start_time(self):
        repository = _RecordingRepeatRepository()
        service = CurabilityService(repository)
        start_time = datetime(2026, 5, 1, 10, 30)

        service.repeat_curability_stages(
            12,
            _Form(
                {
                    "reason": "The 24-hour sample failed inspection.",
                    "prepared_at": "2026-05-01T10:30"
                },
                {"stage[]": ["24h"]}
            ),
            7
        )

        self.assertEqual(
            repository.call,
            (
                12,
                ["24h"],
                "The 24-hour sample failed inspection.",
                start_time,
                7
            )
        )

    def test_early_discard_uses_the_same_required_replacement_details(self):
        repository = _RecordingRepeatRepository()
        service = CurabilityService(repository)
        start_time = datetime(2026, 5, 1, 10, 30)

        service.discard_and_repeat_curability_stages(
            12,
            _Form(
                {
                    "reason": "Discarded before the 7-day check.",
                    "prepared_at": "2026-05-01T10:30"
                },
                {"stage[]": ["7d"]}
            ),
            7
        )

        self.assertEqual(
            repository.discard_call,
            (
                12,
                ["7d"],
                "Discarded before the 7-day check.",
                start_time,
                7
            )
        )


class CurabilityRetestRepositoryTests(unittest.TestCase):
    def test_repeating_one_stage_keeps_the_other_stage_untouched(self):
        connection = _FakeConnection()
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            CurabilityRepository().repeat_curability_stages(
                12,
                ["24h"],
                "Failed inspection",
                datetime(2026, 5, 1, 10, 30),
                7
            )

        updates = [
            params
            for query, params in connection.cursor_value.executed
            if "UPDATE curability_stage_attempt" in query
        ]
        inserts = [
            params
            for query, params in connection.cursor_value.executed
            if "INSERT INTO curability_stage_attempt" in query
        ]
        self.assertEqual(updates, [(7, "Failed inspection", 401)])
        self.assertEqual(
            inserts,
            [(12, "24h", 2, datetime(2026, 5, 1, 10, 30), 7)]
        )
        self.assertTrue(connection.committed)

    def test_repeat_is_rejected_after_final_result_is_saved(self):
        connection = _FakeConnection(result_exists=True)
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaisesRegex(ValueError, "opgeslagen resultaat"):
                CurabilityRepository().repeat_curability_stages(
                    12,
                    ["24h"],
                    "Failed inspection",
                    datetime(2026, 5, 1, 10, 30),
                    7
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(any(
            "UPDATE curability_stage_attempt" in query
            for query, _ in connection.cursor_value.executed
        ))

    def test_early_discard_records_reason_and_replaces_only_selected_stage(self):
        connection = _FakeConnection(
            active_attempts={
                "24h": (401, 1, None, None),
                "7d": (402, 3, None, None)
            }
        )
        prepared_at = datetime(2026, 5, 1, 10, 30)
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            CurabilityRepository().discard_and_repeat_curability_stages(
                12,
                ["24h"],
                "Discarded before the check.",
                prepared_at,
                7
            )

        updates = [
            params
            for query, params in connection.cursor_value.executed
            if "UPDATE curability_stage_attempt" in query
        ]
        inserts = [
            params
            for query, params in connection.cursor_value.executed
            if "INSERT INTO curability_stage_attempt" in query
        ]
        self.assertEqual(
            updates,
            [(7, "Discarded before the check.", 401)]
        )
        self.assertEqual(
            inserts,
            [(12, "24h", 2, prepared_at, 7)]
        )
        self.assertTrue(connection.committed)

    def test_early_discard_is_rejected_if_any_selected_stage_was_removed(self):
        connection = _FakeConnection(
            active_attempts={
                "24h": (401, 1, None, None),
                "7d": (402, 1, datetime(2026, 5, 1, 10, 0), None)
            }
        )
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaisesRegex(ValueError, "nog niet is uitgehaald"):
                CurabilityRepository().discard_and_repeat_curability_stages(
                    12,
                    ["24h", "7d"],
                    "Discarded early.",
                    datetime(2026, 5, 1, 10, 30),
                    7
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)

    def test_early_discard_is_rejected_after_final_result_is_saved(self):
        connection = _FakeConnection(result_exists=True)
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaisesRegex(ValueError, "opgeslagen resultaat"):
                CurabilityRepository().discard_and_repeat_curability_stages(
                    12,
                    ["24h"],
                    "Discarded before the check.",
                    datetime(2026, 5, 1, 10, 30),
                    7
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(any(
            "UPDATE curability_stage_attempt" in query
            for query, _ in connection.cursor_value.executed
        ))

    def test_result_submission_requires_both_active_stages_complete(self):
        connection = _FakeConnection(completed_stages=["7d"])
        result = CurabilityTest(
            sample_id="55",
            afterstorage_id=None,
            operator_id=7,
            remark="",
            day_1=1.0,
            day_7=2.0,
            conditions_token="preview"
        )
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaisesRegex(ValueError, "Beide actieve"):
                CurabilityRepository().add_results([result])

        self.assertTrue(connection.rolled_back)
        self.assertTrue(any(
            "discarded_at IS NULL" in query
            for query, _ in connection.cursor_value.executed
        ))
        self.assertFalse(any(
            "INSERT INTO curability" in query
            for query, _ in connection.cursor_value.executed
        ))


class CurabilityRemovalRepositoryTests(unittest.TestCase):
    def test_removal_is_rejected_before_stage_due_time(self):
        connection = _FakeConnection(removal_due=False)
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaisesRegex(ValueError, "kan nog niet"):
                CurabilityRepository().curability_remove_stage(
                    12,
                    "24h",
                    7
                )

        self.assertTrue(connection.rolled_back)
        self.assertFalse(any(
            "UPDATE curability_stage_attempt" in query
            for query, _ in connection.cursor_value.executed
        ))

    def test_due_removal_updates_active_stage(self):
        connection = _FakeConnection(removal_due=True)
        with patch(
            "repositories.curability_repository.get_connection",
            return_value=connection
        ):
            CurabilityRepository().curability_remove_stage(12, "7d", 7)

        updates = [
            params
            for query, params in connection.cursor_value.executed
            if "UPDATE curability_stage_attempt" in query
        ]
        self.assertEqual(updates, [(7, 401)])
        self.assertTrue(connection.committed)


class CurabilityDiscardMigrationTests(unittest.TestCase):
    def test_discard_is_separate_from_removal_and_excluded_from_active_index(self):
        migration_path = (
            Path(__file__).resolve().parents[1]
            / "Database"
            / "migrations"
            / "012_curability_early_discard.sql"
        )
        migration_sql = " ".join(
            migration_path.read_text(encoding="utf-8").lower().split()
        )

        self.assertIn(
            "add column discarded_at timestamp without time zone",
            migration_sql
        )
        self.assertIn(
            "add column discarded_by integer references users(user_id)",
            migration_sql
        )
        self.assertIn("add column discard_reason text", migration_sql)
        self.assertIn(
            "removed_at is null and failed_at is null",
            migration_sql
        )
        self.assertIn(
            "where failed_at is null and discarded_at is null",
            migration_sql
        )


class CurabilityRetestDashboardTests(unittest.TestCase):
    def test_curability_tasks_respect_each_products_requirement(self):
        cursor = _RecordingReadCursor()
        DashboardRepository().get_curability_tasks(cursor)
        query = cursor.query.replace(
            "NULL::INTEGER", "NULL"
        ).replace(
            "CURRENT_DATE - INTERVAL '7 days'", "DATE('now', '-7 days')"
        )

        with closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(
                """
                CREATE TABLE products (product_id INTEGER, product_name TEXT);
                CREATE TABLE samples (
                    sample_id INTEGER, batch_nr TEXT, prod_date TEXT,
                    product_id INTEGER, batch_sequence INTEGER DEFAULT 1,
                    use_updated_test_eligibility BOOLEAN DEFAULT TRUE
                );
                CREATE TABLE product_test_requirements (
                    product_id INTEGER, test_type_id INTEGER,
                    frequency INTEGER DEFAULT 1
                );
                CREATE TABLE after_storage (
                    afterstorage_id INTEGER, sample_id INTEGER,
                    removed_from_oven TEXT
                );
                CREATE TABLE curability_preparation (
                    curability_preparation_id INTEGER, sample_id INTEGER,
                    afterstorage_id INTEGER
                );
                CREATE TABLE curability_stage_attempt (
                    curability_preparation_id INTEGER, stage TEXT,
                    removed_at TEXT, failed_at TEXT, discarded_at TEXT
                );
                CREATE TABLE curability (
                    sample_id INTEGER, afterstorage_id INTEGER,
                    day_1 REAL, day_7 REAL
                );
                INSERT INTO products VALUES (1, 'Required'), (2, 'Not required');
                INSERT INTO product_test_requirements (product_id, test_type_id)
                    VALUES (1, 2), (2, 1);
                INSERT INTO samples (sample_id, batch_nr, prod_date, product_id) VALUES
                    (1, 'A', '2020-01-01', 1),
                    (2, 'B', '2020-01-01', 1),
                    (3, 'C', '2020-01-01', 2),
                    (4, 'D', '2020-01-01', 2);
                INSERT INTO after_storage VALUES
                    (11, 1, '2020-02-01'), (12, 2, '2020-02-01'),
                    (13, 3, '2020-02-01'), (14, 4, '2020-02-01');
                INSERT INTO curability_preparation VALUES
                    (21, 2, 12), (22, 4, 14);
                INSERT INTO curability_stage_attempt VALUES
                    (21, '24h', '2020-02-02', NULL, NULL),
                    (21, '7d', '2020-02-08', NULL, NULL),
                    (22, '24h', '2020-02-02', NULL, NULL),
                    (22, '7d', '2020-02-08', NULL, NULL);
                """
            )
            tasks = connection.execute(query).fetchall()

        self.assertEqual(
            {(row[0], row[4], row[5]) for row in tasks},
            {(1, None, "Inzetten"), (2, None, "Inzetten"),
             (1, 11, "Inzetten"), (2, 12, "Opmeten")}
        )

    def test_dashboard_uses_active_stage_attempts_for_status(self):
        repository = DashboardRepository()
        for method_name in ("get_curability_schedule", "get_curability_tasks"):
            with self.subTest(method=method_name):
                cursor = _RecordingReadCursor()
                getattr(repository, method_name)(cursor)

                self.assertIn("curability_stage_attempt", cursor.query)
                self.assertIn("failed_at IS NULL", cursor.query)
                self.assertIn("discarded_at IS NULL", cursor.query)
                self.assertNotIn(
                    "curability_preparation.removed_24h_at",
                    cursor.query
                )
                self.assertNotIn(
                    "curability_prep.removed_7d_at",
                    cursor.query
                )
                if method_name == "get_curability_schedule":
                    self.assertIn("curability_preparation_id", cursor.query)
                    self.assertIn("AS stage", cursor.query)
                    self.assertIn("AS can_remove", cursor.query)
                    self.assertIn("LOCALTIMESTAMP", cursor.query)

    def test_prep_page_restores_original_two_panel_layout(self):
        import app as app_module

        now = datetime.now()
        results = _prep_results(now)

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], results)
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/test/curability/curability_prep")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<th>Ingezet</th>", response.data)
        self.assertIn(b"<th>Status</th>", response.data)
        self.assertIn(b"B-99", response.data)
        self.assertNotIn(b'role="tab"', response.data)
        self.assertNotIn(b'class="curability-retest-form"', response.data)
        self.assertNotIn(b"uit de oven", response.data.lower())

    def test_repeat_page_lists_all_batches_with_active_stages(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], _prep_results(datetime.now()))
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/test/curability/curability_repeat")
            overview_response = client.get("/test/curability")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"B-55", response.data)
        self.assertIn(b"B-99", response.data)
        self.assertIn(b'name="preparation_id"', response.data)
        self.assertIn(b'value="12"', response.data)
        self.assertIn(b'value="13"', response.data)
        self.assertNotIn(b'class="curability-retest-form"', response.data)
        self.assertNotIn(b'class="curability-discard-repeat-form', response.data)
        self.assertIn(b"Selecteer een batchnummer", response.data)
        self.assertEqual(overview_response.status_code, 200)
        self.assertIn(
            b'href="/test/curability/curability_repeat"',
            overview_response.data
        )

    def test_selected_batch_shows_only_its_history_and_repeat_form(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], _prep_results(datetime.now()))
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get(
                "/test/curability/curability_repeat?preparation_id=12"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"B-55", response.data)
        self.assertIn(b"Failed inspection", response.data)
        self.assertIn(b"Discarded before the 7-day check.", response.data)
        self.assertIn(
            b'class="curability-retest-form curability-stage-replacement-form"',
            response.data
        )
        self.assertIn(b'class="curability-discard-repeat-form', response.data)
        normal_form = response.data.split(
            b'class="curability-retest-form curability-stage-replacement-form"',
            1
        )[1].split(b"</form>", 1)[0]
        discard_form = response.data.split(
            b'class="curability-discard-repeat-form curability-stage-replacement-form"',
            1
        )[1].split(b"</form>", 1)[0]
        self.assertIn(b'value="7d"', normal_form)
        self.assertNotIn(b'value="24h"', normal_form)
        self.assertIn(b'value="24h"', discard_form)
        self.assertNotIn(b'value="7d"', discard_form)
        self.assertRegex(
            response.get_data(as_text=True),
            r'<option\s+value="12"\s+selected'
        )

    def test_selected_active_batch_can_be_discarded_before_removal(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], _prep_results(datetime.now()))
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get(
                "/test/curability/curability_repeat?preparation_id=13"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'class="curability-discard-repeat-form', response.data)
        self.assertNotIn(b'class="curability-retest-form"', response.data)
        discard_form = response.data.split(
            b'class="curability-discard-repeat-form curability-stage-replacement-form"',
            1
        )[1].split(b"</form>", 1)[0]
        self.assertIn(b'value="24h"', discard_form)
        self.assertIn(b'value="7d"', discard_form)
        self.assertIn(b"Weggooien en herhalen", discard_form)

    def test_invalid_or_unavailable_batch_selection_shows_no_form(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], _prep_results(datetime.now()))
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get(
                "/test/curability/curability_repeat?preparation_id=999"
            )
            malformed_response = client.get(
                "/test/curability/curability_repeat?preparation_id=invalid"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Deze batch kan niet (meer) worden herhaald.", response.data)
        self.assertNotIn(b'class="curability-retest-form"', response.data)
        self.assertIn(b"Selecteer een geldige batch.", malformed_response.data)
        self.assertNotIn(
            b'class="curability-retest-form"',
            malformed_response.data
        )

    def test_repeat_page_shows_empty_state_when_no_batches_are_eligible(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.get_prep_overview",
            return_value=([], [])
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/test/curability/curability_repeat")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'name="preparation_id"', response.data)
        self.assertIn(b"Geen batches die op dit moment herhaald kunnen worden.", response.data)
        self.assertNotIn(b'class="curability-retest-form"', response.data)

    def test_repeat_submission_returns_to_the_repeat_page(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.repeat_curability_stages"
        ) as submit_repeat:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/test/curability/repeat/12",
                data={
                    "stage[]": ["24h"],
                    "prepared_at": "2026-05-01T10:30",
                    "reason": "Failed inspection"
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.location.endswith("/test/curability/curability_repeat")
        )
        submit_repeat.assert_called_once()

    def test_early_discard_submission_returns_to_selected_batch(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.discard_and_repeat_curability_stages"
        ) as submit_discard:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/test/curability/discard-repeat/12",
                data={
                    "stage[]": ["7d"],
                    "prepared_at": "2026-05-01T10:30",
                    "reason": "Discarded early."
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.location.endswith(
                "/test/curability/curability_repeat?preparation_id=12"
            )
        )
        submit_discard.assert_called_once()

    def test_dashboard_stage_removal_returns_to_dashboard_safely(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.curability.service.curability_remove_stage"
        ) as remove_stage:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/test/curability/remove_7d/42",
                data={"return_to": "dashboard"}
            )
            external_target_response = client.post(
                "/test/curability/remove_24h/43",
                data={"return_to": "https://example.invalid"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.location.endswith("/"))
        self.assertEqual(external_target_response.status_code, 302)
        self.assertTrue(
            external_target_response.location.endswith(
                "/test/curability/curability_prep"
            )
        )
        self.assertEqual(
            remove_stage.call_args_list,
            [
                    call(42, "7d", 17),
                    call(43, "24h", 17)
            ]
        )

    def test_dashboard_stage_removal_requires_curability_permission(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ), patch(
            "routes.curability.service.curability_remove_stage"
        ) as remove_stage:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                    session["user_id"] = 17
                    session["role"] = "dashboard-only"

            response = client.post(
                    "/test/curability/remove_24h/43",
                    data={"return_to": "dashboard"}
            )

        self.assertEqual(response.status_code, 403)
        remove_stage.assert_not_called()

    def test_early_discard_requires_curability_permission(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ), patch(
            "routes.curability.service.discard_and_repeat_curability_stages"
        ) as discard_repeat:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "dashboard-only"

            response = client.post(
                "/test/curability/discard-repeat/12",
                data={
                    "stage[]": ["24h"],
                    "prepared_at": "2026-05-01T10:30",
                    "reason": "Discarded early."
                }
            )

        self.assertEqual(response.status_code, 403)
        discard_repeat.assert_not_called()


def _prep_results(now):
    return [{
        "curability_preparation_id": 12,
        "sample_id": 55,
        "afterstorage_id": None,
        "display_name": "B-55",
        "product_name": "Product A",
        "prepared_date": now,
        "day1_attempt_number": 3,
        "day1_prepared_at": now,
        "day1_removed_at": None,
        "day7_attempt_number": 1,
        "day7_prepared_at": now,
        "day7_removed_at": now,
        "attempt_history": {
            "24h": [{
                "attempt_number": 1,
                "prepared_at": now,
                "prepared_by_name": "Operator A",
                "removed_at": now,
                "removed_by_name": "Operator A",
                "discarded_at": None,
                "discarded_by_name": None,
                "discard_reason": None,
                "failed_at": now,
                "failed_by_name": "Operator B",
                "repeat_reason": "Failed inspection"
            }, {
                "attempt_number": 2,
                "prepared_at": now,
                "prepared_by_name": "Operator B",
                "removed_at": None,
                "removed_by_name": None,
                "discarded_at": now,
                "discarded_by_name": "Operator B",
                "discard_reason": "Discarded before the 7-day check.",
                "failed_at": None,
                "failed_by_name": None,
                "repeat_reason": None
            }, {
                "attempt_number": 3,
                "prepared_at": now,
                "prepared_by_name": "Operator B",
                "removed_at": None,
                "removed_by_name": None,
                "discarded_at": None,
                "discarded_by_name": None,
                "discard_reason": None,
                "failed_at": None,
                "failed_by_name": None,
                "repeat_reason": None
            }],
            "7d": [{
                "attempt_number": 1,
                "prepared_at": now,
                "prepared_by_name": "Operator A",
                "removed_at": now,
                "removed_by_name": "Operator A",
                "discarded_at": None,
                "discarded_by_name": None,
                "discard_reason": None,
                "failed_at": None,
                "failed_by_name": None,
                "repeat_reason": None
            }]
        }
    }, {
        "curability_preparation_id": 13,
        "sample_id": 99,
        "afterstorage_id": None,
        "display_name": "B-99",
        "product_name": "Product B",
        "prepared_date": now,
        "day1_attempt_number": 1,
        "day1_prepared_at": now,
        "day1_removed_at": None,
        "day7_attempt_number": 1,
        "day7_prepared_at": now,
        "day7_removed_at": None,
        "attempt_history": {
            "24h": [{
                "attempt_number": 1,
                "prepared_at": now,
                "prepared_by_name": "Operator A",
                "removed_at": None,
                "removed_by_name": None,
                "discarded_at": None,
                "discarded_by_name": None,
                "discard_reason": None,
                "failed_at": None,
                "failed_by_name": None,
                "repeat_reason": None
            }],
            "7d": [{
                "attempt_number": 1,
                "prepared_at": now,
                "prepared_by_name": "Operator A",
                "removed_at": None,
                "removed_by_name": None,
                "discarded_at": None,
                "discarded_by_name": None,
                "discard_reason": None,
                "failed_at": None,
                "failed_by_name": None,
                "repeat_reason": None
            }]
        }
    }]


class _Form(dict):
    def __init__(self, values=None, lists=None):
        super().__init__(values or {})
        self.lists = lists or {}

    def getlist(self, name):
        return self.lists.get(name, [])


class _RecordingRepeatRepository:
    def __init__(self):
        self.call = None
        self.discard_call = None

    def repeat_curability_stages(
        self,
        preparation_id,
        stages,
        reason,
        prepared_at,
        operator_id
    ):
        self.call = (
            preparation_id,
            stages,
            reason,
            prepared_at,
            operator_id
        )

    def discard_and_repeat_curability_stages(
        self,
        preparation_id,
        stages,
        reason,
        prepared_at,
        operator_id
    ):
        self.discard_call = (
            preparation_id,
            stages,
            reason,
            prepared_at,
            operator_id
        )


class _FakeConnection:
    def __init__(
        self,
        result_exists=False,
        completed_stages=None,
        removal_due=True,
        active_attempts=None
    ):
        self.cursor_value = _FakeCursor(
            result_exists,
            completed_stages or [],
            removal_due,
            active_attempts or {}
        )
        self.committed = False
        self.rolled_back = False

    def cursor(self):
        return self.cursor_value

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class _FakeCursor:
    def __init__(
        self,
        result_exists,
        completed_stages,
        removal_due,
        active_attempts
    ):
        self.result_exists = result_exists
        self.completed_stages = completed_stages
        self.removal_due = removal_due
        self.active_attempts = active_attempts
        self.executed = []
        self.fetchone_result = None
        self.fetchall_result = []

    def execute(self, query, params=None):
        self.executed.append((query, params))
        normalized_query = " ".join(query.split()).lower()
        self.fetchone_result = None
        self.fetchall_result = []

        if "select sample_id, afterstorage_id" in normalized_query:
            self.fetchone_result = (55, None)
        elif "select 1 from curability" in normalized_query:
            if self.result_exists:
                self.fetchone_result = (1,)
        elif (
            "select curability_stage_attempt_id, removed_at, case"
            in normalized_query
        ):
            self.fetchone_result = (401, None, self.removal_due)
        elif (
            "select curability_stage_attempt_id, attempt_number, removed_at, discarded_at"
            in normalized_query
        ):
            stage = params[1]
            self.fetchone_result = self.active_attempts.get(
                stage,
                (401, 1, None, None)
            )
        elif (
            "select curability_stage_attempt_id, attempt_number, removed_at"
            in normalized_query
        ):
            self.fetchone_result = (401, 1, datetime(2026, 4, 30, 10, 0))
        elif "select curability_preparation_id" in normalized_query:
            self.fetchone_result = (12,)
        elif "select stage from curability_stage_attempt" in normalized_query:
            self.fetchall_result = [(stage,) for stage in self.completed_stages]

    def fetchone(self):
        return self.fetchone_result

    def fetchall(self):
        return self.fetchall_result

    def close(self):
        pass


class _RecordingReadCursor:
    def execute(self, query):
        self.query = query

    def fetchall(self):
        return []


if __name__ == "__main__":
    unittest.main()
