import unittest
from unittest.mock import Mock, patch

from flask import Flask

from config.permissions import PERMISSION_KEYS
from helper import permission_required
from repositories.permissions_repository import PermissionsRepository
from services.permissions_service import PermissionsService
from tests.auth_test_helpers import mock_active_user_access


class RolePermissionTests(unittest.TestCase):
    def test_service_rejects_unknown_permissions_without_updating_role(self):
        repository = Mock()
        repository.get_roles.return_value = ["QC"]
        service = PermissionsService(repository)

        with self.assertRaises(ValueError):
            service.replace_role_permissions("QC", ["not.a.permission"])

        repository.replace_role_permissions.assert_not_called()

    def test_service_replaces_valid_permissions_as_a_sorted_unique_set(self):
        repository = Mock()
        repository.get_roles.return_value = ["QC"]
        service = PermissionsService(repository)

        service.replace_role_permissions(
            "QC",
            [
                "dashboard.view",
                "batches.manage",
                "karl_fischer.manage",
                "dashboard.view"
            ]
        )

        repository.replace_role_permissions.assert_called_once_with(
            "QC",
            ["batches.manage", "dashboard.view", "karl_fischer.manage"]
        )

    def test_service_creates_trimmed_role_without_implicit_grants(self):
        repository = Mock()
        repository.role_exists.return_value = False
        service = PermissionsService(repository)

        role_name = service.create_role("  Lab Team  ")

        self.assertEqual(role_name, "Lab Team")
        repository.create_role.assert_called_once_with("Lab Team")

    def test_service_rejects_case_insensitive_duplicate_role_names(self):
        repository = Mock()
        repository.role_exists.return_value = True
        service = PermissionsService(repository)

        with self.assertRaises(ValueError):
            service.create_role("qc")

        repository.create_role.assert_not_called()

    def test_service_renames_role_and_protects_admin(self):
        repository = Mock()
        repository.get_roles.return_value = ["QC", "R&D", "admin"]
        repository.role_exists.return_value = False
        service = PermissionsService(repository)

        self.assertEqual(service.rename_role("QC", "Quality"), "Quality")
        repository.rename_role.assert_called_once_with("QC", "Quality")

        with self.assertRaises(ValueError):
            service.rename_role("admin", "Superuser")

    def test_service_deletes_role_and_returns_replacement(self):
        repository = Mock()
        repository.get_roles.return_value = ["QC", "R&D", "admin"]
        service = PermissionsService(repository)

        replacement = service.delete_role("QC", "R&D")

        self.assertEqual(replacement, "R&D")
        repository.delete_role.assert_called_once_with("QC", "R&D")

    def test_repository_moves_users_before_deleting_role_in_one_transaction(self):
        cursor = Mock()
        cursor.rowcount = 1
        connection = Mock()
        connection.cursor.return_value = cursor
        repository = PermissionsRepository()

        with patch(
            "repositories.permissions_repository.get_connection",
            return_value=connection
        ):
            repository.delete_role("Old Role", "New Role")

        calls = cursor.execute.call_args_list
        self.assertIn("UPDATE users", calls[0].args[0])
        self.assertEqual(calls[0].args[1], ("New Role", "Old Role"))
        self.assertIn("DELETE FROM app_roles", calls[1].args[0])
        self.assertEqual(calls[1].args[1], ("Old Role",))
        connection.commit.assert_called_once()
        connection.rollback.assert_not_called()

    def test_permission_decorator_allows_or_denies_by_role_grant(self):
        app = Flask(__name__)
        app.secret_key = "test"

        @app.get("/protected")
        @permission_required("dashboard.view")
        def protected():
            return "allowed"

        client = app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 17
            session["role"] = "QC"

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=set()
        ):
            self.assertEqual(client.get("/protected").status_code, 403)

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ):
            response = client.get("/protected")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_data(as_text=True), "allowed")

    def test_product_creation_requires_manage_permission(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value={"products.view"}
        ), patch("routes.products.service.create_product") as create_product:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "QC"

            response = client.post("/products", data={"product_code": "P-1"})

        self.assertEqual(response.status_code, 403)
        create_product.assert_not_called()

    def test_permissions_page_remains_admin_only(self):
        import app as app_module

        client = app_module.app.test_client()
        with client.session_transaction() as session:
            session["user_id"] = 17
            session["role"] = "QC"

        with mock_active_user_access():
            response = client.get("/admin/permissions")

        self.assertEqual(response.status_code, 403)

    def test_admin_permissions_page_saves_selected_grants(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.admin.permissions_service.get_roles",
            return_value=["QC", "admin"]
        ), patch(
            "routes.admin.permissions_service.get_permissions_for_role",
            return_value={"dashboard.view"}
        ), patch(
            "routes.admin.permissions_service.replace_role_permissions"
        ) as replace_permissions:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Administrator"
                session["role"] = "admin"
                session["_flashes"] = [("success", "Confirmation appears once")]

            response = client.get("/admin/permissions?role=QC")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.get_data(as_text=True).count("Confirmation appears once"),
                1
            )
            self.assertIn(b"Rechtenbeheer", response.data)
            self.assertIn(b"Dashboard bekijken", response.data)
            self.assertIn(b"Karl-Fischer registreren en beheren", response.data)
            self.assertIn(b'class="permissions-matrix"', response.data)
            self.assertIn(b'name="new_role_name"', response.data)
            self.assertIn(b'name="replacement_role"', response.data)
            self.assertLess(
                response.data.index(b'class="permissions-matrix"'),
                response.data.index(b'id="permission-role"')
            )

            response = client.post(
                "/admin/permissions",
                data={
                    "action": "save_permissions",
                    "role": "QC",
                    "permissions": [
                        "dashboard.view",
                        "test.rheology",
                        "karl_fischer.manage"
                    ]
                }
            )

        self.assertEqual(response.status_code, 302)
        replace_permissions.assert_called_once_with(
            "QC",
            ["dashboard.view", "test.rheology", "karl_fischer.manage"]
        )

    def test_new_roles_are_available_when_creating_users(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "routes.admin.permissions_service.get_roles",
            return_value=["Lab Team", "admin"]
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/admin/create_user")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<option value="Lab Team">Lab Team</option>', response.data)

    def test_role_lifecycle_actions_redirect_to_the_resulting_role(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.admin.permissions_service.get_roles",
            return_value=["QC", "R&D", "admin"]
        ), patch(
            "routes.admin.permissions_service.create_role",
            return_value="Lab Team"
        ) as create_role, patch(
            "routes.admin.permissions_service.rename_role",
            return_value="Quality"
        ) as rename_role, patch(
            "routes.admin.permissions_service.delete_role",
            return_value="R&D"
        ) as delete_role:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            create_response = client.post(
                "/admin/permissions",
                data={
                    "action": "create_role",
                    "role": "QC",
                    "new_role_name": "Lab Team"
                }
            )
            rename_response = client.post(
                "/admin/permissions",
                data={
                    "action": "rename_role",
                    "role": "QC",
                    "new_role_name": "Quality"
                }
            )
            delete_response = client.post(
                "/admin/permissions",
                data={
                    "action": "delete_role",
                    "role": "QC",
                    "replacement_role": "R&D"
                }
            )

        self.assertIn("role=Lab+Team", create_response.location)
        self.assertIn("role=Quality", rename_response.location)
        self.assertIn("role=R%26D", delete_response.location)
        create_role.assert_called_once_with("Lab Team")
        rename_role.assert_called_once_with("QC", "Quality")
        delete_role.assert_called_once_with("QC", "R&D")


if __name__ == "__main__":
    unittest.main()
