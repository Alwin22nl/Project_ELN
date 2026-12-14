import unittest
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from services.samples_service import SamplesService
from tests.auth_test_helpers import mock_active_user_access


class SampleRegistrationTests(unittest.TestCase):
    def test_registration_rejects_missing_or_invalid_product(self):
        for product_id in ("", "not-a-number", "0", "999"):
            with self.subTest(product_id=product_id):
                repository = Mock()
                repository.product_exists.return_value = product_id != "999"
                service = SamplesService(repository)
                form = {
                    "batch_nr": "B-100",
                    "prod_date": "2026-12-01",
                    "product_id": product_id,
                    "remark": ""
                }

                error = service.register_sample(form)

                self.assertEqual(error, "Selecteer een geldig product.")
                repository.batch_exists.assert_not_called()
                repository.add_sample.assert_not_called()

    def test_registration_uses_selected_existing_product(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.get_next_sequence.return_value = 3
        service = SamplesService(repository)
        form = {
            "batch_nr": "B-100",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIsNone(error)
        repository.get_next_sequence.assert_called_once_with(12)
        repository.add_sample.assert_called_once()

    def test_batch_number_accepts_25_characters_and_rejects_longer(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        service = SamplesService(repository)
        form = {
            "batch_nr": "B" * 25,
            "prod_date": "2026-12-01",
            "product_id": "12",
            "remark": ""
        }

        self.assertIsNone(service.register_sample(form))
        self.assertEqual(repository.add_sample.call_args.args[0].batch_nr, "B" * 25)

        repository.reset_mock()
        form["batch_nr"] = "B" * 26
        self.assertEqual(
            service.register_sample(form),
            "Batch Nummer mag maximaal 25 tekens bevatten."
        )
        repository.add_sample.assert_not_called()

    def test_creation_form_requires_an_explicit_product_selection(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_overview",
            return_value=(
                [{"product_id": 12, "product_name": "Standard"}],
                []
            )
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/sample")

        self.assertEqual(response.status_code, 200)
        self.assertIn(
            b'<select name="product_id" required>',
            response.data
        )
        self.assertIn(
            b'<option value="" selected disabled>Selecteer product...</option>',
            response.data
        )


if __name__ == "__main__":
    unittest.main()
