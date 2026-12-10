import unittest
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access


class ReleaseNotesTests(unittest.TestCase):
    def test_sidebar_version_opens_0_9_1_release_notes(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'id="releaseNotesButton"', response.data)
        self.assertIn(b"v0.9.1", response.data)
        self.assertIn(b'<dialog', response.data)
        self.assertIn(b'id="releaseNotesTitle">Release notes \xe2\x80\x94 v0.9.1', response.data)
        self.assertIn(b"producttypen in test- en voorbereidingsschermen", response.data)
        self.assertIn(b"gedeelde optionele opmerking", response.data)
        self.assertIn(b"Limietmeldingen per batch gebundeld", response.data)
        self.assertIn(b"releaseNotesDialog.showModal()", response.data)
        self.assertIn(b"releaseNotesDialog.close()", response.data)


if __name__ == "__main__":
    unittest.main()
