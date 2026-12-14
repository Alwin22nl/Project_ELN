import sqlite3
import unittest
from unittest.mock import Mock, patch

from werkzeug.datastructures import MultiDict

from config.permissions import PERMISSION_KEYS
from repositories.products_repository import ProductsRepository
from services.products_service import ProductService
from tests.auth_test_helpers import mock_active_user_access


class ProductCodeServiceTests(unittest.TestCase):
    def test_leading_zeros_and_existing_upper_bound_are_preserved(self):
        repository = Mock()
        service = ProductService(repository)
        for code in ("01", "00000000001", "2147483647", "0" * 5000 + "1"):
            with self.subTest(code=code[:20]):
                form = MultiDict({"product_code": code, "product_name": "Product"})
                self.assertIsNone(service.create_product(form))
                self.assertEqual(repository.create_product.call_args.args[0].product_code, code)

    def test_invalid_or_out_of_range_codes_are_rejected(self):
        repository = Mock()
        service = ProductService(repository)
        for code in ("", "1a", "-1", " 1", "１２", "2147483648", "9" * 5000):
            with self.subTest(code=code[:20]):
                form = MultiDict({"product_code": code, "product_name": "Product"})
                self.assertIsNotNone(service.create_product(form))
                repository.create_product.assert_not_called()


class ProductCodeRepositoryTests(unittest.TestCase):
    def test_product_codes_are_ordered_numerically_without_losing_zeros(self):
        connection = sqlite3.connect(":memory:")
        connection.row_factory = sqlite3.Row
        connection.execute(
            "CREATE TABLE products (product_id INTEGER, product_code TEXT, product_name TEXT)"
        )
        connection.executemany(
            "INSERT INTO products VALUES (?, ?, 'Product')",
            [
                (1, "10"), (2, "2"), (3, "01"), (4, "0" * 5000 + "1"),
                (5, "0"), (6, "-2"), (7, None)
            ]
        )
        with patch(
            "repositories.products_repository.get_connection", return_value=connection
        ), patch(
            "repositories.products_repository.get_dict_cursor",
            side_effect=lambda conn: conn.cursor()
        ):
            products = ProductsRepository().get_products()

        self.assertEqual([product["product_id"] for product in products], [6, 5, 3, 4, 2, 1, 7])
        self.assertEqual(products[2]["product_code"], "01")


class ProductCodeRouteTests(unittest.TestCase):
    def test_creation_saves_the_entered_code_and_redirects(self):
        import app as app_module

        repository = Mock()
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch("routes.products.service.repository", repository):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/products",
                data={"product_code": "01", "product_name": "New product"}
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(repository.create_product.call_args.args[0].product_code, "01")

    def test_invalid_code_shows_error_without_losing_other_fields(self):
        import app as app_module

        repository = Mock()
        repository.get_products.return_value = [{"product_code": "01", "product_name": "Existing"}]
        repository.get_test_types.return_value = [{"test_type_id": 1, "test_name": "Rheology"}]
        with mock_active_user_access(), patch(
            "helper.permissions_service.get_permissions_for_role",
            return_value=PERMISSION_KEYS
        ), patch("routes.products.service.repository", repository):
            client = app_module.app.test_client()
            with client.session_transaction() as session:
                session["user_id"] = 17
                session["role"] = "admin"

            response = client.post(
                "/products",
                data={
                    "product_code": "2147483648",
                    "product_name": "New product",
                    "required_tests": "1",
                    "frequency_1": "7"
                }
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Product Code mag niet groter zijn dan 2147483647.", response.data)
        self.assertIn(b'value="2147483648"', response.data)
        self.assertIn(b'value="New product"', response.data)
        self.assertIn(b'value="7"', response.data)
        self.assertIn(b'id="test_1"\n                    checked', response.data)
        self.assertIn(b"<td>01</td>", b"".join(response.data.split()))
        repository.create_product.assert_not_called()


if __name__ == "__main__":
    unittest.main()
