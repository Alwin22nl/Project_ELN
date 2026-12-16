import json
import re
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


ROOT = Path(__file__).resolve().parents[1]

class SharedAppShellTests(unittest.TestCase):
    def test_dashboard_renders_shared_navigation_and_afterstorage_controls(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={
                "curability_schedule": [
                    {
                        "batch_nr": "B-24",
                        "prod_date": datetime(2026, 12, 1),
                        "due_time": datetime(2026, 12, 8, 14, 28),
                        "action": "7d sample Uithalen"
                    }
                ],
                "after_storage_schedule": [
                    {
                        "sample_id": 11,
                        "afterstorage_id": None,
                        "batch_nr": "B-11",
                        "product_name": "Product A",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Place in oven"
                    },
                    {
                        "sample_id": 22,
                        "afterstorage_id": 32,
                        "batch_nr": "B-22",
                        "product_name": "Product B",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Remove from oven"
                    }
                ]
            }
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Alwin Bos"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/static/Pictures/pictogram.svg"', response.data)
        self.assertIn(b'class="sidebar"', response.data)
        self.assertIn(b'class="nav-link active"', response.data)
        self.assertIn(b'id="globalSearch"', response.data)
        self.assertIn(b'placeholder="Batch zoeken in ELN..."', response.data)
        self.assertIn(b'id="changeRequestBell"', response.data)
        self.assertNotIn(b'id="topbarHelpButton"', response.data)
        self.assertIn(b'id="releaseNotesButton"', response.data)
        self.assertIn(b'id="releaseNotesDialog"', response.data)
        self.assertIn(b'data-sidebar-theme-user="17"', response.data)
        self.assertIn(b'data-sidebar-theme-option="blue"', response.data)
        self.assertIn(b'data-sidebar-theme-option="pink"', response.data)
        self.assertIn(b'data-sidebar-theme-option="green"', response.data)
        self.assertIn(b'data-sidebar-theme-option="yellow"', response.data)
        self.assertIn(b'aria-label="Kleurenschema app"', response.data)
        self.assertIn(b"Uitharding in diepte agenda", response.data)
        self.assertIn(b"B-11 \xe2\x80\x94 Product A", response.data)
        self.assertIn(b"B-22 AS \xe2\x80\x94 Product B", response.data)
        self.assertIn(b'data-select-all="placeBatchList"', response.data)
        self.assertIn(b'data-clear-selection="removeBatchList"', response.data)
        self.assertEqual(response.data.count(b'class="dashboard-card-toggle"'), 2)
        self.assertIn(b'aria-label="Kaart inklappen"', response.data)
        self.assertIn(b"globalSearch.focus()", response.data)

    def test_app_theme_switching_restoration_and_user_isolation(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", base, re.DOTALL)
        early = next(script for script in scripts if "const savedTheme" in script)
        picker = next(script for script in scripts if "const themeOptions" in script)
        css = "\n".join(
            (ROOT / path).read_text(encoding="utf-8")
            for path in (
                Path("Static") / "style.css",
                Path("Static") / "css" / "limits.css",
                Path("Static") / "css" / "limit_exceedances.css",
            )
        )
        fixture = """
<!doctype html>
<html data-sidebar-theme-user="17"><head><style>THEME_CSS</style>
<script>EARLY_SCRIPT</script></head><body>
<div class="page">
  <div class="dashboard-card"><table><thead><tr><th>Heading</th></tr></thead></table></div>
  <div class="left-panel">Panel <input id="theme-input"></div>
  <a id="theme-link" href="#">Details</a>
  <div class="limits-page"><button id="primary">Save</button>
    <button class="limit-deactivate-button">Deactivate</button></div>
  <div class="result-tooltip">Results</div>
  <span class="user-active">Active</span>
  <span class="limit-status">Exceeded</span>
</div>
<dialog class="release-notes-dialog">Notes</dialog>
<button data-sidebar-theme-option="blue">Blue</button>
<button data-sidebar-theme-option="pink">Pink</button>
<button data-sidebar-theme-option="green">Green</button>
<button data-sidebar-theme-option="yellow">Yellow</button>
<script>PICKER_SCRIPT</script>
<script>
window.addEventListener("load", async () => {
    const check = (condition, message) => { if (!condition) throw new Error(message); };
    const style = (selector, property) => getComputedStyle(document.querySelector(selector))[property];
    const choose = theme => document.querySelector(`[data-sidebar-theme-option="${theme}"]`).click();
    const contrast = (a, b) => {
        const luminance = colour => {
            const channels = colour.match(/\\d+/g).slice(0, 3).map(Number).map(value => {
                value /= 255;
                return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
        };
        const values = [luminance(a), luminance(b)].sort((x, y) => y - x);
        return (values[0] + 0.05) / (values[1] + 0.05);
    };
    const early = EARLY_JSON;
    const picker = PICKER_JSON;
    const loadUser = user => new Promise(resolve => {
        const frame = document.createElement("iframe");
        frame.onload = () => resolve(frame);
        frame.srcdoc = '<html data-sidebar-theme-user="' + user + '"><head><script>' +
            early + '<' + '/script></head><body>' +
            ['blue', 'pink', 'green', 'yellow'].map(theme =>
                '<button data-sidebar-theme-option="' + theme + '"></button>'
            ).join('') + '<script>' + picker + '<' + '/script></body></html>';
        document.body.appendChild(frame);
    });
    try {
        check(!document.documentElement.dataset.sidebarTheme, "default is not blue");
        const statuses = [style(".user-active", "backgroundColor"), style(".limit-status", "backgroundColor"),
            style(".limit-deactivate-button", "backgroundColor")];
        const backgrounds = new Set(), cards = new Set(), panels = new Set(), headers = new Set(), buttons = new Set();
        const tooltips = new Set(), dialogs = new Set(), links = new Set();
        for (const theme of ["blue", "pink", "green", "yellow"]) {
            choose(theme);
            check(document.querySelector(`[data-sidebar-theme-option="${theme}"]`).getAttribute("aria-pressed") === "true",
                theme + " not selected");
            backgrounds.add(style("body", "backgroundColor"));
            cards.add(style(".dashboard-card", "backgroundColor"));
            panels.add(style(".left-panel", "backgroundColor"));
            headers.add(style(".dashboard-card th", "backgroundColor"));
            buttons.add(style("#primary", "backgroundColor"));
            tooltips.add(style(".result-tooltip", "backgroundColor"));
            dialogs.add(style(".release-notes-dialog", "backgroundColor"));
            links.add(style("#theme-link", "color"));
            check(contrast(style("#primary", "color"), style("#primary", "backgroundColor")) >= 4.5,
                theme + " button contrast");
            check(contrast(style("#theme-link", "color"), style("body", "backgroundColor")) >= 4.5,
                theme + " link contrast");
            check(contrast(style("body", "color"), style(".page table", "backgroundColor")) >= 4.5,
                theme + " text contrast");
            document.getElementById("theme-input").focus();
            check(contrast(style("#theme-input", "borderTopColor"), style("#theme-input", "backgroundColor")) >= 3,
                theme + " focus contrast");
            check(statuses.join() === [style(".user-active", "backgroundColor"), style(".limit-status", "backgroundColor"),
                style(".limit-deactivate-button", "backgroundColor")].join(), theme + " changed status colours");
        }
        check([backgrounds, cards, panels, headers, buttons, tooltips, dialogs, links].every(colours => colours.size === 4),
            "a main app surface or accent did not change");
        choose("pink");
        const restored = await loadUser("17");
        check(restored.contentDocument.documentElement.dataset.sidebarTheme === "pink", "saved theme was not restored");
        check(restored.contentDocument.querySelector('[data-sidebar-theme-option="pink"]').getAttribute("aria-pressed") === "true",
            "restored picker state incorrect");
        const other = await loadUser("22");
        check(!other.contentDocument.documentElement.dataset.sidebarTheme, "other user did not default to blue");
        other.contentDocument.querySelector('[data-sidebar-theme-option="green"]').click();
        check(localStorage.getItem("eln-sidebar-theme:17") === "pink", "other user overwrote the preference");
        check((await loadUser("22")).contentDocument.documentElement.dataset.sidebarTheme === "green",
            "other user's preference was not restored");
        check((await loadUser("17")).contentDocument.documentElement.dataset.sidebarTheme === "pink",
            "original user's preference was not restored");
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
});
</script></body></html>
"""
        fixture = (
            fixture.replace("THEME_CSS", css)
            .replace("EARLY_SCRIPT", early)
            .replace("PICKER_SCRIPT", picker)
            .replace("EARLY_JSON", json.dumps(early))
            .replace("PICKER_JSON", json.dumps(picker))
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "theme.html"
            path.write_text(fixture, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--virtual-time-budget=3000", "--dump-dom", path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser theme test did not finish")
        self.assertEqual(match.group(1), "passed")


if __name__ == "__main__":
    unittest.main()
