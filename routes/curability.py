from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash
)
from flask import jsonify

from datetime import datetime
from itertools import zip_longest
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

@curability_bp.route("/curability/curability_repeat", methods=["GET"])
@permission_required("test.curability")
def curability_repeat_page():
    _, results = service.get_prep_overview()
    repeat_candidates = [
        sample for sample in results
        if sample["day1_prepared_at"] or sample["day7_prepared_at"]
    ]
    raw_preparation_id = request.args.get("preparation_id")
    selected_preparation_id = request.args.get("preparation_id", type=int)
    selected_sample = next(
        (
            sample for sample in repeat_candidates
            if sample["curability_preparation_id"] == selected_preparation_id
        ),
        None
    )

    if raw_preparation_id is not None and selected_preparation_id is None:
        flash("Selecteer een geldige batch.", "error")
    elif selected_preparation_id is not None and selected_sample is None:
        flash("Deze batch kan niet (meer) worden herhaald.", "error")

    return render_template(
        "tests/curability/curability_repeat.html",
        repeat_candidates=repeat_candidates,
        selected_sample=selected_sample,
        selected_preparation_id=selected_preparation_id
    )

def _curability_removal_redirect(return_to_dashboard):
    endpoint = (
        "dashboard.dashboard"
        if return_to_dashboard
        else "curability.curability_prep"
    )
    return redirect(url_for(endpoint))


@curability_bp.route("/curability/remove_24h/<int:curability_preparation_id>", methods=["POST"])
@permission_required("test.curability")
def curability_remove_24h(curability_preparation_id):
    return_to_dashboard = request.form.get("return_to") == "dashboard"
    try:
        service.curability_remove_stage(
            curability_preparation_id,
            "24h",
            session["user_id"]
        )
        if return_to_dashboard:
            flash("24-uurs stap als uitgehaald geregistreerd.", "success")
    except ValueError as e:
        flash(str(e), "error")

    return _curability_removal_redirect(return_to_dashboard)


@curability_bp.route("/curability/remove_7d/<int:curability_preparation_id>", methods=["POST"])
@permission_required("test.curability")
def curability_remove_7d(curability_preparation_id):
    return_to_dashboard = request.form.get("return_to") == "dashboard"
    try:
        service.curability_remove_stage(
            curability_preparation_id,
            "7d",
            session["user_id"]
        )
        if return_to_dashboard:
            flash("7-daagse stap als uitgehaald geregistreerd.", "success")
    except ValueError as e:
        flash(str(e), "error")

    return _curability_removal_redirect(return_to_dashboard)

@curability_bp.route(
    "/curability/repeat/<int:curability_preparation_id>",
    methods=["POST"]
)
@permission_required("test.curability")
def curability_repeat(curability_preparation_id):
    try:
        service.repeat_curability_stages(
            curability_preparation_id,
            request.form,
            session["user_id"]
        )
        flash("De geselecteerde stap(pen) zijn opnieuw ingepland.", "success")
    except ValueError as e:
        flash(str(e), "error")

    return redirect(
        url_for("curability.curability_repeat_page")
    )


@curability_bp.route(
    "/curability/discard-repeat/<int:curability_preparation_id>",
    methods=["POST"]
)
@permission_required("test.curability")
def curability_discard_repeat(curability_preparation_id):
    try:
        service.discard_and_repeat_curability_stages(
            curability_preparation_id,
            request.form,
            session["user_id"]
        )
        flash(
            "De geselecteerde stap(pen) zijn weggegooid en opnieuw ingepland.",
            "success"
        )
    except ValueError as e:
        flash(str(e), "error")
        return redirect(
            url_for("curability.curability_repeat_page")
        )

    return redirect(
        url_for(
            "curability.curability_repeat_page",
            preparation_id=curability_preparation_id
        )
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
            samples, results = service.get_test_overview()
            form_rows = [
                dict(zip(
                    ("sample_id", "afterstorage_id", "day_1", "day_7", "remark"),
                    values
                ))
                for values in zip_longest(
                    request.form.getlist("sample_id[]"),
                    request.form.getlist("afterstorage_id[]"),
                    request.form.getlist("day_1[]"),
                    request.form.getlist("day_7[]"),
                    request.form.getlist("remark[]"),
                    fillvalue=""
                )
            ]
            return render_template(
                "tests/curability/curability_test.html",
                samples=samples, results=results, form_rows=form_rows
            ), 400

        return redirect(url_for("curability.curability_test"))

    samples, results = service.get_test_overview()

    return render_template(
        "tests/curability/curability_test.html",
        samples=samples,
        results=results
    )


@curability_bp.route("/curability/conditions")
@permission_required("test.curability")
def curability_conditions():
    sample_id = request.args.get("sample_id", type=int)
    raw_afterstorage_id = request.args.get("afterstorage_id", "")
    afterstorage_id = request.args.get("afterstorage_id", type=int)
    if (
        sample_id is None or sample_id <= 0
        or (raw_afterstorage_id and (
            afterstorage_id is None or afterstorage_id <= 0
        ))
    ):
        return jsonify(error="Selecteer een geldige batch."), 400
    try:
        return jsonify(repository.get_conditions_preview(sample_id, afterstorage_id))
    except ValueError as error:
        return jsonify(error=str(error)), 400
