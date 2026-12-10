from flask import (
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)
from helper import permission_required

from repositories.rheology_repository import RheologyRepository
from services.rheology_service import RheologyService

rheology_bp = Blueprint(
    "rheology",
    __name__,
    url_prefix="/test"
)

repository = RheologyRepository()
service = RheologyService(repository)

@rheology_bp.route("/rheology", methods=["GET", "POST"])
@permission_required("test.rheology")
def rheology():

    if request.method == "POST":
        try:
            service.submit_result(
                request.form,
                operator_id=session["user_id"]
            )

            flash("Resultaat met succes opgeslagen!", "success")

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("rheology.rheology")
        )
    samples, results = service.get_overview()

    return render_template(
        "tests/rheology.html",
        samples=samples,
        results=results
    )