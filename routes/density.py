from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)

from helper import permission_required

from repositories.density_repository import DensityRepository
from services.density_service import DensityService

density_bp = Blueprint(
    "density",
    __name__,
    url_prefix="/test"
)

repository = DensityRepository()
service = DensityService(repository)

@density_bp.route("/density", methods=["GET", "POST"])
@permission_required("test.density")
def density():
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
            url_for("density.density")
        )
    
    samples, results = service.get_overview()

    return render_template(
        "tests/density.html",
        samples=samples,
        results=results
    )

