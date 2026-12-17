from flask import Blueprint, render_template

from helper import permission_required
from config.test import TEST_PAGES
from routes.dashboard import service as dashboard_service

test_bp = Blueprint(
    "tests",
    __name__
)

@test_bp.route("/tests")
@permission_required("test_catalog.view")
def tests():
    return render_template(
        "tests.html",
        tests=TEST_PAGES
    )


@test_bp.route("/tests/afterstorage")
@permission_required("test_catalog.view")
def afterstorage():
    return render_template(
        "tests/afterstorage.html",
        after_storage_schedule=dashboard_service.get_after_storage_schedule()
    )