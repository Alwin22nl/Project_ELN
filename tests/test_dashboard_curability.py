import os
import unittest
from datetime import datetime
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from repositories.dashboard_repository import DashboardRepository
from tests.auth_test_helpers import mock_active_user_access


class DashboardCurabilityDisplayTests(unittest.TestCase):
    def test_preparation_tasks_are_shown_in_the_dashboard_card(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={"curability": [{
                "batch_nr": "READY-1 AS",
                "prod_date": datetime(2026, 12, 1),
                "action": "Inzetten"
            }]}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"
            response = client.get("/")

        self.assertIn(b'href="/test/curability">Uitharding in Diepte</a>', response.data)
        self.assertIn(b"READY-1 AS", response.data)
        self.assertIn(b"Inzetten", response.data)

    def test_empty_task_card_does_not_hide_separate_agenda(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={
                "curability": [],
                "curability_schedule": [{
                    "batch_nr": "AGENDA-1",
                    "prod_date": datetime(2026, 12, 1),
                    "due_time": datetime(2026, 12, 8, 14),
                    "action": "7d sample Uithalen"
                }]
            }
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"
            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'href="/test/curability">Uitharding in Diepte</a>', response.data)
        self.assertIn(b"AGENDA-1", response.data)
        self.assertIn(b"7d sample Uithalen", response.data)


@unittest.skipUnless(
    os.environ.get("ELN_TEMP_POSTGRES_TESTS") == "1",
    "Optional PostgreSQL temporary-table tests"
)
class DashboardCurabilityPostgresTests(unittest.TestCase):
    def test_initial_and_afterstorage_preparation_filtered_before_limit(self):
        import database

        connection = database.get_connection()
        self.addCleanup(connection.close)
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO pg_temp, pg_catalog")
            cursor.execute("CREATE TEMP TABLE products (product_id integer, product_name text)")
            cursor.execute("""CREATE TEMP TABLE samples (
                sample_id integer, batch_nr text, prod_date date, product_id integer
            )""")
            cursor.execute("""CREATE TEMP TABLE product_test_requirements (
                product_id integer, test_type_id integer
            )""")
            cursor.execute("""CREATE TEMP TABLE curability_preparation (
                sample_id integer, afterstorage_id integer, prepared_date timestamp,
                removed_24h_at timestamp, removed_7d_at timestamp
            )""")
            cursor.execute("""CREATE TEMP TABLE curability (
                sample_id integer, afterstorage_id integer, day_1 numeric, day_7 numeric
            )""")
            cursor.execute("""CREATE TEMP TABLE after_storage (
                sample_id integer, afterstorage_id integer, removed_from_oven timestamp
            )""")
            cursor.execute("INSERT INTO products VALUES (1, 'Initial'), (2, 'Afterstorage')")
            cursor.execute("INSERT INTO product_test_requirements VALUES (1, 2)")
            cursor.execute("""INSERT INTO samples
                SELECT n, 'MEASURE-' || n, CURRENT_DATE - 40, 1
                FROM generate_series(1, 30) AS n""")
            cursor.execute("""INSERT INTO curability_preparation
                SELECT n, NULL, NOW() - INTERVAL '20 days', NOW(), NOW()
                FROM generate_series(1, 30) AS n""")
            cursor.execute("""INSERT INTO samples VALUES
                (31, 'PREP-1', CURRENT_DATE - 10, 1),
                (32, 'PREP-2', CURRENT_DATE - 9, 1),
                (33, 'AS-PREP', CURRENT_DATE - 8, 2),
                (34, 'AS-MEASURE', CURRENT_DATE - 8, 2)""")
            cursor.execute("""INSERT INTO after_storage VALUES
                (33, 133, NOW()), (34, 134, NOW())""")
            cursor.execute("""INSERT INTO curability_preparation
                VALUES (34, 134, NOW() - INTERVAL '20 days', NOW(), NOW())""")
        connection.commit()

        repository = DashboardRepository()
        with database.get_dict_cursor(connection) as cursor:
            rows = repository.get_curability_tasks(cursor)
            self.assertEqual(
                [(row["batch_nr"], row["action"]) for row in rows],
                [("PREP-1", "Inzetten"), ("PREP-2", "Inzetten"),
                 ("AS-PREP AS", "Inzetten")]
            )
            cursor.execute("DELETE FROM samples WHERE sample_id IN (31, 32, 33)")
            self.assertEqual(repository.get_curability_tasks(cursor), [])


if __name__ == "__main__":
    unittest.main()
