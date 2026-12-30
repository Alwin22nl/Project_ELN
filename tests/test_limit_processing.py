import os
import unittest
from contextlib import ExitStack
from datetime import datetime
from decimal import Decimal
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from services.limit_evaluation_service import LimitEvaluationService
from services.limit_flags_service import LimitFlagService
from services.limit_processing_service import LimitProcessingService
from tests.auth_test_helpers import mock_active_user_access


class LimitsStub:
    def __init__(self, limits):
        self.limits = limits
        self.requested = []

    def get_active_limit(self, product_id, test_key, field_name, test_stage):
        self.requested.append((product_id, test_key, field_name, test_stage))
        return self.limits.get(field_name)


class FlagRepositoryStub:
    def __init__(self):
        self.open_calls = []
        self.resolve_calls = []

    def open_or_update_flag(self, **kwargs):
        self.open_calls.append(kwargs)
        return {"flag_id": 41, "created": True}

    def get_batch_number(self, sample_id):
        return "B-{}".format(sample_id)


class NotificationServiceStub:
    def __init__(self):
        self.created = []
        self.closed = []

    def get_limit_notification_recipients(self):
        return [{"user_id": 8}]

    def create_notification(self, **kwargs):
        self.created.append(kwargs)

    def upsert_limit_batch_notification(self, **kwargs):
        self.created.append(kwargs)


class MultiValueForm(dict):
    def getlist(self, key):
        return self.get(key, [])


