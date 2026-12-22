import sqlite3
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from repositories.batch_search_repository import BatchSearchRepository
from services.batch_search_service import AmbiguousMixBatchError, BatchSearchService
from tests.auth_test_helpers import mock_active_user_access


class SQLiteCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, parameters=()):
        if "sample_id = ANY(%s)" in query:
            sample_ids = parameters[0]
            placeholders = ", ".join("%s" for _ in sample_ids)
            query = query.replace("sample_id = ANY(%s)", f"sample_id IN ({placeholders})")
            parameters = tuple(sample_ids)
        self.cursor.execute(query.replace("%s", "?").replace("ILIKE", "LIKE"), parameters)

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def close(self):
        self.cursor.close()


class BatchSearchRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.database = sqlite3.connect(":memory:")
        self.addCleanup(self.database.close)
        self.database.row_factory = sqlite3.Row
        self.database.executescript(
            """
            CREATE TABLE products (product_id INTEGER, product_name TEXT);
            CREATE TABLE mix_batches (
                mix_batch_id INTEGER, batch_nr TEXT, mix_date TEXT,
                product_id INTEGER, moisture_ppm NUMERIC, remark TEXT,
                initial_weight_kg NUMERIC, initial_weight_expression TEXT
            );
            CREATE TABLE samples (
                sample_id INTEGER, batch_nr TEXT, prod_date TEXT,
                product_id INTEGER, remark TEXT, mix_batch_id INTEGER
            );
            CREATE TABLE product_test_requirements (product_id INTEGER, test_type_id INTEGER);
            CREATE TABLE curability (
                sample_id INTEGER, afterstorage_id INTEGER, day_1 NUMERIC, day_7 NUMERIC
            );
            INSERT INTO products VALUES (1, 'Product A');
            INSERT INTO product_test_requirements VALUES (1, 2);
            INSERT INTO mix_batches VALUES
                (1, 'LOT', '2026-01-01', 1, 0, 'Mix remark', 1844, '=860+956+28'),
                (2, 'LOT%', '2026-01-01', 1, 50, NULL, 42, NULL);
            INSERT INTO samples VALUES
                (1, 'LOT A', '2026-01-01', 1, NULL, NULL),
                (2, 'OTHER', '2026-01-02', 1, 'Sample remark', 1),
                (3, 'LOT B', '2026-01-03', 1, NULL, 1),
                (4, 'LOT C', '2026-01-04', 1, NULL, 2);
            INSERT INTO curability VALUES
                (1, NULL, 100, 100),
                (2, NULL, 4, 10),
                (3, NULL, 8, 14),
                (4, NULL, 1000, 1000);
            """
        )
        connection_patch = patch(
            "repositories.batch_search_repository.get_connection", return_value=Mock()
        )
        cursor_patch = patch(
            "repositories.batch_search_repository.get_dict_cursor",
            side_effect=lambda connection: SQLiteCursor(self.database.cursor()),
        )
        connection_patch.start()
        cursor_patch.start()
        self.addCleanup(connection_patch.stop)
        self.addCleanup(cursor_patch.stop)
        self.repository = BatchSearchRepository()

    def test_mix_lookup_is_case_insensitive_and_treats_wildcards_literally(self):
        matches = self.repository.get_mix_batches("lot")
        self.assertEqual([row["mix_batch_id"] for row in matches], [1])
        self.assertEqual(matches[0]["moisture_ppm"], 0)
        self.assertEqual(matches[0]["initial_weight_kg"], 1844)
        self.assertEqual(matches[0]["initial_weight_expression"], "=860+956+28")
        self.assertEqual(
            [row["mix_batch_id"] for row in self.repository.get_mix_batches("LOT%")],
            [2],
        )

        self.database.execute(
            "INSERT INTO mix_batches VALUES (3, 'lot', '2026-01-01', 1, 20, NULL, 10, NULL)"
        )
        self.assertEqual(len(self.repository.get_mix_batches("LOT")), 2)

    def test_linked_sample_selection_and_legacy_prefix_selection(self):
        linked = self.repository.get_batch_group("LOT", mix_batch_id=1)
        self.assertEqual([row["batch_nr"] for row in linked], ["OTHER", "LOT B"])
        legacy = self.repository.get_batch_group("LOT")
        self.assertEqual(
            [row["batch_nr"] for row in legacy], ["LOT A", "LOT B", "LOT C"]
        )

    def test_real_queries_aggregate_only_linked_samples(self):
        summary, batches, results, remarks = BatchSearchService(
            self.repository
        ).search_batch("LOT")

        self.assertEqual(summary["mix_batch"]["moisture_ppm"], 0)
        self.assertEqual([batch["batch_nr"] for batch in batches], ["OTHER", "LOT B"])
        self.assertEqual(results[0]["values"], {"24h": 6.0, "7d": 12.0})
        self.assertEqual(remarks[0]["remark"], "Sample remark")


