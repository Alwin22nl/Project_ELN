from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)

from datetime import date, datetime
from helper import login_required

from repositories.shore_a_repository import ShoreARepository
from services.shore_a_service import ShoreAService

shore_a_bp = Blueprint(
    "shore_a",
    __name__,
    url_prefix="/test" 
)

repository = ShoreARepository()
service = ShoreAService(repository)

@shore_a_bp.route("/shore_a")
@login_required
def shore_a():

    return render_template("tests/shore_a/shore_a.html")

@shore_a_bp.route("/shore_a/shore_a_prep", methods=["GET", "POST"])
@login_required
def shore_a_prep():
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
            url_for("shore_a.shore_a_prep")
        )
    
    samples, results = service.get_prep_overview()

    return render_template(
        "tests/shore_a/shore_a_prep.html",
        samples=samples,
        results=results,
        today=date.today(),
        now=datetime.now()
    )

@shore_a_bp.route("/shore_a/shore_a_test", methods=["GET", "POST"])
@login_required
def shore_a_test():
    if request.method == "POST":
        try:
            service.submit_test_result(
                request.form,
                operator_id=session["user_id"]
            )
            flash("Resultaat met succes opgeslagen!", "success")

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("shore_a.shore_a_test")
        )
    
    products, results = service.get_test_overview()

    return render_template(
        "tests/shore_a/shore_a_test.html",
        products=products,
        results = results
    )

  
@shore_a_bp.route("/get_shore_a_prep_samples")
@login_required
def get_shore_a_prep_samples():
    samples = service.get_samples_for_prep()

    return {
        "samples": samples
    }

@shore_a_bp.route("/get_shore_a_test_samples/<int:product_id>")
@login_required
def get_shore_a_test_samples(product_id):

    samples = service.get_samples_for_test(product_id)

    return {
        "samples": samples
    }
