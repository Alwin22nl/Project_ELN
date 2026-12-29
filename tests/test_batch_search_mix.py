import re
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
        if "ANY(%s)" in query:
            flattened = []
            params = iter(parameters)
            def replace_parameter(match):
                value = next(params)
                if match.group(0) == "%s":
                    flattened.append(value)
                    return "?"
                flattened.extend(value)
                return "IN (" + ", ".join("?" for _ in value) + ")"
            query = re.sub(r"=\s*ANY\(%s\)|%s", replace_parameter, query)
            parameters = flattened
        query = re.sub(r"::(?:integer|boolean)", "", query, flags=re.IGNORECASE)
        self.cursor.execute(query.replace("%s", "?").replace("ILIKE", "LIKE"), parameters)

    def fetchall(self):
        return [dict(row) for row in self.cursor.fetchall()]

    def fetchone(self):
        return dict(self.cursor.fetchone())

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
            ALTER TABLE samples ADD COLUMN batch_sequence INTEGER DEFAULT 1;
            ALTER TABLE samples ADD COLUMN use_updated_test_eligibility BOOLEAN DEFAULT 1;
            ALTER TABLE samples ADD COLUMN after_storage_required BOOLEAN DEFAULT 0;
            ALTER TABLE product_test_requirements ADD COLUMN frequency INTEGER DEFAULT 1;
            ALTER TABLE curability ADD COLUMN temp_day1 TEXT;
            ALTER TABLE curability ADD COLUMN rh_day1 TEXT;
            ALTER TABLE curability ADD COLUMN temp_day7 TEXT;
            ALTER TABLE curability ADD COLUMN rh_day7 TEXT;
            CREATE TABLE after_storage (sample_id INTEGER, afterstorage_id INTEGER, placed_in_oven_at TEXT, removed_from_oven TEXT);
            CREATE TABLE rheology (sample_id INTEGER, afterstorage_id INTEGER, yield_stress NUMERIC, vis_at_1 NUMERIC, vis_at_5 NUMERIC, vis_at_10 NUMERIC, humidity NUMERIC);
            CREATE TABLE shore_a (sample_id INTEGER, shore_a_1 NUMERIC, shore_a_2 NUMERIC, shore_a_3 NUMERIC, shore_a_avg NUMERIC, temperature NUMERIC, humidity NUMERIC);
            CREATE TABLE density (sample_id INTEGER, density_product NUMERIC, vessel_empty NUMERIC, vessel_full NUMERIC);
            CREATE TABLE tensile_specimen (sample_id INTEGER, specimen_id INTEGER, specimen_no INTEGER, t_max NUMERIC, e_max NUMERIC, t_50 NUMERIC, t_100 NUMERIC);
            CREATE TABLE tensile_strength (sample_id INTEGER);
            CREATE TABLE adhesion (sample_id INTEGER, rubber NUMERIC, copper NUMERIC, wood NUMERIC, aluminium NUMERIC, aluminium_anod NUMERIC, lead NUMERIC, rvs NUMERIC, concrete NUMERIC, glass NUMERIC, pvc NUMERIC, pmma NUMERIC, pc NUMERIC);
            CREATE TABLE epdm_adhesion (sample_id INTEGER, europees NUMERIC, trc NUMERIC, carlisle NUMERIC, rubber NUMERIC, copper NUMERIC, wood NUMERIC, aluminium NUMERIC, aluminium_anod NUMERIC, lead NUMERIC, rvs NUMERIC, concrete NUMERIC, glass NUMERIC, pvc NUMERIC, pmma NUMERIC, pc NUMERIC);
            CREATE TABLE initial_tack (sample_id INTEGER, initial_tack NUMERIC, area NUMERIC, area_weight NUMERIC, added_weight NUMERIC, humidity NUMERIC);
            CREATE TABLE skinformation (sample_id INTEGER, afterstorage_id INTEGER, skinformation_time NUMERIC, tack_free_time NUMERIC, temp_skinformation_time NUMERIC, rh_skinformation_time NUMERIC, temp_tack_free_time NUMERIC, rh_tack_free_time NUMERIC);
            CREATE TABLE shore_a_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE tensile_strength_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE adhesion_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE epdm_adhesion_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE curability_preparation (curability_preparation_id INTEGER, sample_id INTEGER, afterstorage_id INTEGER, prepared_date TEXT);
            CREATE TABLE curability_stage_attempt (curability_preparation_id INTEGER, stage TEXT, failed_at TEXT, discarded_at TEXT, removed_at TEXT);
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

    def test_status_query_detects_partial_values_and_stage_readiness(self):
        self.database.execute("UPDATE curability SET temp_day1='20', rh_day1=' ', temp_day7='20', rh_day7='50' WHERE sample_id=2")
        self.database.execute("INSERT INTO curability_preparation VALUES (1, 2, NULL, '2026-01-01')")
        self.database.executemany("INSERT INTO curability_stage_attempt VALUES (1, ?, NULL, NULL, ?)", [("24h", "2026-01-02"), ("7d", None)])
        context = self.repository.get_search_status_context(
            self.repository.get_batch_group("LOT", mix_batch_id=1)
        )
        result = next(row for row in context["results"] if row["sample_id"] == 2 and row["test_type_id"] == 2)
        self.assertTrue(result["has_value"])
        self.assertFalse(result["complete"])
        self.assertFalse(context["preparations"][0]["stages_ready"])
        detail = self.repository.get_partial_measurements([2], {2})[0]
        self.assertEqual(detail["temp_day1"], "20")
        self.database.execute("UPDATE curability_stage_attempt SET removed_at='2026-01-08' WHERE stage='7d'")
        self.assertTrue(self.repository.get_search_status_context(
            self.repository.get_batch_group("LOT", mix_batch_id=1)
        )["preparations"][0]["stages_ready"])

    def test_tensile_requires_all_four_results_but_not_t50_or_t100(self):
        self.database.execute("INSERT INTO tensile_strength VALUES (2)")
        self.database.executemany(
            "INSERT INTO tensile_specimen VALUES (2, ?, ?, 10, ?, NULL, NULL)",
            [(number, number, None if number == 4 else 20) for number in range(1, 5)],
        )
        batches = self.repository.get_batch_group("LOT", mix_batch_id=1)
        def result():
            return next(row for row in self.repository.get_search_status_context(batches)["results"]
                        if row["sample_id"] == 2 and row["test_type_id"] == 5)
        self.assertTrue(result()["has_value"])
        self.assertFalse(result()["complete"])
        self.database.execute("UPDATE tensile_specimen SET e_max=20 WHERE specimen_no=4")
        self.assertTrue(result()["complete"])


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
        "batch_sequence": 1,
        "use_updated_test_eligibility": True,
        "after_storage_required": False,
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


class BatchSearchWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.repository = Mock()
        self.service = BatchSearchService(self.repository)
        self.repository.get_partial_measurements.return_value = []
        self.context = {
            "today": date(2026, 2, 1),
            "requirements": [],
            "results": [],
            "preparations": [],
            "afterstorage": [],
        }
        self.repository.get_search_status_context.return_value = self.context

    def test_frequency_progress_partial_and_recorded_nonrequired_results(self):
        batches = [sample(1, "A"), sample(2, "B"), sample(3, "C")]
        batches[1]["batch_sequence"] = 2
        batches[2]["batch_sequence"] = 3
        batches[2]["product_id"] = 2
        self.context["requirements"] = [
            {"product_id": 1, "test_type_id": 2, "frequency": 2},
            {"product_id": 2, "test_type_id": 4, "frequency": 2},
        ]
        self.context["results"] = [
            {"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": True},
            {"sample_id": 2, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": False},
            {"sample_id": 3, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": True},
        ]
        results = [{"test_name": "Curability", "values": {"24h": 1.0, "7d": 2.0}}]
        workspace = self.service.get_workspace(batches, results)
        self.assertEqual((workspace["complete_count"], workspace["due_count"], workspace["progress"]), (1, 2, 50))
        curability = next(card for card in workspace["initial"] if card["name"] == "Curability")
        self.assertEqual([s["status"] for s in curability["statuses"]],
                         ["Geregistreerd", "Gedeeltelijk", "Geregistreerd (niet vereist)"])
        self.assertNotIn("Density", [card["name"] for card in workspace["initial"]])

    def test_recorded_removed_requirement_is_still_loaded(self):
        self.context["results"] = [
            {"sample_id": 1, "test_type_id": 4, "afterstorage_id": None, "has_value": True, "complete": True}
        ]
        self.repository.get_density.return_value = [{"density_product": 1.23}]
        workspace = self.service.get_workspace([sample(1, "A")], [])
        self.assertEqual(workspace["due_count"], 0)
        self.assertIsNone(workspace["progress"])
        self.assertEqual(workspace["initial"][0]["results"][0]["values"]["Density"], 1.23)
        self.assertEqual(workspace["initial"][0]["statuses"][0]["status"], "Geregistreerd (niet vereist)")

    def test_partial_measurements_show_individual_values(self):
        self.context["requirements"] = [{"product_id": 1, "test_type_id": 2, "frequency": 1}]
        self.context["results"] = [
            {"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": False}
        ]
        self.repository.get_partial_measurements.return_value = [
            {"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "day_1": None, "temp_day1": "20 ± 1"}
        ]
        workspace = self.service.get_workspace(
            [sample(1, "A")], [{"test_name": "Curability", "values": {"Status": "No result recorded"}}]
        )
        self.assertEqual(workspace["initial"][0]["statuses"][0]["details"][0]["values"],
                         [("Temperatuur 24h", "20 ± 1")])
        self.assertEqual(workspace["initial"][0]["results"], [])

    def test_afterstorage_is_separate_and_legacy_skinformation_is_shown(self):
        batch = sample(1, "OLD")
        batch["use_updated_test_eligibility"] = False
        batch["batch_sequence"] = 3
        self.context["requirements"] = [{"product_id": 1, "test_type_id": 2, "frequency": 2}]
        self.context["afterstorage"] = [
            {"sample_id": 1, "afterstorage_id": 123, "removed_from_oven": None}
        ]
        workspace = self.service.get_workspace([batch], [])
        self.assertEqual(workspace["due_count"], 0)
        self.assertEqual({card["name"] for card in workspace["afterstorage"]}, {"Curability", "Huidvorming"})
        self.assertEqual({card["statuses"][0]["status"] for card in workspace["afterstorage"]}, {"Gepland"})
        self.context["afterstorage"][0]["removed_from_oven"] = date(2026, 1, 31)
        workspace = self.service.get_workspace([batch], [])
        self.assertEqual({card["statuses"][0]["status"] for card in workspace["afterstorage"]}, {"Nog geen resultaat"})

    def test_invalid_frequency_and_unknown_test_do_not_show_percentage(self):
        self.context["requirements"] = [
            {"product_id": 1, "test_type_id": 4, "frequency": 0},
            {"product_id": 1, "test_type_id": 99, "frequency": 1},
        ]
        workspace = self.service.get_workspace([sample(1, "A")], [])
        self.assertEqual(workspace["unknown_count"], 2)
        self.assertIsNone(workspace["progress"])
        self.assertEqual(workspace["initial"][0]["statuses"][0]["status"], "Instellingen controleren")

    def test_legacy_initial_frequency_rules(self):
        for test_id in range(1, 10):
            with self.subTest(test_id=test_id):
                self.assertEqual(
                    self.service._test_due(test_id, 1, False, True, 2),
                    test_id in {2, 3, 4, 6, 7},
                )
                self.assertTrue(self.service._test_due(test_id, 1, True, True, 2))
                self.assertTrue(self.service._test_due(test_id, 2, False, True, 2))
                self.assertFalse(self.service._test_due(test_id, 3, True, True, 2))

    def test_future_and_unfinished_preparation_are_planned(self):
        batch = sample(1, "A")
        batch["prod_date"] = date(2026, 1, 30)
        self.context["requirements"] = [{"product_id": 1, "test_type_id": 2, "frequency": 1}]
        self.assertEqual(self.service.get_workspace([batch], [])["initial"][0]["statuses"][0]["status"], "Gepland")
        batch["prod_date"] = date(2026, 1, 1)
        self.context["preparations"] = [{
            "sample_id": 1, "test_type_id": 2, "afterstorage_id": None,
            "prepared_date": date(2026, 1, 20), "stages_ready": False,
        }]
        self.assertEqual(self.service.get_workspace([batch], [])["initial"][0]["statuses"][0]["status"], "Gepland")
        self.context["preparations"][0]["stages_ready"] = True
        self.assertEqual(self.service.get_workspace([batch], [])["initial"][0]["statuses"][0]["status"], "Nog geen resultaat")
        self.context["preparations"].append({
            "sample_id": 1, "test_type_id": 2, "afterstorage_id": None,
            "prepared_date": date(2026, 1, 25), "stages_ready": False,
        })
        self.assertEqual(self.service.get_workspace([batch], [])["initial"][0]["statuses"][0]["status"], "Nog geen resultaat")


class BatchSearchMixPageTests(unittest.TestCase):
    def post_search(self, repository, batch_nr="LOT"):
        import app as app_module

        if isinstance(repository.get_search_status_context.return_value, Mock):
            repository.get_search_status_context.return_value = {
                "today": date(2026, 2, 1),
                "requirements": [
                    {"product_id": 1, "test_type_id": test_id, "frequency": 1}
                    for test_id in repository.get_required_tests.return_value
                ] if isinstance(repository.get_required_tests.return_value, list) else [],
                "afterstorage": [{"sample_id": 1, "afterstorage_id": 101, "removed_from_oven": date(2026, 1, 30)}],
                "results": [],
                "preparations": [],
            }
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
        self.assertIn("02-01-2026", html)
        self.assertEqual(html.count("01-01-2026"), 2)
        self.assertNotIn("2026-01-01", html)
        self.assertNotIn("2026-01-02", html)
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

    def test_page_shows_progress_afterstorage_and_disabled_coa(self):
        repository = Mock()
        repository.get_mix_batches.return_value = []
        repository.get_batch_group.return_value = [sample(1, "LOT A")]
        repository.get_required_tests.return_value = [2]
        repository.get_curability.side_effect = lambda ids, afterstorage: [
            {"day_1": 1.2, "day_7": 2.0}
        ]
        repository.get_search_status_context.return_value = {
            "today": date(2026, 2, 1),
            "requirements": [{"product_id": 1, "test_type_id": 2, "frequency": 1}],
            "afterstorage": [{"sample_id": 1, "afterstorage_id": 101, "removed_from_oven": None}],
            "results": [{"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": True}],
            "preparations": [],
        }
        html = self.post_search(repository).get_data(as_text=True)
        self.assertIn("100% voltooid", html)
        self.assertIn('id="batch-afterstorage"', html)
        self.assertIn("Gepland", html)
        self.assertIn("huidige productinstellingen", html)
        self.assertRegex(html, r'<button[^>]*disabled[^>]*>Automatische CoA-integratie')
        self.assertIn('id="batchSearchInput"', html)

    def test_partial_measurements_are_rendered_even_without_an_average(self):
        repository = Mock()
        repository.get_mix_batches.return_value = []
        repository.get_batch_group.return_value = [sample(1, "LOT A")]
        repository.get_required_tests.return_value = [2]
        repository.get_curability.return_value = []
        repository.get_search_status_context.return_value = {
            "today": date(2026, 2, 1),
            "requirements": [{"product_id": 1, "test_type_id": 2, "frequency": 1}],
            "afterstorage": [],
            "results": [{"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "has_value": True, "complete": False}],
            "preparations": [],
        }
        repository.get_partial_measurements.return_value = [
            {"sample_id": 1, "test_type_id": 2, "afterstorage_id": None, "temp_day1": "20 ± 1"}
        ]
        html = self.post_search(repository).get_data(as_text=True)
        self.assertIn("Gedeeltelijk", html)
        self.assertIn("20 ± 1", html)
        self.assertNotIn("No result recorded", html)


if __name__ == "__main__":
    unittest.main()
