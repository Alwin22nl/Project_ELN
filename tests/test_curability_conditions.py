import unittest
import re
import subprocess
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from services.curability_conditions import calculate_conditions
from tests.auth_test_helpers import mock_active_user_access
from tests.test_curability_retest import _FakeConnection
from tests.test_mix_weight_calculator import find_browser
from repositories.curability_repository import CurabilityRepository
from models.curability import CurabilityTest


START = datetime(2026, 1, 1, 10)


def reading(attempt, stage, start, at, temperature, humidity):
    return (
        attempt, stage, start, start + timedelta(days=8), at,
        Decimal(temperature) if temperature is not None else None,
        Decimal(humidity) if humidity is not None else None,
    )


def example_rows():
    return [
        reading(1, "24h", START, START, "20", "40"),
        reading(1, "24h", START, START + timedelta(days=1), "22", "44"),
        reading(2, "7d", START, START, "20", "40"),
        reading(2, "7d", START, START + timedelta(days=1), "22", "44"),
        reading(2, "7d", START, START + timedelta(days=7), "24", "48"),
    ]


class ConditionCalculationTests(unittest.TestCase):
    def test_arithmetic_average_and_sample_deviation(self):
        result = calculate_conditions(example_rows())
        self.assertEqual(result["24h"]["temperature"], "21.0 ± 1.4")
        self.assertEqual(result["24h"]["humidity"], "42.0 ± 2.8")
        self.assertEqual(result["7d"]["temperature"], "22.0 ± 2.0")
        self.assertEqual(result["7d"]["humidity"], "44.0 ± 4.0")
        self.assertEqual(result["7d"]["count"], 3)
        self.assertEqual(result["24h"]["end"], "02-01-2026 10:00")
        self.assertEqual(result["7d"]["end"], "08-01-2026 10:00")

    def test_insufficient_readings_and_changed_snapshot(self):
        rows = example_rows()
        few = calculate_conditions([rows[0], rows[2], rows[3]])
        self.assertEqual(few["24h"]["count"], 1)
        self.assertIsNone(few["24h"]["temperature"])
        self.assertNotEqual(few["token"], calculate_conditions(rows)["token"])
        no_reading = calculate_conditions([
            reading(1, "24h", START, None, None, None), rows[2], rows[3]
        ])
        self.assertEqual(no_reading["24h"]["count"], 0)
        self.assertIsNone(no_reading["24h"]["humidity"])

    def test_rounding_uses_one_decimal_and_attempt_changes_invalidate_preview(self):
        rows = example_rows()
        rows[0] = reading(1, "24h", START, START, "20.2", "40.2")
        rows[1] = reading(1, "24h", START, START + timedelta(days=1), "20.3", "40.3")
        result = calculate_conditions(rows)
        self.assertEqual(result["24h"]["temperature"], "20.3 ± 0.1")
        self.assertEqual(result["24h"]["humidity"], "40.3 ± 0.1")
        rows[0] = reading(3, "24h", START, START, "20.2", "40.2")
        rows[1] = reading(3, "24h", START, START + timedelta(days=1), "20.3", "40.3")
        self.assertNotEqual(result["token"], calculate_conditions(rows)["token"])

    def test_repeated_stages_have_distinct_start_times(self):
        later = START + timedelta(days=2)
        result = calculate_conditions([
            reading(3, "24h", later, later, "21", "42"),
            reading(3, "24h", later, later + timedelta(days=1), "23", "46"),
            *example_rows()[2:],
        ])
        self.assertEqual(result["24h"]["start"], "03-01-2026 10:00")
        self.assertEqual(result["24h"]["end"], "04-01-2026 10:00")
        self.assertEqual(result["7d"]["start"], "01-01-2026 10:00")

    def test_incomplete_stages_are_rejected(self):
        with self.assertRaises(ValueError):
            calculate_conditions(example_rows()[:2])


