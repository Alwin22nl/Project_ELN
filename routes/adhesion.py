from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)

from datetime import date
from helper import permission_required

from repositories.adhesion_repository import AdhesionRepository
from services.adhesion_service import AdhesionService

adhesion_bp = Blueprint(
    "adhesion",
    __name__,
    url_prefix="/test"
)

repository = AdhesionRepository()
service = AdhesionService(repository)

@adhesion_bp.route("/adhesion")
@permission_required("test.adhesion")
def adhesion():

    return render_template("tests/adhesion/adhesion.html")

@adhesion_bp.route("/adhesion/adhesion_prep", methods=["GET", "POST"])
@permission_required("test.adhesion")
def adhesion_prep():
    if request.method == "POST":
        try:
            service.submit_prep_result(
                request.form,
                operator_id=session["user_id"]
            )

            flash("Batch met succes geregistreed!", "success")

        except ValueError as e:
            flash(str(e), "error")
              
        return redirect(
            url_for("adhesion.adhesion_prep")
        )
    samples, results = service.get_prep_overview()

    return render_template(
        "tests/adhesion/adhesion_prep.html",
        samples=samples,
        results=results,
        today=date.today()
    )

@adhesion_bp.route("/adhesion/adhesion_test", methods=["GET", "POST"])
@permission_required("test.adhesion")
def adhesion_test():
    if request.method == "POST":
        try:
            service.submit_test_result(
                request.form,
                operator_id=session["user_id"]
            )
            flash("Resultaat met succes opgeslagen!")

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("adhesion.adhesion_test")
        )

    samples, results = service.get_test_overview()

    return render_template(
        "tests/adhesion/adhesion_test.html",
        samples=samples,
        results=results
    )