def mix_batch(remark="Mix remark", moisture=Decimal("1250"), expression="=860+956+28"):
    return {
        "mix_batch_id": 41,
        "batch_nr": "LOT",
        "mix_date": date(2026, 1, 1),
        "product_id": 1,
        "product_name": "Product A",
        "moisture_ppm": moisture,
        "initial_weight_kg": Decimal("1844"),
        "initial_weight_expression": expression,
        "remark": remark,
    }


def sample(sample_id, batch_nr, remark=None):
    return {
        "sample_id": sample_id,
        "batch_nr": batch_nr,
        "prod_date": date(2026, 1, 2),
        "product_id": 1,
        "product_name": "Product A",
        "remark": remark,
    }


class BatchSearchMixServiceTests(unittest.TestCase):
    def test_linked_samples_keep_averages_and_per_sample_adhesion(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [mix_batch()]
        repository.get_batch_group.return_value = [
            sample(1, "OTHER", "Sample remark"), sample(2, "LOT B")
        ]
        repository.get_required_tests.return_value = [2, 6]
        repository.get_curability.side_effect = lambda ids, afterstorage: (
            [] if afterstorage else [
                {"sample_id": 1, "day_1": 4, "day_7": 10},
                {"sample_id": 2, "day_1": 8, "day_7": 14},
            ]
        )
        fields = (
            "rubber", "copper", "wood", "aluminium", "aluminium_anod",
            "lead", "rvs", "concrete", "glass", "pvc", "pmma", "pc",
        )
        repository.get_adhesion.return_value = [
            {"sample_id": sample_id, **dict.fromkeys(fields, "pass")}
            for sample_id in (1, 2)
        ]

        summary, batches, results, remarks = BatchSearchService(repository).search_batch("LOT")

        repository.get_batch_group.assert_called_once_with("LOT", mix_batch_id=41)
        repository.get_curability.assert_any_call([1, 2], afterstorage=False)
        self.assertEqual(summary["mix_batch"]["moisture_ppm"], Decimal("1250"))
        self.assertEqual([batch["batch_nr"] for batch in batches], ["OTHER", "LOT B"])
        self.assertEqual(results[0]["test_name"], "Curability")
        self.assertEqual(results[0]["values"], {"24h": 6.0, "7d": 12.0})
        self.assertEqual(
            [result["test_name"] for result in results[1:]],
            ["Adhesion - OTHER", "Adhesion - LOT B"],
        )
        self.assertEqual([item["remark"] for item in remarks], ["Sample remark"])

    def test_mix_without_samples_is_still_returned(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [mix_batch(moisture=Decimal("0"))]
        repository.get_batch_group.return_value = []

        summary, batches, results, remarks = BatchSearchService(repository).search_batch("lot")

        self.assertEqual(summary["batch_nr"], "LOT")
        self.assertEqual(summary["mix_batch"]["moisture_ppm"], Decimal("0"))
        self.assertEqual((batches, results, remarks), ([], [], []))
        repository.get_batch_group.assert_called_once_with("lot", mix_batch_id=41)
        repository.get_required_tests.assert_not_called()

    def test_missing_mix_preserves_existing_sample_search(self):
        repository = Mock()
        repository.get_mix_batches.return_value = []
        repository.get_batch_group.return_value = [sample(1, "OLD A", "Old remark")]
        repository.get_required_tests.return_value = []

        summary, batches, results, remarks = BatchSearchService(repository).search_batch("OLD")

        repository.get_batch_group.assert_called_once_with("OLD")
        self.assertNotIn("mix_batch", summary)
        self.assertEqual(batches[0]["batch_nr"], "OLD A")
        self.assertEqual(results, [])
        self.assertEqual(remarks[0]["remark"], "Old remark")

    def test_ambiguous_mix_is_not_selected(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [mix_batch(), mix_batch()]
        with self.assertRaises(AmbiguousMixBatchError):
            BatchSearchService(repository).search_batch("LOT")
        repository.get_batch_group.assert_not_called()


class BatchSearchMixPageTests(unittest.TestCase):
    def post_search(self, repository, batch_nr="LOT"):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ), patch(
            "routes.batch_search.service", BatchSearchService(repository)
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            return client.post("/batch_search", data={"batch_nr": batch_nr})

    def test_curability_averages_use_three_decimals_for_both_stages(self):
        repository = Mock()
        repository.get_mix_batches.return_value = []
        repository.get_batch_group.return_value = [sample(1, "LOT A")]
        repository.get_required_tests.return_value = [2, 4]
        repository.get_curability.side_effect = lambda ids, afterstorage: (
            [{"day_1": 0, "day_7": 1.23456}]
            if afterstorage else [{"day_1": 1.2, "day_7": None}]
        )
        repository.get_density.return_value = [{"density_product": 1.5}]

        response = self.post_search(repository)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertRegex(html, r"<strong>24h:</strong>\s*1,200")
        self.assertRegex(html, r"<strong>24h:</strong>\s*0,000")
        self.assertRegex(html, r"<strong>7d:</strong>\s*1,235")
        self.assertRegex(html, r"<strong>7d:</strong>\s*-")
        self.assertRegex(html, r"<strong>Density:</strong>\s*1\.5")

    def test_mix_only_shows_zero_moisture_and_escaped_remark(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [
            mix_batch(remark="First line\n<script>bad</script>", moisture=Decimal("0"))
        ]
        repository.get_batch_group.return_value = []

        response = self.post_search(repository)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("0 ppm", html)
        self.assertIn("=860+956+28", html)
        self.assertIn("1844 kg", html)
        self.assertIn("First line", html)
        self.assertIn("&lt;script&gt;bad&lt;/script&gt;", html)
        self.assertIn("Geen testresultaten gevonden.", html)

    def test_optional_mix_remark_is_hidden_and_sample_remark_is_preserved(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [mix_batch(remark=None, expression=None)]
        repository.get_batch_group.return_value = [sample(1, "LOT A", "Sample remark")]
        repository.get_required_tests.return_value = []

        html = self.post_search(repository).get_data(as_text=True)
        self.assertIn("1250 ppm", html)
        self.assertIn("1844 kg", html)
        self.assertIn("Niet beschikbaar", html)
        self.assertNotIn("Mix-batch opmerking:", html)
        self.assertIn("Sample remark", html)

    def test_expression_is_escaped_in_search_results(self):
        repository = Mock()
        repository.get_mix_batches.return_value = [mix_batch(expression="<script>bad</script>")]
        repository.get_batch_group.return_value = []

        html = self.post_search(repository).get_data(as_text=True)
        self.assertIn("&lt;script&gt;bad&lt;/script&gt;", html)
        self.assertNotIn("<script>bad</script>", html)

    def test_legacy_search_and_ambiguous_mix_error(self):
        repository = Mock()
        repository.get_mix_batches.return_value = []
        repository.get_batch_group.return_value = [sample(1, "OLD A", "Old remark")]
        repository.get_required_tests.return_value = []
        html = self.post_search(repository, "OLD").get_data(as_text=True)
        self.assertIn("OLD A", html)
        self.assertIn("Old remark", html)
        self.assertNotIn("Vochtgehalte:", html)

        repository.get_mix_batches.return_value = [mix_batch(), mix_batch()]
        html = self.post_search(repository).get_data(as_text=True)
        self.assertIn("Neem contact op met de beheerder.", html)


if __name__ == "__main__":
    unittest.main()
