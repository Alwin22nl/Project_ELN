import os
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from models.samples import Samples
from repositories.change_request_repository import ChangeRequestRepository
from repositories.samples_repository import SampleRepository
from services.change_request_service import ChangeRequestService
from services.sample_product_limit_review import review_sample_limits


class SampleProductRequestTests(unittest.TestCase):
    def setUp(self):
        self.repository = Mock()
        self.repository.get_sample_product.return_value = {
            "sample_id": 10, "batch_nr": "A", "product_id": 1,
            "product_name": "Old", "prod_date": date(2026, 1, 1),
            "mix_batch_id": 5, "mix_batch_nr": "Old mix",
        }
        self.repository.get_product_name.return_value = "New"
        self.repository.get_mix_batch.return_value = {"product_id": 2, "batch_nr": "New mix"}
        self.repository.create_sample_product_request.return_value = 22
        self.notifications = Mock()
        self.notifications.get_other_users.return_value = [{"user_id": 8}]
        self.service = ChangeRequestService(self.repository, self.notifications)
        self.form = {
            "request_type": "sample_product", "sample_current_product_id": "1",
            "sample_product_id": "10", "sample_new_product_id": "2",
            "sample_new_mix_id": "6", "reason": "Correction",
        }

    def test_request_records_names_ids_mix_and_notifies(self):
        self.assertEqual(self.service.create_request(self.form, 3), 22)
        context = self.repository.create_sample_product_request.call_args.args[3]
        self.assertEqual((context["old_product_id"], context["new_product_id"]), (1, 2))
        self.assertEqual((context["old_mix_batch_id"], context["new_mix_batch_id"]), (5, 6))
        self.notifications.create_notification.assert_called_once()

    def test_requires_explicit_compatible_mix_and_changed_product(self):
        for changes in (
            {"sample_new_mix_id": ""},
            {"sample_new_product_id": "1"},
            {"sample_current_product_id": "8"},
            {"reason": " "},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    self.service.create_request({**self.form, **changes}, 3)
        self.repository.get_mix_batch.return_value = {"product_id": 9}
        with self.assertRaisesRegex(ValueError, "mix-batch"):
            self.service.create_request(self.form, 3)
        self.repository.create_sample_product_request.assert_not_called()
        self.service.create_request({**self.form, "sample_new_mix_id": "none"}, 3)
        self.assertIsNone(self.repository.create_sample_product_request.call_args.args[3]["new_mix_batch_id"])

    def test_approval_uses_independent_review(self):
        self.repository.get_request.return_value = {
            "status": "pending", "requested_by": 3, "table_name": "samples", "field_name": "product_id"
        }
        with self.assertRaisesRegex(ValueError, "eigen"):
            self.service.approve_request(22, 3)
        self.service.approve_request(22, 8)
        self.repository.approve_sample_product_request.assert_called_once_with(22, 8, "")
        self.notifications.close_change_request_notifications.assert_called_once_with(22)


class SampleProductLimitReviewTests(unittest.TestCase):
    def test_any_afterstorage_breach_and_missing_limit(self):
        cursor = Mock()
        cursor.fetchall.side_effect = [
            [{"limit_id": 4, "test_key": "rheology", "field_name": "yield_stress",
              "test_stage": "after_storage", "min_value": Decimal("5"), "max_value": Decimal("10")}],
            [{"density_id": 1, "density_product": Decimal("1.2")}],
            [],
            [{"rheology_id": 3, "afterstorage_id": 31, "yield_stress": Decimal("6")},
             {"rheology_id": 4, "afterstorage_id": 32, "yield_stress": Decimal("11")}],
            [], [], [], [], [], [],
        ]
        summary = review_sample_limits(cursor, 10, 2, "A", 44)
        breach = next(item for item in summary if item["test"] == "Rheology")
        self.assertEqual((breach["status"], breach["record_id"], breach["value"]), ("outside", 4, "11"))
        missing = next(item for item in summary if item["test"] == "Dichtheid")
        self.assertEqual(missing["status"], "no_limit")
        flag_calls = [call for call in cursor.execute.call_args_list
                      if isinstance(call.args[0], str) and "INSERT INTO limit_flags" in call.args[0]]
        self.assertEqual(len(flag_calls), 1)
        self.assertEqual(flag_calls[0].args[1][5], Decimal("11"))


@unittest.skipUnless(os.environ.get("ELN_CORRECTION_TEST_DSN"), "Requires isolated PostgreSQL test DSN")
class SampleProductPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg2
        from psycopg2 import sql
        cls.psycopg2 = psycopg2
        cls.dsn = os.environ["ELN_CORRECTION_TEST_DSN"]
        connection = psycopg2.connect(cls.dsn)
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_database(), inet_server_addr()::text")
            database, address = cursor.fetchone()
            if database != "eln_product_correction_test" or address not in ("127.0.0.1/32", "127.0.0.1"):
                raise unittest.SkipTest("PostgreSQL test DSN must target the isolated local test cluster")
            cls.schema = "eln_correction_test_" + uuid.uuid4().hex
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(cls.schema)))
            cursor.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(cls.schema)))
            tables = (
                "users", "products", "mix_batches", "samples", "change_requests", "audit_log",
                "limits", "limit_flags", "notifications", "rheology", "curability", "shore_a",
                "density", "tensile_specimen", "tensile_strength", "adhesion", "epdm_adhesion",
                "initial_tack", "skinformation",
            )
            for table in tables:
                cursor.execute(sql.SQL("CREATE TABLE {} (LIKE public.{} INCLUDING ALL)").format(
                    sql.Identifier(table), sql.Identifier(table)
                ))
                cursor.execute(
                    """SELECT a.attname FROM pg_attribute a
                       JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                       WHERE a.attrelid = %s::regclass
                         AND pg_get_expr(d.adbin, d.adrelid) LIKE 'nextval(%%'""",
                    (f"public.{table}",),
                )
                for (column,) in cursor.fetchall():
                    sequence = f"{table}_{column}_test_seq"
                    cursor.execute(sql.SQL("CREATE SEQUENCE {}").format(sql.Identifier(sequence)))
                    cursor.execute(sql.SQL(
                        "ALTER TABLE {} ALTER COLUMN {} SET DEFAULT nextval({}::regclass)"
                    ).format(sql.Identifier(table), sql.Identifier(column),
                             sql.Literal(f"{cls.schema}.{sequence}")))
                    cursor.execute(sql.SQL("ALTER SEQUENCE {} OWNED BY {}.{}").format(
                        sql.Identifier(sequence), sql.Identifier(table), sql.Identifier(column)
                    ))
            cursor.execute("ALTER TABLE change_requests DROP COLUMN sample_product_context")
            migration = (Path(__file__).resolve().parents[1] / "Database" / "migrations" /
                         "021_sample_product_corrections.sql").read_text(encoding="utf-8")
            cursor.execute(migration)
        connection.commit()
        connection.close()

    @classmethod
    def tearDownClass(cls):
        from psycopg2 import sql
        connection = cls.psycopg2.connect(cls.dsn)
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(cls.schema)))
        connection.commit()
        connection.close()

    def connection(self):
        from psycopg2 import sql
        connection = self.psycopg2.connect(self.dsn)
        with connection.cursor() as cursor:
            cursor.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(self.schema)))
        return connection

    def setUp(self):
        self.connection_patch = patch("repositories.change_request_repository.get_connection", side_effect=self.connection)
        self.sample_patch = patch("repositories.samples_repository.get_connection", side_effect=self.connection)
        self.connection_patch.start()
        self.sample_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.sample_patch.stop)
        self.db = self.connection()
        self.addCleanup(self.db.close)
        with self.db.cursor() as cursor:
            cursor.execute("""TRUNCATE users, products, mix_batches, samples, change_requests, audit_log,
                limits, limit_flags, notifications, rheology, curability, shore_a, density, tensile_specimen,
                tensile_strength, adhesion, epdm_adhesion, initial_tack, skinformation RESTART IDENTITY""")
            cursor.execute("INSERT INTO users (user_id,name,user_role) OVERRIDING SYSTEM VALUE VALUES (1,'One','admin'),(2,'Two','admin')")
            cursor.execute("INSERT INTO products (product_id,product_name) OVERRIDING SYSTEM VALUE VALUES (1,'Old'),(2,'New')")
            cursor.execute("""INSERT INTO samples (sample_id,batch_nr,prod_date,product_id,batch_sequence)
                OVERRIDING SYSTEM VALUE VALUES
                (1,'A','2026-01-02',1,1),(2,'B','2026-01-03',1,2),
                (3,'C','2026-01-01',2,1),(4,'D','2026-01-03',2,2)""")
            cursor.execute("SELECT setval(pg_get_serial_sequence('samples','sample_id'), 4)")
            cursor.execute("INSERT INTO limits (limit_id,product_id,test_key,field_name,test_stage,min_value,max_value,is_active) VALUES (10,1,'density','density_product','initial',0,1,TRUE),(11,2,'density','density_product','initial',0,2,TRUE)")
            cursor.execute("INSERT INTO density (sample_id,operator_id,vessel_empty,vessel_full,vessel_volume,density_product) VALUES (1,1,1,61,50,1.2)")
            cursor.execute("INSERT INTO limit_flags (sample_id,limit_id,test_key,field_name,test_stage,measured_value,min_value,max_value) VALUES (1,10,'density','density_product','initial',1.2,0,1)")
        self.db.commit()
        self.repository = ChangeRequestRepository()
        notifications = Mock()
        notifications.get_other_users.return_value = []
        self.service = ChangeRequestService(self.repository, notifications)
        self.form = {
            "request_type": "sample_product", "sample_current_product_id": "1",
            "sample_product_id": "1", "sample_new_product_id": "2",
            "sample_new_mix_id": "none", "reason": "Correct",
        }

    def test_approval_renumbers_preserves_results_and_old_alert(self):
        request_id = self.service.create_request(self.form, 1)
        self.service.approve_request(request_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT sample_id, product_id, batch_sequence FROM samples ORDER BY sample_id")
            self.assertEqual(cursor.fetchall(), [(1, 2, 2), (2, 1, 1), (3, 2, 1), (4, 2, 3)])
            cursor.execute("SELECT status, limit_id, resolution_reason FROM limit_flags WHERE sample_id=1")
            flag = cursor.fetchone()
            self.assertEqual(flag[:2], ("resolved", 10))
            self.assertIn(str(request_id), flag[2])
            cursor.execute("SELECT density_product FROM density WHERE sample_id=1")
            self.assertEqual(cursor.fetchone()[0], Decimal("1.2"))
            cursor.execute("SELECT COUNT(*) FROM audit_log WHERE table_name='samples'")
            self.assertEqual(cursor.fetchone()[0], 3)
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "approved")

    def test_stale_request_rolls_back(self):
        request_id = self.service.create_request(self.form, 1)
        with self.db.cursor() as cursor:
            cursor.execute("UPDATE samples SET prod_date='2026-01-05' WHERE sample_id=1")
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "inmiddels gewijzigd"):
            self.service.approve_request(request_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT product_id, batch_sequence FROM samples WHERE sample_id=1")
            self.assertEqual(cursor.fetchone(), (1, 1))
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "pending")

    def test_mix_link_revalidated_when_request_is_approved(self):
        with self.db.cursor() as cursor:
            cursor.execute(
                "INSERT INTO mix_batches (mix_batch_id,batch_nr,mix_date,product_id,initial_weight_kg,moisture_ppm) "
                "OVERRIDING SYSTEM VALUE VALUES (1,'M','2026-01-01',2,100,1000)"
            )
        self.db.commit()
        request_id = self.service.create_request({**self.form, "sample_new_mix_id": "1"}, 1)
        with self.db.cursor() as cursor:
            cursor.execute("UPDATE mix_batches SET product_id=1 WHERE mix_batch_id=1")
        self.db.commit()
        with self.assertRaisesRegex(ValueError, "mix-batch"):
            self.service.approve_request(request_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT product_id, mix_batch_id FROM samples WHERE sample_id=1")
            self.assertEqual(cursor.fetchone(), (1, None))

    def test_limit_review_failure_rolls_back_entire_approval(self):
        request_id = self.service.create_request(self.form, 1)
        with patch("repositories.change_request_repository.review_sample_limits", side_effect=RuntimeError("review failed")):
            with self.assertRaisesRegex(RuntimeError, "review failed"):
                self.service.approve_request(request_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT product_id, batch_sequence FROM samples WHERE sample_id=1")
            self.assertEqual(cursor.fetchone(), (1, 1))
            cursor.execute("SELECT status FROM limit_flags WHERE sample_id=1")
            self.assertEqual(cursor.fetchone()[0], "open")
            cursor.execute("SELECT count(*) FROM audit_log")
            self.assertEqual(cursor.fetchone()[0], 0)
            cursor.execute("SELECT status FROM change_requests WHERE change_request_id=%s", (request_id,))
            self.assertEqual(cursor.fetchone()[0], "pending")

    def test_later_result_correction_rechecks_new_product_limits(self):
        request_id = self.service.create_request(self.form, 1)
        self.service.approve_request(request_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT density_id FROM density WHERE sample_id=1")
            record_id = cursor.fetchone()[0]
        correction_id = self.service.create_request({
            "request_type": "test", "sample_id": "1", "test_target": "density",
            "record_id": str(record_id), "field_name": "vessel_full",
            "new_value": "126", "reason": "Correct result",
        }, 1)
        self.service.approve_request(correction_id, 2)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT limit_id, measured_value FROM limit_flags WHERE sample_id=1 AND status='open'")
            self.assertEqual(cursor.fetchone(), (11, Decimal("2.5")))

    def test_registration_appends_backdated_sample_after_correction(self):
        request_id = self.service.create_request(self.form, 1)
        self.service.approve_request(request_id, 2)
        SampleRepository().add_sample(Samples("E", date(2020, 1, 1), 2, False, ""))
        with self.db.cursor() as cursor:
            cursor.execute("SELECT batch_sequence FROM samples WHERE batch_nr='E'")
            self.assertEqual(cursor.fetchone()[0], 4)

    def wait_for_advisory_wait(self, namespace, key):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            with self.db.cursor() as cursor:
                cursor.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype='advisory' "
                    "AND classid=%s AND objid=%s AND NOT granted)",
                    (namespace, key),
                )
                if cursor.fetchone()[0]:
                    return
            time.sleep(0.05)
        self.fail("Expected advisory lock wait was not observed")

    def test_result_approval_waits_for_product_review_and_rechecks_limits(self):
        product_request = self.service.create_request(self.form, 1)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT density_id FROM density WHERE sample_id=1")
            record_id = cursor.fetchone()[0]
        result_request = self.service.create_request({
            "request_type": "test", "sample_id": "1", "test_target": "density",
            "record_id": str(record_id), "field_name": "vessel_full",
            "new_value": "126", "reason": "Correct result",
        }, 1)
        review_started = threading.Event()
        release_review = threading.Event()
        result_started = threading.Event()

        def delayed_review(*args, **kwargs):
            if args[4] == product_request:
                review_started.set()
                if not release_review.wait(10):
                    raise TimeoutError("Product review was not released")
            return review_sample_limits(*args, **kwargs)

        def approve_result():
            result_started.set()
            self.service.approve_request(result_request, 2)

        with patch("repositories.change_request_repository.review_sample_limits", side_effect=delayed_review):
            with ThreadPoolExecutor(max_workers=2) as executor:
                product = executor.submit(self.service.approve_request, product_request, 2)
                try:
                    self.assertTrue(review_started.wait(10))
                    result = executor.submit(approve_result)
                    self.assertTrue(result_started.wait(10))
                    self.wait_for_advisory_wait(192781, 1)
                finally:
                    release_review.set()
                product.result(timeout=10)
                result.result(timeout=10)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT limit_id, measured_value FROM limit_flags WHERE sample_id=1 AND status='open'")
            self.assertEqual(cursor.fetchone(), (11, Decimal("2.5")))

    def test_registration_waits_for_sequence_correction(self):
        request_id = self.service.create_request(self.form, 1)
        review_started = threading.Event()
        release_review = threading.Event()

        def delayed_review(*args, **kwargs):
            review_started.set()
            if not release_review.wait(10):
                raise TimeoutError("Product review was not released")
            return review_sample_limits(*args, **kwargs)

        with patch("repositories.change_request_repository.review_sample_limits", side_effect=delayed_review):
            with ThreadPoolExecutor(max_workers=2) as executor:
                approval = executor.submit(self.service.approve_request, request_id, 2)
                try:
                    self.assertTrue(review_started.wait(10))
                    registration = executor.submit(
                        SampleRepository().add_sample, Samples("E", date(2020, 1, 1), 2, False, "")
                    )
                    self.wait_for_advisory_wait(192780, 2)
                finally:
                    release_review.set()
                approval.result(timeout=10)
                registration.result(timeout=10)
        with self.db.cursor() as cursor:
            cursor.execute("SELECT batch_sequence FROM samples WHERE product_id=2 ORDER BY batch_sequence")
            self.assertEqual(cursor.fetchall(), [(1,), (2,), (3,), (4,)])


if __name__ == "__main__":
    unittest.main()
