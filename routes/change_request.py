from flask import(
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash,
    jsonify
)

from datetime import date
from helper import permission_required

from repositories.change_request_repository import ChangeRequestRepository
from services.change_request_service import ChangeRequestService

from repositories.notifications_repository import NotificationsRepository
from services.notifications_service import NotificationsService

change_request_bp = Blueprint(
    "change_request",
    __name__
)

change_request_repository = ChangeRequestRepository()

notifications_repository = NotificationsRepository()
notifications_service = NotificationsService(notifications_repository)

service = ChangeRequestService(change_request_repository, notifications_service)

@change_request_bp.route("/change_request/create", methods=["GET", "POST"])
@permission_required("change_requests.create")
def create_request():

    form_data = {}
    if request.method == "POST":
        form_data = request.form.to_dict()
        try:
            service.create_request(
                request.form,
                requested_by=session["user_id"]
            )

            flash(
                "Wijzigingsaanvraag is ingediend!",
                "success"
            )

            return redirect(
                url_for(".create_request")
            )

        except ValueError as e:
            flash(str(e), "error")

    products = service.get_products()

    return render_template(
        "change_request/create.html",
        products=products,
        form_data=form_data
    )

@change_request_bp.route("/change_request/batches")
@permission_required("change_requests.create")
def get_batches():
    product_id = request.args.get("product_id", type=int)
    batches = service.get_batches(product_id)

    return jsonify(batches)

@change_request_bp.route("/change_request/mix-batches")
@permission_required("change_requests.create")
def get_mix_batches():
    try:
        return jsonify(service.get_mix_batches(request.args.get("product_id", type=int)))
    except ValueError as error:
        return jsonify(error=str(error)), 400

@change_request_bp.route("/change_request/sample-product")
@permission_required("change_requests.create")
def get_sample_product():
    sample_id = request.args.get("sample_id", type=int)
    if not sample_id or sample_id <= 0:
        return jsonify(error="Selecteer een geldige batch."), 400
    sample = change_request_repository.get_sample_product(sample_id)
    if sample is None:
        return jsonify(error="De geselecteerde batch bestaat niet."), 404
    return jsonify(sample)

@change_request_bp.route("/change_request/mix-fields")
@permission_required("change_requests.create")
def get_mix_fields():
    try:
        return jsonify(service.get_mix_fields(request.args.get("mix_batch_id", type=int)))
    except ValueError as error:
        return jsonify(error=str(error)), 400

@change_request_bp.route("/change_request/tests")
@permission_required("change_requests.create")
def get_tests():
    sample_id = request.args.get("sample_id", type=int)
    tests = service.get_available_tests(sample_id)

    return jsonify(tests)

@change_request_bp.route("/change_request/fields")
@permission_required("change_requests.create")
def get_fields():
    test_key = request.args.get("test_key")
    record_id = request.args.get("record_id", type=int) 

    fields = service.get_changeable_fields(test_key, record_id)
    return jsonify(fields)

@change_request_bp.route("/change_request/my_requests")
@permission_required("change_requests.view_own")
def my_requests():

    change_requests = service.get_requests_by_user(
        session["user_id"]
    )

    return render_template(
        "change_request/my_requests.html",
        change_requests=change_requests
    )

@change_request_bp.route("/change_request/approvals")
@permission_required("change_requests.review")
def approvals():

    pending_requests = service.get_pending_requests(
        session["user_id"]
    )

    return render_template(
        "change_request/approvals.html",
        pending_requests=pending_requests
    )

@change_request_bp.route(
    "/change_request/<int:change_request_id>/approve",
    methods=["POST"]
)
@permission_required("change_requests.review")
def approve_request(change_request_id):

    try:
        service.approve_request(
            change_request_id=change_request_id,
            reviewer_id=session["user_id"],
            review_comment=request.form.get(
                "review_comment",
                ""
            )
        )

        flash(
            "Wijzigingsaanvraag is goedgekeurd en uitgevoerd!",
            "success"
        )

    except ValueError as e:
        flash(str(e), "error")

    return redirect(
        url_for(".approvals")
    )


@change_request_bp.route(
    "/change_request/<int:change_request_id>/reject",
    methods=["POST"]
)
@permission_required("change_requests.review")
def reject_request(change_request_id):

    try:
        service.reject_request(
            change_request_id=change_request_id,
            reviewer_id=session["user_id"],
            review_comment=request.form.get(
                "review_comment",
                ""
            )
        )

        flash(
            "Wijzigingsaanvraag is afgewezen.",
            "success"
        )

    except ValueError as e:
        flash(str(e), "error")

    return redirect(
        url_for(".approvals")
    )

@change_request_bp.route("/change_request/specimens")
@permission_required("change_requests.create")
def get_specimens():

    sample_id = request.args.get(
        "sample_id",
        type=int
    )

    specimens = service.get_tensile_specimens(
        sample_id
    )

    return jsonify(specimens)
