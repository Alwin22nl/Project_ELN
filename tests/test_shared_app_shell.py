import unittest
from datetime import datetime
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access

class SharedAppShellTests(unittest.TestCase):
    def test_dashboard_renders_shared_navigation_and_afterstorage_controls(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.dashboard.service.get_dashboard_context",
            return_value={
                "curability_schedule": [
                    {
                        "batch_nr": "B-24",
                        "prod_date": datetime(2026, 12, 1),
                        "due_time": datetime(2026, 12, 8, 14, 28),
                        "action": "7d sample Uithalen",
                        "curability_preparation_id": 42,
                        "stage": "7d",
                        "can_remove": True
                    },
                    {
                        "batch_nr": "B-25",
                        "prod_date": datetime(2026, 12, 1),
                        "due_time": datetime(2026, 12, 8, 16, 0),
                        "action": "24h sample Uithalen",
                        "curability_preparation_id": 43,
                        "stage": "24h",
                        "can_remove": False
                    }
                ],
                "after_storage_schedule": [
                    {
                        "sample_id": 11,
                        "afterstorage_id": None,
                        "batch_nr": "B-11",
                        "product_name": "Product A",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Place in oven"
                    },
                    {
                        "sample_id": 22,
                        "afterstorage_id": 32,
                        "batch_nr": "B-22",
                        "product_name": "Product B",
                        "due_date": datetime(2026, 12, 8),
                        "action": "Remove from oven"
                    }
                ]
            }
        ), patch(
            "routes.dashboard.skinformation_repository.has_active_draft",
            return_value=False
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Alwin Bos"
                session["role"] = "admin"

            response = client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'href="/static/Pictures/pictogram.svg"', response.data)
        self.assertIn(b'class="sidebar"', response.data)
        self.assertIn(b'class="nav-link active"', response.data)
        self.assertIn(b'id="globalSearch"', response.data)
        self.assertIn(b'placeholder="Batch zoeken in ELN..."', response.data)
        self.assertIn(b'id="changeRequestBell"', response.data)
        self.assertNotIn(b'id="topbarHelpButton"', response.data)
        self.assertIn(b'id="releaseNotesButton"', response.data)
        self.assertIn(b'id="releaseNotesDialog"', response.data)
        self.assertIn(b'data-sidebar-theme-user="17"', response.data)
        self.assertIn(b'data-sidebar-theme-option="blue"', response.data)
        self.assertIn(b'data-sidebar-theme-option="pink"', response.data)
        self.assertIn(b'data-sidebar-theme-option="green"', response.data)
        self.assertIn(b'data-sidebar-theme-option="yellow"', response.data)
        self.assertIn(b"Uitharding in diepte agenda", response.data)
        self.assertIn(
            b'id="dashboard-curability-schedule-refresh"',
            response.data
        )
        self.assertIn(
            b'id="dashboard-task-cards-refresh"',
            response.data
        )
        self.assertIn(
            b'id="after-storage-dashboard-card"',
            response.data
        )
        self.assertEqual(
            response.data.count(b"data-dashboard-refresh-region"),
            2
        )
        self.assertIn(
            b"window.setInterval(refreshDashboardTaskRegions, 30000)",
            response.data
        )
        refresh_ids = response.data.split(
            b"const dashboardRefreshRegionIds = [", 1
        )[1].split(b"];",
            1
        )[0]
        self.assertNotIn(b"after-storage-dashboard-card", refresh_ids)
        self.assertEqual(
            response.data.count(b'class="dashboard-curability-removal-form"'),
            1
        )
        self.assertIn(b'class="dashboard-curability-action"', response.data)
        self.assertIn(
            b'class="dashboard-curability-removal-button"',
            response.data
        )
        self.assertIn(
            b'action="/test/curability/remove_7d/42"',
            response.data
        )
        self.assertNotIn(
            b'/test/curability/remove_24h/43',
            response.data
        )
        self.assertIn(b'name="return_to"', response.data)
        self.assertIn(b'value="dashboard"', response.data)
        self.assertIn(b"B-11 \xe2\x80\x94 Product A", response.data)
        self.assertIn(b"B-22 AS \xe2\x80\x94 Product B", response.data)
        self.assertIn(b'data-select-all="placeBatchList"', response.data)
        self.assertIn(b'data-clear-selection="removeBatchList"', response.data)
        self.assertEqual(response.data.count(b'class="dashboard-card-toggle"'), 2)
        self.assertIn(b'aria-label="Kaart inklappen"', response.data)
        self.assertIn(b"globalSearch.focus()", response.data)


if __name__ == "__main__":
    unittest.main()