class ConditionsSaveTests(unittest.TestCase):
    def test_changed_preview_and_insufficient_readings_roll_back(self):
        for condition, token in (
            (calculate_conditions(example_rows()), "stale"),
            (calculate_conditions([example_rows()[0], *example_rows()[2:]]), "anything"),
        ):
            with self.subTest(condition=condition, token=token):
                connection = _FakeConnection(completed_stages=["24h", "7d"])
                result = CurabilityTest(
                    sample_id="55", operator_id=7, afterstorage_id=None, remark="",
                    day_1=1, day_7=2, conditions_token=token,
                )
                with patch("repositories.curability_repository.get_connection", return_value=connection), \
                     patch.object(CurabilityRepository, "_conditions_for_preparation", return_value=condition):
                    with self.assertRaises(ValueError):
                        CurabilityRepository().add_results([result])
                self.assertTrue(connection.rolled_back)
                self.assertFalse(connection.committed)
                self.assertFalse(any("INSERT INTO curability" in sql for sql, _ in connection.cursor_value.executed))

    def test_stale_second_row_rolls_back_first_row(self):
        connection = _FakeConnection(completed_stages=["24h", "7d"])
        conditions = calculate_conditions(example_rows())
        results = [
            CurabilityTest("55", None, 7, "", 1, 2, conditions["token"]),
            CurabilityTest("55", 12, 7, "", 1, 2, "stale"),
        ]
        with patch("repositories.curability_repository.get_connection", return_value=connection), \
             patch.object(CurabilityRepository, "_conditions_for_preparation", return_value=conditions):
            with self.assertRaises(ValueError):
                CurabilityRepository().add_results(results)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)
        self.assertEqual(sum("INSERT INTO curability" in sql for sql, _ in connection.cursor_value.executed), 1)


