import unittest
from unittest.mock import patch


class AuthenticationPasswordChangeTests(unittest.TestCase):
    def test_successful_password_change_redirects_to_dashboard(self):
        import app as app_module

        with patch(
            "routes.authentication.service.change_password",
            return_value=True
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17

            response = client.post(
                "/change_password",
                data={
                    "password1": "new-password",
                    "password2": "new-password"
                }
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")


if __name__ == "__main__":
    unittest.main()
