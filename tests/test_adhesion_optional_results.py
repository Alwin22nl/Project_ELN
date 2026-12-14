import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

from config.limit_result_config import LIMIT_RESULT_CONFIG
from config.permissions import PERMISSION_KEYS
from repositories.adhesion_repository import AdhesionRepository
from repositories.epdm_adhesion_repository import EpdmAdhesionRepository
from services.adhesion_service import AdhesionService
from services.epdm_adhesion_service import EpdmService
from tests.auth_test_helpers import mock_active_user_access


CASES = (
    ("adhesion", AdhesionService, AdhesionRepository, "adhesion_exists"),
    ("epdm_adhesion", EpdmService, EpdmAdhesionRepository, "epdm_adhesion_exists"),
)


def _form(test_key):
    return {
        "sample_id": "42",
        "remark": "Missing substrate",
        **{field: "" for field in LIMIT_RESULT_CONFIG[test_key]["fields"]}
    }


class AdhesionOptionalResultsTests(unittest.TestCase):
    def test_partial_results_save_missing_values_as_null_and_evaluate_zero(self):
        for test_key, service_class, repository_class, exists_method in CASES:
            with self.subTest(test=test_key):
                repository = repository_class()
                connection = Mock()
                processor = Mock()
                form = _form(test_key)
                form["rubber"] = "0"
                form["glass"] = " 35.25 "
                form["wood"] = "  "

                with patch.object(repository, exists_method, return_value=False), patch(
                    f"repositories.{test_key}_repository.get_connection",
                    return_value=connection
                ), patch(
                    f"services.{test_key}_service.get_limit_processing_service",
                    return_value=processor
                ):
                    service_class(repository).submit_test_result(form, operator_id=7)

                insert_values = connection.cursor.return_value.execute.call_args.args[1]
                self.assertEqual(insert_values[0:3], (42, 7, "Missing substrate"))
                self.assertIn(Decimal("0"), insert_values)
                self.assertIn(Decimal("35.25"), insert_values)
                self.assertEqual(
                    insert_values.count(None),
                    len(LIMIT_RESULT_CONFIG[test_key]["fields"]) - 2
                )
                connection.commit.assert_called_once()
                evaluated = processor.process_test.call_args.kwargs["results"]
                self.assertEqual(evaluated["rubber"], Decimal("0"))
                self.assertEqual(evaluated["glass"], Decimal("35.25"))
                self.assertIsNone(evaluated["wood"])

    def test_all_blank_or_invalid_results_are_rejected_before_save(self):
        for test_key, service_class, _, exists_method in CASES:
            for value in ("", " ", "not a number", "-1", "101", "NaN"):
                with self.subTest(test=test_key, value=value):
                    repository = Mock()
                    getattr(repository, exists_method).return_value = False
                    processor = Mock()
                    form = _form(test_key)
                    form["rubber"] = value
                    with patch(
                        f"services.{test_key}_service.get_limit_processing_service",
                        return_value=processor
                    ), self.assertRaises(ValueError):
                        service_class(repository).submit_test_result(form, operator_id=7)
                    repository.submit_test_results.assert_not_called()
                    processor.process_test.assert_not_called()

    def test_result_pages_display_blank_values_without_hiding_zero(self):
        import app as app_module

        pages = (
            ("adhesion", "/test/adhesion/adhesion_test", "rubber", "copper"),
            ("epdm_adhesion", "/test/epdm_adhesion/epdm_adhesion_test", "europees", "trc"),
        )
        for module, url, zero_field, blank_field in pages:
            with self.subTest(test=module):
                result = {"batch_nr": "B-42", zero_field: Decimal("0"), blank_field: None}
                result.update({
                    field: None for field in LIMIT_RESULT_CONFIG[module]["fields"]
                    if field not in result
                })
                with mock_active_user_access(), patch(
                    "helper.permissions_service.get_permissions_for_role",
                    return_value=PERMISSION_KEYS
                ), patch(
                    f"routes.{module}.service.get_test_overview",
                    return_value=([], [result])
                ):
                    client = app_module.app.test_client()
                    with client.session_transaction() as session:
                        session["user_id"] = 7
                        session["role"] = "admin"
                    response = client.get(url)

                self.assertEqual(response.status_code, 200)
                html = b"".join(response.data.split())
                self.assertIn(b"<td>B-42</td><td>0</td><td></td>", html)
                self.assertIn("Vul minimaal één resultaat in".encode(), response.data)

    def test_result_routes_reject_all_blank_and_accept_partial_results(self):
        import app as app_module

        pages = (
            ("adhesion", "/test/adhesion/adhesion_test", "adhesion_exists"),
            ("epdm_adhesion", "/test/epdm_adhesion/epdm_adhesion_test", "epdm_adhesion_exists"),
        )
        for module, url, exists_method in pages:
            with self.subTest(test=module):
                repository = Mock()
                getattr(repository, exists_method).return_value = False
                with mock_active_user_access(), patch(
                    "helper.permissions_service.get_permissions_for_role",
                    return_value=PERMISSION_KEYS
                ), patch(f"routes.{module}.service.repository", repository), patch(
                    f"routes.{module}.service.get_test_overview", return_value=([], [])
                ), patch(f"services.{module}_service.get_limit_processing_service"):
                    client = app_module.app.test_client()
                    with client.session_transaction() as session:
                        session["user_id"] = 7
                        session["role"] = "admin"

                    form = _form(module)
                    response = client.post(url, data=form, follow_redirects=True)
                    self.assertIn("Vul minimaal één hechtingsresultaat in.".encode(), response.data)
                    repository.submit_test_results.assert_not_called()

                    form["rubber"] = "0"
                    response = client.post(url, data=form, follow_redirects=True)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("succes".encode(), response.data)
                    saved = repository.submit_test_results.call_args.args[0]
                    self.assertEqual(saved.rubber, Decimal("0"))
                    self.assertIsNone(saved.glass)


if __name__ == "__main__":
    unittest.main()
