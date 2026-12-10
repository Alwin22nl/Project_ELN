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

from repositories.epdm_adhesion_repository import EpdmAdhesionRepository
from services.epdm_adhesion_service import EpdmService

epdm_adhesion_bp = Blueprint(
    "epdm_adhesion",
    __name__,
    url_prefix="/test"
)

repository = EpdmAdhesionRepository()
service = EpdmService(repository)

@epdm_adhesion_bp.route("/epdm_adhesion")
@permission_required("test.epdm_adhesion")
def epdm_adhesion():

    return render_template("tests/epdm_adhesion/epdm_adhesion.html")

@epdm_adhesion_bp.route("/epdm_adhesion/epdm_andhesion_prep", methods=["GET", "POST"])
@permission_required("test.epdm_adhesion")
def epdm_adhesion_prep():
    if request.method == "POST":
        try:
            service.submit_prep_result(
                request.form,
                operator_id=session["user_id"]
            )
            flash("Batch met succes geregistreerd!", "success") 

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("epdm_adhesion.epdm_adhesion_prep")
        )
    samples, results = service.get_prep_overview()

    return render_template(
        "tests/epdm_adhesion/epdm_adhesion_prep.html",
        samples=samples,
        results=results,
        today=date.today()
    )

@epdm_adhesion_bp.route("/epdm_adhesion/epdm_adhesion_test", methods=["GET", "POST"])
@permission_required("test.epdm_adhesion")
def epdm_adhesion_test():
    if request.method == "POST":
        try:
            service.submit_test_result(
                request.form,
                operator_id=session["user_id"]
            )
            flash("Resultaat met succes geregistreerd!", "success")

        except ValueError as e:
            flash(str(e), "error")
        
        return redirect(
            url_for("epdm_adhesion.epdm_adhesion_test")
        )
    
    samples, results = service.get_test_overview()

    return render_template(
        "tests/epdm_adhesion/epdm_adhesion_test.html",
        samples=samples,
        results=results
    )