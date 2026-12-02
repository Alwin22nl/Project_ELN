import unittest
from contextlib import ExitStack
from decimal import Decimal
from unittest.mock import Mock, patch

from services.limit_evaluation_service import LimitEvaluationService
from services.limit_flags_service import LimitFlagService
from services.limit_processing_service import LimitProcessingService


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

    def resolve_flag(self, **kwargs):
        self.resolve_calls.append(kwargs)
        return 41


class NotificationServiceStub:
    def __init__(self):
        self.created = []
        self.closed = []

    def get_limit_notification_recipients(self):
        return [{"user_id": 8}]

    def create_notification(self, **kwargs):
        self.created.append(kwargs)

    def close_limit_flag_notifications(self, flag_id):
        self.closed.append(flag_id)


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

    def test_flag_service_creates_notifications_and_resolves_open_flags(self):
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

        within = dict(outside, value=Decimal("10"), status="within")
        resolved = service.process_evaluations(
            7, "test", {"measurement": within}
        )

        self.assertEqual(resolved[0]["action"], "resolved")
        self.assertEqual(resolved[0]["flag_id"], 41)
        self.assertEqual(repository.resolve_calls[0]["field_name"], "measurement")
        self.assertEqual(notifications.closed, [41])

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
                "temp_day7[]": ["23"], "rh_day7[]": ["50"]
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


if __name__ == "__main__":
    unittest.main()
