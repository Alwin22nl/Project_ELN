import os
import re
import subprocess
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from repositories.change_request_repository import ChangeRequestRepository
from repositories.samples_repository import SampleRepository
from models.samples import Samples
from services.change_request_service import ChangeRequestService
from services.mix_batch_changes import prepare_mix_change
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


def mix_row(**changes):
    row = {
        "mix_batch_id": 41,
        "batch_nr": "LOT",
        "product_id": 12,
        "product_name": "Product A",
        "mix_date": date(2026, 12, 1),
        "initial_weight_kg": Decimal("100"),
        "initial_weight_expression": None,
        "initial_vtmo_kg": Decimal("2"),
        "moisture_ppm": Decimal("2300"),
        "vtmo_kg": Decimal("1.5"),
        "total_vtmo_kg": Decimal("3.5"),
        "new_total_weight_kg": Decimal("101.5"),
        "remark": None,
        "has_linked_samples": False,
    }
    row.update(changes)
    return row


class MixChangeValidationTests(unittest.TestCase):
    def test_all_editable_fields_produce_a_change(self):
        examples = (
            ("batch_nr", "NEW", "NEW"),
            ("product_id", "13", "13"),
            ("mix_date", "2026-12-02", "2026-12-02"),
            ("initial_weight_kg", "=0,1+0.2", "0.3"),
            ("initial_vtmo_kg", "3", "3"),
            ("moisture_ppm", "2400", "2400"),
            ("remark", "Corrected", "Corrected"),
        )
        for field, raw, expected in examples:
            with self.subTest(field=field):
                result = prepare_mix_change(mix_row(), field, raw)
                self.assertEqual(result["updates"][field], expected)
        weight = prepare_mix_change(mix_row(), "initial_weight_kg", "=0,1+0.2")
        self.assertEqual(weight["updates"]["initial_weight_expression"], "=0,1+0.2")
        self.assertIsNone(weight["snapshot"]["initial_weight_expression"])
        self.assertIn("berekening niet beschikbaar", weight["old_display"])
        self.assertEqual(len(weight["preview"]), 3)

    def test_moisture_change_recalculates_all_totals(self):
        result = prepare_mix_change(mix_row(), "moisture_ppm", "2400")
        self.assertEqual(result["updates"]["vtmo_kg"], "1.5")
        self.assertEqual(result["updates"]["total_vtmo_kg"], "3.5")
        self.assertEqual(result["updates"]["new_total_weight_kg"], "101.5")

    def test_invalid_or_disallowed_changes_are_rejected(self):
        for field, value in (
            ("unknown", "5"), ("remark", " "), ("batch_nr", "x" * 21),
            ("mix_date", "2026-02-30"), ("product_id", "0"),
            ("initial_weight_kg", "=1+"), ("initial_vtmo_kg", "-1"),
            ("moisture_ppm", "NaN"),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    prepare_mix_change(mix_row(), field, value)

    def test_creation_checks_target_product_links_and_duplicate_numbers(self):
        repository = Mock()
        repository.get_mix_batch.return_value = mix_row()
        repository.get_product_name.return_value = "Product B"
        repository.mix_batch_number_exists.return_value = False
        repository.create_mix_request.return_value = 22
        notifications = Mock()
        notifications.get_other_users.return_value = [{"user_id": 5}]
        service = ChangeRequestService(repository, notifications)
        form = {
            "request_type": "mix_batch", "mix_product_id": "12", "mix_batch_id": "41",
            "mix_field_name": "initial_weight_kg", "mix_new_value": "=60+50", "reason": "Correction",
        }
        self.assertEqual(service.create_request(form, 3), 22)
        context = repository.create_mix_request.call_args.args[4]
        self.assertEqual(context["updates"]["initial_weight_kg"], "110")
        notifications.create_notification.assert_called_once()

        repository.create_mix_request.reset_mock()
        repository.get_mix_batch.return_value = mix_row(has_linked_samples=True)
        with self.assertRaisesRegex(ValueError, "testbatches"):
            service.create_request({**form, "mix_field_name": "product_id", "mix_new_value": "13"}, 3)
        repository.get_mix_batch.return_value = mix_row()
        repository.mix_batch_number_exists.return_value = True
        with self.assertRaisesRegex(ValueError, "bestaat al"):
            service.create_request({**form, "mix_field_name": "batch_nr", "mix_new_value": "NEW"}, 3)
        with self.assertRaisesRegex(ValueError, "hoort niet"):
            service.create_request({**form, "mix_product_id": "99"}, 3)
        repository.create_mix_request.assert_not_called()


class MixChangeApprovalTests(unittest.TestCase):
    def setUp(self):
        self.row = mix_row()
        self.context = prepare_mix_change(self.row, "initial_weight_kg", "=60+50")
        self.change = {
            "status": "pending", "requested_by": 3, "table_name": "mix_batches",
            "mix_batch_id": 41, "record_id": 41, "field_name": "initial_weight_kg",
            "mix_context": self.context, "reason": "Correction",
        }
        self.connection = Mock()
        self.cursor = Mock()
        self.connection_patch = patch(
            "repositories.change_request_repository.get_connection", return_value=self.connection
        )
        self.cursor_patch = patch(
            "repositories.change_request_repository.get_dict_cursor", return_value=self.cursor
        )
        self.connection_patch.start()
        self.cursor_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.cursor_patch.stop)

    def test_approval_updates_and_audits_every_dependent_field(self):
        self.cursor.fetchone.side_effect = [self.change, self.row]
        ChangeRequestRepository().approve_mix_request(9, 5, "")
        self.connection.commit.assert_called_once()
        calls = self.cursor.execute.call_args_list
        self.assertIn("FOR UPDATE", calls[0].args[0])
        self.assertIn("FOR UPDATE", calls[1].args[0])
        self.assertEqual(calls[2].args[1][-1], 41)
        audit_params = calls[3].args[1]
        self.assertEqual(audit_params[2].adapted["initial_weight_expression"], None)
        self.assertEqual(audit_params[3].adapted["initial_weight_expression"], "=60+50")
        self.assertIn("vtmo_kg", audit_params[3].adapted)

    def test_stale_preview_and_self_approval_roll_back(self):
        for change, row in (
            (self.change, mix_row(moisture_ppm=Decimal("2400"))),
            ({**self.change, "requested_by": 5}, self.row),
        ):
            with self.subTest(change=change):
                self.connection.reset_mock()
                self.cursor.reset_mock()
                self.cursor.fetchone.side_effect = [change, row]
                with self.assertRaises(ValueError):
                    ChangeRequestRepository().approve_mix_request(9, 5, "")
                self.connection.rollback.assert_called_once()
                self.connection.commit.assert_not_called()

    def test_product_change_rechecks_links_under_lock(self):
        context = prepare_mix_change(self.row, "product_id", "13")
        change = {**self.change, "field_name": "product_id", "mix_context": context}
        self.cursor.fetchone.side_effect = [change, self.row, {"ok": 1}, {"linked": 1}]
        with self.assertRaisesRegex(ValueError, "testbatches"):
            ChangeRequestRepository().approve_mix_request(9, 5, "")
        self.connection.rollback.assert_called_once()
        self.connection.commit.assert_not_called()

    def test_sample_link_locks_mix_batch_and_rechecks_product(self):
        connection = Mock()
        cursor = connection.cursor.return_value
        cursor.fetchone.return_value = (13,)
        sample = Samples("LOT A", date(2026, 12, 1), 12, False, "", 41)
        with patch("repositories.samples_repository.get_connection", return_value=connection):
            with self.assertRaisesRegex(ValueError, "hoort niet meer"):
                SampleRepository().add_sample(sample)
        self.assertIn("FOR UPDATE", cursor.execute.call_args_list[1].args[0])
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()


