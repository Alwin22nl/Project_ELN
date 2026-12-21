import html
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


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


class OverviewTooltipTests(unittest.TestCase):
    def test_tooltip_layout_scrolling_and_hover_transitions(self):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")

        template = (ROOT / "templates" / "overview.html").read_text(encoding="utf-8")
        script = template.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        script = script.replace("{{ url_for('overview.result_details') }}", "/details")
        stylesheet = (ROOT / "static" / "style.css").read_text(encoding="utf-8")
        tooltip_style = ".result-tooltip {" + stylesheet.split(
            ".result-tooltip {", 1
        )[1].split("}", 1)[0] + "}"

        fixture = """
<!doctype html>
<style>
body { margin: 0; }
.result-hover { position: fixed; width: 45px; height: 24px; }
#top-left { top: 10px; left: 10px; }
#top-right { top: 10px; right: 10px; }
#bottom-left { bottom: 10px; left: 10px; }
#bottom-right { bottom: 10px; right: 10px; }
TOOLTIP_STYLE
</style>
<div id="top-left" class="result-hover" data-sample-id="short"
     data-test-type="tensile" data-afterstorage="false"></div>
<div id="top-right" class="result-hover" data-sample-id="long"
     data-test-type="tensile" data-afterstorage="false"></div>
<div id="bottom-left" class="result-hover" data-sample-id="slow"
     data-test-type="tensile" data-afterstorage="false"></div>
<div id="bottom-right" class="result-hover" data-sample-id="other"
     data-test-type="curability" data-afterstorage="true"></div>
<div id="result-tooltip" class="result-tooltip"></div>
<script>
let resolveSlow;
window.fetch = async url => {
    const sample = new URL(url, "http://localhost").searchParams.get("sample_id");
    if (sample.startsWith("slow")) {
        return new Promise(resolve => { resolveSlow = resolve; });
    }
    return {json: async () => ({
        operator: sample,
        details: sample === "long"
            ? Array.from({length: 100}, (_, i) => ({name: `Measurement ${i}`, value: i}))
            : []
    })};
};
</script>
<script>POPUP_SCRIPT</script>
<script>
const popup = document.getElementById("result-tooltip");
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const enter = element => element.dispatchEvent(new MouseEvent("mouseenter"));
const leave = element => element.dispatchEvent(new MouseEvent("mouseleave"));
function check(condition, message) {
    if (!condition) throw new Error(message);
}
function checkBounds(cell, below) {
    const box = popup.getBoundingClientRect();
    const anchor = cell.getBoundingClientRect();
    check(box.left >= 0 && box.right <= innerWidth, `${cell.id}: horizontal bounds`);
    check(box.top >= 0 && box.bottom <= innerHeight, `${cell.id}: vertical bounds`);
    check(below ? box.top >= anchor.bottom : box.bottom <= anchor.top,
        `${cell.id}: wrong opening direction (${box.top}, ${box.bottom}, ${anchor.top}, ${anchor.bottom}, ${innerHeight})`);
}

(async () => {
    const topLeft = document.getElementById("top-left");
    const topRight = document.getElementById("top-right");
    const bottomLeft = document.getElementById("bottom-left");
    const bottomRight = document.getElementById("bottom-right");

    enter(topLeft);
    await wait(0);
    checkBounds(topLeft, true);
    check(popup.textContent.includes("short"), "short details missing");

    enter(topRight);
    await wait(0);
    checkBounds(topRight, true);
    check(popup.scrollHeight > popup.clientHeight, "long details are not scrollable");
    const box = popup.getBoundingClientRect();
    check(document.elementFromPoint(box.left + 5, box.top + 5) === popup,
        "pop-up cannot receive pointer events");
    leave(topRight);
    enter(popup);
    await wait(300);
    check(popup.style.display === "block", "pop-up closed while hovered");
    popup.scrollTop = popup.scrollHeight;
    await wait(10);
    check(popup.scrollTop > 0 && popup.style.display === "block", "scrolling failed");
    check(popup.scrollTop + popup.clientHeight >= popup.scrollHeight - 1,
        "last detail cannot be reached");
    leave(popup);
    await wait(300);
    check(popup.style.display === "none", "pop-up did not close");

    enter(bottomRight);
    await wait(0);
    checkBounds(bottomRight, false);
    check(popup.textContent.includes("other"), "After Storage details missing");
    const previousWidth = innerWidth;
    frameElement.style.width = "640px";
    frameElement.style.height = "420px";
    await wait(0);
    check(innerWidth !== previousWidth, "browser did not resize");
    window.dispatchEvent(new Event("resize"));
    checkBounds(bottomRight, false);

    enter(bottomLeft);
    leave(bottomLeft);
    enter(topLeft);
    await wait(0);
    resolveSlow({json: async () => ({operator: "stale", details: []})});
    await wait(0);
    check(popup.textContent.includes("short"), "stale response replaced current details");
    checkBounds(topLeft, true);
    leave(topLeft);
    await wait(300);
    check(popup.style.display === "none", "pop-up did not close after leaving cell");

    bottomLeft.dataset.sampleId = "slow-again";
    enter(bottomLeft);
    leave(bottomLeft);
    await wait(300);
    resolveSlow({json: async () => ({operator: "late", details: []})});
    await wait(0);
    check(popup.style.display === "none", "late response reopened the pop-up");

    bottomLeft.dataset.sampleId = "slow-before-close";
    enter(bottomLeft);
    leave(bottomLeft);
    resolveSlow({json: async () => ({operator: "too late", details: []})});
    await wait(0);
    check(popup.style.display === "none", "response showed after the pointer left");
    await wait(300);

    bottomLeft.dataset.sampleId = "slow-race";
    enter(bottomLeft);
    const resolveOlder = resolveSlow;
    leave(bottomLeft);
    enter(bottomLeft);
    resolveSlow({json: async () => ({operator: "newest", details: []})});
    await wait(0);
    resolveOlder({json: async () => ({operator: "outdated", details: []})});
    await wait(0);
    leave(bottomLeft);
    await wait(300);
    enter(bottomLeft);
    await wait(0);
    check(popup.textContent.includes("newest"), "stale response replaced the cache");
    leave(bottomLeft);
    await wait(300);

    bottomLeft.dataset.sampleId = "short";
    enter(bottomLeft);
    await wait(0);
    checkBounds(bottomLeft, false);

    leave(bottomLeft);
    await wait(300);
    bottomLeft.dataset.sampleId = "long";
    enter(bottomLeft);
    await wait(0);
    checkBounds(bottomLeft, false);
    check(popup.scrollHeight > popup.clientHeight, "bottom details are not scrollable");

    enter(bottomRight);
    await wait(0);
    window.dispatchEvent(new Event("scroll"));
    check(popup.style.display === "none", "page scroll did not dismiss pop-up");
    parent.document.body.dataset.testResult = "passed";
})().catch(error => {
    parent.document.body.dataset.testResult = "failed: " + error.message;
});
</script>
"""
        fixture = fixture.replace("TOOLTIP_STYLE", tooltip_style).replace(
            "POPUP_SCRIPT", script
        )
        wrapper = (
            '<!doctype html><body style="margin:0">'
            '<iframe style="width:800px;height:500px;border:0" srcdoc="'
            + html.escape(fixture, quote=True)
            + '"></iframe></body>'
        )
        with tempfile.TemporaryDirectory() as directory:
            fixture_path = Path(directory) / "tooltip.html"
            fixture_path.write_text(wrapper, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--window-size=800,600", "--virtual-time-budget=5000",
                    "--dump-dom", fixture_path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser test did not finish")
        self.assertEqual(html.unescape(match.group(1)), "passed")


if __name__ == "__main__":
    unittest.main()
