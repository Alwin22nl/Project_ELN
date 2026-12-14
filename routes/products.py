from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    request,
    abort
)

from helper import has_permission, permission_required_any

from repositories.products_repository import ProductsRepository
from services.products_service import ProductService

product_bp = Blueprint(
    "product",
    __name__
)

repository = ProductsRepository()
service = ProductService(repository)

@product_bp.route("/products", methods=["GET", "POST"])
@permission_required_any("products.view", "products.manage")
def products():
    error = None
    form_data = None
    if request.method == "POST":
        if not has_permission("products.manage"):
            abort(403)

        form_data = request.form
        error = service.create_product(form_data)

        if not error:
            return redirect(
                url_for(".products")
            )

    products, tests = service.get_products_overview()

    return render_template(
        "products.html",
        products=products,
        tests=tests,
        error=error,
        form_data=form_data
    )