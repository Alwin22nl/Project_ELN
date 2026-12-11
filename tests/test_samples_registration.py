import unittest
from unittest.mock import Mock, patch
from datetime import date
from decimal import Decimal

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
        repository.find_matching_mix_batches.return_value = []
        repository.get_mix_batches_by_product.return_value = []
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
        self.assertIsNone(repository.add_sample.call_args.args[0].mix_batch_id)

    def test_registration_automatically_links_a_unique_matching_mix_batch(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.find_matching_mix_batches.return_value = [
            {"mix_batch_id": 41, "batch_nr": "2026-17-01"}
        ]
        repository.get_next_sequence.return_value = 1
        service = SamplesService(repository)
        form = {
            "batch_nr": "2026-17-01 B",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIsNone(error)
        self.assertEqual(
            repository.add_sample.call_args.args[0].mix_batch_id,
            41
        )

    def test_registration_requires_manual_selection_for_ambiguous_mix_match(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.find_matching_mix_batches.return_value = [
            {"mix_batch_id": 41, "batch_nr": "2026-17-01"},
            {"mix_batch_id": 42, "batch_nr": "2026-17-01 B"}
        ]
        service = SamplesService(repository)
        form = {
            "batch_nr": "2026-17-01 B 1",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIn("Selecteer de juiste masterbatch", error)
        repository.add_sample.assert_not_called()

    def test_registration_accepts_a_manually_selected_mix_batch(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.get_mix_batch_for_product.return_value = {
            "mix_batch_id": 41
        }
        repository.get_next_sequence.return_value = 1
        service = SamplesService(repository)
        form = {
            "batch_nr": "2026-17-01-X",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "mix_batch_id": "41",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIsNone(error)
        self.assertEqual(
            repository.add_sample.call_args.args[0].mix_batch_id,
            41
        )

    def test_registration_prompts_for_manual_link_when_product_has_mixes(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.find_matching_mix_batches.return_value = []
        repository.get_mix_batches_by_product.return_value = [
            {"mix_batch_id": 41, "batch_nr": "2026-17-01"}
        ]
        service = SamplesService(repository)
        form = {
            "batch_nr": "unusual-label",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIn("Selecteer de juiste masterbatch", error)
        repository.add_sample.assert_not_called()

    def test_registration_allows_explicitly_unlinked_purchased_batch(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        repository.get_next_sequence.return_value = 1
        service = SamplesService(repository)
        form = {
            "batch_nr": "SUPPLIER-100",
            "prod_date": "2026-12-01",
            "product_id": "12",
            "mix_batch_id": "none",
            "remark": ""
        }

        error = service.register_sample(form)

        self.assertIsNone(error)
        self.assertIsNone(repository.add_sample.call_args.args[0].mix_batch_id)

    def test_mix_registration_calculates_vtmo_and_new_total_weight(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.mix_batch_exists.return_value = False
        service = SamplesService(repository)
        form = {
            "batch_nr": "2026-17-01",
            "mix_date": "2026-12-01",
            "product_id": "12",
            "initial_weight_kg": "2023.7",
            "initial_vtmo_kg": "7.5",
            "moisture_ppm": "2300",
            "remark": "Morning mix"
        }

        error = service.register_mix_batch(form)

        self.assertIsNone(error)
        mix_batch = repository.add_mix_batch.call_args.args[0]
        self.assertEqual(mix_batch.batch_nr, "2026-17-01")
        self.assertEqual(mix_batch.mix_date, date(2026, 12, 1))
        self.assertEqual(mix_batch.initial_weight_kg, Decimal("2023.7"))
        self.assertEqual(mix_batch.initial_vtmo_kg, Decimal("7.5"))
        self.assertEqual(mix_batch.moisture_ppm, Decimal("2300"))
        self.assertEqual(mix_batch.remark, "Morning mix")
        self.assertEqual(mix_batch.vtmo_kg, Decimal("31.0"))
        self.assertEqual(mix_batch.total_vtmo_kg, Decimal("38.5"))
        self.assertEqual(
            mix_batch.new_total_weight_kg,
            Decimal("2054.7")
        )

    def test_mix_registration_rejects_invalid_weights_and_moisture(self):
        invalid_inputs = (
            ("0", "0", "10"),
            ("-1", "0", "10"),
            ("10", "-1", "10"),
            ("10", "0", "-1"),
            ("10", "NaN", "10"),
            ("10", "0", "NaN"),
        )
        for weight, initial_vtmo, moisture in invalid_inputs:
            with self.subTest(
                weight=weight,
                initial_vtmo=initial_vtmo,
                moisture=moisture
            ):
                repository = Mock()
                repository.product_exists.return_value = True
                repository.mix_batch_exists.return_value = False
                service = SamplesService(repository)

                error = service.register_mix_batch({
                    "batch_nr": "2026-17-01",
                    "mix_date": "2026-12-01",
                    "product_id": "12",
                    "initial_weight_kg": weight,
                    "initial_vtmo_kg": initial_vtmo,
                    "moisture_ppm": moisture,
                    "remark": ""
                })

                self.assertIsNotNone(error)
                repository.add_mix_batch.assert_not_called()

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
            b'<select id="create_product_id" name="product_id" required>',
            response.data
        )
        self.assertIn(b'value=""', response.data)
        self.assertIn(b'disabled', response.data)
        self.assertIn(b'Selecteer product...', response.data)
        self.assertIn(b'name="mix_batch_id"', response.data)
        self.assertIn(b'data-active-tab="create"', response.data)
        self.assertIn(b'data-mix-batches-url="/get_mix_batches"', response.data)

    def test_karl_fischer_has_its_own_page_and_layout(self):
        import app as app_module

        products = [{"product_id": 12, "product_name": "MS30"}]
        mix_batches = [{
            "mix_batch_id": 1,
            "batch_nr": "2026-17-01",
            "product_name": "MS30",
            "mix_date": date(2026, 12, 1),
            "initial_weight_kg": Decimal("250"),
            "initial_vtmo_kg": Decimal("2.5"),
            "moisture_ppm": Decimal("400"),
            "vtmo_kg": None,
            "total_vtmo_kg": None,
            "new_total_weight_kg": None,
            "linked_batch_numbers": "2026-17-01 B",
            "remark": "Morning mix"
        }]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_products",
            return_value=products
        ), patch(
            "routes.samples.service.get_recent_mix_batches",
            return_value=mix_batches
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/mix_batches")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<h1>Karl-Fischer</h1>", response.data)
        self.assertIn(b'href="/mix_batches"', response.data)
        self.assertIn(b'id="mix-batch-number"', response.data)
        self.assertIn(b"Begingewicht (kg)", response.data)
        self.assertIn(b"Vochtgehalte (ppm)", response.data)
        self.assertIn(b"Toe te voegen VTMO (kg)", response.data)
        self.assertIn(b"VTMO totaal (kg)", response.data)
        self.assertIn(b"Initi\xc3\xable VTMO (kg)", response.data)
        self.assertIn(b"Nieuw totaalgewicht (kg)", response.data)
        self.assertIn(b"Laatste masterbatches", response.data)
        self.assertIn(b'class="mix-batch-table-wrap"', response.data)
        self.assertIn(b"2026-17-01 B", response.data)
        self.assertIn(b"Morning mix", response.data)

    def test_old_karl_fischer_batch_tab_url_redirects_to_separate_page(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/sample?tab=karl-fischer")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/mix_batches")

    def test_mix_registration_returns_to_separate_karl_fischer_page(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.register_mix_batch",
            return_value=None
        ) as register_mix_batch:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/mix_batches",
                data={
                    "batch_nr": "2026-17-01",
                    "product_id": "12",
                    "mix_date": "2026-12-01",
                    "initial_weight_kg": "250",
                    "moisture_ppm": "400",
                    "remark": ""
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers["Location"],
            "/mix_batches"
        )
        register_mix_batch.assert_called_once()

    def test_mix_batch_selector_endpoint_returns_product_matches(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_mix_batches_by_product",
            return_value=[{
                "mix_batch_id": 41,
                "batch_nr": "2026-17-01",
                "mix_date": "2026-12-01"
            }]
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.get("/get_mix_batches?product_id=12")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()[0]["mix_batch_id"], 41)

    def test_mix_batch_selector_endpoint_rejects_missing_product(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.get("/get_mix_batches")

        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
