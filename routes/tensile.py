from flask import(
    Blueprint,
    redirect,
    render_template,
    url_for,
    request,
    session,
    flash
)

from datetime import date, datetime
from helper import permission_required

from repositories.tensile_repository import TensileRepository
from services.tensile_service import TensileService

tensile_bp = Blueprint(
    "tensile",
    __name__,
    url_prefix="/test"
)

repository = TensileRepository()
service = TensileService(repository)

@tensile_bp.route("/tensile")
@permission_required("test.tensile")
def tensile():

    return render_template("tests/tensile/tensile.html")

@tensile_bp.route("/tensile/tensile_prep", methods=["GET", "POST"])
@permission_required("test.tensile")
def tensile_prep():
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
            url_for("tensile.tensile_prep")
        )
    samples, prepared = service.get_prep_overview()

    return render_template(
        "tests/tensile/tensile_prep.html",
        samples=samples,
        prepared=prepared,
        today=date.today(),
        now=datetime.now()
    )

@tensile_bp.route("/tensile/tensile_measure", methods=["GET", "POST"])
@permission_required("test.tensile")
def tensile_measure():
    if request.method == "POST":
        try:
            service.submit_measurements(
                request.form
            )
            flash("Metingen met succes opgeslagen!", "success")

        except ValueError as e:
            flash(str(e), "error")

        return redirect (
            url_for("tensile.tensile_measure")
        )
    samples = service.get_samples_for_measurement()
    return render_template(
        "tests/tensile/tensile_measure.html",
        samples=samples
    )

@tensile_bp.route("/tensile/tensile_test", methods=["GET", "POST"])
@permission_required("test.tensile")
def tensile_test():
    if request.method == "POST":
        try:
            service.submit_test_result(
                request.form,
                operator_id=session["user_id"]
            )
            flash("Resultaat met succes opgeslagen", "success")

        except ValueError as e:
            flash(str(e), "error")
            
        return redirect(
            url_for("tensile.tensile_test")
        )
    batches, results = service.get_test_overview()

    return render_template(
        "tests/tensile/tensile_test.html",
        batches=batches,
        results=results
    )

@tensile_bp.route("/get_tensile_prep_samples")
@permission_required("test.tensile")
def get_tensile_prep_sample():
    samples = service.get_samples_for_prep()

    return {
        "samples": samples
    }

@tensile_bp.route("/get_tensile_measure_samples")
@permission_required("test.tensile")
def get_tensile_measure_sample():
    samples = service.get_samples_for_measurement()

    return {
        "samples": samples
    }

@tensile_bp.route("/get_tensile_test_samples")
@permission_required("test.tensile")
def get_tensile_test_sample():
    samples = service.get_samples_for_test()

    return {
        "samples": samples
    }
@tensile_bp.route("/get_tensile_specimens/<int:sample_id>")
@permission_required("test.tensile")
def get_tensile_specimens(sample_id):
    specimens = service.get_tensile_specimens(sample_id)

    return {
        "specimens": specimens
    }