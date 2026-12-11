import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from repositories.dashboard_repository import DashboardRepository
from services.dashboard_service import DashboardService
from tests.auth_test_helpers import mock_active_user_access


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

    def test_dashboard_shows_separate_bulk_place_and_remove_forms(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={
                "after_storage_schedule": [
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
                    }
                ]
            }
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft",
            return_value=False
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'name="sample_id[]"', response.data)
        self.assertIn(b'name="afterstorage_id[]"', response.data)
        self.assertIn(b'name="oven_location"', response.data)
        self.assertEqual(response.data.count(b'name="remark"'), 2)
        self.assertIn(b"B-11 \xe2\x80\x94 Product A", response.data)
        self.assertIn(b"B-22 AS \xe2\x80\x94 Product B", response.data)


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
