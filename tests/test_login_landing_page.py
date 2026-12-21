import unittest
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS, POST_LOGIN_DESTINATIONS
from tests.auth_test_helpers import mock_active_user_access


class LoginLandingPageTests(unittest.TestCase):
    def setUp(self):
        import app as app_module

        self.client = app_module.app.test_client()

    def _authenticated_user(self, role):
        return {
            "user_id": 17,
            "username": "sales-user",
            "user_role": role,
            "name": "Sales User",
            "must_change_password": False,
        }

    def test_login_page_keeps_enter_login_behavior(self):
        response = self.client.get("/login")

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"form_enter_navigation.js", response.data)

    def test_dashboard_permission_keeps_dashboard_as_login_landing_page(self):
        with patch(
            "routes.authentication.service.authenticate",
            return_value=self._authenticated_user("QC")
        ), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ):
            response = self.client.post(
                "/login",
                data={"username": "sales-user", "password": "password"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_batch_search_permission_redirects_sales_to_batch_search(self):
        with patch(
            "routes.authentication.service.authenticate",
            return_value=self._authenticated_user("SALES")
        ), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"batch_search.page"}
        ):
            response = self.client.post(
                "/login",
                data={"username": "sales-user", "password": "password"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/batch_search")

    def test_karl_fischer_permission_redirects_to_karl_fischer(self):
        with patch(
            "routes.authentication.service.authenticate",
            return_value=self._authenticated_user("QC")
        ), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"karl_fischer.manage"}
        ):
            response = self.client.post(
                "/login",
                data={"username": "sales-user", "password": "password"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/mix_batches")

    def test_role_without_page_permissions_gets_clear_landing_page(self):
        with patch(
            "routes.authentication.service.authenticate",
            return_value=self._authenticated_user("New Role")
        ), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=set()
        ):
            response = self.client.post(
                "/login",
                data={"username": "sales-user", "password": "password"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/no_permissions")

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=set()
        ):
            response = self.client.get("/no_permissions")

        self.assertEqual(response.status_code, 200)
        self.assertIn("Geen toegang ingesteld", response.get_data(as_text=True))

    def test_every_permission_has_a_registered_login_destination(self):
        import app as app_module

        mapped_permissions = {
            permission_key
            for permission_key, _ in POST_LOGIN_DESTINATIONS
        }
        registered_endpoints = {
            rule.endpoint
            for rule in app_module.app.url_map.iter_rules()
        }
        missing_endpoints = {
            endpoint
            for _, endpoint in POST_LOGIN_DESTINATIONS
            if endpoint not in registered_endpoints
        }

        self.assertEqual(mapped_permissions, PERMISSION_KEYS)
        self.assertFalse(missing_endpoints)


if __name__ == "__main__":
    unittest.main()
