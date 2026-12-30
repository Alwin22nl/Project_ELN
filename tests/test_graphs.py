import json
import re
import subprocess
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from services.permissions_service import PermissionsService
from repositories.ambient_import_requests import ImportAlreadyRunning
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


ROOT = Path(__file__).resolve().parents[1]


class GraphPageTests(unittest.TestCase):
    def setUp(self):
        import app
        self.client = app.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 17
            session["role"] = "QC"

    def test_graph_catalog_and_year_page_use_separate_permissions(self):
        rows = [
            {"recorded_at": datetime(2026, 1, 2, 8, 15),
             "temperature_c": Decimal("20.5"), "humidity_percent": Decimal("45.3")},
            {"recorded_at": datetime(2026, 12, 3, 10, 30),
             "temperature_c": Decimal("22"), "humidity_percent": Decimal("40")},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"graphs.view"}
        ), patch("routes.graphs.ambient_logbook_repository.get_graph_data",
                 return_value=([2026, 2025], rows)) as get_data:
            catalog = self.client.get("/graphs")
            page = self.client.get("/graphs/ambient?year=2026")
            denied = self.client.post("/graphs/ambient/import")
            invalid = self.client.get("/graphs/ambient?year=not-a-year")
        self.assertEqual(catalog.status_code, 200)
        self.assertIn(b"Temperatuur en luchtvochtigheid", catalog.data)
        self.assertRegex(catalog.data, rb"<title>\s*Grafieken - Zettex ELN\s*</title>")
        self.assertIn(b"<h1>Grafieken</h1>", catalog.data)
        self.assertIn(b"<span>Grafieken</span>", catalog.data)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(invalid.status_code, 400)
        get_data.assert_called_once_with(2026)
        html = page.get_data(as_text=True)
        self.assertIn("terug naar Grafieken</a>", html)
        self.assertIn('id="temperature-chart"', html)
        self.assertIn('id="humidity-chart"', html)
        self.assertNotIn('id="ambient-import-button"', html)
        payload = re.search(
            r'<script id="ambient-readings-data" type="application/json">(.*?)</script>', html
        ).group(1)
        readings = json.loads(payload)
        self.assertEqual(len(readings), 2)
        self.assertEqual(readings[0]["recorded_at"], "2026-01-02T08:15:00")
        self.assertEqual(readings[0]["temperature"], "20.5")
        self.assertEqual(readings[0]["humidity"], "45.3")

    def test_empty_year_and_unauthorized_access(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"graphs.view"}
        ), patch("routes.graphs.ambient_logbook_repository.get_graph_data", return_value=([], [])):
            html = self.client.get("/graphs/ambient?year=2024").get_data(as_text=True)
            self.assertIn("Geen metingen gevonden voor 2024.", html)
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=set()
        ):
            for url in ("/graphs", "/graphs/ambient", "/graphs/ambient/import/status"):
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_viewing_graphs_does_not_start_an_import(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"graphs.view", "graphs.import"}
        ), patch("routes.graphs.ambient_logbook_repository.get_graph_data", return_value=([], [])), \
             patch("routes.graphs.ambient_import_requests.get_status",
                   return_value={"available": False, "request": None}), \
             patch("routes.graphs.start_manual_import") as start_import:
            self.assertEqual(self.client.get("/graphs/ambient").status_code, 200)
            self.assertEqual(self.client.get("/graphs/ambient/import/status").status_code, 200)
        start_import.assert_not_called()

    def test_manual_import_requires_both_permissions_and_csrf(self):
        permissions = {"graphs.view", "graphs.import"}
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=permissions
        ), patch(
            "routes.graphs.ambient_logbook_repository.get_graph_data", return_value=([], [])
        ), patch(
            "routes.graphs.start_manual_import", return_value="request"
        ) as start_import:
            page = self.client.get("/graphs/ambient")
            self.assertIn(b'id="ambient-import-button"', page.data)
            self.assertEqual(self.client.post("/graphs/ambient/import").status_code, 403)
            with self.client.session_transaction() as session:
                token = session["ambient_import_csrf"]
            result = self.client.post("/graphs/ambient/import", headers={"X-CSRF-Token": token})
            self.assertEqual(result.status_code, 202)
            self.assertEqual(result.get_json()["request_id"], "request")
            start_import.assert_called_once_with(17)
            start_import.side_effect = ImportAlreadyRunning()
            result = self.client.post("/graphs/ambient/import", headers={"X-CSRF-Token": token})
            self.assertEqual(result.status_code, 409)

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"graphs.import"}
        ):
            self.assertEqual(self.client.post(
                "/graphs/ambient/import", headers={"X-CSRF-Token": token}
            ).status_code, 403)

    def test_import_permission_requires_view_permission_when_assigning_roles(self):
        repository = Mock()
        repository.get_roles.return_value = ["QC"]
        service = PermissionsService(repository)
        with self.assertRaises(ValueError):
            service.replace_role_permissions("QC", {"graphs.import"})
        repository.replace_role_permissions.assert_not_called()

    def test_graphs_render_each_reading_as_a_line_without_markers(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        rows = [
            {"recorded_at": datetime(2026, 1, 2, 8, 15),
             "temperature_c": Decimal("20.5"), "humidity_percent": Decimal("45.3")},
            {"recorded_at": datetime(2026, 12, 3, 10, 30),
             "temperature_c": Decimal("22"), "humidity_percent": Decimal("40")},
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value={"graphs.view"}
        ), patch("routes.graphs.ambient_logbook_repository.get_graph_data", return_value=([2026], rows)):
            html = self.client.get("/graphs/ambient?year=2026").get_data(as_text=True)
        script = (ROOT / "Static" / "js" / "graphs.js").read_text(encoding="utf-8")
        html = re.sub(r'<script src="[^"]*graphs\.js" defer></script>',
                      lambda match: "<script>" + script + "</script>", html)
        check = """
        <script>
        const temp = document.querySelector('#temperature-chart polyline');
        const humidity = document.querySelector('#humidity-chart polyline');
        const tempPoints = temp.getAttribute('points').split(' ');
        const humidityPoints = humidity.getAttribute('points').split(' ');
        const good = !document.querySelector('.ambient-chart circle')
            && tempPoints.length === 2 && humidityPoints.length === 2
            && Number(tempPoints[0].split(',')[0]) < Number(tempPoints[1].split(',')[0])
            && !temp.getAttribute('points').includes('NaN')
            && !humidity.getAttribute('points').includes('NaN')
            && document.querySelector('.ambient-readings').textContent.includes('20.5');
        document.body.dataset.testResult = good ? 'passed' : 'failed';
        </script>
        """
        html = html.replace("</html>", check + "</html>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graphs.html"
            path.write_text(html, encoding="utf-8")
            result = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking", "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=3000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r'<body[^>]*data-test-result="passed"')

    def test_import_button_shows_numeric_progress_in_a_browser(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"graphs.view", "graphs.import"}
        ), patch("routes.graphs.ambient_logbook_repository.get_graph_data", return_value=([], [])):
            html = self.client.get("/graphs/ambient?year=2026").get_data(as_text=True)
        script = (ROOT / "Static" / "js" / "graphs.js").read_text(encoding="utf-8")
        fake_fetch = """
        <script>
        window.importSent = false;
        window.retryEnabled = false;
        window.fetch = async (url, options = {}) => {
            if (options.method === 'POST') {
                window.importSent = Boolean(options.headers['X-CSRF-Token']);
                return {ok: true, json: async () => ({request_id: 'request'})};
            }
            return {ok: true, json: async () => window.importSent
                ? {available: true, request: {request_id: 'request', status: 'running', progress: 47, message: null}}
                : {available: false, request: {request_id: 'old', status: 'running', progress: 25, message: null}}
            };
        };
        </script>
        """
        html = re.sub(r'<script src="[^"]*graphs\.js" defer></script>',
                      lambda match: fake_fetch + "<script>" + script + "</script>", html)
        check = """
        <script>
        setTimeout(() => {
            const button = document.getElementById('ambient-import-button');
            window.retryEnabled = !button.disabled &&
                document.getElementById('ambient-import-status').textContent.includes('opnieuw');
            button.click();
        }, 100);
        setTimeout(() => {
            const progress = document.getElementById('ambient-import-progress');
            const status = document.getElementById('ambient-import-status');
            document.body.dataset.testResult = window.retryEnabled && window.importSent && progress.value === 47
                && status.textContent.includes('47%') ? 'passed' : 'failed';
        }, 2500);
        </script>
        """
        html = html.replace("</html>", check + "</html>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graphs-import.html"
            path.write_text(html, encoding="utf-8")
            result = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking", "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=3000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r'<body[^>]*data-test-result="passed"')

    def test_single_reading_is_explained_without_a_marker(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        script = (ROOT / "Static" / "js" / "graphs.js").read_text(encoding="utf-8")
        reading = [{"recorded_at": "2026-01-02T08:15:00",
                    "recorded_at_display": "02-01-2026 08:15:00",
                    "temperature": "0", "humidity": "0"}]
        html = """
        <html><body><select id="graph-year"><option value="2026">2026</option></select>
        <svg id="temperature-chart"></svg><svg id="humidity-chart"></svg>
        <script id="ambient-readings-data" type="application/json">""" + json.dumps(reading) + """</script>
        <script>""" + script + """</script>
        <script>
        const temp = document.getElementById('temperature-chart');
        const humidity = document.getElementById('humidity-chart');
        const good = !document.querySelector('svg circle, svg polyline')
            && temp.textContent.includes('Eén meetwaarde: 0 °C')
            && humidity.textContent.includes('Eén meetwaarde: 0 % RH')
            && !temp.outerHTML.includes('NaN')
            && !humidity.outerHTML.includes('NaN');
        document.body.dataset.testResult = good ? 'passed' : 'failed';
        </script></body></html>
        """
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "single.html"
            path.write_text(html, encoding="utf-8")
            result = subprocess.run(
                [browser, "--headless", "--disable-gpu", "--no-first-run",
                 "--disable-background-networking", "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--virtual-time-budget=3000", "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(result.stdout, r'<body[^>]*data-test-result="passed"')


if __name__ == "__main__":
    unittest.main()
