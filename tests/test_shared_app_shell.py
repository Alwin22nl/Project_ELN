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
    def test_dashboard_renders_shared_navigation_without_afterstorage_controls(self):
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
                        "action": "7d sample Uithalen",
                        "curability_preparation_id": 42,
                        "stage": "7d",
                        "can_remove": True
                    },
                    {
                        "batch_nr": "B-25",
                        "prod_date": datetime(2026, 12, 1),
                        "due_time": datetime(2026, 12, 8, 16, 0),
                        "action": "24h sample Uithalen",
                        "curability_preparation_id": 43,
                        "stage": "24h",
                        "can_remove": False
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
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft",
            return_value=False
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
        self.assertNotIn(b"B-11 \xe2\x80\x94 Product A", response.data)
        self.assertNotIn(b"B-22 AS \xe2\x80\x94 Product B", response.data)
        self.assertNotIn(b'data-select-all="placeBatchList"', response.data)
        self.assertNotIn(b'data-clear-selection="removeBatchList"', response.data)
        self.assertEqual(response.data.count(b'class="dashboard-card-toggle"'), 1)
        self.assertIn(b'aria-label="Kaart inklappen"', response.data)
        self.assertIn(b"globalSearch.focus()", response.data)

    def test_dashboard_card_order(self):
        import app as app_module

        class Row(dict):
            def __getattr__(self, name):
                return datetime(2026, 12, 1) if name.startswith("prod") else "x"

        rows = [Row()]
        keys = [
            "rheology", "skinformation", "tensile", "shore_a", "curability",
            "initial_tack", "density", "adhesion", "epdm_adhesion",
        ]
        context = {key: rows for key in keys}
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context", return_value=context
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Alwin Bos"
                session["role"] = "admin"
            html = client.get("/").get_data(as_text=True)

        links = [
            "tensile.tensile", "shore_a.shore_a", "curability.curability",
            "adhesion.adhesion", "epdm_adhesion.epdm_adhesion", "density.density",
            "initial_tack.initial_tack", "rheology.rheology",
            "skinformation.skinformation",
        ]
        from flask import url_for
        with app_module.app.test_request_context():
            hrefs = [url_for(link) for link in links]
        positions = [html.index(f'<h2><a href="{href}">') for href in hrefs]
        self.assertEqual(positions, sorted(positions))

    def test_test_overview_preserves_links_and_permissions(self):
        import app as app_module
        from config.test import TEST_PAGES
        from flask import url_for

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ) as permissions:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/tests")
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            with app_module.app.test_request_context():
                for test in TEST_PAGES:
                    self.assertIn(f'href="{url_for(test["endpoint"])}"', html)
                    self.assertIn(test["description"], html)
                    self.assertIn(f'href="#catalog-{test["icon"]}"', html)
            self.assertEqual(html.count('class="test-card catalog-card"'), len(TEST_PAGES))
            self.assertNotIn("Beschikbaar", html)
            self.assertNotIn("Alle testen", html)

            permissions.return_value = {"test_catalog.view", "test.rheology"}
            restricted = client.get("/tests").get_data(as_text=True)
            self.assertEqual(restricted.count('class="test-card catalog-card"'), 2)
            self.assertIn("Vloeigedrag en visco-elastische eigenschappen.", restricted)
            self.assertNotIn("Bepaling van de treksterkte en rek bij breuk.", restricted)

    def test_test_overview_layout_and_shared_background_in_browser(self):
        import app as app_module

        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ):
            client = app_module.app.test_client()
            login = client.get("/login")
            self.assertEqual(login.status_code, 200)
            self.assertIn(b'data-sidebar-theme-user=""', login.data)
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"
            response = client.get("/tests")
            self.assertEqual(response.status_code, 200)

        css = (ROOT / "Static" / "style.css").read_text(encoding="utf-8")
        html = response.get_data(as_text=True).replace(
            "</head>", f"<style>{css}</style></head>", 1
        )
        script = """
<script>
window.addEventListener("load", () => {
    try {
        const check = (condition, message) => { if (!condition) throw new Error(message); };
        const grid = document.querySelector(".catalog-grid");
        const cards = [...grid.querySelectorAll(".catalog-card")];
        const gridRect = grid.getBoundingClientRect();
        check(cards.length === 10, "missing cards");
        check(cards.every(card => {
            const rect = card.getBoundingClientRect();
            return rect.width > 0 && rect.left >= gridRect.left - 1 && rect.right <= gridRect.right + 1;
        }), "card overflows grid");
        check(cards[0].getBoundingClientRect().left < cards[1].getBoundingClientRect().left,
            "cards did not form columns");
        const waves = document.querySelector(".app-background-waves");
        const waveStyle = getComputedStyle(waves);
        check(waveStyle.position === "fixed" && waveStyle.pointerEvents === "none",
            "waves do not stay behind the content");
        check(waves.querySelector(".app-wave-top") && waves.querySelector(".app-wave-bottom"),
            "wave shapes are missing");
        const wavesRect = waves.getBoundingClientRect();
        check(Math.abs(wavesRect.right - document.documentElement.clientWidth) <= 1 &&
            Math.abs(wavesRect.bottom - document.documentElement.clientHeight) <= 1,
            "waves do not reach the viewport edges");
        if (window.innerWidth > 700) {
            const sidebarRight = document.querySelector(".sidebar").getBoundingClientRect().right;
            check(Math.abs(wavesRect.left - sidebarRight) <= 1, "waves overlap the sidebar");
        }
        const colours = new Set();
        for (const theme of ["blue", "pink", "green", "yellow"]) {
            if (theme === "blue") delete document.documentElement.dataset.sidebarTheme;
            else document.documentElement.dataset.sidebarTheme = theme;
            colours.add(getComputedStyle(waves.querySelector("#app-wave-top stop")).stopColor);
        }
        check(colours.size === 4, "waves do not follow the theme");
        const originalTop = waves.getBoundingClientRect().top;
        const originalBottom = waves.getBoundingClientRect().bottom;
        document.querySelector(".page").style.minHeight = "2000px";
        window.scrollTo(0, 400);
        check(window.scrollY > 0, "test page did not scroll");
        check(waves.getBoundingClientRect().top === originalTop &&
            waves.getBoundingClientRect().bottom === originalBottom, "waves moved while scrolling");
        cards[0].scrollIntoView({block: "center"});
        const cardRect = cards[0].getBoundingClientRect();
        const hit = document.elementFromPoint(cardRect.left + cardRect.width / 2, cardRect.top + cardRect.height / 2);
        check(cards[0].contains(hit), "waves block card interaction");
        cards[0].focus();
        check(document.activeElement === cards[0], "card cannot receive focus");
        check(getComputedStyle(cards[0]).outlineStyle !== "none", "card focus is not visible");
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
});
</script>
"""
        html = html.replace("</html>", script + "</html>")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.html"
            path.write_text(html, encoding="utf-8")
            for width in (500, 1400):
                result = subprocess.run(
                    [
                        browser, "--headless", "--disable-gpu", "--no-first-run",
                        "--disable-background-networking", f"--window-size={width},1000",
                        "--user-data-dir=" + str(Path(directory) / f"profile-{width}"),
                        "--virtual-time-budget=3000", "--dump-dom", path.as_uri(),
                    ],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
                self.assertIsNotNone(match, f"Browser test did not finish at {width}px")
                self.assertEqual(match.group(1), "passed")

            login_html = login.get_data(as_text=True).replace(
                "</head>", f"<style>{css}</style></head>", 1
            )
            login_script = """
<script>
window.addEventListener("load", () => {
    const waves = document.querySelector(".app-background-waves");
    const blue = getComputedStyle(document.documentElement).getPropertyValue("--app-background").trim();
    const username = document.querySelector('input[name="username"]');
    username.focus();
    document.body.dataset.testResult =
        !document.documentElement.dataset.sidebarTheme &&
        blue === "#f2f6fc" &&
        waves && getComputedStyle(waves).position === "fixed" &&
        getComputedStyle(waves).pointerEvents === "none" &&
        waves.querySelector(".app-wave-top") && waves.querySelector(".app-wave-bottom") &&
        document.activeElement === username ? "passed" : "failed";
});
</script>
"""
            login_path = Path(directory) / "login.html"
            login_path.write_text(login_html.replace("</html>", login_script + "</html>"), encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile-login"),
                    "--virtual-time-budget=3000", "--dump-dom", login_path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
            self.assertIsNotNone(match, "Browser login test did not finish")
            self.assertEqual(match.group(1), "passed")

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
  <div class="dashboard-card"><button type="submit" class="afterstorage-action-button">Place in oven</button></div>
  <form class="login-container" method="post" action="/login"><button type="submit" id="login">Login</button></form>
  <form class="limits-page" method="post" action="/limit">
    <button type="submit" id="primary">Save</button>
    <button type="submit" class="limit-deactivate-button">Deactivate</button>
    <button type="submit" disabled id="disabled">Disabled</button>
  </form>
  <button type="submit" class="btn" id="filter">Filter</button>
  <a href="/overview" class="btn btn-secondary">Wissen</a>
  <button type="submit" class="reject-button">Reject</button>
  <button type="submit" class="danger-button">Delete role</button>
  <button type="button" id="start-timer">Start timer</button>
  <button type="button" data-select-all="batches">Select all</button>
  <template id="row-template"><button type="button" class="remove-row">Remove</button></template>
  <div class="result-tooltip">Results</div>
  <span class="user-active">Active</span>
  <span class="limit-status">Exceeded</span>
  <span class="notification-indicator"></span>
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
    const rootColour = name => {
        const probe = document.createElement("span");
        probe.style.color = getComputedStyle(document.documentElement).getPropertyValue(name);
        document.body.appendChild(probe);
        const colour = getComputedStyle(probe).color;
        probe.remove();
        return colour;
    };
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
        const statuses = [style(".user-active", "backgroundColor"), style(".limit-status", "backgroundColor")];
        const utility = [style("#start-timer", "backgroundImage"), style("[data-select-all]", "backgroundImage")];
        const row = document.getElementById("row-template").content.cloneNode(true);
        document.querySelector(".page").appendChild(row);
        const selected = document.createElement("div");
        selected.className = "curability-selection-item";
        const removeSelection = document.createElement("button");
        removeSelection.type = "button";
        selected.appendChild(removeSelection);
        document.querySelector(".page").appendChild(selected);
        let submissions = 0;
        document.querySelector(".limits-page").addEventListener("submit", event => {
            event.preventDefault();
            submissions++;
        });
        document.getElementById("disabled").click();
        check(submissions === 0, "disabled button submitted the form");
        document.getElementById("primary").click();
        check(submissions === 1 && document.getElementById("primary").form.action.endsWith("/limit"),
            "form submission changed");
        const backgrounds = new Set(), cards = new Set(), panels = new Set(), headers = new Set(), buttons = new Set();
        const tooltips = new Set(), dialogs = new Set(), links = new Set();
        for (const theme of ["blue", "pink", "green", "yellow"]) {
            choose(theme);
            check(document.querySelector(`[data-sidebar-theme-option="${theme}"]`).getAttribute("aria-pressed") === "true",
                theme + " not selected");
            const marker = style(".notification-indicator", "backgroundColor").match(/\\d+/g).map(Number);
            check(marker[0] >= 200 && marker[1] < 40 && marker[2] < 40 &&
                contrast(style(".notification-indicator", "backgroundColor"),
                    style(".notification-indicator", "borderTopColor")) >= 3,
                theme + " notification marker is not a visible red");
            backgrounds.add(style("body", "backgroundColor"));
            cards.add(style(".dashboard-card", "backgroundColor"));
            panels.add(style(".left-panel", "backgroundColor"));
            headers.add(style(".dashboard-card th", "backgroundColor"));
            const gradient = style("#primary", "backgroundImage");
            buttons.add(gradient);
            for (const selector of [".afterstorage-action-button", "#login", ".limit-deactivate-button",
                "#filter", ".btn-secondary", ".reject-button", ".danger-button", ".remove-row",
                ".curability-selection-item button"]) {
                check(style(selector, "backgroundImage") === gradient, theme + " inconsistent button: " + selector);
            }
            tooltips.add(style(".result-tooltip", "backgroundColor"));
            dialogs.add(style(".release-notes-dialog", "backgroundColor"));
            links.add(style("#theme-link", "color"));
            for (const variable of ["--app-button-start", "--app-button-end", "--app-button-hover"]) {
                check(contrast(style("#primary", "color"), rootColour(variable)) >= 4.5,
                    theme + " button contrast: " + variable);
            }
            check(contrast(style("#theme-link", "color"), style("body", "backgroundColor")) >= 4.5,
                theme + " link contrast");
            check(contrast(style("body", "color"), style(".page table", "backgroundColor")) >= 4.5,
                theme + " text contrast");
            document.getElementById("theme-input").focus();
            check(contrast(style("#theme-input", "borderTopColor"), style("#theme-input", "backgroundColor")) >= 3,
                theme + " focus contrast");
            document.getElementById("primary").focus();
            check(document.getElementById("primary").matches(":focus-visible") &&
                style("#primary", "outlineStyle") === "solid" && parseFloat(style("#primary", "outlineWidth")) >= 3,
                theme + " button focus indicator");
            check(statuses.join() === [style(".user-active", "backgroundColor"), style(".limit-status", "backgroundColor")].join(),
                theme + " changed status colours");
            check(utility.join() === [style("#start-timer", "backgroundImage"),
                style("[data-select-all]", "backgroundImage")].join(), theme + " changed utility buttons");
            check(style("#disabled", "cursor") === "not-allowed" && Number(style("#disabled", "opacity")) < 1,
                theme + " disabled button is not distinct");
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

    def test_global_search_enter_is_not_intercepted(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        script = (ROOT / "Static" / "js" / "form_enter_navigation.js").read_text(
            encoding="utf-8"
        )
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertIn('id="globalSearch"', base)
        fixture = """
<!doctype html>
<html><body>
<form class="global-search"><input type="search" id="globalSearch" name="batch_nr"></form>
<form><input id="batchSearchInput" name="batch_nr"></form>
<form><input id="first"><input id="second"></form>
<script>NAVIGATION_SCRIPT</script>
<script>
window.addEventListener("load", () => {
    const pressEnter = element => element.dispatchEvent(
        new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true})
    );
    const searchAllowed = pressEnter(document.getElementById("globalSearch"));
    const batchSearchAllowed = pressEnter(document.getElementById("batchSearchInput"));
    const formBlocked = !pressEnter(document.getElementById("first"));
    const nextFocused = document.activeElement.id === "second";
    document.body.dataset.testResult = searchAllowed && batchSearchAllowed && formBlocked && nextFocused
        ? "passed" : "failed";
});
</script></body></html>
""".replace("NAVIGATION_SCRIPT", script)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "enter.html"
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
        self.assertIn('data-test-result="passed"', result.stdout)

    def test_mix_batch_table_panel_matches_register_panel_height(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        css = (ROOT / "Static" / "style.css").read_text(encoding="utf-8")
        rows = "".join(f"<tr><td>B-{i}</td><td>x</td></tr>" for i in range(80))
        fixture = f"""
<!doctype html>
<html><head><style>{css}</style></head><body>
<div class="container batch-management-layout mix-batch-layout">
  <section class="left-panel"><div style="height:900px">Register</div></section>
  <section class="right-panel"><h2>Laatste</h2>
    <div class="mix-batch-table-wrap"><table class="mix-batch-table"><tbody>{rows}</tbody></table></div>
  </section>
</div>
<script>
window.addEventListener("load", () => {{
    const left = document.querySelector(".left-panel").getBoundingClientRect().height;
    const right = document.querySelector(".right-panel").getBoundingClientRect().height;
    const wrap = document.querySelector(".mix-batch-table-wrap");
    const ok = Math.abs(left - right) < 1 && wrap.scrollHeight > wrap.clientHeight;
    document.body.dataset.testResult = ok ? "passed" : "failed: " + left + " vs " + right;
}});
</script></body></html>
"""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mix.html"
            path.write_text(fixture, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking", "--window-size=1400,1000",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--virtual-time-budget=3000", "--dump-dom", path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser layout test did not finish")
        self.assertEqual(match.group(1), "passed")

    def test_user_menu_closes_on_outside_click_and_escape(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", base, re.DOTALL)
        picker = next(script for script in scripts if "const themeOptions" in script)
        fixture = """
<!doctype html>
<html data-sidebar-theme-user="17"><body>
<details class="sidebar-user-menu" open>
  <summary>User</summary>
  <button data-sidebar-theme-option="blue">Blue</button>
  <button data-sidebar-theme-option="pink">Pink</button>
</details>
<p id="elsewhere">Elsewhere</p>
<script>PICKER_SCRIPT</script>
<script>
window.addEventListener("load", () => {
    const menu = document.querySelector(".sidebar-user-menu");
    const check = (condition, message) => { if (!condition) throw new Error(message); };
    try {
        document.querySelector('[data-sidebar-theme-option="pink"]').click();
        check(menu.open, "closed after choosing a colour");
        document.getElementById("elsewhere").click();
        check(!menu.open, "outside click did not close");
        menu.open = true;
        document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape"}));
        check(!menu.open, "Escape did not close");
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
});
</script></body></html>
""".replace("PICKER_SCRIPT", picker)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "menu.html"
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
        self.assertIsNotNone(match, "Browser menu test did not finish")
        self.assertEqual(match.group(1), "passed")


if __name__ == "__main__":
    unittest.main()