class LimitProcessingTests(unittest.TestCase):
    def test_limit_evaluation_is_inclusive_and_detects_both_sides(self):
        limits = LimitsStub({
            "measurement": {
                "limit_id": 3,
                "min_value": Decimal("10"),
                "max_value": Decimal("20")
            }
        })
        evaluator = LimitEvaluationService(limits)

        self.assertEqual(
            evaluator.evaluate_result(1, "test", "measurement", "10")["status"],
            "within"
        )
        self.assertEqual(
            evaluator.evaluate_result(1, "test", "measurement", "20")["status"],
            "within"
        )
        self.assertEqual(
            evaluator.evaluate_result(1, "test", "measurement", "9")["status"],
            "outside"
        )
        self.assertEqual(
            evaluator.evaluate_result(1, "test", "measurement", "21")["status"],
            "outside"
        )

    def test_tensile_averages_are_evaluated_against_limits(self):
        limits = LimitsStub({
            "t_50": {
                "limit_id": 4,
                "min_value": Decimal("5"),
                "max_value": None
            }
        })
        evaluator = LimitEvaluationService(limits)
        specimens = [
            {"t_50": 2, "t_100": 4, "t_max": 6, "e_max": 8},
            {"t_50": 4, "t_100": 6, "t_max": 8, "e_max": 10},
            {"t_50": 6, "t_100": 8, "t_max": 10, "e_max": 12},
            {"t_50": 100, "t_100": 100, "t_max": 100, "e_max": 100, "remark": "exclude"},
        ]

        evaluations = evaluator.evaluate_tensile(7, specimens)

        self.assertEqual(evaluations["t_50"]["value"], Decimal("4"))
        self.assertEqual(evaluations["t_50"]["status"], "outside")
        self.assertEqual(evaluations["t_100"]["value"], Decimal("6"))
        self.assertEqual(evaluations["t_100"]["status"], "no_limit")

    def test_tensile_optional_measurements_use_available_unremarked_values(self):
        limits = LimitsStub({
            "t_50": {"limit_id": 4, "min_value": Decimal("5"), "max_value": None},
            "t_100": {"limit_id": 5, "min_value": Decimal("5"), "max_value": None},
        })
        evaluator = LimitEvaluationService(limits)
        specimens = [
            {"t_50": 2, "t_100": None, "t_max": 6, "e_max": 8},
            {"t_50": None, "t_100": None, "t_max": 8, "e_max": 10},
            {"t_50": 4, "t_100": None, "t_max": 10, "e_max": 12},
            {"t_50": 100, "t_100": 100, "t_max": 100, "e_max": 100, "remark": "exclude"},
        ]

        evaluations = evaluator.evaluate_tensile(7, specimens)
        self.assertEqual(evaluations["t_50"]["value"], Decimal("3"))
        self.assertEqual(evaluations["t_50"]["status"], "outside")
        self.assertIsNone(evaluations["t_100"]["value"])
        self.assertEqual(evaluations["t_100"]["status"], "not_evaluated")
        self.assertEqual(evaluations["t_max"]["value"], Decimal("8"))

        flag_repository = FlagRepositoryStub()
        notifications = NotificationServiceStub()
        changes = LimitFlagService(flag_repository, notifications).process_evaluations(
            7, "tensile", evaluations
        )
        self.assertEqual([change["field"] for change in changes], ["t_50"])
        self.assertEqual(len(notifications.created), 1)

        specimens[1]["t_max"] = None
        self.assertIsNone(evaluator.calculate_tensile_averages(specimens)["t_max"])
        self.assertTrue(all(
            value is None
            for value in evaluator.calculate_tensile_averages(specimens[:3]).values()
        ))

    def test_tensile_submission_accepts_blank_optional_fields(self):
        from services.tensile_service import TensileService

        repository = Mock()
        repository.tensile_test_exists.return_value = False
        processor = Mock()
        form = MultiValueForm({
            "sample_id": "9",
            "specimen_id[]": ["1", "2", "3", "4"],
            "remark[]": ["", "", "", ""],
            "t_50[]": ["", "2", " ", "4"],
            "t_100[]": ["", "", "", ""],
            "t_max[]": ["3", "4", "5", "6"],
            "e_max[]": ["4", "5", "6", "7"],
        })
        with patch("services.tensile_service.get_limit_processing_service", return_value=processor):
            TensileService(repository).submit_test_result(form, operator_id=2)

        results = repository.complete_test.call_args.args[2]
        self.assertEqual([result.t_50 for result in results], [None, 2.0, None, 4.0])
        self.assertEqual([result.t_100 for result in results], [None] * 4)
        specimens = processor.process_tensile.call_args.kwargs["specimens"]
        self.assertEqual([row["t_50"] for row in specimens], [None, 2.0, None, 4.0])
        self.assertEqual([row["t_max"] for row in specimens], [3.0, 4.0, 5.0, 6.0])

    def test_tensile_submission_rejects_missing_required_invalid_and_unaligned_rows(self):
        from services.tensile_service import TensileService

        base = {
            "sample_id": "9", "specimen_id[]": ["1"], "remark[]": [""],
            "t_50[]": [""], "t_100[]": [""], "t_max[]": ["3"], "e_max[]": ["4"],
        }
        cases = (
            {"t_max[]": [""]},
            {"e_max[]": [""]},
            {"t_50[]": ["not-a-number"]},
            {"t_100[]": ["nan"]},
            {"t_50[]": []},
            {"specimen_id[]": []},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                repository = Mock()
                repository.tensile_test_exists.return_value = False
                form = MultiValueForm(dict(base, **changes))
                with patch("services.tensile_service.get_limit_processing_service") as processor:
                    with self.assertRaises(ValueError):
                        TensileService(repository).submit_test_result(form, operator_id=2)
                    repository.complete_test.assert_not_called()
                    processor.assert_not_called()

    def test_tensile_result_route_saves_blanks_and_displays_missing_averages(self):
        import app as app_module
        from werkzeug.datastructures import MultiDict

        results = [{
            "batch_nr": "B-42", "t_max": 2, "e_max": 10,
            "t_50": None, "t_100": 0,
        }]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS,
        ), patch(
            "services.notifications_service.NotificationsService.has_active_notifications",
            return_value=False,
        ), patch(
            "routes.tensile.service.get_test_overview", return_value=([], results),
        ), patch(
            "routes.tensile.repository.tensile_test_exists", return_value=False,
        ), patch(
            "routes.tensile.repository.complete_test",
        ) as complete, patch(
            "services.tensile_service.get_limit_processing_service",
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["name"] = "Operator"
                session["role"] = "admin"

            form = MultiDict({
                "sample_id": "9", "specimen_id[]": "1", "remark[]": "",
                "t_50[]": "", "t_100[]": "", "t_max[]": "2", "e_max[]": "10",
            })
            response = client.post("/test/tensile/tensile_test", data=form, follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Resultaat met succes opgeslagen", response.data)
            saved = complete.call_args.args[2][0]
            self.assertIsNone(saved.t_50)
            self.assertIsNone(saved.t_100)
            self.assertRegex(
                response.get_data(as_text=True),
                r"(?s)<td>\s*B-42\s*</td>\s*<td>\s*2\s*</td>"
                r"\s*<td>\s*10\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*0\s*</td>",
            )

            complete.reset_mock()
            form["t_max[]"] = ""
            response = client.post("/test/tensile/tensile_test", data=form, follow_redirects=True)
            self.assertIn(b"T max is verplicht voor elk proefstuk.", response.data)
            complete.assert_not_called()

    def test_flag_service_bundles_notifications_and_keeps_breaches_recorded(self):
        repository = FlagRepositoryStub()
        notifications = NotificationServiceStub()
        service = LimitFlagService(repository, notifications)
        outside = {
            "value": Decimal("9"),
            "limit_id": 3,
            "min_value": Decimal("10"),
            "max_value": None,
            "field_name": "measurement",
            "status": "outside"
        }

        created = service.process_evaluations(
            7, "test", {"measurement": outside}
        )

        self.assertEqual(created[0]["action"], "created")
        self.assertEqual(repository.open_calls[0]["sample_id"], 7)
        self.assertEqual(len(notifications.created), 1)
        self.assertEqual(notifications.created[0]["sample_id"], 7)
        self.assertEqual(notifications.created[0]["batch_nr"], "B-7")

        within = dict(outside, value=Decimal("10"), status="within")
        unchanged = service.process_evaluations(
            7, "test", {"measurement": within}
        )

        self.assertEqual(unchanged, [])
        self.assertEqual(len(repository.open_calls), 1)
        self.assertEqual(len(notifications.created), 1)

    def test_processing_looks_up_product_and_passes_stage(self):
        class EvaluationStub:
            def evaluate_test(self, **kwargs):
                self.kwargs = kwargs
                return {"measurement": {"status": "within", "field_name": "measurement"}}

        class FlagServiceStub:
            def process_evaluations(self, **kwargs):
                self.kwargs = kwargs
                return []

        class LimitsRepositoryStub:
            def get_product_id_for_sample(self, sample_id):
                self.sample_id = sample_id
                return 22

        evaluator = EvaluationStub()
        flag_service = FlagServiceStub()
        repository = LimitsRepositoryStub()
        processor = LimitProcessingService(evaluator, flag_service, repository)

        processor.process_test(
            sample_id=7,
            test_key="rheology",
            results={"measurement": 12},
            test_stage="after_storage"
        )

        self.assertEqual(repository.sample_id, 7)
        self.assertEqual(evaluator.kwargs["product_id"], 22)
        self.assertEqual(evaluator.kwargs["test_stage"], "after_storage")
        self.assertEqual(flag_service.kwargs["test_stage"], "after_storage")

    def test_all_configured_test_services_send_saved_results_for_evaluation(self):
        from services.adhesion_service import AdhesionService
        from services.curability_service import CurabilityService
        from services.density_service import DensityService
        from services.epdm_adhesion_service import EpdmService
        from services.initial_tack_service import InitialTackService
        from services.rheology_service import RheologyService
        from services.shore_a_service import ShoreAService
        from services.skinformation_service import SkinformationService
        from services.tensile_service import TensileService

        service_modules = (
            "services.adhesion_service",
            "services.curability_service",
            "services.density_service",
            "services.epdm_adhesion_service",
            "services.initial_tack_service",
            "services.rheology_service",
            "services.shore_a_service",
            "services.skinformation_service",
            "services.tensile_service"
        )
        processor = Mock()

        with ExitStack() as stack:
            for module_name in service_modules:
                stack.enter_context(patch(
                    module_name + ".get_limit_processing_service",
                    return_value=processor
                ))

            repository = Mock()
            repository.density_exists.return_value = False
            DensityService(repository).submit_result(
                {
                    "sample_id": "1", "remark": "",
                    "vessel_empty": "1", "vessel_full": "11",
                    "vessel_volume": "10"
                },
                operator_id=2
            )
            density_result = repository.add_result.call_args.args[0]
            self.assertEqual(density_result.vessel_volume, 50.0)
            self.assertEqual(
                repository.add_result.call_args.args[1],
                0.2
            )

            repository = Mock()
            repository.shore_a_exists.return_value = False
            ShoreAService(repository).submit_test_result(
                {
                    "sample_id": "2", "remark": "",
                    "shore_a_1": "1", "shore_a_2": "2", "shore_a_3": "3",
                    "temperature": "23", "humidity": "50"
                },
                operator_id=2
            )

            repository = Mock()
            repository.rheology_exists.return_value = False
            RheologyService(repository).submit_result(
                {
                    "sample_id": "3", "afterstorage_id": "30", "remark": "",
                    "yield_stress": "1", "vis_at_1": "2",
                    "vis_at_5": "3", "vis_at_10": "4", "humidity": "50"
                },
                operator_id=2
            )

            repository = Mock()
            repository.skinformation_exists.return_value = False
            repository.get_available_samples.return_value = [
                {"sample_id": 4, "afterstorage_id": None}
            ]
            SkinformationService(repository).submit_result(MultiValueForm({
                "sample_id[]": ["4"], "afterstorage_id[]": [""],
                "remark[]": [""], "skinformation_time[]": ["10"],
                "temp_skinformation_time[]": ["23"],
                "rh_skinformation_time[]": ["50"],
                "tack_free_time[]": ["12"],
                "temp_tack_free_time[]": ["23"],
                "rh_tack_free_time[]": ["50"]
            }), operator_id=2)

            repository = Mock()
            repository.curability_exists.return_value = False
            CurabilityService(repository).submit_test_result(MultiValueForm({
                "sample_id[]": ["5"], "afterstorage_id[]": ["50"],
                "remark[]": [""], "day_1[]": ["1"], "temp_day1[]": ["23"],
                "rh_day1[]": ["50"], "day_7[]": ["2"],
                "temp_day7[]": ["23"], "rh_day7[]": ["50"],
                "conditions_token[]": ["preview"]
            }), operator_id=2)

            repository = Mock()
            repository.initial_tack_exists.return_value = False
            InitialTackService(repository).submit_result(
                {
                    "sample_id": "6", "remark": "", "area": "1",
                    "area_weight": "1", "added_weight": "2", "humidity": "50"
                },
                operator_id=2
            )

            adhesion_fields = (
                "rubber", "copper", "wood", "aluminium", "aluminium_anod",
                "lead", "rvs", "concrete", "glass", "pvc", "pmma", "pc"
            )
            repository = Mock()
            repository.adhesion_exists.return_value = False
            AdhesionService(repository).submit_test_result(
                dict({"sample_id": "7", "remark": ""}, **{
                    field: "1" for field in adhesion_fields
                }),
                operator_id=2
            )

            epdm_fields = (
                "europees", "trc", "carlisle", "rubber", "copper", "wood",
                "aluminium", "aluminium_anod", "lead", "rvs", "concrete",
                "glass", "pvc", "pmma", "pc"
            )
            repository = Mock()
            repository.epdm_adhesion_exists.return_value = False
            EpdmService(repository).submit_test_result(
                dict({"sample_id": "8", "remark": ""}, **{
                    field: "1" for field in epdm_fields
                }),
                operator_id=2
            )

            repository = Mock()
            repository.tensile_test_exists.return_value = False
            TensileService(repository).submit_test_result(MultiValueForm({
                "sample_id": "9",
                "specimen_id[]": ["1", "2", "3", "4"],
                "remark[]": ["", "", "", ""],
                "t_50[]": ["1", "2", "3", "4"],
                "t_100[]": ["2", "3", "4", "5"],
                "t_max[]": ["3", "4", "5", "6"],
                "e_max[]": ["4", "5", "6", "7"]
            }), operator_id=2)

        processed_test_keys = {
            call.kwargs["test_key"]
            for call in processor.process_test.call_args_list
        }
        self.assertEqual(processed_test_keys, {
            "density", "shore_a", "rheology", "skinformation",
            "curability", "initial_tack", "adhesion", "epdm_adhesion"
        })
        self.assertEqual(processor.process_test.call_count, 8)
        processor.process_tensile.assert_called_once()

    def test_active_limit_batch_query_filters_by_user_and_type(self):
        from repositories.notifications_repository import NotificationsRepository

        connection = Mock()
        cursor = Mock()
        rows = [{"notification_id": 25}]
        cursor.fetchall.return_value = rows

        with patch(
            "repositories.notifications_repository.get_connection",
            return_value=connection
        ), patch(
            "repositories.notifications_repository.get_dict_cursor",
            return_value=cursor
        ):
            result = NotificationsRepository().get_active_limit_batch_notifications(17)

        query, params = cursor.execute.call_args.args
        self.assertRegex(
            query,
            r"WHERE user_id = %s\s+AND notification_type = 'limit_exceeded'"
        )
        self.assertEqual(params, (17,))
        self.assertEqual(result, rows)

    def test_notification_summary_keeps_batch_alerts_individual_and_dismissible(self):
        from services.notifications_service import NotificationsService

        repository = Mock()
        repository.get_notification_summary.return_value = [{
            "notification_type": "change_request",
            "active_count": 2,
            "unread_count": 1,
            "latest_created_at": datetime(2026, 12, 4, 10, 0)
        }]
        repository.get_active_limit_batch_notifications.return_value = [{
            "notification_id": 25,
            "notification_type": "limit_exceeded",
            "title": "Limietoverschrijding — B-25",
            "message": "Deze batch bevat meetresultaten buiten de limieten.",
            "link": "/limits/exceedances",
            "is_read": False,
            "created_at": datetime(2026, 12, 4, 11, 0)
        }]

        notifications = NotificationsService(repository).get_notification_summary(9)

        self.assertEqual(len(notifications), 2)
        batch_alert = notifications[0]
        self.assertEqual(batch_alert["notification_id"], 25)
        self.assertTrue(batch_alert["dismissible"])
        self.assertEqual(batch_alert["unread_count"], 1)
        self.assertEqual(notifications[1]["count"], 2)
        repository.get_active_limit_batch_notifications.assert_called_once_with(9)

    def test_dismiss_route_only_uses_the_logged_in_user(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "routes.notifications.service.dismiss_limit_batch_notification",
            return_value=True
        ) as dismiss:
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17

            response = client.post("/notifications/25/dismiss")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"success": True})
        dismiss.assert_called_once_with(user_id=17, notification_id=25)

    def test_limit_notification_dismissal_is_scoped_to_its_owner(self):
        from repositories.notifications_repository import NotificationsRepository

        class Cursor:
            def execute(self, query, params):
                self.query = query
                self.params = params

            def fetchone(self):
                return (25,)

            def close(self):
                pass

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()

            def cursor(self):
                return self.cursor_instance

            def commit(self):
                pass

            def rollback(self):
                pass

            def close(self):
                pass

        connection = Connection()
        with patch(
            "repositories.notifications_repository.get_connection",
            return_value=connection
        ):
            dismissed = NotificationsRepository().dismiss_limit_batch_notification(
                user_id=17,
                notification_id=25
            )

        self.assertTrue(dismissed)
        self.assertEqual(connection.cursor_instance.params, (25, 17))
        self.assertIn("AND user_id = %s", connection.cursor_instance.query)
        self.assertIn("AND reference_type = 'limit_batch'", connection.cursor_instance.query)

    def test_exceedance_page_groups_breaches_per_batch(self):
        import app as app_module

        detected_at = datetime(2026, 12, 4, 10, 0)
        rows = [
            {
                "sample_id": 7, "batch_nr": "B-7", "product_id": 3,
                "test_key": "rheology", "field_name": "yield_stress",
                "test_stage": "initial", "measured_value": Decimal("12"),
                "min_value": Decimal("1"), "max_value": Decimal("10"),
                "detected_at": detected_at
            },
            {
                "sample_id": 7, "batch_nr": "B-7", "product_id": 3,
                "test_key": "rheology", "field_name": "vis_at_1",
                "test_stage": "initial", "measured_value": Decimal("15"),
                "min_value": Decimal("1"), "max_value": Decimal("10"),
                "detected_at": detected_at
            }
        ]
        with mock_active_user_access(), patch(
                 "helper.permissions_service.get_permissions_for_role",
                 return_value=PERMISSION_KEYS
             ), \
             patch("routes.limit_flags.flag_service.get_breaches", return_value=rows), \
             patch(
                 "routes.limit_flags.limits_repository.get_products_for_limits",
                 return_value=[{"product_id": 3, "display_name": "Product X"}]
             ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"
            response = client.get("/limits/exceedances")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data.count(b"B-7"), 1)
        self.assertIn(b"Yield Stress", response.data)
        self.assertIn(b"Viscositeit @ 1", response.data)


