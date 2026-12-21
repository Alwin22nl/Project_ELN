from flask import (
    Blueprint,
    request,
    session,
    redirect,
    render_template,
    url_for,
    flash
)

from helper import has_permission, permission_required

from repositories.dashboard_repository import DashboardRepository
from repositories.skinformation_repository import SkinformationRepository
from services.dashboard_service import DashboardService

dashboard_bp = Blueprint(
    "dashboard",
    __name__
)

repository = DashboardRepository()
service = DashboardService(repository)
skinformation_repository = SkinformationRepository()

@dashboard_bp.route("/")
@permission_required("dashboard.view")
def dashboard():
    context = service.get_dashboard_context()
    context["skinformation_draft_exists"] = (
        skinformation_repository.has_active_draft(session["user_id"])
        if has_permission("test.skinformation")
        else False
    )

    return render_template(
        "home.html",
        **context
    )

@dashboard_bp.route("/afterstorage/place", methods=["POST"])
@permission_required("test_catalog.view")
def place_afterstorage():
    try:
        batch_count = service.place_afterstorage(
            sample_ids=request.form.getlist("sample_id[]"),
            oven_location=request.form.get("oven_location"),
            remark=request.form.get("remark", "")
        )
        flash(
            "{} batches met succes in de oven gezet!".format(batch_count),
            "success"
        )

    except ValueError as e:
        flash(str(e), "error")

    return redirect(
        url_for("tests.afterstorage")
    )

@dashboard_bp.route("/afterstorage/remove", methods=["POST"])
@permission_required("test_catalog.view")
def remove_afterstorage():
    try:
        batch_count = service.remove_afterstorage(
            afterstorage_ids=request.form.getlist("afterstorage_id[]"),
            remark=request.form.get("remark", "")
        )
        flash(
            "{} batches met succes uit de oven gehaald!".format(batch_count),
            "success"
        )

    except ValueError as e:
        flash(str(e), "error")
        
    return redirect(
        url_for("tests.afterstorage")
    )