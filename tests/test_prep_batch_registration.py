import unittest
from datetime import datetime
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from services.shore_a_service import ShoreAService
from services.tensile_service import TensileService
from tests.auth_test_helpers import mock_active_user_access


class MultiValueForm(dict):
    def getlist(self, key):
        return self.get(key, [])


class PrepBatchRegistrationTests(unittest.TestCase):
    def test_shore_a_registers_multiple_batches_with_shared_preparation_data(self):
        repository = Mock()
        service = ShoreAService(repository)
        form = MultiValueForm({
            "sample_id[]": ["12", "24"],
            "prepared_date": "2026-12-08T08:30",
            "remark": "Morning preparation"
        })

        count = service.submit_prep_results(form, operator_id=5)

        self.assertEqual(count, 2)
        results = repository.add_prep_results.call_args.args[0]
        self.assertEqual(
            [result.sample_id for result in results],
            ["12", "24"]
        )
        self.assertTrue(all(result.operator_id == 5 for result in results))
        self.assertTrue(all(result.remark == "Morning preparation" for result in results))
        self.assertTrue(all(
            result.prepared_date == datetime(2026, 12, 8, 8, 30)
            for result in results
        ))

    def test_tensile_registers_multiple_batches_with_shared_preparation_data(self):
        repository = Mock()
        service = TensileService(repository)
        form = MultiValueForm({
            "sample_id[]": ["31", "42"],
            "prepared_date": "2026-12-08T09:15",
            "remark": ""
        })

        count = service.submit_prep_results(form, operator_id=7)

        self.assertEqual(count, 2)
        results = repository.add_prep_results.call_args.args[0]
        self.assertEqual(
            [result.sample_id for result in results],
            ["31", "42"]
        )
        self.assertTrue(all(result.operator_id == 7 for result in results))
        self.assertTrue(all(
            result.prepared_date == datetime(2026, 12, 8, 9, 15)
            for result in results
        ))

    def test_services_reject_empty_and_duplicate_selections(self):
        for service_type in (ShoreAService, TensileService):
            with self.subTest(service=service_type.__name__):
                service = service_type(Mock())
                for sample_ids in ([], ["12", "12"]):
                    form = MultiValueForm({
                        "sample_id[]": sample_ids,
                        "prepared_date": "2026-12-08T08:30",
                        "remark": ""
                    })
                    with self.assertRaises(ValueError):
                        service.submit_prep_results(form, operator_id=5)

    def test_bulk_repository_rolls_back_if_any_batch_is_no_longer_eligible(self):
        from repositories.shore_a_repository import ShoreARepository
        from models.shore_a import ShoreAPrepResult

        class Cursor:
            def __init__(self):
                self.executed = []

            def execute(self, query, params=()):
                self.executed.append((query, params))

            def fetchall(self):
                return [{"sample_id": 12}]

            def close(self):
                pass

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()
                self.committed = False
                self.rolled_back = False

            def commit(self):
                self.committed = True

            def rollback(self):
                self.rolled_back = True

            def close(self):
                pass

        connection = Connection()
        results = [
            ShoreAPrepResult(
                sample_id="12",
                operator_id=5,
                remark="",
                prepared_date=datetime(2026, 12, 8, 8, 30)
            ),
            ShoreAPrepResult(
                sample_id="24",
                operator_id=5,
                remark="",
                prepared_date=datetime(2026, 12, 8, 8, 30)
            )
        ]

        with patch(
            "repositories.shore_a_repository.get_connection",
            return_value=connection
        ), patch(
            "repositories.shore_a_repository.get_dict_cursor",
            return_value=connection.cursor_instance
        ):
            with self.assertRaises(ValueError):
                ShoreARepository().add_prep_results(results)

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)
        self.assertEqual(len(connection.cursor_instance.executed), 1)

    def test_prep_pages_render_cross_product_checkbox_lists(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.shore_a.service.get_prep_overview",
            return_value=(
                [{
                    "sample_id": 12,
                    "display_name": "B-12",
                    "product_name": "Product A"
                }],
                []
            )
        ), patch(
            "routes.tensile.service.get_prep_overview",
            return_value=(
                [{
                    "sample_id": 24,
                    "batch_nr": "B-24",
                    "product_name": "Product B"
                }],
                []
            )
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            shore_response = client.get("/test/shore_a/shore_a_prep")
            tensile_response = client.get("/test/tensile/tensile_prep")

        self.assertEqual(shore_response.status_code, 200)
        self.assertEqual(tensile_response.status_code, 200)
        self.assertIn(b'name="sample_id[]"', shore_response.data)
        self.assertIn(b"B-12 \xe2\x80\x94 Product A", shore_response.data)
        self.assertNotIn(b"Selecteer Product", shore_response.data)
        self.assertIn(b'name="sample_id[]"', tensile_response.data)
        self.assertIn(b"B-24 \xe2\x80\x94 Product B", tensile_response.data)
        self.assertNotIn(b"Selecteer Product", tensile_response.data)
        self.assertIn(b'name="prepared_date"', shore_response.data)
        self.assertIn(b'name="prepared_date"', tensile_response.data)


if __name__ == "__main__":
    unittest.main()
