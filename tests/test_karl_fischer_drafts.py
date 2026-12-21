import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from models.mix_batch import MixBatch
from repositories.samples_repository import MixDraftConflict, SampleRepository
from services.samples_service import SamplesService
from tests.auth_test_helpers import mock_active_user_access
from tests.test_mix_weight_calculator import find_browser


ROOT = Path(__file__).resolve().parents[1]


def draft_data(**changes):
    data = {
        "batch_nr": "",
        "product_id": "",
        "mix_date": "",
        "initial_weight_kg": "",
        "initial_weight_expression": "",
        "initial_vtmo_kg": "0",
        "moisture_ppm": "",
        "remark": "",
    }
    data.update(changes)
    return data


class SQLiteCursor:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, query, parameters=()):
        query = query.replace("::jsonb", "").replace("%s", "?")
        parameters = tuple(
            str(value) if isinstance(value, (date, Decimal)) else value
            for value in parameters
        )
        self.cursor.execute(query, parameters)

    def fetchone(self):
        row = self.cursor.fetchone()
        if row is None:
            return None
        result = dict(row)
        if "draft_data" in result:
            result["draft_data"] = json.loads(result["draft_data"])
        return result

    def close(self):
        self.cursor.close()


class SQLiteConnection:
    def __init__(self, path):
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row

    def cursor(self):
        return SQLiteCursor(self.connection.cursor())

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.connection.close()


class KarlFischerDraftRepositoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database_path = Path(directory.name) / "draft.sqlite"
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.executescript(
                """
                CREATE TABLE karl_fischer_draft (
                    singleton_id INTEGER PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    draft_data TEXT NOT NULL,
                    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                INSERT INTO karl_fischer_draft VALUES (1, 0, '{}', CURRENT_TIMESTAMP);
                CREATE TABLE products (product_id INTEGER PRIMARY KEY);
                INSERT INTO products VALUES (12);
                CREATE TABLE mix_batches (
                    batch_nr TEXT UNIQUE, mix_date TEXT, product_id INTEGER,
                    initial_weight_kg NUMERIC, initial_weight_expression TEXT, initial_vtmo_kg NUMERIC,
                    moisture_ppm NUMERIC, vtmo_kg NUMERIC, total_vtmo_kg NUMERIC,
                    new_total_weight_kg NUMERIC, remark TEXT
                );
                """
            )
        connection_patch = patch(
            "repositories.samples_repository.get_connection",
            side_effect=lambda: SQLiteConnection(self.database_path),
        )
        cursor_patch = patch(
            "repositories.samples_repository.get_dict_cursor",
            side_effect=lambda connection: connection.cursor(),
        )
        connection_patch.start()
        cursor_patch.start()
        self.addCleanup(connection_patch.stop)
        self.addCleanup(cursor_patch.stop)
        self.repository = SampleRepository()
        self.service = SamplesService(self.repository)

    def test_expression_migration_preserves_existing_rows(self):
        migration = (
            ROOT / "Database" / "migrations" / "019_mix_batch_weight_expression.sql"
        ).read_text(encoding="utf-8").replace("public.", "")
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(
                "CREATE TABLE mix_batches (initial_weight_kg NUMERIC NOT NULL);"
                "INSERT INTO mix_batches VALUES (1844);"
            )
            connection.executescript(migration)
            self.assertEqual(
                connection.execute(
                    "SELECT initial_weight_kg, initial_weight_expression FROM mix_batches"
                ).fetchone(),
                (1844, None),
            )

    def test_shared_save_clear_and_stale_requests(self):
        initial = self.service.get_mix_draft()
        self.assertEqual(initial["revision"], 0)
        partial = draft_data(batch_nr="LOT", initial_weight_kg="=860+",
                             initial_weight_expression="=860+")
        revision = self.service.save_mix_draft(0, partial)
        self.assertEqual(revision, 1)
        self.assertEqual(self.service.get_mix_draft()["draft_data"], partial)

        with self.assertRaises(MixDraftConflict):
            self.service.save_mix_draft(0, draft_data(remark="stale"))
        self.assertEqual(self.service.save_mix_draft(1, draft_data()), 2)
        self.assertEqual(self.service.get_mix_draft()["draft_data"], {})
        with self.assertRaises(MixDraftConflict):
            self.service.save_mix_draft(1, partial)
        self.assertEqual(self.service.get_mix_draft()["revision"], 2)

    def test_concurrent_saves_cannot_both_win_the_same_revision(self):
        barrier = threading.Barrier(2)

        def save(value):
            barrier.wait(timeout=5)
            try:
                self.service.save_mix_draft(0, draft_data(batch_nr=value))
                return "saved"
            except MixDraftConflict:
                return "conflict"

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(save, ["FIRST", "SECOND"]))
        self.assertCountEqual(results, ["saved", "conflict"])
        self.assertEqual(self.service.get_mix_draft()["revision"], 1)

    def test_registration_clears_draft_atomically_and_rejects_stale_saves(self):
        self.service.save_mix_draft(0, draft_data(batch_nr="LOT", product_id="12"))
        error = self.service.register_mix_batch({
            "batch_nr": "LOT",
            "product_id": "12",
            "mix_date": "2026-12-01",
            "initial_weight_kg": "1844",
            "initial_weight_expression": "=860+956+28",
            "initial_vtmo_kg": "0",
            "moisture_ppm": "2300",
            "remark": "",
            "draft_revision": "1",
        })
        self.assertIsNone(error)
        self.assertEqual(self.service.get_mix_draft(), {"revision": 2, "draft_data": {}})
        with self.assertRaises(MixDraftConflict):
            self.service.save_mix_draft(1, draft_data(batch_nr="LOT"))
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(
                connection.execute(
                    "SELECT initial_weight_kg, initial_weight_expression FROM mix_batches"
                ).fetchone(),
                (1844, "=860+956+28"),
            )

    def test_mismatched_expression_keeps_draft_and_does_not_register(self):
        data = draft_data(batch_nr="LOT", initial_weight_expression="=1+2")
        self.service.save_mix_draft(0, data)
        error = self.service.register_mix_batch({
            "batch_nr": "LOT",
            "product_id": "12",
            "mix_date": "2026-12-01",
            "initial_weight_kg": "4",
            "initial_weight_expression": "=1+2",
            "initial_vtmo_kg": "0",
            "moisture_ppm": "2300",
            "draft_revision": "1",
        })
        self.assertIsNotNone(error)
        self.assertEqual(self.service.get_mix_draft(), {"revision": 1, "draft_data": data})
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM mix_batches").fetchone()[0], 0)

    def test_registration_route_preserves_expression_when_total_mismatches(self):
        import app as app_module

        data = draft_data(batch_nr="LOT", initial_weight_expression="=1+2")
        self.service.save_mix_draft(0, data)
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.samples.service", self.service), patch.object(
            self.service, "get_products", return_value=[{"product_id": 12, "product_name": "Product"}]
        ), patch.object(self.service, "get_recent_mix_batches", return_value=[]):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"
            response = client.post("/mix_batches", data={
                "batch_nr": "LOT",
                "product_id": "12",
                "mix_date": "2026-12-01",
                "initial_weight_kg": "4",
                "initial_weight_expression": "=1+2",
                "initial_vtmo_kg": "0",
                "moisture_ppm": "2300",
                "draft_revision": "1",
            })

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('name="initial_weight_expression"\n                value="=1+2"', html)
        self.assertIn("De berekening komt niet overeen", html)
        self.assertEqual(self.service.get_mix_draft(), {"revision": 1, "draft_data": data})

    def test_failed_registration_rolls_back_clear(self):
        revision = self.service.save_mix_draft(0, draft_data(batch_nr="LOT"))
        batch = MixBatch(
            batch_nr="LOT", mix_date=date(2026, 12, 1), product_id=12,
            initial_weight_kg=Decimal("10"), initial_vtmo_kg=Decimal("0"),
            moisture_ppm=Decimal("2"), remark="",
        )
        self.repository.add_mix_batch(batch)
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.add_mix_batch(batch, draft_revision=revision)
        self.assertEqual(
            self.service.get_mix_draft(),
            {"revision": 1, "draft_data": draft_data(batch_nr="LOT")},
        )

    def test_invalid_registration_keeps_draft(self):
        data = draft_data(batch_nr="LOT", product_id="12", moisture_ppm="-1")
        self.service.save_mix_draft(0, data)
        error = self.service.register_mix_batch({
            "batch_nr": "LOT",
            "product_id": "12",
            "mix_date": "2026-12-01",
            "initial_weight_kg": "10",
            "initial_vtmo_kg": "0",
            "moisture_ppm": "-1",
            "draft_revision": "1",
        })
        self.assertIsNotNone(error)
        self.assertEqual(self.service.get_mix_draft(), {"revision": 1, "draft_data": data})

    def test_stale_registration_does_not_create_mix_batch(self):
        self.service.save_mix_draft(0, draft_data(batch_nr="NEWER"))
        batch = MixBatch(
            batch_nr="STALE", mix_date=date(2026, 12, 1), product_id=12,
            initial_weight_kg=Decimal("10"), initial_vtmo_kg=Decimal("0"),
            moisture_ppm=Decimal("2"), remark="",
        )
        with self.assertRaises(MixDraftConflict):
            self.repository.add_mix_batch(batch, draft_revision=0)
        self.assertEqual(self.service.get_mix_draft()["draft_data"]["batch_nr"], "NEWER")
        with closing(sqlite3.connect(self.database_path)) as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM mix_batches").fetchone()[0], 0)

    def test_invalid_draft_payload_does_not_change_storage(self):
        for revision, data in (
            (True, draft_data()), ("-1", draft_data()), (0, {}),
            (0, draft_data(batch_nr=1)), (0, {**draft_data(), "extra": "value"}),
        ):
            with self.subTest(revision=revision, data=data):
                with self.assertRaises(ValueError):
                    self.service.save_mix_draft(revision, data)
        self.assertEqual(self.service.get_mix_draft(), {"revision": 0, "draft_data": {}})


