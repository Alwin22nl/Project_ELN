from models.products import Product

class ProductService:
    def __init__(self, repository):
        self.repository = repository

    def create_product(self, form):
        product_code = form.get("product_code", "")
        if not product_code or any(char not in "0123456789" for char in product_code):
            return "Product Code mag alleen cijfers bevatten."

        numeric_code = product_code.lstrip("0") or "0"
        if len(numeric_code) > 10 or (
            len(numeric_code) == 10 and numeric_code > "2147483647"
        ):
            return "Product Code mag niet groter zijn dan 2147483647."

        product = Product(
            product_code=product_code,
            product_name=form["product_name"]
        )

        selected_tests = form.getlist("required_tests")

        requirements = []

        for test_id in selected_tests:
            frequency = form.get(f"frequency_{test_id}", 1)
            requirements.append({
                "test_type_id": int(test_id),
                "frequency": int(frequency)
            })

        self.repository.create_product(product, requirements)
        return None

    def get_products_overview(self):
        products = self.repository.get_products()
        tests = self.repository.get_test_types()

        return products, tests

    