class MixChangePageTests(unittest.TestCase):
    def test_mix_lookups_and_approval_require_existing_permissions(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"change_requests.create"}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"
            self.assertEqual(client.post("/change_request/9/approve").status_code, 403)
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=set()
        ):
            self.assertEqual(client.get("/change_request/mix-batches?product_id=12").status_code, 403)
            self.assertEqual(client.get("/change_request/mix-fields?mix_batch_id=41").status_code, 403)

    def test_invalid_mix_request_keeps_user_input(self):
        import app as app_module

        repository = Mock()
        repository.get_products.return_value = [{"product_id": 12, "product_name": "A"}]
        repository.get_mix_batch.return_value = mix_row()
        service = ChangeRequestService(repository, Mock())
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.change_request.service", service):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            response = client.post("/change_request/create", data={
                "request_type": "mix_batch", "mix_product_id": "12", "mix_batch_id": "41",
                "mix_field_name": "initial_weight_kg", "mix_new_value": "=1+",
                "reason": "Recheck the weight",
            })
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Vul een geldige berekening", html)
        self.assertIn('"mix_new_value": "=1+"', html)
        self.assertIn("Recheck the weight", html)
        repository.create_mix_request.assert_not_called()

    def test_selector_lookups_and_review_preview(self):
        import app as app_module

        repository = Mock()
        repository.get_mix_batches.return_value = [{"mix_batch_id": 41, "batch_nr": "LOT"}]
        repository.get_mix_batch.return_value = mix_row()
        context = prepare_mix_change(mix_row(), "initial_weight_kg", "=60+50")
        repository.get_pending_requests.return_value = [{
            "change_request_id": 9, "table_name": "mix_batches", "field_name": "initial_weight_kg",
            "batch_nr": "LOT", "requested_at": datetime(2026, 12, 1),
            "requested_by_name": "Tester", "old_value": context["old_display"],
            "new_value": context["new_display"], "reason": "Correction", "mix_context": context,
        }]
        service = ChangeRequestService(repository, Mock())
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.change_request.service", service):
            repository.get_products.return_value = [{"product_id": 12, "product_name": "Product A"}]
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            page = client.get("/change_request/create")
            batches = client.get("/change_request/mix-batches?product_id=12")
            fields = client.get("/change_request/mix-fields?mix_batch_id=41")
            approvals = client.get("/change_request/approvals")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="request_type"', page.get_data(as_text=True))
        self.assertEqual(batches.get_json()[0]["batch_nr"], "LOT")
        self.assertEqual(len(fields.get_json()), 7)
        html = approvals.get_data(as_text=True)
        self.assertIn("Mix-batch", html)
        self.assertIn("=60+50 = 110 kg", html)
        self.assertIn("VTMO totaal (kg)", html)

    def test_browser_switches_request_types_and_submits_only_mix_fields(self):
        import app as app_module

        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        repository = Mock()
        repository.get_products.return_value = [
            {"product_id": 12, "product_name": "A"},
            {"product_id": 13, "product_name": "B"},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.change_request.service", ChangeRequestService(repository, Mock())):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            page = client.get("/change_request/create").get_data(as_text=True)
        form = re.search(r'<form method="POST" id="changeRequestForm">.*?</form>', page, re.DOTALL)
        self.assertIsNotNone(form)
        template = (Path(__file__).resolve().parents[1] / "templates" / "change_request" / "create.html").read_text(encoding="utf-8")
        script = template.split("<script>", 1)[1].split("</script>", 1)[0]
        script = script.replace("{{ form_data|tojson }}", "{}")
        html = """<!doctype html><html><body>FORM
        <script>
        window.fetch = async url => ({ok: true, json: async () => url.includes("mix-batches")
            ? [{mix_batch_id: 41, batch_nr: "LOT"}]
            : url.includes("sample-product") ? {mix_batch_nr: "OLD"}
            : url.includes("/batches?") ? [{sample_id: 23, batch_nr: "SAMPLE"}]
            : [{field: "initial_weight_kg", label: "Begingewicht", value: "100 kg"}]});
        </script><script>SCRIPT</script>
        <script>
        window.addEventListener("load", async () => {
            const check = (v, msg) => { if (!v) throw new Error(msg); };
            const change = el => el.dispatchEvent(new Event("change", {bubbles: true}));
            try {
                const type = document.getElementById("request_type");
                const test = document.getElementById("test-request-fields");
                const mix = document.getElementById("mix-request-fields");
                check(!test.disabled && mix.disabled && mix.hidden, "incorrect default");
                type.value = "mix_batch"; change(type);
                check(test.disabled && test.hidden && !mix.disabled && !mix.hidden, "switch failed");
                const product = document.getElementById("mix_product_id");
                product.value = "12"; change(product);
                await new Promise(resolve => setTimeout(resolve, 20));
                const batch = document.getElementById("mix_batch_id");
                check(!batch.disabled, "batch list unavailable");
                batch.value = "41"; change(batch);
                await new Promise(resolve => setTimeout(resolve, 20));
                const field = document.getElementById("mix_field_name");
                field.value = "initial_weight_kg"; change(field);
                document.getElementById("mix_new_value").value = "=60+50";
                document.getElementById("reason").value = "Correction";
                const form = document.getElementById("changeRequestForm");
                check(form.checkValidity(), "valid mix form rejected");
                const data = new FormData(form);
                check(data.get("mix_new_value") === "=60+50", "mix value missing");
                check(!data.has("sample_id") && !data.has("test_target"), "hidden test fields submitted");
                type.value = "test"; change(type);
                check(!test.disabled && mix.disabled && mix.hidden, "switch back failed");
                type.value = "sample_product"; change(type);
                const sample = document.getElementById("sample-product-fields");
                check(!sample.disabled && !sample.hidden && test.disabled && mix.disabled, "sample switch failed");
                const current = document.getElementById("sample_current_product_id");
                current.value = "12"; change(current);
                await new Promise(resolve => setTimeout(resolve, 20));
                const sampleBatch = document.getElementById("sample_product_id");
                sampleBatch.value = "23"; change(sampleBatch);
                const newProduct = document.getElementById("sample_new_product_id");
                newProduct.value = "13"; change(newProduct);
                await new Promise(resolve => setTimeout(resolve, 20));
                document.getElementById("sample_new_mix_id").value = "none";
                check(form.checkValidity(), "valid product correction rejected");
                const sampleData = new FormData(form);
                check(sampleData.get("sample_product_id") === "23" &&
                    sampleData.get("sample_new_product_id") === "13" &&
                    sampleData.get("sample_new_mix_id") === "none", "sample correction fields missing");
                check(!sampleData.has("mix_batch_id") && !sampleData.has("sample_id"), "hidden fields submitted");
                document.body.dataset.testResult = "passed";
            } catch (error) {
                document.body.dataset.testResult = "failed: " + error.message;
            }
        });
        </script></body></html>""".replace("FORM", form.group(0)).replace("SCRIPT", script)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "request.html"
            path.write_text(html, encoding="utf-8")
            result = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking", "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=3000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser test did not finish")
        self.assertEqual(match.group(1), "passed")


@unittest.skipUnless(os.environ.get("ELN_TEMP_POSTGRES_TESTS") == "1", "Optional PostgreSQL temporary-table tests")
class MixChangePostgresTests(unittest.TestCase):
    def setUp(self):
        import database

        self.connection = database.get_connection()
        self.addCleanup(self.connection.close)
        with self.connection.cursor() as cursor:
            cursor.execute("SET search_path TO pg_temp, pg_catalog")
            cursor.execute("CREATE TEMP TABLE users (user_id integer primary key, name text)")
            cursor.execute("CREATE TEMP TABLE products (product_id integer primary key, product_name text)")
            cursor.execute("""CREATE TEMP TABLE mix_batches (
                mix_batch_id integer primary key, batch_nr text unique,
                product_id integer references products, mix_date date, initial_weight_kg numeric,
                initial_weight_expression text, initial_vtmo_kg numeric, moisture_ppm numeric,
                remark text, vtmo_kg numeric, total_vtmo_kg numeric, new_total_weight_kg numeric
            )""")
            cursor.execute("""CREATE TEMP TABLE samples (
                sample_id serial primary key, batch_nr text, prod_date date, product_id integer,
                batch_sequence integer, after_storage_required boolean, remark text,
                mix_batch_id integer references mix_batches
            )""")
            cursor.execute("""CREATE TEMP TABLE change_requests (
                change_request_id serial primary key, requested_by integer, sample_id integer,
                table_name varchar(100), record_id integer, field_name text, old_value text,
                new_value text, reason text, status text default 'pending',
                requested_at timestamp default current_timestamp, reviewed_by integer,
                reviewed_at timestamp, review_comment text
            )""")
            cursor.execute("""CREATE TEMP TABLE audit_log (
                table_name text, record_id integer, changed_by integer, changed_at timestamp,
                old_values jsonb, new_values jsonb, reason text
            )""")
            cursor.execute("""INSERT INTO change_requests
                (requested_by, sample_id, table_name, record_id, field_name, old_value, new_value, reason)
                VALUES (1, 23, 'density', 99, 'humidity', '40', '50', 'Existing request')""")
            migration = (
                Path(__file__).resolve().parents[1] / "Database" / "migrations"
                / "020_mix_batch_change_requests.sql"
            ).read_text(encoding="utf-8")
            cursor.execute(migration)
            cursor.execute("ALTER TABLE change_requests ADD COLUMN sample_product_context jsonb")
            cursor.execute("INSERT INTO users VALUES (1, 'Existing'), (3, 'Requester'), (5, 'Reviewer')")
            cursor.execute("INSERT INTO products VALUES (12, 'A'), (13, 'B')")
            cursor.execute("""INSERT INTO mix_batches VALUES
                (41, 'LOT', 12, '2026-12-01', 100, NULL, 2, 2300, NULL, 1.5, 3.5, 101.5)""")
        self.connection.commit()

        class TempConnection:
            def cursor(inner_self, *args, **kwargs):
                return self.connection.cursor(*args, **kwargs)

            def commit(inner_self):
                self.connection.commit()

            def rollback(inner_self):
                self.connection.rollback()

            def close(inner_self):
                pass

        wrapper = TempConnection()
        for module in ("repositories.change_request_repository", "repositories.samples_repository"):
            connection_patch = patch(f"{module}.get_connection", return_value=wrapper)
            connection_patch.start()
            self.addCleanup(connection_patch.stop)
        self.repository = ChangeRequestRepository()
        notifications = Mock()
        notifications.get_other_users.return_value = []
        self.service = ChangeRequestService(self.repository, notifications)
        self.form = {
            "request_type": "mix_batch", "mix_product_id": "12", "mix_batch_id": "41",
            "mix_field_name": "initial_weight_kg", "mix_new_value": "=60+50", "reason": "Correct",
        }

    def test_approval_persists_totals_and_audit(self):
        request_id = self.service.create_request(self.form, 3)
        pending = [row for row in self.service.get_pending_requests(5) if row["change_request_id"] == request_id]
        self.assertEqual(pending[0]["batch_nr"], "LOT")
        self.assertEqual(pending[0]["test_label"], "Mix-batch")
        self.assertEqual(len(pending[0]["mix_context"]["preview"]), 3)
        own = self.service.get_requests_by_user(3)
        self.assertEqual(own[0]["change_request_id"], request_id)
        self.service.approve_request(request_id, 5)
        with self.connection.cursor() as cursor:
            cursor.execute("""SELECT initial_weight_kg, initial_weight_expression,
                              vtmo_kg, total_vtmo_kg, new_total_weight_kg FROM mix_batches""")
            self.assertEqual(cursor.fetchone(), (110, "=60+50", Decimal("1.5"), Decimal("3.5"), Decimal("111.5")))
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "approved")
            cursor.execute("SELECT new_values->>'initial_weight_expression' FROM audit_log")
            self.assertEqual(cursor.fetchone()[0], "=60+50")

    def test_product_link_and_stale_preview_prevent_approval(self):
        product_request = self.service.create_request(
            {**self.form, "mix_field_name": "product_id", "mix_new_value": "13"}, 3
        )
        SampleRepository().add_sample(Samples("LOT A", date(2026, 12, 1), 12, False, "", 41))
        with self.assertRaisesRegex(ValueError, "testbatches"):
            self.service.approve_request(product_request, 5)
        weight_request = self.service.create_request(self.form, 3)
        with self.connection.cursor() as cursor:
            cursor.execute("UPDATE mix_batches SET moisture_ppm=2400 WHERE mix_batch_id=41")
        self.connection.commit()
        with self.assertRaisesRegex(ValueError, "inmiddels gewijzigd"):
            self.service.approve_request(weight_request, 5)
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT status FROM change_requests WHERE table_name='mix_batches' ORDER BY change_request_id")
            self.assertEqual(cursor.fetchall(), [("pending",), ("pending",)])
            cursor.execute("SELECT COUNT(*) FROM audit_log")
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_existing_request_survives_migration_and_every_field_can_be_approved(self):
        examples = (
            ("batch_nr", "NEW", "NEW"),
            ("product_id", "13", 13),
            ("mix_date", "2026-12-02", date(2026, 12, 2)),
            ("initial_weight_kg", "=0,1+0.2", Decimal("0.3")),
            ("initial_vtmo_kg", "3", Decimal("3")),
            ("moisture_ppm", "2400", Decimal("2400")),
            ("remark", "Corrected", "Corrected"),
        )
        current_product = "12"
        for field, raw, expected in examples:
            with self.subTest(field=field):
                request_id = self.service.create_request({
                    **self.form, "mix_product_id": current_product,
                    "mix_field_name": field, "mix_new_value": raw,
                }, 3)
                self.service.approve_request(request_id, 5)
                with self.connection.cursor() as cursor:
                    from psycopg2 import sql
                    cursor.execute(
                        sql.SQL("SELECT {} FROM mix_batches WHERE mix_batch_id=41").format(
                            sql.Identifier(field)
                        )
                    )
                    self.assertEqual(cursor.fetchone()[0], expected)
                if field == "product_id":
                    current_product = "13"
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT sample_id, mix_batch_id, mix_context FROM change_requests WHERE table_name='density'")
            self.assertEqual(cursor.fetchone(), (23, None, None))
            cursor.execute("SELECT COUNT(*) FROM audit_log")
            self.assertEqual(cursor.fetchone()[0], len(examples))

    def test_duplicate_batch_number_at_approval_rolls_back(self):
        request_id = self.service.create_request({
            **self.form, "mix_field_name": "batch_nr", "mix_new_value": "OTHER"
        }, 3)
        with self.connection.cursor() as cursor:
            cursor.execute("""INSERT INTO mix_batches VALUES
                (42, 'OTHER', 12, '2026-12-01', 100, NULL, 2, 2300, NULL, 1.5, 3.5, 101.5)""")
        self.connection.commit()
        with self.assertRaisesRegex(ValueError, "bestaat al"):
            self.service.approve_request(request_id, 5)
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "pending")
            cursor.execute("SELECT batch_nr FROM mix_batches WHERE mix_batch_id=41")
            self.assertEqual(cursor.fetchone()[0], "LOT")

    def test_failed_audit_rolls_back_mix_change_and_request_status(self):
        from psycopg2.errors import CheckViolation

        request_id = self.service.create_request(self.form, 3)
        with self.connection.cursor() as cursor:
            cursor.execute("ALTER TABLE audit_log ADD CONSTRAINT reject_audit CHECK (false)")
        self.connection.commit()
        with self.assertRaises(CheckViolation):
            self.service.approve_request(request_id, 5)
        with self.connection.cursor() as cursor:
            cursor.execute("SELECT initial_weight_kg, initial_weight_expression FROM mix_batches WHERE mix_batch_id=41")
            self.assertEqual(cursor.fetchone(), (100, None))
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "pending")