@unittest.skipUnless(os.environ.get("ELN_TEMP_POSTGRES_TESTS") == "1", "Optional PostgreSQL temporary-table tests")
class TensileOptionalResultsPostgresTests(unittest.TestCase):
    def test_blank_values_are_stored_as_null_and_averaged_when_available(self):
        import database
        from repositories.tensile_repository import TensileRepository
        from services.tensile_service import TensileService

        connection = database.get_connection()
        self.addCleanup(connection.close)
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO pg_temp, pg_catalog")
            cursor.execute("CREATE TEMP TABLE samples (sample_id integer, batch_nr text)")
            cursor.execute("""
                CREATE TEMP TABLE tensile_specimen (
                    specimen_id integer, sample_id integer, t_50 numeric,
                    t_100 numeric, t_max numeric, e_max numeric, remark text
                )
            """)
            cursor.execute("""
                CREATE TEMP TABLE tensile_strength (
                    sample_id integer, operator_id integer, remark text
                )
            """)
            cursor.execute("INSERT INTO samples VALUES (9, 'B-9')")
            cursor.execute("""
                INSERT INTO tensile_specimen (specimen_id, sample_id)
                VALUES (1, 9), (2, 9), (3, 9), (4, 9)
            """)
        connection.commit()

        class TempConnection:
            def cursor(self, *args, **kwargs):
                return connection.cursor(*args, **kwargs)

            def close(self):
                pass

            def commit(self):
                connection.commit()

            def rollback(self):
                connection.rollback()

        form = MultiValueForm({
            "sample_id": "9", "specimen_id[]": ["1", "2", "3", "4"],
            "remark[]": ["", "", "", ""], "t_50[]": ["", "2", "", "4"],
            "t_100[]": ["", "", "", ""], "t_max[]": ["3", "4", "5", "6"],
            "e_max[]": ["4", "5", "6", "7"],
        })
        with patch(
            "repositories.tensile_repository.get_connection", return_value=TempConnection(),
        ), patch("services.tensile_service.get_limit_processing_service"):
            repository = TensileRepository()
            TensileService(repository).submit_test_result(form, operator_id=2)
            results = repository.get_latest_results()

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT t_50, t_100 FROM tensile_specimen ORDER BY specimen_id
            """)
            self.assertEqual(cursor.fetchall(), [
                (None, None), (Decimal("2"), None),
                (None, None), (Decimal("4"), None),
            ])
        self.assertEqual(results[0]["t_50"], Decimal("3"))
        self.assertIsNone(results[0]["t_100"])


if __name__ == "__main__":
    unittest.main()
