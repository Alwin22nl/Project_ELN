import io
import logging
import os
import threading
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from uuid import uuid4

import psycopg2
from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel

from database import get_connection
from repositories import ambient_import_requests
from repositories.ambient_logbook_repository import reconcile_readings


DEFAULT_WORKBOOK = r"L:\R&D\Quality Control\Logboek & Tool Temp. & RH%.xlsx"
HEARTBEAT_SECONDS = 5
LOGGER = logging.getLogger(__name__)


class LogbookError(ValueError):
    pass


class WorkbookChangedError(LogbookError):
    pass


class WorkerUnavailableError(RuntimeError):
    pass


def _file_signature(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read_snapshot(path):
    before = _file_signature(path)
    contents = path.read_bytes()
    if _file_signature(path) != before or len(contents) != before[0]:
        raise WorkbookChangedError("Workbook changed while it was being read")
    return contents, before


def _reading_date(value, epoch):
    if isinstance(value, datetime):
        if value.time() != time.min:
            raise LogbookError("date contains a time")
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value >= 1 and value == int(value):
            converted = from_excel(value, epoch)
            if isinstance(converted, datetime):
                return converted.date()
    raise LogbookError("invalid date")


def _reading_time(value):
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = Decimal(str(value))
        if number.is_finite() and number >= 0:
            hours = int(number)
            minutes = (number - hours) * 100
            if number.as_tuple().exponent == -1:
                raise LogbookError("ambiguous numeric time; use an Excel time")
            if minutes == int(minutes) and hours < 24 and minutes < 60:
                return time(hours, int(minutes))
    raise LogbookError("invalid time")


def _number(value, field):
    if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
        raise LogbookError(f"invalid {field}")
    result = Decimal(str(value))
    if not result.is_finite():
        raise LogbookError(f"invalid {field}")
    return result


def parse_workbook(contents, progress=None):
    workbook = load_workbook(io.BytesIO(contents), read_only=True, data_only=False)
    try:
        if "Logboek" not in workbook.sheetnames:
            raise LogbookError("Logboek sheet is missing")
        worksheet = workbook["Logboek"]
        rows = worksheet.iter_rows(min_col=1, max_col=5, values_only=True)
        header = next(rows, ())
        if len(header) < 5 or tuple(header[i] for i in (0, 1, 3, 4)) != (
            "Datum", "Tijd", "Temp. (C)", "RH%"
        ):
            raise LogbookError("Logboek headers do not match the expected layout")

        readings = []
        seen = set()
        max_row = worksheet.max_row or 1
        last_progress = -1
        if progress is not None:
            progress(5)
        for row_number, row in enumerate(rows, start=2):
            if progress is not None and row_number % 10000 == 0:
                percent = min(95, 5 + int(90 * row_number / max_row))
                if percent > last_progress:
                    progress(percent)
                    last_progress = percent
            values = tuple(row[i] for i in (0, 1, 3, 4))
            if all(value is None for value in values):
                continue
            try:
                recorded_at = datetime.combine(
                    _reading_date(values[0], workbook.epoch),
                    _reading_time(values[1]),
                )
                temperature = _number(values[2], "temperature")
                humidity = _number(values[3], "humidity")
            except LogbookError as error:
                raise LogbookError(f"Logboek row {row_number}: {error}") from error
            if recorded_at in seen:
                raise LogbookError(f"Logboek row {row_number}: duplicate date and time")
            seen.add(recorded_at)
            readings.append((recorded_at, temperature, humidity))
        if not readings:
            raise LogbookError("Logboek contains no readings")
        if progress is not None:
            progress(95)
        return readings
    finally:
        workbook.close()


def import_workbook(path, progress=None, finish_import=None, ensure_worker=None):
    if progress is not None:
        progress(1)
    contents, signature = _read_snapshot(path)
    if progress is None:
        readings = parse_workbook(contents)
    else:
        readings = parse_workbook(contents, progress)

    def ensure_unchanged():
        if ensure_worker is not None:
            ensure_worker()
        if _file_signature(path) != signature:
            raise WorkbookChangedError("Workbook changed during import")

    if progress is not None:
        progress(97)
    if finish_import is None:
        reconcile_readings(readings, ensure_unchanged)
    else:
        reconcile_readings(readings, ensure_unchanged, finish_import)
    LOGGER.info("Imported %d logbook readings", len(readings))
    return signature


class ImportWorker:
    def __init__(self):
        self.worker_id = str(uuid4())
        self.connection = get_connection()
        self.stopped = threading.Event()
        self.lost = threading.Event()
        try:
            self.connection.autocommit = True
            ambient_import_requests.start_worker(self.connection, self.worker_id)
            self.thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
            self.thread.start()
        except (OSError, psycopg2.Error, RuntimeError):
            self.connection.close()
            raise

    def _heartbeat_loop(self):
        while not self.stopped.wait(HEARTBEAT_SECONDS):
            try:
                ambient_import_requests.heartbeat(self.connection, self.worker_id)
            except (OSError, psycopg2.Error, RuntimeError):
                LOGGER.exception("Logbook worker heartbeat failed")
                self.lost.set()
                return

    def ensure_active(self):
        if self.lost.is_set():
            raise WorkerUnavailableError("Logboekimporter is niet meer beschikbaar.")

    def close(self):
        self.stopped.set()
        self.thread.join()
        try:
            if not self.lost.is_set():
                ambient_import_requests.stop_worker(self.connection, self.worker_id)
        finally:
            self.connection.close()


def _process_request(path, worker, request_id):
    last_progress = -1

    def report(value):
        nonlocal last_progress
        worker.ensure_active()
        if value > last_progress:
            ambient_import_requests.set_progress(request_id, value)
            last_progress = value

    def finish(cursor):
        worker.ensure_active()
        ambient_import_requests.finish_request(cursor, request_id, worker.worker_id)

    try:
        return import_workbook(path, report, finish, worker.ensure_active)
    except (OSError, ValueError, KeyError, BadZipFile, ParseError, EOFError,
            psycopg2.Error, RuntimeError) as error:
        LOGGER.exception("Manual logbook import failed")
        message = str(error) if isinstance(error, LogbookError) else (
            "Import mislukt; controleer het logboekbestand en de applicatielog."
        )
        try:
            ambient_import_requests.fail_request(request_id, message)
        except psycopg2.Error as reporting_error:
            LOGGER.exception("Could not record manual import failure")
            raise WorkerUnavailableError(
                "De importstatus kon niet worden opgeslagen."
            ) from reporting_error
        if isinstance(error, WorkerUnavailableError):
            raise
        return None


def _run_manual_import(path, worker, request_id):
    try:
        _process_request(path, worker, request_id)
    except WorkerUnavailableError:
        LOGGER.exception("Manual logbook import stopped")
    finally:
        try:
            worker.close()
        except psycopg2.Error:
            LOGGER.exception("Could not release the logbook import worker")


def start_manual_import(requested_by):
    worker = ImportWorker()
    request_id = None
    try:
        request_id = ambient_import_requests.start_request(requested_by)
        path = Path(os.environ.get("LOGBOOK_XLSX_PATH", DEFAULT_WORKBOOK))
        thread = threading.Thread(
            target=_run_manual_import, args=(path, worker, request_id), daemon=True
        )
        thread.start()
    except (psycopg2.Error, RuntimeError):
        try:
            if request_id is not None:
                ambient_import_requests.fail_request(
                    request_id, "De import kon niet worden gestart."
                )
        finally:
            worker.close()
        raise
    return request_id


if __name__ == "__main__":
    raise SystemExit("Start de logboekimport via de knop op de grafiekenpagina.")
