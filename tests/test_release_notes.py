import unittest
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access


class ReleaseNotesTests(unittest.TestCase):
    def test_sidebar_version_opens_current_and_previous_release_notes(self):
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
        self.assertIn(b"v0.11.3", response.data)
        self.assertIn(b"<h3>v0.11.2</h3>", response.data)
        self.assertIn(b"<h3>v0.11.1</h3>", response.data)
        self.assertIn(b"<h3>v0.11.0</h3>", response.data)
        self.assertNotIn(b"v0.10.", response.data)
        self.assertIn(b'<dialog', response.data)
        self.assertIn(
            b'id="releaseNotesTitle">Release notes \xe2\x80\x94 v0.11.3',
            response.data
        )
        self.assertIn(b"Fixed an error that prevented notifications from loading.", response.data)
        self.assertIn(b"Curability measurements have one button to refresh all batch", response.data)
        self.assertIn(b"calculations, with logbook summaries below the input table.", response.data)
        self.assertIn(b"The chart navigation and pages are now named Grafieken.", response.data)
        self.assertIn(b"Temperature and humidity logbook readings can now be", response.data)
        self.assertIn(b"Curability results preview and save the logbook temperature", response.data)
        self.assertIn(b"Grafieken now shows yearly temperature and humidity readings", response.data)
        self.assertIn(b"Curability thickness results are displayed with three", response.data)
        self.assertIn(b"The afterstorage placement list now shows each batch", response.data)
        self.assertIn(b"Test-batch registration defaults to automatic mix-batch", response.data)
        self.assertIn(b"Batch search now shows test progress by batch and frequency", response.data)
        self.assertIn(b"Curability temperature and humidity results containing", response.data)
        self.assertIn(b"dedicated Karl-Fischer page", response.data)
        self.assertIn(b"The afterstorage schedule has moved from the dashboard", response.data)
        self.assertIn(b"The dashboard curability task card now shows only batches", response.data)
        self.assertIn(b"user menu with the colour scheme now closes", response.data)
        self.assertIn(b"The dashboard cards are reordered", response.data)
        self.assertIn(b"The test overview has redesigned cards", response.data)
        self.assertIn(b"A persistent notification highlights afterstorage batches", response.data)
        self.assertIn(b"Tensile results can be saved without T50 or T100 values", response.data)
        self.assertIn(b"sidebar colour now also themes the main app", response.data)
        self.assertIn(b"Initial weight accepts addition expressions", response.data)
        self.assertIn(b"Initial-weight calculations are saved with new mix-batches", response.data)
        self.assertIn(b"Mix-batch corrections can be requested and reviewed", response.data)
        self.assertIn(b"Karl-Fischer registration automatically saves a shared draft", response.data)
        self.assertIn(b"VTMO to add is calculated", response.data)
        self.assertIn(b"rounded to the nearest 0.5 kg", response.data)
        self.assertNotIn(b"0.0000054815", response.data)
        self.assertIn(b"linked test batches", response.data)
        self.assertIn(b"Batch search shows mix-batch moisture and remarks", response.data)
        self.assertIn(b"up to the latest", response.data)
        self.assertIn(b"200 matching batches", response.data)
        self.assertIn(b"without appearing in the registration form", response.data)
        self.assertIn(b"releaseNotesDialog.showModal()", response.data)
        self.assertIn(b"releaseNotesDialog.close()", response.data)


if __name__ == "__main__":
    unittest.main()
