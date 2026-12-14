import sqlite3
import unittest
from datetime import date
from html.parser import HTMLParser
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

    def test_recent_batches_show_after_storage_requirement_in_last_column(self):
        import app as app_module

        database = sqlite3.connect(":memory:")
        self.addCleanup(database.close)
        database.row_factory = sqlite3.Row
        database.executescript(
            """
            CREATE TABLE products (product_id INTEGER, product_name TEXT);
            CREATE TABLE samples (
                sample_id INTEGER, batch_nr TEXT, prod_date DATE,
                product_id INTEGER, after_storage_required BOOLEAN
            );
            INSERT INTO products VALUES (12, 'Standard');
            INSERT INTO samples VALUES
                (1, 'B-YES', '2026-01-01', 12, 1),
                (2, 'B-NO', '2026-01-02', 12, 0),
                (3, 'B-NULL', '2026-01-03', 12, NULL);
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
                ["Batch", "Product", "Productie Datum", "After storage vereist"],
                ["B-NULL", "Standard", "03-01-2026", ""],
                ["B-NO", "Standard", "02-01-2026", ""],
                ["B-YES", "Standard", "01-01-2026", "✓"],
            ]
        )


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