class KarlFischerDraftRouteTests(unittest.TestCase):
    def setUp(self):
        import app as app_module

        self.client = app_module.app.test_client()
        with self.client.session_transaction() as session:
            session["user_id"] = 17
            session["role"] = "QC"

    def test_page_restores_shared_draft_and_unavailable_product(self):
        data = draft_data(
            batch_nr="LOT", product_id="99",
            initial_weight_kg="=860+", initial_weight_expression="=860+",
            remark="Shared note",
        )
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.samples.service.get_products", return_value=[]), patch(
            "routes.samples.service.get_recent_mix_batches", return_value=[]
        ), patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 7, "draft_data": data},
        ):
            response = self.client.get("/mix_batches")

        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('name="draft_revision" value="7"', html)
        self.assertIn('value="=860+"', html)
        self.assertIn("Shared note", html)
        self.assertIn('value="99" data-stale="true" selected', html)

    def test_draft_endpoint_requires_permission_and_reports_conflict(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=set()
        ):
            response = self.client.post("/mix_batches/draft", json={"revision": "0", "data": draft_data()})
        self.assertEqual(response.status_code, 403)

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"karl_fischer.manage"},
        ), patch(
            "routes.samples.service.save_mix_draft", side_effect=[1, MixDraftConflict()]
        ) as save:
            response = self.client.post("/mix_batches/draft", json={"revision": "0", "data": draft_data()})
            conflict = self.client.post("/mix_batches/draft", json={"revision": "0", "data": draft_data()})
            invalid = self.client.post("/mix_batches/draft", data="not json")
        self.assertEqual(response.get_json(), {"revision": "1"})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(save.call_count, 2)

    def test_stale_registration_preserves_input_and_offers_reload(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_products",
            return_value=[{"product_id": 12, "product_name": "Product"}],
        ), patch(
            "routes.samples.service.get_recent_mix_batches", return_value=[]
        ), patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 5, "draft_data": draft_data(batch_nr="NEW")},
        ), patch(
            "routes.samples.service.register_mix_batch", side_effect=MixDraftConflict()
        ):
            response = self.client.post("/mix_batches", data={
                "draft_revision": "4", "batch_nr": "MY INPUT", "product_id": "12",
            })

        html = response.get_data(as_text=True)
        self.assertIn('name="draft_revision" value="4"', html)
        self.assertIn('value="MY INPUT"', html)
        self.assertIn('data-draft-conflict="true"', html)
        self.assertIn("Kopieer uw invoer", html)

    def test_registration_requires_draft_revision(self):
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.samples.service.get_products", return_value=[]), patch(
            "routes.samples.service.get_recent_mix_batches", return_value=[]
        ), patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 0, "draft_data": {}},
        ), patch("routes.samples.service.register_mix_batch") as register:
            response = self.client.post("/mix_batches", data={"batch_nr": "LOT"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("concept is ongeldig", response.get_data(as_text=True))
        register.assert_not_called()


class KarlFischerDraftBrowserTests(unittest.TestCase):
    def test_completed_form_performs_actual_registration_request(self):
        import app as app_module

        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        node = shutil.which("node")
        if not node or subprocess.run(
            [node, "-e", "process.exit(typeof WebSocket === 'function' && typeof fetch === 'function' ? 0 : 1)"],
            capture_output=True,
        ).returncode:
            self.skipTest("Node.js with built-in WebSocket and fetch is required")
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch(
            "routes.samples.service.get_products",
            return_value=[{"product_id": 12, "product_name": "Product"}],
        ), patch(
            "routes.samples.service.get_recent_mix_batches", return_value=[]
        ), patch(
            "routes.samples.service.get_mix_draft",
            return_value={"revision": 1, "draft_data": {
                "batch_nr": "LOT", "product_id": "12", "mix_date": "2026-12-01",
                "initial_weight_kg": "=860+956+28",
                "initial_weight_expression": "=860+956+28",
                "initial_vtmo_kg": "0", "moisture_ppm": "2300", "remark": "",
            }},
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"
            page = client.get("/mix_batches").get_data(as_text=True)

        match = re.search(r'<form\s+id="mix-batch-form".*?</form>', page, re.DOTALL)
        self.assertIsNotNone(match)
        template = (ROOT / "templates" / "mix_batches.html").read_text(encoding="utf-8")
        calculator = template.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        html = (
            "<html><body>" + match.group(0)
            + '<form><select id="mix-product-filter"><option>All</option></select></form>'
            + "<script>" + calculator + "</script>"
            + '<script src="/static/js/mix_batch_draft.js"></script>'
        )

        html += "</body></html>"
        autosave = (ROOT / "Static" / "js" / "mix_batch_draft.js").read_bytes()
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def handle(self):
                try:
                    super().handle()
                except ConnectionResetError:
                    pass

            def log_message(self, format, *args):
                pass

            def reply(self, body, content_type="text/html; charset=utf-8"):
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = urlsplit(self.path).path
                requests.append(("GET " + path, b""))
                if path == "/":
                    self.reply(html.encode("utf-8"))
                elif path == "/static/js/mix_batch_draft.js":
                    self.reply(autosave, "application/javascript")
                elif path == "/notifications":
                    self.reply(b"[]", "application/json")
                else:
                    self.reply(b"")

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                path = urlsplit(self.path).path
                requests.append((path, body))
                if path == "/mix_batches/draft":
                    self.reply(b'{"revision":"1"}', "application/json")
                elif path == "/mix_batches":
                    self.send_response(204)
                    self.end_headers()
                else:
                    self.send_error(404)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                with tempfile.TemporaryDirectory() as directory:
                    try:
                        result = subprocess.run(
                            [
                                node, "-e", """
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const [browser, profile, url] = process.argv.slice(1);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
(async () => {
    const chrome = spawn(browser, [
        "--headless", "--disable-gpu", "--no-first-run", "--disable-background-networking",
        "--remote-debugging-port=0", "--user-data-dir=" + profile, url
    ], {stdio: "ignore"});
    let socket;
    try {
        const portFile = path.join(profile, "DevToolsActivePort");
        for (let i = 0; i < 200 && !fs.existsSync(portFile); i++) await sleep(50);
        const port = fs.readFileSync(portFile, "utf8").split("\\n")[0];
        let target;
        for (let i = 0; i < 100 && !target; i++) {
            const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
            target = targets.find(item => item.type === "page" && item.url.startsWith(url));
            if (!target) await sleep(50);
        }
        if (!target) throw new Error("Browser page not found");
        socket = new WebSocket(target.webSocketDebuggerUrl);
        await new Promise((resolve, reject) => {
            socket.onopen = resolve;
            socket.onerror = reject;
        });
        let nextId = 0;
        const pending = new Map();
        socket.onmessage = event => {
            const message = JSON.parse(event.data);
            if (!pending.has(message.id)) return;
            const {resolve, reject} = pending.get(message.id);
            pending.delete(message.id);
            if (message.error) reject(new Error(message.error.message));
            else resolve(message.result);
        };
        const send = (method, params = {}) => new Promise((resolve, reject) => {
            const id = ++nextId;
            pending.set(id, {resolve, reject});
            socket.send(JSON.stringify({id, method, params}));
        });
        let box;
        for (let i = 0; i < 100; i++) {
            const response = await send("Runtime.evaluate", {
                expression: `(() => {
                    if (document.readyState !== "complete") return null;
                    window.submitCount = 0;
                    document.getElementById("mix-batch-form").addEventListener("submit", () => window.submitCount++);
                    const r = document.querySelector('#mix-batch-form button[type=submit]').getBoundingClientRect();
                    return {x: r.x + r.width / 2, y: r.y + r.height / 2};
                })()`,
                returnByValue: true
            });
            box = response.result.value;
            if (box) break;
            await sleep(50);
        }
        if (!box) throw new Error("Form did not load");
        await send("Input.dispatchMouseEvent", {type: "mousePressed", ...box, button: "left", clickCount: 1});
        await send("Input.dispatchMouseEvent", {type: "mouseReleased", ...box, button: "left", clickCount: 1});
        await sleep(1500);
        const state = await send("Runtime.evaluate", {
            expression: "JSON.stringify({submitCount: window.submitCount, status: document.getElementById('mix-draft-status').textContent.trim()})",
            returnByValue: true
        });
        console.log(state.result.value);
        await send("Browser.close");
    } finally {
        if (socket) socket.close();
        chrome.kill();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
""",
                                browser, str(Path(directory) / "profile"),
                                f"http://127.0.0.1:{server.server_port}/",
                            ],
                            capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=30,
                        )
                    except subprocess.TimeoutExpired:
                        self.fail(f"Browser test timed out; requests: {requests!r}")
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(result.returncode, 0, result.stderr)
        registrations = [body for path, body in requests if path == "/mix_batches"]
        self.assertEqual(len(registrations), 1, f"{result.stdout}; {requests!r}")
        self.assertFalse(any(path == "/mix_batches/draft" for path, _ in requests))
        submitted = parse_qs(registrations[0].decode("utf-8"))
        self.assertEqual(submitted["initial_weight_kg"], ["1844"])
        self.assertEqual(submitted["draft_revision"], ["1"])

    def run_browser_scenario(self, scenario):
        browser = find_browser()
        if not browser:
            self.skipTest("Chrome, Chromium or Edge is required")
        template = (ROOT / "templates" / "mix_batches.html").read_text(encoding="utf-8")
        calculator = template.rsplit("<script>", 1)[1].split("</script>", 1)[0]
        autosave = (ROOT / "Static" / "js" / "mix_batch_draft.js").read_text(encoding="utf-8")
        fixture = """
<!doctype html>
<form id="mix-batch-form" data-draft-url="/draft" data-draft-conflict="false">
    <input type="hidden" name="draft_revision" value="0">
    <p id="mix-draft-status"></p>
    <a id="mix-draft-reload" href="" hidden>Reload</a>
    <input name="batch_nr" required>
    <select id="mix-product" name="product_id" required>
        <option value="">Select</option><option value="12">Product</option>
    </select>
    <input type="date" name="mix_date" required>
    <input id="initial-weight" name="initial_weight_kg" required>
    <input type="hidden" id="initial-weight-expression" name="initial_weight_expression">
    <small id="initial-weight-error"></small>
    <input type="number" name="initial_vtmo_kg" value="0" required>
    <input type="number" id="moisture-ppm" name="moisture_ppm" required>
    <textarea name="remark"></textarea>
    <output id="vtmo-amount"></output>
    <button type="submit">Save</button>
</form>
<form><select id="mix-product-filter"><option>All</option></select></form>
<script>
const server = {revision: 0, data: {}, calls: 0, fail: false, hold: false, release: null};
window.fetch = async (url, options) => {
    const request = JSON.parse(options.body);
    server.calls++;
    if (server.hold) {
        server.hold = false;
        await new Promise(resolve => { server.release = resolve; });
    }
    if (server.fail) return {ok: false, status: 503, redirected: false};
    if (Number(request.revision) !== server.revision) {
        return {ok: false, status: 409, redirected: false};
    }
    server.revision++;
    server.data = request.data;
    return {ok: true, status: 200, redirected: false,
        json: async () => ({revision: String(server.revision)})};
};
</script>
<script>CALCULATOR_SCRIPT</script>
<script>AUTOSAVE_SCRIPT</script>
<script>
window.addEventListener("load", () => setTimeout(async () => {
    const form = document.getElementById("mix-batch-form");
    const status = document.getElementById("mix-draft-status");
    const weight = document.getElementById("initial-weight");
    const reload = document.getElementById("mix-draft-reload");
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
    const check = (condition, message) => { if (!condition) throw new Error(message); };
    const edit = (name, value) => {
        const element = form.elements[name];
        element.value = value;
        element.dispatchEvent(new Event("input", {bubbles: true}));
    };
    const fill = () => {
        edit("batch_nr", "LOT");
        edit("product_id", "12");
        edit("mix_date", "2026-12-01");
        edit("moisture_ppm", "2300");
        weight.focus();
        edit("initial_weight_kg", "=860+956+28");
    };
    try {
        SCENARIO
        document.body.dataset.testResult = "passed";
    } catch (error) {
        document.body.dataset.testResult = "failed: " + error.message;
    }
}, 100));
</script>
"""
        fixture = fixture.replace("CALCULATOR_SCRIPT", calculator).replace(
            "AUTOSAVE_SCRIPT", autosave
        ).replace("SCENARIO", scenario)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "draft.html"
            path.write_text(fixture, encoding="utf-8")
            result = subprocess.run(
                [
                    browser, "--headless", "--disable-gpu", "--no-first-run",
                    "--disable-background-networking",
                    "--user-data-dir=" + str(Path(directory) / "profile"),
                    "--virtual-time-budget=7000", "--dump-dom", path.as_uri(),
                ],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        match = re.search(r'<body[^>]*data-test-result="([^"]*)"', result.stdout)
        self.assertIsNotNone(match, "Browser test did not finish")
        self.assertEqual(match.group(1), "passed")

    def test_partial_save_and_conflicting_editor(self):
        self.run_browser_scenario("""
        edit("batch_nr", "LOT");
        weight.focus();
        edit("initial_weight_kg", "=860+");
        await wait(600);
        check(server.data.initial_weight_expression === "=860+", "partial expression not saved");
        check(status.textContent.includes("opgeslagen"), "saved status missing");
        server.revision++;
        edit("remark", "Keep my local text");
        await wait(600);
        check(!reload.hidden && status.textContent.includes("iemand anders"), "conflict not shown");
        check(form.elements.remark.value === "Keep my local text", "local text was lost");
        const calls = server.calls;
        edit("remark", "Still local");
        await wait(600);
        check(server.calls === calls, "conflicting tab kept saving");
        """)

    def test_submit_flushes_and_retries_failed_autosave(self):
        self.run_browser_scenario("""
        let submitted = null;
        form.addEventListener("submit", event => {
            if (!event.defaultPrevented) {
                event.preventDefault();
                submitted = {weight: weight.value, revision: form.elements.draft_revision.value};
            }
        });
        server.fail = true;
        fill();
        form.requestSubmit();
        await wait(100);
        check(submitted === null && status.textContent.includes("mislukt"), "failed save did not block submit");
        server.fail = false;
        form.requestSubmit();
        await wait(100);
        check(submitted !== null, "retry did not submit");
        check(submitted.weight === "1844" && submitted.revision === "1", "wrong submitted weight or revision");
        check(server.data.initial_weight_expression === "=860+956+28", "expression was not saved");
        """)

    def test_changes_during_inflight_save_are_not_lost(self):
        self.run_browser_scenario("""
        server.hold = true;
        edit("batch_nr", "LOT");
        await wait(600);
        check(server.release !== null, "save did not start");
        edit("batch_nr", "");
        server.release();
        await wait(100);
        check(server.calls === 2, "latest state was not saved after in-flight request");
        check(server.data.batch_nr === "", "cleared state was overwritten");
        check(form.elements.draft_revision.value === "2", "revision not advanced");
        """)

    def test_invalid_edits_during_submit_do_not_bypass_later_autosave(self):
        self.run_browser_scenario("""
        let submitted = null;
        form.addEventListener("submit", event => {
            if (!event.defaultPrevented) {
                event.preventDefault();
                submitted = {revision: form.elements.draft_revision.value};
            }
        });
        server.hold = true;
        fill();
        form.requestSubmit();
        await wait(100);
        check(server.release !== null, "submit did not start a save");
        edit("moisture_ppm", "");
        server.release();
        await wait(100);
        check(submitted === null, "invalid edited form was submitted");
        edit("moisture_ppm", "2400");
        form.requestSubmit();
        await wait(100);
        check(submitted !== null, "corrected form was not submitted");
        check(server.data.moisture_ppm === "2400", "corrected value was not saved");
        check(submitted.revision === String(server.revision), "wrong revision submitted");
        """)


if __name__ == "__main__":
    unittest.main()
