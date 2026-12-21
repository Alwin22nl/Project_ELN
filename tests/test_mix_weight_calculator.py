import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from services.samples_service import SamplesService
from tests.auth_test_helpers import mock_active_user_access


ROOT = Path(__file__).resolve().parents[1]


def find_browser():
    for name in ("chrome", "chromium", "chromium-browser", "msedge"):
        browser = shutil.which(name)
        if browser:
            return browser
    for variable, relative in (
        ("PROGRAMFILES", r"Google\Chrome\Application\chrome.exe"),
        ("PROGRAMFILES(X86)", r"Microsoft\Edge\Application\msedge.exe"),
    ):
        base = os.environ.get(variable)
        if base:
            browser = Path(base) / relative
            if browser.is_file():
                return str(browser)
    return None


class MixWeightCalculatorTests(unittest.TestCase):
    def test_numeric_result_is_registered_with_existing_decimal_calculation(self):
        repository = Mock()
        repository.product_exists.return_value = True
        repository.mix_batch_exists.return_value = False

        error = SamplesService(repository).register_mix_batch({
            "batch_nr": "MIX-1",
            "mix_date": "2026-12-01",
            "product_id": "12",
            "initial_weight_kg": "0.3",
            "initial_weight_expression": "=0,1+0.2",
            "initial_vtmo_kg": "0",
            "moisture_ppm": "2300",
        })

        self.assertIsNone(error)
        saved = repository.add_mix_batch.call_args.args[0]
        self.assertEqual(saved.initial_weight_kg, Decimal("0.3"))
        self.assertEqual(saved.initial_weight_expression, "=0,1+0.2")
        self.assertEqual(saved.new_total_weight_kg, Decimal("0.3"))

    def test_expression_is_validated_against_the_registered_total(self):
        examples = (
            ("=860+956+28", "1844", True),
            (" = 0,1 + 0.2 ", "0.3", True),
            ("0.10000000000000000000000000001+0.2", "0.30000000000000000000000000001", True),
            ("1e3", "1000", True),
            ("2,5", "2.5", True),
            ("=860+956+28", "1845", False),
            ("=1+", "1", False),
            ("1e3+2", "1002", False),
            ("1-2", "1", False),
            ("=0+0", "1", False),
            ("1e-400", "1e-400", False),
        )
        for expression, weight, valid in examples:
            with self.subTest(expression=expression):
                repository = Mock()
                repository.product_exists.return_value = True
                repository.mix_batch_exists.return_value = False
                form = {
                    "batch_nr": "MIX-1",
                    "mix_date": "2026-12-01",
                    "product_id": "12",
                    "initial_weight_kg": weight,
                    "initial_weight_expression": expression,
                    "initial_vtmo_kg": "0",
                    "moisture_ppm": "2300",
                }
                error = SamplesService(repository).register_mix_batch(form)
                if valid:
                    self.assertIsNone(error)
                    self.assertEqual(
                        repository.add_mix_batch.call_args.args[0].initial_weight_expression,
                        expression,
                    )
                else:
                    self.assertIsNotNone(error)
                    repository.add_mix_batch.assert_not_called()

    def test_validation_error_preserves_numeric_weight_and_expression(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ), patch(
            "routes.samples.service.get_products",
            return_value=[{"product_id": 12, "product_name": "Product"}],
        ), patch(
            "routes.samples.service.get_recent_mix_batches",
            return_value=[],
        ), patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 0, "draft_data": {}},
        ), patch(
            "routes.samples.service.register_mix_batch",
            return_value="Een ander veld is ongeldig.",
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            response = client.post("/mix_batches", data={
                "initial_weight_kg": "1844",
                "initial_weight_expression": "=860+956+28",
                "draft_revision": "0",
            })

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertRegex(html, r'name="initial_weight_kg"\s+value="1844"')
        self.assertRegex(
            html, r'name="initial_weight_expression"\s+value="=860\+956\+28"'
        )
        self.assertIn("Een ander veld is ongeldig.", html)

    def test_browser_focus_validation_preview_and_submission(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        template = (ROOT / "templates" / "mix_batches.html").read_text(encoding="utf-8")
        script = template.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        fixture = """
<!doctype html>
<form id="mix-form">
    <input id="initial-weight" name="initial_weight_kg" value="1844" required>
    <input id="initial-weight-expression" name="initial_weight_expression" type="hidden" value="=860+956+28">
    <small id="initial-weight-error"></small>
    <input id="moisture-ppm" type="number" value="2300" required>
    <input id="initial-vtmo" type="number" value="0">
    <output id="vtmo-amount"></output>
    <button type="submit">Save</button>
</form>
<form><select id="mix-product-filter"><option>All</option></select></form>
<script>CALCULATOR_SCRIPT</script>
<script>
window.addEventListener("load", () => setTimeout(() => {
    const form = document.getElementById("mix-form");
    const weight = document.getElementById("initial-weight");
    const expression = document.getElementById("initial-weight-expression");
    const error = document.getElementById("initial-weight-error");
    const output = document.getElementById("vtmo-amount");
    const moisture = document.getElementById("moisture-ppm");
    let submitted = null;
    form.addEventListener("submit", event => {
        event.preventDefault();
        submitted = {weight: weight.value, expression: expression.value};
    });
    const check = (condition, message) => { if (!condition) throw new Error(message); };
    const edit = value => {
        weight.focus();
        weight.value = value;
        weight.dispatchEvent(new Event("input", {bubbles: true}));
    };
    try {
        check(weight.value === "1844", "restored form did not show the total");
        moisture.focus();
        const wheel = new WheelEvent("wheel", {bubbles: true, cancelable: true, deltaY: 100});
        moisture.dispatchEvent(wheel);
        check(moisture.value === "2300", "scroll changed moisture");
        check(document.activeElement !== moisture, "scroll left moisture focused");
        check(!wheel.defaultPrevented, "scrolling the page was blocked");
        const vtmo = document.getElementById("initial-vtmo");
        vtmo.focus();
        vtmo.dispatchEvent(new WheelEvent("wheel", {bubbles: true, cancelable: true, deltaY: 100}));
        check(document.activeElement === vtmo, "scroll affected another input");
        moisture.value = "2400";
        moisture.dispatchEvent(new Event("input", {bubbles: true}));
        check(output.textContent === "29.5", "editing moisture did not update the preview");
        moisture.value = "2300";
        moisture.dispatchEvent(new Event("input", {bubbles: true}));
        weight.focus();
        check(weight.value === "=860+956+28", "restored form lost the expression");
        weight.blur();
        edit("=860+956+28");
        check(output.textContent.includes("Vul gewicht"), "preview changed before blur");
        check(document.activeElement === weight, "weight could not receive focus");
        weight.blur();
        check(weight.value === "1844", "incorrect total for example");
        check(output.textContent === "28.5", "incorrect VTMO preview");
        weight.focus();
        check(weight.value === "=860+956+28", "expression not restored on focus");

        edit("=0,1 + 0.2");
        check(output.textContent.includes("Vul gewicht"), "stale preview remained");
        weight.blur();
        check(weight.value === "0.3", "decimal sum is not exact");
        weight.focus();
        check(weight.value === "=0,1 + 0.2", "decimal expression not restored");

        edit("2,25+1.5");
        weight.blur();
        check(weight.value === "3.75", "optional equals or decimal separator failed");
        edit("1e3");
        weight.blur();
        check(weight.value === "1e3", "plain numeric input changed");

        for (const invalid of ["=1+", "=1-2", "=1*2", "=0+0", "=1+NaN"]) {
            edit(invalid);
            weight.blur();
            check(!weight.checkValidity(), `accepted invalid expression ${invalid}`);
            check(error.textContent.length > 0, "missing validation message");
            form.requestSubmit();
            check(submitted === null, "invalid expression was submitted");
        }

        edit("=1,25 + 2.5");
        form.requestSubmit();
        check(submitted !== null, "valid focused field was not submitted");
        check(submitted.weight === "3.75", "submitted weight differs from result");
        check(submitted.expression === "=1,25 + 2.5", "expression not preserved");
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
}, 100));
</script>
"""
        fixture = fixture.replace("CALCULATOR_SCRIPT", script)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "calculator.html"
            path.write_text(fixture, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--virtual-time-budget=3000", "--dump-dom", path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser test did not finish")
        self.assertEqual(match.group(1), "passed")


if __name__ == "__main__":
    unittest.main()
