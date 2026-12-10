import unittest
from unittest.mock import Mock, patch

from repositories.admin_repository import AdminRepository
from services.admin_service import AdminService
from tests.auth_test_helpers import mock_active_user_access


class AdminUserManagementTests(unittest.TestCase):
    def test_service_prevents_changing_the_current_admin_account(self):
        repository = Mock()
        service = AdminService(repository)

        with self.assertRaises(ValueError):
            service.update_user_role(17, "QC", actor_id=17)
        with self.assertRaises(ValueError):
            service.set_user_active(17, False, actor_id=17)

        repository.update_user_role.assert_not_called()
        repository.set_user_active.assert_not_called()

    def test_service_delegates_other_users_role_and_status_changes(self):
        repository = Mock()
        repository.set_user_active.return_value = True
        service = AdminService(repository)

        service.update_user_role(22, "QC", actor_id=17)
        changed = service.set_user_active(22, False, actor_id=17)

        self.assertTrue(changed)
        repository.update_user_role.assert_called_once_with(22, "QC", "admin")
        repository.set_user_active.assert_called_once_with(22, False, "admin")

    def test_last_active_admin_cannot_be_demoted(self):
        cursor = _AdminCursor(
            active_admins=[{"user_id": 17}],
            target={"user_id": 17, "user_role": "admin", "active": True}
        )
        connection = Mock()
        connection.cursor.return_value = cursor
        repository = AdminRepository()

        with patch(
            "repositories.admin_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaises(ValueError):
                repository.update_user_role(17, "QC", "admin")

        self.assertFalse(any("UPDATE users" in query for query, _ in cursor.calls))
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()

    def test_an_admin_can_be_demoted_if_another_active_admin_remains(self):
        cursor = _AdminCursor(
            active_admins=[{"user_id": 17}, {"user_id": 18}],
            target={"user_id": 17, "user_role": "admin", "active": True}
        )
        connection = Mock()
        connection.cursor.return_value = cursor
        repository = AdminRepository()

        with patch(
            "repositories.admin_repository.get_connection",
            return_value=connection
        ):
            repository.update_user_role(17, "QC", "admin")

        update_call = next(
            call for call in cursor.calls
            if call[0].strip().startswith("UPDATE users")
        )
        self.assertEqual(update_call[1], ("QC", 17))
        connection.commit.assert_called_once()
        connection.rollback.assert_not_called()

    def test_last_active_admin_cannot_be_deactivated(self):
        cursor = _AdminCursor(
            active_admins=[{"user_id": 17}],
            target={"user_id": 17, "user_role": "admin", "active": True}
        )
        connection = Mock()
        connection.cursor.return_value = cursor
        repository = AdminRepository()

        with patch(
            "repositories.admin_repository.get_connection",
            return_value=connection
        ):
            with self.assertRaises(ValueError):
                repository.set_user_active(17, False, "admin")

        self.assertFalse(any("UPDATE users" in query for query, _ in cursor.calls))
        connection.rollback.assert_called_once()
        connection.commit.assert_not_called()

    def test_admin_routes_accept_role_and_status_changes(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "routes.admin.permissions_service.get_roles",
            return_value=["QC", "admin"]
        ), patch(
            "routes.admin.service.update_user_role"
        ) as update_user_role, patch(
            "routes.admin.service.set_user_active",
            return_value=True
        ) as set_user_active:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            role_response = client.post(
                "/admin/users/22/role",
                data={"user_role": "QC"}
            )
            status_response = client.post(
                "/admin/users/22/status",
                data={"action": "deactivate"}
            )

        self.assertEqual(role_response.status_code, 302)
        self.assertEqual(status_response.status_code, 302)
        update_user_role.assert_called_once_with(22, "QC", 17)
        set_user_active.assert_called_once_with(
            22,
            active=False,
            actor_id=17
        )

    def test_users_table_keeps_existing_columns_and_exposes_role_actions(self):
        import app as app_module

        users = [{
            "user_id": 22,
            "username": "operator",
            "name": "Lab Operator",
            "user_role": "QC",
            "active": True
        }]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=set()
        ), patch(
            "routes.admin.permissions_service.get_roles",
            return_value=["QC", "admin"]
        ), patch(
            "routes.admin.service.get_admin_overview",
            return_value=users
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
                session["_flashes"] = [("success", "Confirmation appears once")]

            response = client.get("/admin/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<th>Username</th>", response.data)
        self.assertIn(b"<th>Name</th>", response.data)
        self.assertIn(b"<th>Role</th>", response.data)
        self.assertIn(b"<th>Status</th>", response.data)
        self.assertIn(b"<th>Action</th>", response.data)
        self.assertIn(b'name="user_role"', response.data)
        self.assertIn(b'value="deactivate"', response.data)
        self.assertIn(b"Reset Password", response.data)
        self.assertEqual(
            response.get_data(as_text=True).count("Confirmation appears once"),
            1
        )


class _AdminCursor:
    def __init__(self, active_admins, target):
        self.active_admins = active_admins
        self.target = target
        self.calls = []
        self.rowcount = 1

    def execute(self, query, params):
        self.calls.append((query, params))

    def fetchall(self):
        return self.active_admins

    def fetchone(self):
        return self.target

    def close(self):
        pass


if __name__ == "__main__":
    unittest.main()
