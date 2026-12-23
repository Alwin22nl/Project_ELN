import re
import sqlite3
import subprocess
import tempfile
import unittest
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import Mock, patch
from datetime import date
from decimal import Decimal

from config.permissions import PERMISSION_KEYS
from repositories.samples_repository import SampleRepository
from services.samples_service import SamplesService
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


class SampleRegistrationTests(unittest.TestCase):
    def setUp(self):
        draft_patch = patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 0, "draft_data": {}},
        )
        draft_patch.start()
        self.addCleanup(draft_patch.stop)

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
        repository.get_next_sequence.assert_not_called()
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

    def test_batch_number_accepts_25_characters_and_rejects_longer(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.batch_exists.return_value = False
        service = SamplesService(repository)
        form = {
            "batch_nr": "B" * 25,
            "prod_date": "2026-12-01",
            "product_id": "12",
            "mix_batch_id": "none",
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
            "initial_weight_kg": Decimal("2023.7"),
            "initial_vtmo_kg": Decimal("7.5"),
            "moisture_ppm": Decimal("2300"),
            "vtmo_kg": Decimal("31.0"),
            "total_vtmo_kg": Decimal("38.5"),
            "new_total_weight_kg": Decimal("2054.7"),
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
        self.assertIn(b"Nieuw totaal (kg)", response.data)
        self.assertNotIn(b'id="total-vtmo"', response.data)
        self.assertNotIn(b'id="new-total-weight"', response.data)
        self.assertIn(b"Laatste Mix-batches", response.data)
        self.assertIn(b'id="mix-product-filter"', response.data)
        self.assertIn(b"Alle producten", response.data)
        self.assertIn(b'class="mix-batch-table-wrap"', response.data)
        self.assertIn(b"2026-17-01 B", response.data)
        self.assertIn(b"Morning mix", response.data)
        self.assertIn(b"38.5", response.data)
        self.assertIn(b"2054.7", response.data)

    def test_karl_fischer_filters_recent_mix_batches_by_product(self):
        import app as app_module

        products = [{"product_id": 12, "product_name": "MS30"}]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_products",
            return_value=products
        ), patch(
            "routes.samples.service.get_recent_mix_batches",
            return_value=[]
        ) as get_recent_mix_batches:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/mix_batches?product_id=12")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'value="12"', response.data)
        self.assertIn(b"selected", response.data)
        get_recent_mix_batches.assert_called_once_with(12)

    def test_karl_fischer_page_and_navigation_use_separate_permission(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"batches.manage"}
        ), patch(
            "routes.samples.service.get_overview",
            return_value=([], [])
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            batch_page = client.get("/sample")
            denied_karl_fischer_page = client.get("/mix_batches")

        self.assertEqual(batch_page.status_code, 200)
        self.assertNotIn(b'href="/mix_batches"', batch_page.data)
        self.assertEqual(denied_karl_fischer_page.status_code, 403)

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"karl_fischer.manage"}
        ), patch(
            "routes.samples.service.get_products",
            return_value=[]
        ), patch(
            "routes.samples.service.get_recent_mix_batches",
            return_value=[]
        ):
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            karl_fischer_page = client.get("/mix_batches")

        self.assertEqual(karl_fischer_page.status_code, 200)
        self.assertIn(b'href="/mix_batches"', karl_fischer_page.data)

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
            "routes.samples.service.get_products",
            return_value=[{"product_id": 12, "product_name": "MS30"}]
        ), patch(
            "routes.samples.service.register_mix_batch",
            return_value=None
        ) as register_mix_batch:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/mix_batches?product_id=12",
                data={
                    "batch_nr": "2026-17-01",
                    "draft_revision": "0",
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
            "/mix_batches?product_id=12"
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

    def test_recent_mix_batches_filters_by_product_before_200_row_limit(self):
        cursor = Mock()
        cursor.fetchall.return_value = []
        connection = Mock()

        with patch(
            "repositories.samples_repository.get_connection",
            return_value=connection
        ), patch(
            "repositories.samples_repository.get_dict_cursor",
            return_value=cursor
        ):
            SampleRepository().get_recent_mix_batches(product_id=12)

        query, parameters = cursor.execute.call_args[0]
        self.assertIn("WHERE mix_batches.product_id = %s", query)
        self.assertLess(
            query.index("WHERE mix_batches.product_id"),
            query.index("GROUP BY")
        )
        self.assertLess(query.index("GROUP BY"), query.index("LIMIT %s"))
        self.assertEqual(parameters, (12, 200))

    def test_batch_page_lists_mix_batch_and_afterstorage_requirement(self):
        import app as app_module

        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        database.executescript(
            """
            CREATE TABLE products (product_id INTEGER, product_name TEXT);
            CREATE TABLE mix_batches (mix_batch_id INTEGER, batch_nr TEXT);
            CREATE TABLE samples (
                sample_id INTEGER, batch_nr TEXT, prod_date DATE,
                product_id INTEGER, after_storage_required BOOLEAN, mix_batch_id INTEGER
            );
            INSERT INTO products VALUES (12, 'Standard');
            INSERT INTO mix_batches VALUES (41, 'MIX-41');
            INSERT INTO samples VALUES
                (1, 'B-YES', '2026-01-01', 12, 1, 41),
                (2, 'B-NO', '2026-01-02', 12, 0, NULL),
                (3, 'B-NULL', '2026-01-03', 12, NULL, NULL);
            """
        )

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "repositories.samples_repository.get_connection", return_value=Mock()
        ), patch(
            "repositories.samples_repository.get_dict_cursor",
            side_effect=lambda connection: _SQLiteCursor(database.cursor())
        ), patch(
            "services.notifications_service.NotificationsService.has_active_notifications",
            return_value=False,
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/sample")

        self.assertEqual(response.status_code, 200)
        table = _FirstTableParser()
        table.feed(response.get_data(as_text=True))
        self.assertEqual(
            table.rows,
            [
                ["Batch", "Mix-batch", "Product", "Vuldatum", "After storage vereist"],
                ["B-NULL", "—", "Standard", "03-01-2026", ""],
                ["B-NO", "—", "Standard", "02-01-2026", ""],
                ["B-YES", "MIX-41", "Standard", "01-01-2026", "✓"],
            ]
        )


class MixBatchSelectionBrowserTests(unittest.TestCase):
    def render_registration(self, form=None):
        import app as app_module

        products = [
            {"product_id": 1, "product_name": "ms Polymer"},
            {"product_id": 2, "product_name": "Purchased"},
            {"product_id": 3, "product_name": "MS Sealant"},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_overview", return_value=(products, [])
        ), patch(
            "routes.samples.service.register_sample", return_value="Validatiefout"
        ), patch(
            "services.notifications_service.NotificationsService.has_active_notifications",
            return_value=False,
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            if form is None:
                response = client.get("/sample")
            else:
                response = client.post("/sample", data=form)
        self.assertEqual(response.status_code, 200)
        fragment = re.search(
            r'(<nav\s+class="batch-tabs".*?</script>)',
            response.get_data(as_text=True),
            re.DOTALL,
        )
        self.assertIsNotNone(fragment)
        return fragment.group(1)

    def run_browser_scenario(self, fragment, scenario):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        fixture = """
<!doctype html><html><body>
<script>
window.requests = [];
window.fetch = url => new Promise((resolve, reject) => requests.push({url, resolve, reject}));
function answer(index, rows) {
    requests[index].resolve({ok: true, json: () => Promise.resolve(rows)});
}
const settle = () => new Promise(resolve => setTimeout(resolve, 20));
function check(condition, message) { if (!condition) throw new Error(message); }
</script>
FRAGMENT
<script>
window.addEventListener("load", async () => {
    try {
        SCENARIO
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
});
</script></body></html>
""".replace("FRAGMENT", fragment).replace("SCENARIO", scenario)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "batch.html"
            path.write_text(fixture, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--virtual-time-budget=5000", "--dump-dom", path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser interaction test did not finish")
        self.assertEqual(match.group(1), "passed")

    def test_product_defaults_and_stale_responses(self):
        self.run_browser_scenario(self.render_registration(), """
        const product = document.getElementById("create_product_id");
        const mix = document.getElementById("mix_batch_id");
        const controls = document.getElementById("mix-batch-controls");
        const choose = id => { product.value = id; product.dispatchEvent(new Event("change")); };
        check(controls.hidden, "selector visible before product selection");
        choose("1");
        check(!controls.hidden && mix.value === "", "lowercase MS did not default to automatic");
        mix.value = "none"; mix.dispatchEvent(new Event("change"));
        answer(0, [{mix_batch_id: 41, batch_nr: "FIRST", mix_date: "2026-01-01"}]);
        await settle();
        check(mix.value === "none", "loading overwrote manual choice");
        mix.value = "41"; mix.dispatchEvent(new Event("change"));
        choose("2");
        check(mix.value === "none", "non-MS did not default to no mix");
        choose("3");
        check(mix.value === "", "MS did not reset to automatic");
        answer(1, [{mix_batch_id: 42, batch_nr: "STALE", mix_date: "2026-01-01"}]);
        answer(2, [{mix_batch_id: 43, batch_nr: "CURRENT", mix_date: "2026-01-01"}]);
        await settle();
        check(!Array.from(mix.options).some(option => option.value === "42"), "stale result used");
        check(Array.from(mix.options).some(option => option.value === "43"), "current result missing");
        product.querySelector('option[value=""]').disabled = false;
        choose("");
        check(controls.hidden, "selector visible after clearing product");
        """)

    def test_validation_errors_restore_all_choice_types(self):
        for product_id, choice in (("2", ""), ("3", "none"), ("3", "41")):
            with self.subTest(product=product_id, choice=choice):
                fragment = self.render_registration({
                    "batch_nr": "B-1", "prod_date": "2026-12-01",
                    "product_id": product_id, "mix_batch_id": choice,
                })
                self.run_browser_scenario(fragment, """
        const mix = document.getElementById("mix_batch_id");
        const controls = document.getElementById("mix-batch-controls");
        check(!controls.hidden, "selector hidden after validation error");
        check(mix.value === EXPECTED, "submitted selection not restored");
        answer(0, [{mix_batch_id: 41, batch_nr: "MATCH", mix_date: "2026-01-01"}]);
        await settle();
        check(mix.value === EXPECTED && mix.checkValidity(), "selection changed after loading");
        """.replace("EXPECTED", '"' + choice + '"'))

    def test_loading_failure_retry_and_unavailable_selection(self):
        form = {
            "batch_nr": "B-1", "prod_date": "2026-12-01",
            "product_id": "3", "mix_batch_id": "41",
        }
        fragment = self.render_registration(form)
        self.run_browser_scenario(fragment, """
        const mix = document.getElementById("mix_batch_id");
        const error = document.getElementById("mix-batch-error");
        requests[0].reject(new Error("network"));
        await settle();
        check(!error.hidden && mix.value === "41", "failure lost choice or error");
        check(!mix.checkValidity(), "unresolved manual choice can be submitted");
        document.getElementById("mix-batch-retry").click();
        answer(1, [{mix_batch_id: 41, batch_nr: "MATCH", mix_date: "2026-01-01"}]);
        await settle();
        check(error.hidden && mix.value === "41" && mix.checkValidity(), "retry did not restore choice");
        """)
        self.run_browser_scenario(fragment, """
        const mix = document.getElementById("mix_batch_id");
        const error = document.getElementById("mix-batch-error");
        answer(0, [null]);
        await settle();
        check(!error.hidden && mix.value === "41", "invalid response lost choice");
        check(!mix.checkValidity(), "unresolved manual choice can be submitted");
        """)
        self.run_browser_scenario(fragment, """
        const mix = document.getElementById("mix_batch_id");
        const unavailable = document.getElementById("mix-batch-unavailable");
        answer(0, []);
        await settle();
        check(!unavailable.hidden && mix.value === "41", "missing selection not shown");
        check(!mix.checkValidity(), "missing selection can be submitted");
        mix.value = "none"; mix.dispatchEvent(new Event("change"));
        check(unavailable.hidden && mix.checkValidity(), "new choice not accepted");
        """)


class _SQLiteCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=()):
        self.cursor.execute(query.replace("%s", "?"), params)

    def fetchall(self):
        rows = [dict(row) for row in self.cursor.fetchall()]
        for row in rows:
            if "prod_date" in row:
                row["prod_date"] = date.fromisoformat(row["prod_date"])
        return rows

    def close(self):
        self.cursor.close()


class _FirstTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.in_table = False
        self.finished = False
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table" and not self.finished:
            self.in_table = True
        elif self.in_table and tag == "tr":
            self.rows.append([])
        elif self.in_table and tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if self.in_table and tag in ("td", "th"):
            self.rows[-1].append("".join(self.cell).strip())
            self.cell = None
        elif self.in_table and tag == "table":
            self.in_table = False
            self.finished = True


if __name__ == "__main__":
    unittest.main()
