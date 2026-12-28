import re
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from config.permissions import PERMISSION_KEYS
from tests.auth_test_helpers import mock_active_user_access

class CrossProductSelectionTests(unittest.TestCase):
    def test_curability_recent_results_show_three_decimal_places(self):
        import app as app_module

        results = [
            {
                "display_name": "B-1", "day_1": Decimal("0"),
                "day_7": Decimal("1.2346"), "temp_day1": "23 ± 2",
                "rh_day1": "50", "temp_day7": "22", "rh_day7": "55",
            },
            {
                "display_name": "B-2", "day_1": Decimal("1.2"),
                "day_7": None, "temp_day1": "23", "rh_day1": "50",
                "temp_day7": "22", "rh_day7": "55",
            },
        ]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ), patch(
            "routes.curability.service.get_test_overview", return_value=([], results),
        ), patch(
            "services.notifications_service.NotificationsService.has_active_notifications",
            return_value=False,
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            response = client.get("/test/curability/curability_test")

        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertRegex(html, r"<td>0,000</td>\s*<td>23 ± 2</td>")
        self.assertIn("<td>1,235</td>", html)
        self.assertIn("<td>1,200</td>", html)
        self.assertIn("<td>None</td>", html)

    def test_skinformation_timer_is_in_header_above_test_inputs(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.skinformation.service.get_available_samples",
            return_value=[]
        ), patch(
            "routes.skinformation.service.get_or_create_draft",
            return_value={
                "skinformation_draft_id": 1,
                "draft_data": [],
                "timer_elapsed_seconds": 0,
                "timer_started_at": None,
                "server_now": datetime.now(timezone.utc)
            }
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.get("/test/skinformation")

        self.assertEqual(response.status_code, 200)
        header_start = response.data.index(
            b'class="skinformation-page-header"'
        )
        timer_start = response.data.index(b'class="timer-box"')
        form_start = response.data.index(b'id="skinformation-form"')
        self.assertLess(header_start, timer_start)
        self.assertLess(timer_start, form_start)
        self.assertIn(b'id="start-timer"', response.data)

    def test_test_and_prep_pages_render_batch_and_product_without_product_filter(self):
        import app as app_module

        samples = [
            {
                "sample_id": 11,
                "display_name": "B-11",
                "batch_nr": "B-11",
                "product_name": "Product A",
                "afterstorage_id": None
            },
            {
                "sample_id": 22,
                "display_name": "B-22",
                "batch_nr": "B-22",
                "product_name": "Product B",
                "afterstorage_id": None
            }
        ]
        pages = [
            ("routes.density.service.get_overview", "/test/density"),
            ("routes.rheology.service.get_overview", "/test/rheology"),
            ("routes.initial_tack.service.get_overview", "/test/initial_tack"),
            (
                "routes.shore_a.service.get_test_overview",
                "/test/shore_a/shore_a_test"
            ),
            (
                "routes.adhesion.service.get_prep_overview",
                "/test/adhesion/adhesion_prep"
            ),
            (
                "routes.adhesion.service.get_test_overview",
                "/test/adhesion/adhesion_test"
            ),
            (
                "routes.epdm_adhesion.service.get_prep_overview",
                "/test/epdm_adhesion/epdm_andhesion_prep"
            ),
            (
                "routes.epdm_adhesion.service.get_test_overview",
                "/test/epdm_adhesion/epdm_adhesion_test"
            ),
            (
                "routes.curability.service.get_prep_overview",
                "/test/curability/curability_prep"
            ),
            (
                "routes.curability.service.get_test_overview",
                "/test/curability/curability_test"
            )
        ]

        with ExitStack() as stack:
            stack.enter_context(mock_active_user_access())
            stack.enter_context(
                patch(
                    "helper.permissions_service.get_permissions_for_role",
                    return_value=PERMISSION_KEYS
                )
            )
            for service_method, _ in pages:
                stack.enter_context(
                    patch(service_method, return_value=(samples, []))
                )

            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            for _, path in pages:
                with self.subTest(path=path):
                    response = client.get(path)

                    self.assertEqual(response.status_code, 200)
                    self.assertNotIn(b'name="product_id"', response.data)
                    self.assertIn(b"B-11", response.data)
                    self.assertIn(b"Product A", response.data)
                    self.assertIn(b"B-22", response.data)
                    self.assertIn(b"Product B", response.data)
                    if path == "/test/density":
                        self.assertNotIn(
                            b'name="vessel_volume"',
                            response.data
                        )
                        self.assertIn(
                            b"Volume is vast ingesteld op 50 ml.",
                            response.data
                        )

    def test_eligible_batch_queries_are_unfiltered_by_product(self):
        from repositories.adhesion_repository import AdhesionRepository
        from repositories.curability_repository import CurabilityRepository
        from repositories.density_repository import DensityRepository
        from repositories.epdm_adhesion_repository import EpdmAdhesionRepository
        from repositories.initial_tack_repository import InitialTackRepository
        from repositories.rheology_repository import RheologyRepository
        from repositories.shore_a_repository import ShoreARepository

        queries = [
            (
                "repositories.density_repository",
                DensityRepository,
                "get_available_samples"
            ),
            (
                "repositories.rheology_repository",
                RheologyRepository,
                "get_available_samples"
            ),
            (
                "repositories.initial_tack_repository",
                InitialTackRepository,
                "get_available_samples"
            ),
            (
                "repositories.shore_a_repository",
                ShoreARepository,
                "get_samples_for_test"
            ),
            (
                "repositories.adhesion_repository",
                AdhesionRepository,
                "get_samples_for_prep"
            ),
            (
                "repositories.adhesion_repository",
                AdhesionRepository,
                "get_samples_for_test"
            ),
            (
                "repositories.epdm_adhesion_repository",
                EpdmAdhesionRepository,
                "get_samples_for_prep"
            ),
            (
                "repositories.epdm_adhesion_repository",
                EpdmAdhesionRepository,
                "get_samples_for_test"
            ),
            (
                "repositories.curability_repository",
                CurabilityRepository,
                "get_samples_for_prep"
            ),
            (
                "repositories.curability_repository",
                CurabilityRepository,
                "get_samples_for_test"
            )
        ]

        for module_name, repository_type, method_name in queries:
            with self.subTest(repository=repository_type.__name__, method=method_name):
                cursor = _RecordingCursor()
                connection = _RecordingConnection()
                with patch(
                    module_name + ".get_connection",
                    return_value=connection
                ), patch(
                    module_name + ".get_dict_cursor",
                    return_value=cursor
                ):
                    result = getattr(repository_type(), method_name)()

                self.assertEqual(result, [])
                self.assertIsNone(cursor.params)
                self.assertIn("product_name", cursor.query)
                self.assertNotRegex(
                    cursor.query,
                    re.compile(r"samples\.product_id\s*=\s*%s", re.IGNORECASE)
                )


class _RecordingCursor:
    def __init__(self):
        self.query = None
        self.params = None

    def execute(self, query, params=None):
        self.query = query
        self.params = params

    def fetchall(self):
        return []

    def close(self):
        pass


class _RecordingConnection:
    def close(self):
        pass


if __name__ == "__main__":
    unittest.main()
