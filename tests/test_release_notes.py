import unittest
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access


class ReleaseNotesTests(unittest.TestCase):
    def test_sidebar_version_opens_current_release_notes_and_keeps_patch_history(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={}
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft",
            return_value=False
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="releaseNotesButton"', response.data)
        self.assertRegex(
            response.get_data(as_text=True),
            r'id="releaseNotesButton"[^>]*>\s*v0\.10\.7\s*</button>'
        )
        self.assertIn(b"v0.10.6", response.data)
        self.assertIn(b"v0.10.5", response.data)
        self.assertIn(b"v0.10.4", response.data)
        self.assertIn(b"v0.10.3", response.data)
        self.assertIn(b"v0.10.2", response.data)
        self.assertIn(b"v0.10.1", response.data)
        self.assertIn(b"v0.10.0", response.data)
        self.assertIn(b'<dialog', response.data)
        self.assertIn(
            b'id="releaseNotesTitle">Release notes \xe2\x80\x94 v0.10.7',
            response.data
        )
        self.assertIn(b"Tensile dashboard and preparation eligibility now require", response.data)
        self.assertIn(b"<h2>Release notes \xe2\x80\x94 v0.10.6</h2>", response.data)
        self.assertIn(b"preparation now require a selected", response.data)
        self.assertIn(b"Tensile and Hardheid preparation now use date-only entry", response.data)
        self.assertIn(b"<h2>Release notes \xe2\x80\x94 v0.10.5</h2>", response.data)
        self.assertIn(b"Product Overview batches are ordered by production date", response.data)
        self.assertIn(b"Product Overview result details stay within the screen", response.data)
        self.assertIn(b"<h2>Release notes \xe2\x80\x94 v0.10.4</h2>", response.data)
        self.assertIn(
            b"Curability task list is now ordered by action",
            response.data
        )
        self.assertIn(b"Dashboard tensile tasks are ordered Opmeten, Testen, then Inzetten", response.data)
        self.assertIn(b"Adhesion and EPDM Adhesion tests can be saved with unavailable", response.data)
        self.assertIn(b"The batch registration table now marks batches requiring After Storage", response.data)
        self.assertIn(
            b"New batches follow their product's test requirements and frequency",
            response.data
        )
        self.assertIn(b"moves to the next form field", response.data)
        self.assertIn(b"Curability temperature and RH fields", response.data)
        self.assertIn(b"Curability repeats use a separate page", response.data)
        self.assertIn(b"Active 24-hour and 7-day Curability stages can be discarded", response.data)
        self.assertIn(b"A compact inline button lets technicians", response.data)
        self.assertIn(b"Dashboard task sections refresh automatically every 30 seconds", response.data)
        self.assertIn(b"Huidvorming measurements are automatically saved", response.data)
        self.assertIn(b"form_enter_navigation.js", response.data)
        self.assertIn(b'class="global-search-submit"', response.data)
        self.assertIn(b"Standardized displayed labels", response.data)
        self.assertIn(b"Renamed the Shore A test to Hardheid", response.data)
        self.assertIn(b"fixed 50 ml volume", response.data)
        self.assertIn(b"Moved the Huidvorming timer into the page header", response.data)
        self.assertNotIn(b"Added a dedicated Karl-Fischer page", response.data)
        self.assertNotIn(b"Added initial VTMO and total VTMO tracking", response.data)
        self.assertIn(b"releaseNotesDialog.showModal()", response.data)
        self.assertIn(b"releaseNotesDialog.close()", response.data)


if __name__ == "__main__":
    unittest.main()