class ConditionsRouteTests(unittest.TestCase):
    def setUp(self):
        import app
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 17
            session["role"] = "QC"

    def test_preview_requires_curability_permission_and_valid_identifiers(self):
        url = "/test/curability/conditions"
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=set()
        ):
            self.assertEqual(self.client.get(url + "?sample_id=1").status_code, 403)
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"test.curability"}
        ), patch("routes.curability.repository.get_conditions_preview", return_value=calculate_conditions(example_rows())) as preview:
            self.assertEqual(self.client.get(url + "?sample_id=invalid").status_code, 400)
            self.assertEqual(self.client.get(url + "?sample_id=1&afterstorage_id=bad").status_code, 400)
            response = self.client.get(url + "?sample_id=1&afterstorage_id=4")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["24h"]["temperature"], "21.0 ± 1.4")
            preview.assert_called_once_with(1, 4)

    def test_failed_save_preserves_measurements_for_retry(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"test.curability"}
        ), patch("routes.curability.service.submit_test_result", side_effect=ValueError("Stale")), \
             patch("routes.curability.service.get_test_overview", return_value=([], [])):
            response = self.client.post("/test/curability/curability_test", data={
                "sample_id[]": "55", "afterstorage_id[]": "", "remark[]": "check",
                "day_1[]": "1.5", "day_7[]": "2.5", "conditions_token[]": "stale",
            })
        self.assertEqual(response.status_code, 400)
        text = response.get_data(as_text=True)
        self.assertIn('"day_1": "1.5"', text)
        self.assertIn('"day_7": "2.5"', text)
        self.assertIn('"remark": "check"', text)

    def test_browser_preview_multiple_rows_and_stale_responses(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        samples = [
            {"sample_id": 1, "afterstorage_id": None, "display_name": "A", "product_name": "P"},
            {"sample_id": 2, "afterstorage_id": 9, "display_name": "B", "product_name": "P"},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"test.curability"}
        ), patch("routes.curability.service.get_test_overview", return_value=(samples, [])):
            html = self.client.get("/test/curability/curability_test").get_data(as_text=True)
        static = Path(__file__).resolve().parents[1] / "Static"
        js = (static / "js" / "curability.js").read_text(encoding="utf-8")
        css = (static / "style.css").read_text(encoding="utf-8")
        html = html.replace("</head>", "<style>" + css + "</style></head>")
        stub = """
        <script>
        window.previewRequests = [];
        window.fetch = async function(url) {
            window.previewRequests.push(url);
            const slow = url.includes('sample_id=2');
            await new Promise(resolve => setTimeout(resolve, slow ? 700 : 20));
            const result = slow
                ? { count: 1, start: '11-09-2026 11:12', end: '12-09-2026 11:12', temperature: null, humidity: null }
                : { count: 4, start: '11-09-2026 11:12', end: '12-09-2026 11:12', temperature: '21.0 ± 1.4', humidity: '42.0 ± 2.8' };
            const week = slow ? result : {...result, count: 35, end: '18-09-2026 11:12'};
            return { ok: true, json: async () => ({'24h': result, '7d': week, token: slow ? 'old' : 'fresh'}) };
        };
        </script>
        """
        html = re.sub(r'<script src="[^"]*curability\.js"></script>',
                      lambda match: stub + "<script>" + js + "</script>", html)
        check = """
        <script>
        window.addEventListener('load', async () => {
            const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
            const change = el => el.dispatchEvent(new Event('change', {bubbles:true}));
            const input = el => el.dispatchEvent(new Event('input', {bubbles:true}));
            const setMeasurements = row => {
                for (const name of ['day_1[]', 'day_7[]']) {
                    const field = row.querySelector(`[name="${name}"]`);
                    field.value = '1';
                    input(field);
                }
            };
            try {
                const first = document.querySelector('.batch-row');
                first.querySelector('.sample-select').value = '1';
                change(first.querySelector('.sample-select'));
                const table = document.getElementById('batch-table');
                const initialRowHeight = first.getBoundingClientRect().height;
                const initialColumnWidths = Array.from(first.cells, cell => cell.getBoundingClientRect().width);
                const firstCard = document.querySelector('.conditions-card');
                const day1 = first.querySelector('[name="day_1[]"]');
                day1.value = '1';
                input(day1);
                await wait(450);
                if (first.querySelector('[name="temp_day1[]"]').value !== '21.0 ± 1.4') throw Error('single-stage preview');
                if (first.querySelector('[name="temp_day7[]"]').value) throw Error('unentered stage preview');
                if (first.querySelector('.conditions-token').value) throw Error('incomplete token');
                if (firstCard.querySelectorAll('.conditions-period').length !== 1) throw Error('unentered stage summary');
                const day7 = first.querySelector('[name="day_7[]"]');
                day7.value = '1';
                input(day7);
                await wait(450);
                if (first.querySelector('.conditions-token').value !== 'fresh') throw Error('first token');
                if (first.querySelector('[name="temp_day1[]"]').value !== '21.0 ± 1.4') throw Error('first value');
                if (!first.querySelector('[name="temp_day1[]"]').readOnly) throw Error('editable condition');
                const periods = firstCard.querySelectorAll('.conditions-period');
                if (periods.length !== 2) throw Error('period summaries');
                if (periods[0].querySelector('.conditions-period-heading').textContent !== '24 uur · 4 metingen') throw Error('24h count');
                if (periods[0].querySelector('.conditions-period-dates').textContent !== '11-09-2026 11:12 – 12-09-2026 11:12') throw Error('24h dates');
                if (periods[1].querySelector('.conditions-period-heading').textContent !== '7 dagen · 35 metingen') throw Error('7d count');
                if (periods[1].querySelector('.conditions-period-dates').textContent !== '11-09-2026 11:12 – 18-09-2026 11:12') throw Error('7d dates');
                if (getComputedStyle(firstCard).borderTopStyle !== 'solid') throw Error('summary style');
                if (!firstCard.querySelector('.conditions-batch').textContent.includes('A')) throw Error('first batch label');
                if (table.contains(firstCard)) throw Error('summary inside table');
                if (Math.abs(first.getBoundingClientRect().height - initialRowHeight) > 1) throw Error('row height changed');
                if (Array.from(first.cells).some((cell, index) => Math.abs(cell.getBoundingClientRect().width - initialColumnWidths[index]) > 1)) throw Error('column width changed');

                document.getElementById('add-row').click();
                const second = document.querySelectorAll('.batch-row')[1];
                const secondCard = document.querySelectorAll('.conditions-card')[1];
                second.querySelector('.sample-select').value = '2';
                change(second.querySelector('.sample-select'));
                setMeasurements(second);
                await wait(1100);
                if (second.querySelector('.conditions-token').value) throw Error('insufficient token');
                if (!secondCard.querySelector('.conditions-period-warning').textContent.includes('Minimaal twee')) throw Error('missing warning');
                if (!secondCard.querySelector('.conditions-period-heading').textContent.includes('1 meting')) throw Error('singular count');
                if (!secondCard.querySelector('.conditions-batch').textContent.includes('B')) throw Error('second batch label');
                if (first.querySelector('.conditions-token').value !== 'fresh') throw Error('other row changed');

                if (document.querySelectorAll('#refresh-conditions').length !== 1) throw Error('missing central refresh');
                if (document.querySelector('.batch-row button:not(.remove-row)')) throw Error('row refresh button');
                const refresh = document.getElementById('refresh-conditions');
                const refreshBounds = refresh.getBoundingClientRect();
                const actionBounds = refresh.parentElement.getBoundingClientRect();
                if (Math.abs(refreshBounds.left + refreshBounds.right - actionBounds.left - actionBounds.right) > 1) throw Error('refresh not centered');
                if (refreshBounds.bottom > document.getElementById('batch-table').getBoundingClientRect().top) throw Error('refresh not above table');
                if (getComputedStyle(refresh).backgroundImage !== getComputedStyle(document.querySelector('#curability-results-form button[type="submit"]')).backgroundImage) throw Error('refresh style differs');
                const requestsBeforeRefresh = window.previewRequests.length;
                refresh.click();
                await wait(300);
                const refreshed = window.previewRequests.slice(requestsBeforeRefresh);
                if (!refreshed.some(url => url.includes('sample_id=1'))) throw Error('first row not refreshed');
                if (!refreshed.some(url => url.includes('sample_id=2'))) throw Error('second row not refreshed');
                second.querySelector('.sample-select').value = '1';
                change(second.querySelector('.sample-select'));
                await wait(1100);
                if (second.querySelector('.conditions-token').value !== 'fresh') throw Error('stale response won');
                if (second.querySelector('[name="rh_day7[]"]').value !== '42.0 ± 2.8') throw Error('second value');
                if (!secondCard.querySelector('.conditions-batch').textContent.includes('A')) throw Error('updated batch label');
                first.querySelector('.remove-row').click();
                if (document.querySelectorAll('.conditions-card').length !== 1 || !secondCard.isConnected) throw Error('wrong summary removed');
                second.querySelector('.sample-select').value = '2';
                change(second.querySelector('.sample-select'));
                await wait(300);
                second.querySelector('.remove-row').click();
                await wait(800);
                if (document.querySelector('.conditions-card')) throw Error('removed summary returned');
                document.body.dataset.testResult = 'passed';
            } catch (error) {
                document.body.dataset.testResult = 'failed';
                document.body.dataset.testError = error.message;
            }
        });
        </script>
        """
        html = html.replace("</html>", check + "</html>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "curability.html"
            path.write_text(html, encoding="utf-8")
            completed = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking",
                 "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=7000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertRegex(completed.stdout, r'<body[^>]*data-test-result="passed"')


if __name__ == "__main__":
    unittest.main()
