from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)

from datetime import datetime
from helper import permission_required

from repositories.curability_repository import CurabilityRepository
from services.curability_service import CurabilityService

curability_bp = Blueprint(
    "curability",
    __name__,
    url_prefix="/test"
)

repository = CurabilityRepository()
service = CurabilityService(repository)

@curability_bp.route("/curability")
@permission_required("test.curability")
def curability():

    return render_template("tests/curability/curability.html")

@curability_bp.route("/curability/curability_prep", methods=["GET", "POST"])
@permission_required("test.curability")
def curability_prep():
    if request.method == "POST":
        try:
            batch_count = service.submit_prep_results(
                request.form,
                operator_id=session["user_id"]
            )

            flash(
                "{} batches met succes geregistreerd!".format(batch_count),
                "success"
            )

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("curability.curability_prep")
        )

    samples, results = service.get_prep_overview()

    return render_template(
        "tests/curability/curability_prep.html",
        samples=samples,
        results=results,
        now=datetime.now()
    )

@curability_bp.route("/curability/remove_24h/<int:curability_preparation_id>", methods=["POST"])
@permission_required("test.curability")
def curability_remove_24h(curability_preparation_id):
    service.curability_remove_24h(
        curability_preparation_id
    )
    return redirect(
        url_for("curability.curability_prep")
    )


@curability_bp.route("/curability/remove_7d/<int:curability_preparation_id>", methods=["POST"])
@permission_required("test.curability")
def curability_remove_7d(curability_preparation_id):
    service.curability_remove_7d(curability_preparation_id)
    return redirect(
        url_for("curability.curability_prep")
    )


@curability_bp.route("/curability/curability_test", methods=["GET", "POST"])
@permission_required("test.curability")
def curability_test():
    if request.method == "POST":
        try:
            service.submit_test_result(
                request.form,
                operator_id=session["user_id"]
            )

            flash("Resultaten met succes opgeslagen!", "success")

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("curability.curability_test")
        )

    samples, results = service.get_test_overview()

    return render_template(
        "tests/curability/curability_test.html",
        samples=samples,
        results=results
    )