@unittest.skipUnless(os.environ.get("ELN_TEMP_POSTGRES_TESTS") == "1", "Optional PostgreSQL isolated-schema test")
class MixChangeConcurrencyTests(unittest.TestCase):
    def test_product_approval_serializes_with_sample_registration(self):
        import database
        from psycopg2 import sql

        schema = "eln_mix_change_test_" + uuid.uuid4().hex
        setup = database.get_connection()
        try:
            with setup.cursor() as cursor:
                cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            setup.commit()
        except Exception:
            setup.close()
            raise

        def cleanup():
            try:
                setup.rollback()
                with setup.cursor() as cursor:
                    tables = sql.SQL(", ").join(
                        sql.SQL("{}.{}").format(sql.Identifier(schema), sql.Identifier(name))
                        for name in ("change_requests", "audit_log", "samples", "mix_batches", "products")
                    )
                    cursor.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(tables))
                    cursor.execute(sql.SQL("DROP SCHEMA {}").format(sql.Identifier(schema)))
                setup.commit()
            finally:
                setup.close()

        self.addCleanup(cleanup)
        with setup.cursor() as cursor:
            cursor.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
            cursor.execute("CREATE TABLE products (product_id integer primary key, product_name text)")
            cursor.execute("""CREATE TABLE mix_batches (
                mix_batch_id integer primary key, batch_nr text unique, product_id integer,
                mix_date date, initial_weight_kg numeric, initial_weight_expression text,
                initial_vtmo_kg numeric, moisture_ppm numeric, remark text, vtmo_kg numeric,
                total_vtmo_kg numeric, new_total_weight_kg numeric
            )""")
            cursor.execute("""CREATE TABLE samples (
                sample_id serial primary key, batch_nr text, prod_date date, product_id integer,
                batch_sequence integer, after_storage_required boolean, remark text, mix_batch_id integer
            )""")
            cursor.execute("""CREATE TABLE change_requests (
                change_request_id serial primary key, requested_by integer, sample_id integer,
                table_name text, record_id integer, field_name text, old_value text, new_value text,
                reason text, status text default 'pending', requested_at timestamp default current_timestamp,
                reviewed_by integer, reviewed_at timestamp, review_comment text, mix_batch_id integer,
                mix_context jsonb, sample_product_context jsonb
            )""")
            cursor.execute("""CREATE TABLE audit_log (
                table_name text, record_id integer, changed_by integer, changed_at timestamp,
                old_values jsonb, new_values jsonb, reason text
            )""")
            cursor.execute("INSERT INTO products VALUES (12, 'A'), (13, 'B')")
            cursor.execute("""INSERT INTO mix_batches VALUES
                (41, 'LOT', 12, '2026-12-01', 100, NULL, 2, 2300, NULL, 1.5, 3.5, 101.5)""")
        setup.commit()

        locked = threading.Event()
        link_started = threading.Event()
        release = threading.Event()

        class CursorProxy:
            def __init__(self, cursor):
                self.cursor = cursor

            def execute(self, query, parameters=None):
                if (threading.current_thread().name.startswith("link")
                        and isinstance(query, str) and query.startswith("SELECT product_id FROM mix_batches")
                        and "FOR UPDATE" in query):
                    link_started.set()
                result = self.cursor.execute(query, parameters)
                if (threading.current_thread().name.startswith("approve")
                        and isinstance(query, str)
                        and query.startswith("SELECT * FROM mix_batches")
                        and "FOR UPDATE" in query):
                    locked.set()
                    if not release.wait(10):
                        raise RuntimeError("Approval lock was not released by the test.")
                return result

            def __getattr__(self, name):
                return getattr(self.cursor, name)

        class ConnectionProxy:
            def __init__(self, connection):
                self.connection = connection

            def cursor(self, *args, **kwargs):
                return CursorProxy(self.connection.cursor(*args, **kwargs))

            def __getattr__(self, name):
                return getattr(self.connection, name)

        def connection_factory():
            connection = database.get_connection()
            with connection.cursor() as cursor:
                cursor.execute(sql.SQL("SET search_path TO {}, pg_catalog").format(sql.Identifier(schema)))
                cursor.execute("SET lock_timeout = '8s'")
            connection.commit()
            return ConnectionProxy(connection)

        notifications = Mock()
        notifications.get_other_users.return_value = []
        service = ChangeRequestService(ChangeRequestRepository(), notifications)
        form = {
            "request_type": "mix_batch", "mix_product_id": "12", "mix_batch_id": "41",
            "mix_field_name": "product_id", "mix_new_value": "13", "reason": "Correction",
        }
        with patch("repositories.change_request_repository.get_connection", side_effect=connection_factory), patch(
            "repositories.samples_repository.get_connection", side_effect=connection_factory
        ):
            request_id = service.create_request(form, 3)
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="approve") as approvals, ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="link"
            ) as registrations:
                approval = approvals.submit(service.approve_request, request_id, 5)
                try:
                    self.assertTrue(locked.wait(10), "Approval did not lock the mix-batch")
                    link = registrations.submit(
                        SampleRepository().add_sample,
                        Samples("LOT A", date(2026, 12, 1), 12, False, "", 41), 1
                    )
                    self.assertTrue(link_started.wait(10), "Sample registration did not attempt the lock")
                    time.sleep(0.3)
                    self.assertFalse(link.done(), "Sample link did not wait for the mix-batch lock")
                finally:
                    release.set()
                approval.result(timeout=10)
                with self.assertRaisesRegex(ValueError, "hoort niet meer"):
                    link.result(timeout=10)
        with setup.cursor() as cursor:
            cursor.execute("SELECT product_id FROM mix_batches WHERE mix_batch_id=41")
            self.assertEqual(cursor.fetchone()[0], 13)
            cursor.execute("SELECT count(*) FROM samples")
            self.assertEqual(cursor.fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
