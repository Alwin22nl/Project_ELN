import os
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from repositories.dashboard_repository import DashboardRepository
from services.dashboard_service import DashboardService
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


class DashboardAfterstorageBatchTests(unittest.TestCase):
    def test_service_sends_shared_placement_values_for_selected_batches(self):
        repository = Mock()
        service = DashboardService(repository)

        count = service.place_afterstorage(
            sample_ids=["11", "22"],
            oven_location="Oven A",
            remark="Morning batch"
        )

        self.assertEqual(count, 2)
        repository.place_afterstorage_batches.assert_called_once_with(
            [11, 22],
            "Oven A",
            "Morning batch"
        )

    def test_service_sends_removal_ids_and_optional_remark(self):
        repository = Mock()
        service = DashboardService(repository)

        count = service.remove_afterstorage(
            afterstorage_ids=["31", "42"],
            remark="  "
        )

        self.assertEqual(count, 2)
        repository.remove_afterstorage_batches.assert_called_once_with(
            [31, 42],
            None
        )

    def test_service_rejects_empty_invalid_and_duplicate_selections(self):
        repository = Mock()
        service = DashboardService(repository)

        for selected_ids in ([], ["invalid"], ["7", "7"]):
            with self.subTest(selected_ids=selected_ids):
                with self.assertRaises(ValueError):
                    service.remove_afterstorage(selected_ids)

        repository.remove_afterstorage_batches.assert_not_called()

    def test_repository_places_selected_batches_in_one_transaction(self):
        connection = _RecordingConnection([(11,), (22,)])

        with patch(
            "repositories.dashboard_repository.get_connection",
            return_value=connection
        ):
            DashboardRepository().place_afterstorage_batches(
                [11, 22],
                "Oven A",
                "Morning batch"
            )

        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)
        self.assertEqual(len(connection.cursor_instance.executed), 2)
        insert_sql, insert_params = connection.cursor_instance.executed[1]
        self.assertIn("INSERT INTO after_storage", insert_sql)
        self.assertEqual(
            insert_params,
            ("Oven A", "Morning batch", [11, 22])
        )

    def test_repository_appends_removal_remark_without_replacing_prior_note(self):
        connection = _RecordingConnection([(31,), (42,)])

        with patch(
            "repositories.dashboard_repository.get_connection",
            return_value=connection
        ):
            DashboardRepository().remove_afterstorage_batches(
                [31, 42],
                "Finished inspection"
            )

        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)
        update_sql, update_params = connection.cursor_instance.executed[1]
        self.assertIn("Removal:", update_sql)
        self.assertEqual(
            update_params,
            (
                "Finished inspection",
                "Finished inspection",
                "Finished inspection",
                [31, 42]
            )
        )

    def test_repository_rejects_partial_eligibility_without_writing(self):
        for method_name, params in (
            ("place_afterstorage_batches", ([11, 22], "Oven A", None)),
            ("remove_afterstorage_batches", ([31, 42], None))
        ):
            with self.subTest(method=method_name):
                connection = _RecordingConnection([(11,)])

                with patch(
                    "repositories.dashboard_repository.get_connection",
                    return_value=connection
                ):
                    with self.assertRaises(ValueError):
                        getattr(DashboardRepository(), method_name)(*params)

                self.assertTrue(connection.rolled_back)
                self.assertFalse(connection.committed)
                self.assertEqual(len(connection.cursor_instance.executed), 1)

    def test_test_page_shows_ready_and_upcoming_batches(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"test_catalog.view"}
        ), patch(
            "routes.tests.dashboard_service.get_after_storage_schedule",
            return_value=[
                    {
                        "sample_id": 11,
                        "afterstorage_id": None,
                        "batch_nr": "B-11",
                        "product_name": "Product A",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Place in oven"
                    },
                    {
                        "sample_id": 22,
                        "afterstorage_id": 32,
                        "batch_nr": "B-22",
                        "product_name": "Product B",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Remove from oven"
                    },
                    {
                        "sample_id": 33,
                        "afterstorage_id": 43,
                        "batch_nr": "B-33",
                        "product_name": "Product C",
                        "due_date": datetime(2026, 12, 9),
                        "action": "Upcoming removal"
                    }
                ]
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/tests/afterstorage")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="sample_id[]"', response.data)
        self.assertIn(b'name="afterstorage_id[]"', response.data)
        self.assertIn(b'name="oven_location"', response.data)
        self.assertEqual(response.data.count(b'name="remark"'), 2)
        self.assertIn(b"B-11 \xe2\x80\x94 Product A", response.data)
        self.assertIn(b"B-22 AS \xe2\x80\x94 Product B", response.data)
        self.assertIn(b"B-33 AS \xe2\x80\x94 Product C", response.data)
        self.assertIn(b"09-12-2026", response.data)
        self.assertNotIn(b'value="43"', response.data)
        self.assertIn(b'data-select-all="placeBatchList"', response.data)
        self.assertIn(b'data-clear-selection="removeBatchList"', response.data)

    def test_catalog_access_actions_and_empty_states(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"test_catalog.view"}
        ), patch(
            "routes.tests.dashboard_service.get_after_storage_schedule",
            return_value=[]
        ), patch(
            "routes.dashboard.service.place_afterstorage", return_value=1
        ) as place, patch(
            "routes.dashboard.service.remove_afterstorage",
            side_effect=ValueError("Niet beschikbaar")
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "QC"
            catalog = client.get("/tests")
            page = client.get("/tests/afterstorage")
            success = client.post("/afterstorage/place", data={"sample_id[]": "11", "oven_location": "A"})
            failure = client.post("/afterstorage/remove", data={"afterstorage_id[]": "22"}, follow_redirects=True)

        self.assertIn(b'href="/tests/afterstorage"', catalog.data)
        self.assertIn(b"Geen batches klaar om in de oven te plaatsen.", page.data)
        self.assertIn(b"Geen batches klaar om uit de oven te halen.", page.data)
        self.assertIn(b"Geen aankomende batches in de oven.", page.data)
        self.assertEqual(success.location, "/tests/afterstorage")
        place.assert_called_once_with(sample_ids=["11"], oven_location="A", remark="")
        self.assertEqual(failure.status_code, 200)
        self.assertIn(b"Niet beschikbaar", failure.data)

    def test_dashboard_permission_alone_cannot_access_schedule_or_actions(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "QC"
            self.assertEqual(client.get("/tests/afterstorage").status_code, 403)
            self.assertEqual(client.post("/afterstorage/place").status_code, 403)
            self.assertEqual(client.post("/afterstorage/remove").status_code, 403)

    def test_select_all_and_clear_act_only_on_their_own_list(self):
        import app as app_module

        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        rows = [
            {"sample_id": 11, "afterstorage_id": None, "batch_nr": "A",
             "product_name": "A", "due_date": datetime(2026, 12, 8), "action": "Place in oven"},
            {"sample_id": 12, "afterstorage_id": 22, "batch_nr": "B",
             "product_name": "B", "due_date": datetime(2026, 12, 8), "action": "Remove from oven"},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"test_catalog.view"}
        ), patch("routes.tests.dashboard_service.get_after_storage_schedule", return_value=rows):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "QC"
            html = client.get("/tests/afterstorage").get_data(as_text=True)
        check = """
        <script>
        window.addEventListener("load", () => {
            const place = document.querySelector('#placeBatchList input');
            const remove = document.querySelector('#removeBatchList input');
            document.querySelector('[data-select-all="placeBatchList"]').click();
            const first = place.checked && !remove.checked;
            document.querySelector('[data-select-all="removeBatchList"]').click();
            document.querySelector('[data-clear-selection="placeBatchList"]').click();
            const second = !place.checked && remove.checked;
            document.querySelector('[data-clear-selection="removeBatchList"]').click();
            document.body.dataset.testResult = first && second && !remove.checked ? "passed" : "failed";
        });
        </script>
        """
        html = html.replace("</html>", check + "</html>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "afterstorage.html"
            path.write_text(html, encoding="utf-8")
            result = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking", "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=3000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r'<body[^>]*data-test-result="passed"')


@unittest.skipUnless(os.environ.get("ELN_TEMP_POSTGRES_TESTS") == "1", "Optional PostgreSQL temporary-table tests")
class AfterstorageSchedulePostgresTests(unittest.TestCase):
    def test_schedule_matches_calendar_day_eligibility_and_orders_upcoming(self):
        import database

        connection = database.get_connection()
        self.addCleanup(connection.close)
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO pg_temp, pg_catalog")
            cursor.execute("CREATE TEMP TABLE products (product_id integer, product_name text)")
            cursor.execute("""CREATE TEMP TABLE samples (
                sample_id integer, batch_nr text, product_id integer,
                prod_date date, after_storage_required boolean
            )""")
            cursor.execute("""CREATE TEMP TABLE after_storage (
                afterstorage_id integer, sample_id integer,
                placed_in_oven_at timestamp, removed_from_oven timestamp, remark text
            )""")
            cursor.execute("INSERT INTO products VALUES (1, 'Product')")
            cursor.execute("""INSERT INTO samples VALUES
                (1, 'Ready', 1, CURRENT_DATE - 40, true),
                (2, 'Tomorrow', 1, CURRENT_DATE - 40, true),
                (3, 'Later', 1, CURRENT_DATE - 40, true),
                (4, 'Place', 1, CURRENT_DATE - 7, true),
                (5, 'Removed', 1, CURRENT_DATE - 40, true)""")
            cursor.execute("""INSERT INTO after_storage
                (afterstorage_id, sample_id, placed_in_oven_at, removed_from_oven) VALUES
                (11, 1, CURRENT_DATE - INTERVAL '28 days' + INTERVAL '23 hours', NULL),
                (12, 2, CURRENT_DATE - INTERVAL '27 days', NULL),
                (13, 3, CURRENT_DATE - INTERVAL '25 days', NULL),
                (15, 5, CURRENT_DATE - INTERVAL '29 days', NOW())""")
        connection.commit()

        class TempConnection:
            def cursor(self, *args, **kwargs):
                return connection.cursor(*args, **kwargs)

            def close(self):
                pass

            def commit(self):
                connection.commit()

            def rollback(self):
                connection.rollback()

        with patch("repositories.dashboard_repository.get_connection", return_value=TempConnection()):
            repository = DashboardRepository()
            rows = repository.get_after_storage_schedule()
            with self.assertRaises(ValueError):
                repository.remove_afterstorage_batches([12], None)
            repository.remove_afterstorage_batches([11], "Ready")

        self.assertEqual(
            [(row["batch_nr"], row["action"]) for row in rows],
            [("Ready", "Remove from oven"), ("Place", "Place in oven"),
             ("Tomorrow", "Upcoming removal"), ("Later", "Upcoming removal")]
        )
        with connection.cursor() as cursor:
            cursor.execute("SELECT removed_from_oven IS NOT NULL, remark FROM after_storage WHERE afterstorage_id = 11")
            self.assertEqual(cursor.fetchone(), (True, "Removal: Ready"))
            cursor.execute("SELECT removed_from_oven IS NULL FROM after_storage WHERE afterstorage_id = 12")
            self.assertEqual(cursor.fetchone(), (True,))


class _RecordingCursor:
    def __init__(self, eligible_rows):
        self.eligible_rows = eligible_rows
        self.executed = []

    def execute(self, query, params=()):
        self.executed.append((query, params))

    def fetchall(self):
        return self.eligible_rows

    def close(self):
        pass


class _RecordingConnection:
    def __init__(self, eligible_rows):
        self.cursor_instance = _RecordingCursor(eligible_rows)
        self.committed = False
        self.rolled_back = False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


if __name__ == "__main__":
    unittest.main()
