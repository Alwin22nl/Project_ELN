import unittest
from datetime import date, datetime
from html.parser import HTMLParser
from unittest.mock import Mock, patch

from config.permissions import PERMISSION_KEYS
from services.adhesion_service import AdhesionService
from services.epdm_adhesion_service import EpdmService
from services.shore_a_service import ShoreAService
from services.tensile_service import TensileService
from tests.auth_test_helpers import mock_active_user_access


class MultiValueForm(dict):
    def getlist(self, key):
        return self.get(key, [])


class InputParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.inputs = []

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            self.inputs.append(dict(attrs))


class PrepBatchRegistrationTests(unittest.TestCase):
    def test_shore_a_registers_multiple_batches_with_shared_preparation_data(self):
        repository = Mock()
        service = ShoreAService(repository)
        form = MultiValueForm({
            "sample_id[]": ["12", "24"],
            "prepared_date": "2026-12-08",
            "remark": "Morning preparation"
        })

        with patch("services.preparation_date.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 1, 2, 8, 30, 45, 123456)
            count = service.submit_prep_results(form, operator_id=5)
        clock.now.assert_called_once_with()

        self.assertEqual(count, 2)
        results = repository.add_prep_results.call_args.args[0]
        self.assertEqual(
            [result.sample_id for result in results],
            ["12", "24"]
        )
        self.assertTrue(all(result.operator_id == 5 for result in results))
        self.assertTrue(all(result.remark == "Morning preparation" for result in results))
        self.assertTrue(all(
            result.prepared_date == datetime(2026, 12, 8, 8, 30, 45, 123456)
            for result in results
        ))

    def test_tensile_registers_multiple_batches_with_shared_preparation_data(self):
        repository = Mock()
        service = TensileService(repository)
        form = MultiValueForm({
            "sample_id[]": ["31", "42"],
            "prepared_date": "2026-12-08",
            "remark": ""
        })

        with patch("services.preparation_date.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 1, 2, 9, 15, 11)
            count = service.submit_prep_results(form, operator_id=7)
        clock.now.assert_called_once_with()

        self.assertEqual(count, 2)
        results = repository.add_prep_results.call_args.args[0]
        self.assertEqual(
            [result.sample_id for result in results],
            ["31", "42"]
        )
        self.assertTrue(all(result.operator_id == 7 for result in results))
        self.assertTrue(all(
            result.prepared_date == datetime(2026, 12, 8, 9, 15, 11)
            for result in results
        ))

    def test_services_reject_empty_and_duplicate_selections(self):
        for service_type in (ShoreAService, TensileService):
            with self.subTest(service=service_type.__name__):
                service = service_type(Mock())
                for sample_ids in ([], ["12", "12"]):
                    form = MultiValueForm({
                        "sample_id[]": sample_ids,
                        "prepared_date": "2026-12-08",
                        "remark": ""
                    })
                    with self.assertRaises(ValueError):
                        service.submit_prep_results(form, operator_id=5)

    def test_adhesion_preparations_use_selected_date_and_submission_time(self):
        for service_type, exists_method, add_method in (
            (AdhesionService, "adhesion_prep_exists", "add_adhesion_prep"),
            (EpdmService, "epdm_adhesion_prep_exists", "add_epdm_adhesion_prep"),
        ):
            with self.subTest(service=service_type.__name__):
                repository = Mock()
                getattr(repository, exists_method).return_value = False
                form = {"sample_id": "12", "prepared_date": "2025-03-04", "remark": "Note"}
                with patch("services.preparation_date.datetime", wraps=datetime) as clock:
                    clock.now.return_value = datetime(2026, 1, 2, 17, 8, 9)
                    service_type(repository).submit_prep_result(form, operator_id=5)
                clock.now.assert_called_once_with()
                result = getattr(repository, add_method).call_args.args[0]
                self.assertEqual(result.prepared_date, datetime(2025, 3, 4, 17, 8, 9))
                self.assertEqual((result.sample_id, result.operator_id, result.remark), (12, 5, "Note"))

    def test_missing_and_invalid_dates_are_rejected_without_writes(self):
        for service_type, method, add_method in (
            (AdhesionService, "submit_prep_result", "add_adhesion_prep"),
            (EpdmService, "submit_prep_result", "add_epdm_adhesion_prep"),
            (ShoreAService, "submit_prep_results", "add_prep_results"),
            (TensileService, "submit_prep_results", "add_prep_results"),
        ):
            for value in (None, "", "2026-02-30", "2026-12-08T08:30"):
                with self.subTest(service=service_type.__name__, value=value):
                    repository = Mock()
                    form = MultiValueForm({"sample_id": "12", "sample_id[]": ["12"], "remark": ""})
                    if value is not None:
                        form["prepared_date"] = value
                    with self.assertRaisesRegex(ValueError, "geldige voorbereidingsdatum"):
                        getattr(service_type(repository), method)(form, operator_id=5)
                    getattr(repository, add_method).assert_not_called()

    def test_adhesion_repositories_insert_preparation_timestamp(self):
        from models.adhesion import AdhesionPrep
        from models.epdm_adhesion import EpdmAdhesionPrep
        from repositories.adhesion_repository import AdhesionRepository
        from repositories.epdm_adhesion_repository import EpdmAdhesionRepository

        for repository_type, model_type, module, method in (
            (AdhesionRepository, AdhesionPrep, "repositories.adhesion_repository", "add_adhesion_prep"),
            (EpdmAdhesionRepository, EpdmAdhesionPrep, "repositories.epdm_adhesion_repository", "add_epdm_adhesion_prep"),
        ):
            with self.subTest(repository=repository_type.__name__):
                connection = Mock()
                timestamp = datetime(2025, 3, 4, 17, 8, 9)
                result = model_type(sample_id=12, operator_id=5, remark="Note", prepared_date=timestamp)
                with patch(f"{module}.get_connection", return_value=connection):
                    getattr(repository_type(), method)(result)
                query, params = connection.cursor.return_value.execute.call_args.args
                self.assertIn("prepared_date", query)
                self.assertEqual(params, (12, 5, "Note", timestamp))
                connection.commit.assert_called_once_with()

    def test_bulk_repository_rolls_back_if_any_batch_is_no_longer_eligible(self):
        from repositories.shore_a_repository import ShoreARepository
        from models.shore_a import ShoreAPrepResult

        class Cursor:
            def __init__(self):
                self.executed = []

            def execute(self, query, params=()):
                self.executed.append((query, params))

            def fetchall(self):
                return [{"sample_id": 12}]

            def close(self):
                pass

        class Connection:
            def __init__(self):
                self.cursor_instance = Cursor()
                self.committed = False
                self.rolled_back = False

            def commit(self):
                self.committed = True

            def rollback(self):
                self.rolled_back = True

            def close(self):
                pass

        connection = Connection()
        results = [
            ShoreAPrepResult(
                sample_id="12",
                operator_id=5,
                remark="",
                prepared_date=datetime(2026, 12, 8, 8, 30)
            ),
            ShoreAPrepResult(
                sample_id="24",
                operator_id=5,
                remark="",
                prepared_date=datetime(2026, 12, 8, 8, 30)
            )
        ]

        with patch(
            "repositories.shore_a_repository.get_connection",
            return_value=connection
        ), patch(
            "repositories.shore_a_repository.get_dict_cursor",
            return_value=connection.cursor_instance
        ):
            with self.assertRaises(ValueError):
                ShoreARepository().add_prep_results(results)

        self.assertTrue(connection.rolled_back)
        self.assertFalse(connection.committed)
        self.assertEqual(len(connection.cursor_instance.executed), 1)

    def test_prep_pages_render_cross_product_checkbox_lists(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch(
            "routes.shore_a.service.get_prep_overview",
            return_value=(
                [{
                    "sample_id": 12,
                    "display_name": "B-12",
                    "product_name": "Product A"
                }],
                []
            )
        ), patch(
            "routes.tensile.service.get_prep_overview",
            return_value=(
                [{
                    "sample_id": 24,
                    "batch_nr": "B-24",
                    "product_name": "Product B"
                }],
                []
            )
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            shore_response = client.get("/test/shore_a/shore_a_prep")
            tensile_response = client.get("/test/tensile/tensile_prep")

        self.assertEqual(shore_response.status_code, 200)
        self.assertEqual(tensile_response.status_code, 200)
        self.assertIn(b'name="sample_id[]"', shore_response.data)
        self.assertIn(b"B-12 \xe2\x80\x94 Product A", shore_response.data)
        self.assertNotIn(b"Selecteer Product", shore_response.data)
        self.assertIn(b'name="sample_id[]"', tensile_response.data)
        self.assertIn(b"B-24 \xe2\x80\x94 Product B", tensile_response.data)
        self.assertNotIn(b"Selecteer Product", tensile_response.data)
        self.assertIn(b'name="prepared_date"', shore_response.data)
        self.assertIn(b'name="prepared_date"', tensile_response.data)

    def test_all_prep_pages_render_required_date_defaulting_to_today(self):
        import app as app_module

        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("routes.adhesion.service.get_prep_overview", return_value=([], [])), patch(
            "routes.epdm_adhesion.service.get_prep_overview", return_value=([], [])
        ), patch("routes.shore_a.service.get_prep_overview", return_value=([], [])), patch(
            "routes.tensile.service.get_prep_overview", return_value=([], [])
        ):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            for url in (
                "/test/adhesion/adhesion_prep",
                "/test/epdm_adhesion/epdm_andhesion_prep",
                "/test/shore_a/shore_a_prep",
                "/test/tensile/tensile_prep",
            ):
                with self.subTest(url=url):
                    today_before = date.today().isoformat()
                    response = client.get(url)
                    today_after = date.today().isoformat()
                    self.assertEqual(response.status_code, 200)
                    parser = InputParser()
                    parser.feed(response.get_data(as_text=True))
                    inputs = [item for item in parser.inputs if item.get("name") == "prepared_date"]
                    self.assertEqual(len(inputs), 1)
                    self.assertEqual(inputs[0]["type"], "date")
                    self.assertIn(inputs[0]["value"], (today_before, today_after))
                    self.assertIn("required", inputs[0])
                    self.assertNotIn("max", inputs[0])

    def test_prep_routes_save_date_and_reject_invalid_submissions(self):
        import app as app_module

        pages = (
            ("/test/adhesion/adhesion_prep", "routes.adhesion.service.repository", "add_adhesion_prep", False),
            ("/test/epdm_adhesion/epdm_andhesion_prep", "routes.epdm_adhesion.service.repository", "add_epdm_adhesion_prep", False),
            ("/test/shore_a/shore_a_prep", "routes.shore_a.service.repository", "add_prep_results", True),
            ("/test/tensile/tensile_prep", "routes.tensile.service.repository", "add_prep_results", True),
        )
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role", return_value=PERMISSION_KEYS
        ), patch("services.preparation_date.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime(2026, 1, 2, 17, 8, 9)
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            for url, repository_path, add_method, is_bulk in pages:
                with self.subTest(url=url):
                    repository = Mock()
                    repository.adhesion_prep_exists.return_value = False
                    repository.epdm_adhesion_prep_exists.return_value = False
                    form = {"sample_id": "12", "sample_id[]": ["12", "24"], "remark": "Note"}
                    with patch(repository_path, repository):
                        response = client.post(url, data={**form, "prepared_date": "2027-03-04"})
                        self.assertEqual(response.status_code, 302)
                        saved = getattr(repository, add_method).call_args.args[0]
                        results = saved if is_bulk else [saved]
                        self.assertEqual(len(results), 2 if is_bulk else 1)
                        self.assertTrue(all(
                            result.prepared_date == datetime(2027, 3, 4, 17, 8, 9)
                            for result in results
                        ))
                        getattr(repository, add_method).reset_mock()
                        response = client.post(url, data={**form, "prepared_date": "not-a-date"})
                        self.assertEqual(response.status_code, 302)
                        getattr(repository, add_method).assert_not_called()
                        with client.session_transaction() as session:
                            self.assertIn(
                                ("error", "Voer een geldige voorbereidingsdatum in."),
                                session.pop("_flashes")
                            )


if __name__ == "__main__":
    unittest.main()
