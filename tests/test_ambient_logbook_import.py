import io
import sqlite3
import tempfile
import unittest
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from openpyxl import Workbook
import psycopg2

from repositories.ambient_logbook_repository import reconcile_readings
from services.ambient_logbook_import import (
    ImportWorker,
    LogbookError,
    WorkbookChangedError,
    WorkerUnavailableError,
    _process_request,
    _run_manual_import,
    import_workbook,
    parse_workbook,
    start_manual_import,
)


def workbook_bytes(rows, headers=("Datum", "Tijd", None, "Temp. (C)", "RH%")):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Logboek"
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


class LogbookParsingTests(unittest.TestCase):
    def test_reads_dates_excel_times_and_numeric_hours_minutes(self):
        contents = workbook_bytes([
            (date(2026, 11, 16), time(9, 42), None, 19.8, 47.8),
            (date(2026, 11, 16), 10.46, None, 19.9, 48),
        ])
        self.assertEqual(parse_workbook(contents), [
            (datetime(2026, 11, 16, 9, 42), Decimal("19.8"), Decimal("47.8")),
            (datetime(2026, 11, 16, 10, 46), Decimal("19.9"), Decimal("48")),
        ])

    def test_invalid_or_incomplete_data_rejects_entire_workbook(self):
        valid = (date(2026, 1, 1), time(10, 0), None, 20, 45)
        invalid_rows = [
            [valid, valid],
            [valid, (date(2026, 1, 2), None, None, 21, 46)],
            [valid, (date(2026, 1, 2), 10.5, None, 21, 46)],
            [valid, (date(2026, 1, 2), 10.75, None, 21, 46)],
            [valid, (date(2026, 1, 2), time(10, 0), None, "=1+2", 46)],
            [],
        ]
        for rows in invalid_rows:
            with self.subTest(rows=rows), self.assertRaises(LogbookError):
                parse_workbook(workbook_bytes(rows))
        with self.assertRaises(LogbookError):
            parse_workbook(workbook_bytes([valid], headers=("Date", "Time", None, "T", "H")))

    def test_progress_tracks_rows_and_never_completes_before_database_commit(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Logboek"
        sheet.append(("Datum", "Tijd", None, "Temp. (C)", "RH%"))
        for column, value in ((1, date(2026, 1, 1)), (2, time(10)), (4, 20), (5, 45)):
            sheet.cell(row=20002, column=column, value=value)
        output = io.BytesIO()
        workbook.save(output)
        workbook.close()
        progress = []
        readings = parse_workbook(output.getvalue(), progress.append)
        self.assertEqual(len(readings), 1)
        self.assertEqual(progress[0], 5)
        self.assertEqual(progress[-1], 95)
        self.assertTrue(any(5 < value < 95 for value in progress))
        self.assertEqual(progress, sorted(progress))

    def test_import_never_reconciles_invalid_or_changed_workbook(self):
        valid = workbook_bytes([(date(2026, 1, 1), time(10), None, 20, 45)])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "logbook.xlsx"
            path.write_bytes(valid)

            def change_source(contents):
                readings = parse_workbook(contents)
                path.write_bytes(valid + b"changed")
                return readings

            def check_source(readings, ensure_unchanged):
                ensure_unchanged()

            with patch(
                "services.ambient_logbook_import.parse_workbook", side_effect=change_source
            ), patch(
                "services.ambient_logbook_import.reconcile_readings", side_effect=check_source
            ):
                with self.assertRaises(WorkbookChangedError):
                    import_workbook(path)

            path.write_bytes(workbook_bytes([]))
            with patch("services.ambient_logbook_import.reconcile_readings") as reconcile:
                with self.assertRaises(LogbookError):
                    import_workbook(path)
                reconcile.assert_not_called()

class ManualImportTests(unittest.TestCase):
    def test_button_request_starts_import_in_application_thread(self):
        worker = Mock()
        thread = Mock()
        with patch("services.ambient_logbook_import.ImportWorker", return_value=worker), \
             patch("services.ambient_logbook_import.ambient_import_requests.start_request",
                   return_value="request") as start_request, \
             patch("services.ambient_logbook_import.threading.Thread", return_value=thread) as make_thread, \
             patch("services.ambient_logbook_import.import_workbook") as run_import:
            result = start_manual_import(17)
        self.assertEqual(result, "request")
        start_request.assert_called_once_with(17)
        self.assertIs(make_thread.call_args.kwargs["target"], _run_manual_import)
        self.assertEqual(make_thread.call_args.kwargs["args"][1:], (worker, "request"))
        thread.start.assert_called_once_with()
        run_import.assert_not_called()
        worker.close.assert_not_called()

    def test_failed_thread_start_marks_request_failed_and_releases_worker(self):
        worker = Mock()
        thread = Mock()
        thread.start.side_effect = RuntimeError("thread unavailable")
        with patch("services.ambient_logbook_import.ImportWorker", return_value=worker), \
             patch("services.ambient_logbook_import.ambient_import_requests.start_request", return_value="request"), \
             patch("services.ambient_logbook_import.ambient_import_requests.fail_request") as fail, \
             patch("services.ambient_logbook_import.threading.Thread", return_value=thread):
            with self.assertRaises(RuntimeError):
                start_manual_import(17)
        fail.assert_called_once_with("request", "De import kon niet worden gestart.")
        worker.close.assert_called_once()

    def test_manual_import_thread_always_releases_worker(self):
        worker = Mock()
        with patch("services.ambient_logbook_import._process_request") as process:
            _run_manual_import(Path("logbook.xlsx"), worker, "request")
        process.assert_called_once_with(Path("logbook.xlsx"), worker, "request")
        worker.close.assert_called_once()

    def test_request_reports_progress_and_finishes_inside_reconciliation(self):
        worker = Mock()
        worker.worker_id = "worker"
        cursor = Mock()
        signature = (100, 1, 1)

        def run_import(path, report, finish, ensure_worker):
            for value in (1, 5, 50, 50, 95, 97):
                report(value)
            ensure_worker()
            finish(cursor)
            return signature

        with patch("services.ambient_logbook_import.import_workbook", side_effect=run_import), \
             patch("services.ambient_logbook_import.ambient_import_requests.set_progress") as progress, \
             patch("services.ambient_logbook_import.ambient_import_requests.finish_request") as finish:
            result = _process_request(Path("logbook.xlsx"), worker, "request")
        self.assertEqual(result, signature)
        self.assertEqual([call.args[1] for call in progress.call_args_list], [1, 5, 50, 95, 97])
        finish.assert_called_once_with(cursor, "request", "worker")

    def test_invalid_manual_import_is_marked_failed(self):
        worker = Mock()
        with patch("services.ambient_logbook_import.import_workbook",
                   side_effect=LogbookError("Invalid row")), \
             patch("services.ambient_logbook_import.ambient_import_requests.fail_request") as fail, \
             patch("services.ambient_logbook_import.LOGGER") as logger:
            self.assertIsNone(_process_request(Path("logbook.xlsx"), worker, "request"))
        fail.assert_called_once_with("request", "Invalid row")
        logger.exception.assert_called_once()

    def test_failure_to_record_error_stops_worker_for_restart(self):
        worker = Mock()
        with patch("services.ambient_logbook_import.import_workbook",
                   side_effect=OSError("Workbook unavailable")), \
             patch("services.ambient_logbook_import.ambient_import_requests.fail_request",
                   side_effect=psycopg2.OperationalError("Database unavailable")), \
             patch("services.ambient_logbook_import.LOGGER"):
            with self.assertRaises(WorkerUnavailableError):
                _process_request(Path("logbook.xlsx"), worker, "request")

    def test_worker_closes_heartbeat_and_releases_connection(self):
        connection = Mock()
        with patch("services.ambient_logbook_import.get_connection", return_value=connection), \
             patch("services.ambient_logbook_import.ambient_import_requests.start_worker") as start, \
             patch("services.ambient_logbook_import.ambient_import_requests.stop_worker") as stop:
            worker = ImportWorker()
            worker.close()
        start.assert_called_once_with(connection, worker.worker_id)
        stop.assert_called_once_with(connection, worker.worker_id)
        connection.close.assert_called_once()
        self.assertFalse(worker.thread.is_alive())


class _SqliteCursor:
    def __init__(self, connection):
        self.cursor = connection.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.cursor.close()

    def execute(self, query, params=()):
        if "pg_advisory_xact_lock" in query:
            return
        query = query.replace("public.", "")
        if "CREATE TEMP TABLE" in query:
            self.cursor.execute("DROP TABLE IF EXISTS ambient_logbook_import")
            query = query.replace(" ON COMMIT DROP", "")
        query = query.replace(
            "FROM ambient_logbook_import\n                    ON CONFLICT",
            "FROM ambient_logbook_import WHERE TRUE\n                    ON CONFLICT",
        )
        self.cursor.execute(query, params)


class _SqliteConnection:
    def __init__(self, database):
        self.database = database

    def __enter__(self):
        self.database.execute("BEGIN")
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            self.database.commit()
        else:
            self.database.rollback()

    def cursor(self):
        return _SqliteCursor(self.database)

    def close(self):
        pass


def _insert_values(cursor, query, readings, page_size):
    cursor.cursor.executemany(
        """INSERT INTO ambient_logbook_import
           (recorded_at, temperature_c, humidity_percent) VALUES (?, ?, ?)""",
        [(recorded_at.isoformat(" "), str(temperature), str(humidity))
         for recorded_at, temperature, humidity in readings],
    )


class LogbookReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.database = sqlite3.connect(":memory:")
        self.addCleanup(self.database.close)
        self.database.execute("""
            CREATE TABLE ambient_logbook_readings (
                recorded_at text PRIMARY KEY, temperature_c numeric NOT NULL,
                humidity_percent numeric NOT NULL, present_in_source boolean NOT NULL
            )
        """)
        self.database.commit()
        self.connection_patch = patch(
            "repositories.ambient_logbook_repository.get_connection",
            side_effect=lambda: _SqliteConnection(self.database),
        )
        self.values_patch = patch(
            "repositories.ambient_logbook_repository.execute_values", side_effect=_insert_values
        )
        self.connection_patch.start()
        self.values_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.addCleanup(self.values_patch.stop)

    def rows(self):
        return self.database.execute(
            "SELECT recorded_at, temperature_c, humidity_percent, present_in_source "
            "FROM ambient_logbook_readings ORDER BY recorded_at"
        ).fetchall()

    def test_new_changed_removed_restored_and_repeated_readings(self):
        first = (datetime(2026, 1, 1, 10), Decimal("20"), Decimal("45"))
        second = (datetime(2026, 1, 1, 11), Decimal("21"), Decimal("46"))
        updated = (first[0], Decimal("22"), Decimal("47"))
        reconcile_readings([first, second], lambda: None)
        reconcile_readings([first, second], lambda: None)
        self.assertEqual(len(self.rows()), 2)
        reconcile_readings([updated], lambda: None)
        self.assertEqual(self.rows(), [
            ("2026-01-01 10:00:00", 22, 47, 1),
            ("2026-01-01 11:00:00", 21, 46, 0),
        ])
        reconcile_readings([updated, second], lambda: None)
        self.assertEqual(self.rows()[1][3], 1)

    def test_source_change_rolls_back_all_database_changes(self):
        first = (datetime(2026, 1, 1, 10), Decimal("20"), Decimal("45"))
        reconcile_readings([first], lambda: None)
        updated = (first[0], Decimal("22"), Decimal("47"))
        checks = iter([None, WorkbookChangedError("changed")])

        def verify_source():
            result = next(checks)
            if result is not None:
                raise result

        with self.assertRaises(WorkbookChangedError):
            reconcile_readings([updated], verify_source)
        self.assertEqual(self.rows(), [("2026-01-01 10:00:00", 20, 45, 1)])


if __name__ == "__main__":
    unittest.main()
