import re
import sqlite3
import unittest
from unittest.mock import Mock, patch

from repositories.adhesion_repository import AdhesionRepository
from repositories.curability_repository import CurabilityRepository
from repositories.dashboard_repository import DashboardRepository
from repositories.density_repository import DensityRepository
from repositories.epdm_adhesion_repository import EpdmAdhesionRepository
from repositories.initial_tack_repository import InitialTackRepository
from repositories.rheology_repository import RheologyRepository
from repositories.shore_a_repository import ShoreARepository
from repositories.skinformation_repository import SkinformationRepository
from repositories.tensile_repository import TensileRepository


TEST_QUERIES = (
    (1, "rheology", RheologyRepository, "get_available_samples", "get_rheology_tasks"),
    (2, "curability", CurabilityRepository, "get_samples_for_prep", "get_curability_tasks"),
    (3, "shore_a", ShoreARepository, "get_samples_for_prep", "get_shore_a_tasks"),
    (4, "density", DensityRepository, "get_available_samples", "get_density_tasks"),
    (5, "tensile", TensileRepository, "get_samples_for_prep", "get_tensile_tasks"),
    (6, "adhesion", AdhesionRepository, "get_samples_for_prep", "get_adhesion_tasks"),
    (7, "epdm_adhesion", EpdmAdhesionRepository, "get_samples_for_prep", "get_epdm_adhesion_tasks"),
    (8, "initial_tack", InitialTackRepository, "get_available_samples", "get_initial_tack_tasks"),
    (9, "skinformation", SkinformationRepository, "get_available_samples", "get_skinformation_tasks"),
)


class _QueryCursor:
    def execute(self, query, params=()):
        self.query = query

    def fetchall(self):
        return []

    def close(self):
        pass


def _page_query(module, repository_class, method):
    cursor = _QueryCursor()
    with patch(f"repositories.{module}_repository.get_connection", return_value=Mock()), patch(
        f"repositories.{module}_repository.get_dict_cursor", return_value=cursor
    ):
        getattr(repository_class(), method)()
    return cursor.query


def _sqlite_query(query, keep_order=False):
    query = re.sub(r"::(?:integer|date)", "", query, flags=re.IGNORECASE)
    query = re.sub(
        r"CURRENT_DATE\s*-\s*(?:INTERVAL\s*)?'7\s*days?'", "DATE('now', '-7 days')",
        query, flags=re.IGNORECASE
    )
    query = re.sub(
        r"CURRENT_DATE\s*-\s*7", "DATE('now', '-7 days')", query,
        flags=re.IGNORECASE
    )
    query = re.sub(r"\bepdm_prep IS NULL\b", "epdm_prep.sample_id IS NULL", query)
    if not keep_order:
        query = re.sub(r"\bORDER BY\b[\s\S]*$", "", query, flags=re.IGNORECASE)
    return query


class BatchTestEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript(
            """
            CREATE TABLE products (product_id INTEGER, product_name TEXT);
            CREATE TABLE samples (
                sample_id INTEGER, batch_nr TEXT, prod_date TEXT,
                product_id INTEGER, batch_sequence INTEGER,
                use_updated_test_eligibility BOOLEAN
            );
            CREATE TABLE product_test_requirements (
                product_id INTEGER, test_type_id INTEGER, frequency INTEGER
            );
            CREATE TABLE after_storage (
                afterstorage_id INTEGER, sample_id INTEGER, removed_from_oven TEXT
            );
            CREATE TABLE rheology (rheology_id INTEGER, sample_id INTEGER, afterstorage_id INTEGER);
            CREATE TABLE skinformation (sample_id INTEGER, afterstorage_id INTEGER);
            CREATE TABLE initial_tack (sample_id INTEGER);
            CREATE TABLE density (sample_id INTEGER);
            CREATE TABLE shore_a (sample_id INTEGER);
            CREATE TABLE shore_a_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE tensile_strength (sample_id INTEGER);
            CREATE TABLE tensile_strength_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE tensile_specimen (sample_id INTEGER);
            CREATE TABLE adhesion (sample_id INTEGER);
            CREATE TABLE adhesion_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE epdm_adhesion (sample_id INTEGER);
            CREATE TABLE epdm_adhesion_preparation (sample_id INTEGER, prepared_date TEXT);
            CREATE TABLE curability (
                sample_id INTEGER, afterstorage_id INTEGER, day_1 REAL, day_7 REAL
            );
            CREATE TABLE curability_preparation (
                curability_preparation_id INTEGER, sample_id INTEGER, afterstorage_id INTEGER
            );
            CREATE TABLE curability_stage_attempt (
                curability_preparation_id INTEGER, stage TEXT, removed_at TEXT,
                failed_at TEXT, discarded_at TEXT
            );
            INSERT INTO products VALUES (1, 'Required'), (2, 'Not required'), (3, 'Every batch');
            """
        )
        self.db.executemany(
            "INSERT INTO product_test_requirements VALUES (?, ?, ?)",
            [(product, test, frequency) for product, frequency in ((1, 2), (3, 1))
             for test in range(1, 10)] + [(2, 99, 1)]
        )
        for offset, product, updated in (
            (0, 1, True), (10, 1, False), (20, 2, True),
            (30, 3, True), (40, 2, False)
        ):
            for sequence in range(1, 5):
                sample_id = offset + sequence
                self.db.execute(
                    "INSERT INTO samples VALUES (?, ?, '2020-01-01', ?, ?, ?)",
                    (sample_id, str(sample_id), product, sequence, updated)
                )
                self.db.execute(
                    "INSERT INTO after_storage VALUES (?, ?, '2020-02-01')",
                    (100 + sample_id, sample_id)
                )

    def _rows(self, query):
        return self.db.execute(_sqlite_query(query)).fetchall()

    def test_initial_dashboard_and_pages_follow_policy(self):
        for test_id, module, repository_class, page_method, dashboard_method in TEST_QUERIES:
            with self.subTest(test=module):
                cursor = _QueryCursor()
                getattr(DashboardRepository(), dashboard_method)(cursor)
                dashboard = self._rows(cursor.query)
                page = self._rows(_page_query(module, repository_class, page_method))
                if test_id in (1, 2, 9):
                    dashboard = [row for row in dashboard if row[4] is None]
                    page = [row for row in page if row[1] is None]

                future_expected = {1, 2, 4, 31, 32, 33, 34}
                self.assertEqual({row[0] for row in dashboard if row[0] < 11 or 20 < row[0] < 41}, future_expected)
                self.assertEqual({row[0] for row in page if row[0] < 11 or 20 < row[0] < 41}, future_expected)

                dashboard_legacy = {12, 14} if test_id in (1, 3, 5, 8, 9) else {11, 12, 14}
                if test_id == 2:
                    dashboard_legacy.add(13)
                page_legacy = {12, 14} if test_id in (1, 5, 8, 9) else {11, 12, 14}
                self.assertEqual({row[0] for row in dashboard if 10 < row[0] < 21 or row[0] > 40}, dashboard_legacy)
                self.assertEqual({row[0] for row in page if 10 < row[0] < 21 or row[0] > 40}, page_legacy)

    def test_tensile_excludes_unrequired_products_even_after_work_started(self):
        self.db.execute("INSERT INTO product_test_requirements VALUES (2, 5, 2)")
        self.db.executemany(
            "INSERT INTO tensile_strength_preparation VALUES (?, '2020-01-01')",
            [(1,), (2,), (21,), (22,), (41,), (42,)]
        )
        self.db.executemany(
            "INSERT INTO tensile_specimen VALUES (?)",
            [(2,), (22,), (42,)]
        )
        cursor = _QueryCursor()
        DashboardRepository().get_tensile_tasks(cursor)
        before_removal = {row[0]: row[4] for row in self._rows(cursor.query)}
        self.assertEqual(before_removal[21], "Opmeten")
        self.assertEqual(before_removal[22], "Testen")
        self.assertEqual(before_removal[42], "Testen")
        page_query = _page_query("tensile", TensileRepository, "get_samples_for_prep")
        self.assertTrue({24, 44}.issubset({row[0] for row in self._rows(page_query)}))

        self.db.execute(
            "DELETE FROM product_test_requirements WHERE product_id = 2 AND test_type_id = 5"
        )
        dashboard = {row[0]: row[4] for row in self._rows(cursor.query)}
        page = {row[0] for row in self._rows(page_query)}

        self.assertEqual(dashboard[1], "Opmeten")
        self.assertEqual(dashboard[2], "Testen")
        self.assertTrue({21, 22, 24, 41, 42, 44}.isdisjoint(dashboard))
        self.assertTrue({21, 22, 24, 41, 42, 44}.isdisjoint(page))
        self.assertNotIn(11, dashboard)
        self.assertNotIn(11, page)
        self.assertIn(12, dashboard)
        self.assertIn(12, page)

    def test_after_storage_dashboard_and_pages_follow_policy(self):
        for test_id, module, repository_class, page_method, dashboard_method in TEST_QUERIES:
            if test_id not in (1, 2, 9):
                continue
            with self.subTest(test=module):
                cursor = _QueryCursor()
                getattr(DashboardRepository(), dashboard_method)(cursor)
                dashboard = [row for row in self._rows(cursor.query) if row[4] is not None]
                page = [row for row in self._rows(_page_query(module, repository_class, page_method)) if row[1] is not None]
                future_expected = {1, 2, 4, 31, 32, 33, 34}
                self.assertEqual({row[0] for row in dashboard if row[0] < 11 or 20 < row[0] < 41}, future_expected)
                self.assertEqual({row[0] for row in page if row[0] < 11 or 20 < row[0] < 41}, future_expected)

                legacy_required = {11, 12, 13, 14}
                legacy_all = legacy_required | {41, 42, 43, 44}
                self.assertEqual(
                    {row[0] for row in dashboard if 10 < row[0] < 21 or row[0] > 40},
                    legacy_required if test_id == 2 else legacy_all
                )
                self.assertEqual(
                    {row[0] for row in page if 10 < row[0] < 21 or row[0] > 40},
                    legacy_all if test_id == 9 else legacy_required
                )

    def test_after_storage_still_requires_removal_and_no_existing_result(self):
        self.db.execute("UPDATE after_storage SET removed_from_oven = NULL WHERE sample_id = 1")
        self.db.execute("INSERT INTO rheology VALUES (1, 2, 102)")
        self.db.execute("INSERT INTO skinformation VALUES (2, 102)")
        self.db.execute("INSERT INTO curability VALUES (2, 102, 1, 1)")
        self.db.execute("INSERT INTO curability_preparation VALUES (1, 2, 102)")
        self.db.executemany(
            "INSERT INTO curability_stage_attempt VALUES (1, ?, '2020-02-08', NULL, NULL)",
            [("24h",), ("7d",)]
        )
        for test_id, module, repository_class, page_method, dashboard_method in TEST_QUERIES:
            if test_id not in (1, 2, 9):
                continue
            with self.subTest(test=module):
                cursor = _QueryCursor()
                getattr(DashboardRepository(), dashboard_method)(cursor)
                dashboard = [row for row in self._rows(cursor.query) if row[4] is not None]
                page = [row for row in self._rows(_page_query(module, repository_class, page_method)) if row[1] is not None]
                self.assertNotIn(1, {row[0] for row in dashboard})
                self.assertNotIn(1, {row[0] for row in page})
                self.assertNotIn(2, {row[0] for row in dashboard})
                self.assertNotIn(2, {row[0] for row in page})

    def test_tensile_and_shore_tasks_are_ordered_before_limiting(self):
        self.db.execute("DELETE FROM after_storage")
        self.db.execute("DELETE FROM samples")
        self.db.executemany(
            "INSERT INTO samples VALUES (?, ?, ?, 1, 2, TRUE)",
            [(sample_id, str(sample_id), "2019-01-01") for sample_id in range(1, 29)]
            + [
                (60, "60", "2021-01-03"),
                (61, "61", "2021-01-01"),
                (62, "62", "2021-01-01"),
                (70, "70", "2020-03-01"),
                (71, "71", "2020-02-01"),
            ]
        )
        self.db.executemany(
            "INSERT INTO tensile_strength_preparation VALUES (?, '2020-01-01')",
            [(sample_id,) for sample_id in (60, 61, 62, 70, 71)]
        )
        self.db.executemany(
            "INSERT INTO tensile_specimen VALUES (?)",
            [(70,), (71,)]
        )
        self.db.executemany(
            "INSERT INTO shore_a_preparation VALUES (?, '2020-01-01')",
            [(60,), (61,), (62,)]
        )

        for method, expected in (
            ("get_tensile_tasks", [61, 62, 60, 71, 70] + list(range(1, 21))),
            ("get_shore_a_tasks", [61, 62, 60] + list(range(1, 23))),
        ):
            with self.subTest(method=method):
                cursor = _QueryCursor()
                getattr(DashboardRepository(), method)(cursor)
                rows = self.db.execute(_sqlite_query(cursor.query, keep_order=True)).fetchall()
                self.assertEqual([row[0] for row in rows], expected)


if __name__ == "__main__":
    unittest.main()
