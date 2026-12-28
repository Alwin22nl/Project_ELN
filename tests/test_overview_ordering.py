import re
import sqlite3
import unittest
from datetime import date
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from repositories.overview_repository import OverviewRepository
from tests.auth_test_helpers import mock_active_user_access


class _SQLiteCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, params=()):
        params = tuple(value.isoformat() if isinstance(value, date) else value for value in params)
        self.cursor.execute(query.replace("%s", "?"), params)

    def fetchall(self):
        rows = [dict(row) for row in self.cursor.fetchall()]
        for row in rows:
            if "prod_date" in row:
                row["prod_date"] = date.fromisoformat(row["prod_date"])
        return rows

    def close(self):
        self.cursor.close()


class OverviewOrderingTests(unittest.TestCase):
    def setUp(self):
        self.database = sqlite3.connect(":memory:")
        self.addCleanup(self.database.close)
        self.database.row_factory = sqlite3.Row
        self.database.executescript(
            """
            CREATE TABLE products (product_id INTEGER, product_name TEXT);
            CREATE TABLE product_test_requirements (product_id INTEGER, test_type_id INTEGER);
            CREATE TABLE samples (
                sample_id INTEGER, batch_nr TEXT, prod_date TEXT, product_id INTEGER
            );
            CREATE TABLE after_storage (sample_id INTEGER, afterstorage_id INTEGER);
            CREATE TABLE rheology (
                sample_id INTEGER, afterstorage_id INTEGER, yield_stress REAL, vis_at_10 REAL
            );
            CREATE TABLE initial_tack (sample_id INTEGER, initial_tack REAL);
            CREATE TABLE skinformation (
                sample_id INTEGER, afterstorage_id INTEGER,
                tack_free_time REAL, skinformation_time REAL
            );
            CREATE TABLE curability (
                sample_id INTEGER, afterstorage_id INTEGER, day_1 REAL, day_7 REAL
            );
            CREATE TABLE shore_a (sample_id INTEGER, shore_a_avg REAL);
            CREATE TABLE density (sample_id INTEGER, density_product REAL);
            CREATE TABLE adhesion (sample_id INTEGER);
            CREATE TABLE epdm_adhesion (sample_id INTEGER);
            CREATE TABLE tensile_specimen (
                sample_id INTEGER, t_max REAL, e_max REAL, remark TEXT
            );
            INSERT INTO products VALUES (1, 'Product A'), (2, 'Product B');
            INSERT INTO samples VALUES
                (1, 'LATE', '2026-03-01', 1),
                (2, 'EARLY', '2026-01-10', 1),
                (4, 'SAME-B', '2026-02-01', 1),
                (3, 'SAME-A', '2026-02-01', 1),
                (5, 'OTHER', '2025-01-01', 2);
            """
        )
        self.connection_patch = patch(
            "repositories.overview_repository.get_connection", return_value=Mock()
        )
        self.cursor_patch = patch(
            "repositories.overview_repository.get_dict_cursor",
            side_effect=lambda connection: _SQLiteCursor(self.database.cursor())
        )
        self.connection_patch.start()
        self.cursor_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.cursor_patch.stop)

    def test_repository_orders_by_production_date_and_sample_id(self):
        repository = OverviewRepository()
        rows = repository.get_results(product_id=1)
        self.assertEqual([row["batch_nr"] for row in rows], ["EARLY", "SAME-A", "SAME-B", "LATE"])

        rows = repository.get_results(product_id=1, date_from=date(2026, 2, 1))
        self.assertEqual([row["batch_nr"] for row in rows], ["SAME-A", "SAME-B", "LATE"])

    def test_curability_values_and_averages_include_three_decimals(self):
        import app as app_module

        self.database.executescript(
            """
            INSERT INTO product_test_requirements VALUES (1, 2), (1, 4);
            INSERT INTO after_storage VALUES (2, 22), (3, 33);
            INSERT INTO curability VALUES
                (2, NULL, 1, 1.2), (3, NULL, 0, 1.23456),
                (2, 22, 2.5, NULL), (3, 33, 0, 3.45678);
            INSERT INTO density VALUES (2, 9.5);
            """
        )
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ), patch(
            "services.notifications_service.NotificationsService.has_active_notifications",
            return_value=False,
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            response = client.get("/overview?product_id=1")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        table = re.search(r'<table class="nice-table">(.*?)</table>', html, re.DOTALL).group(1)
        rows = re.findall(r"<tr(?:\s[^>]*)?>(.*?)</tr>", table, re.DOTALL)
        cells = [
            [re.sub(r"<[^>]*>", "", cell).strip()
             for cell in re.findall(r"<td(?:\s[^>]*)?>(.*?)</td>", row, re.DOTALL)]
            for row in rows[1:]
        ]
        self.assertEqual(
            cells[0], ["Average", "", "0,500", "1,217", "9.5", "1,250", "3,457"]
        )
        self.assertEqual(
            cells[1], ["EARLY", "10-01-2026", "1,000", "1,200", "9.5", "2,500", ""]
        )
        self.assertEqual(
            cells[2], ["SAME-A", "01-02-2026", "0,000", "1,235", "", "0,000", "3,457"]
        )
        self.assertEqual(cells[3][2:], ["", "", "", "", ""])

    def test_filtered_page_keeps_average_before_chronological_batches(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/overview?product_id=1&prod_date_from=01-02-2026")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertNotIn("EARLY", html)
        self.assertLess(html.index("Average"), html.index("SAME-A"))
        self.assertLess(html.index("SAME-A"), html.index("SAME-B"))
        self.assertLess(html.index("SAME-B"), html.index("LATE"))


if __name__ == "__main__":
    unittest.main()
