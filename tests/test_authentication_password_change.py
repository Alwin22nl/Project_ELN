import unittest
from unittest.mock import patch

from tests.auth_test_helpers import mock_active_user_access


class AuthenticationPasswordChangeTests(unittest.TestCase):
    def test_successful_password_change_redirects_to_dashboard(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "routes.authentication.service.change_password",
            return_value=True
        ), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.post(
                "/change_password",
                data={
                    "password1": "new-password",
                    "password2": "new-password"
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_existing_session_tracks_changed_role_on_next_request(self):
        import app as app_module

        with patch(
            "helper.authentication_repository.get_user_access",
            return_value={"active": True, "user_role": "R&D"}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.get("/change_password")

            with client.session_transaction() as session:
                current_role = session["role"]

        self.assertEqual(response.status_code, 200)
        self.assertEqual(current_role, "R&D")

    def test_deactivated_account_session_is_cleared_on_next_request(self):
        import app as app_module

        with patch(
            "helper.authentication_repository.get_user_access",
            return_value={"active": False, "user_role": "QC"}
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.get("/change_password")

            with client.session_transaction() as session:
                self.assertNotIn("user_id", session)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login")


if __name__ == "__main__":
    unittest.main()
