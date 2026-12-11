from flask import(
    Blueprint,
    render_template,
    redirect,
    request,
    url_for,
    session,
    jsonify,
    flash
)

from helper import permission_required

from repositories.samples_repository import SampleRepository
from services.samples_service import SamplesService

sample_bp = Blueprint(
    "sample",
    __name__
)

repository = SampleRepository()
service = SamplesService(repository)

@sample_bp.route("/sample", methods=["GET", "POST"])
@permission_required("batches.manage")
def sample():
    form_data = {}
    active_tab = request.args.get("tab", "create")

    if request.method == "POST":
        active_tab = "create"
        error = service.register_sample(request.form)
        if error:
            flash(error, "error")
            form_data = request.form
        else:
            flash("Batch met succes aangemaakt!", "success")
            return redirect(url_for(".sample"))

    if active_tab == "karl-fischer":
        return redirect(url_for(".mix_batches"))

    if active_tab not in {"create", "append"}:
        active_tab = "create"

    products, samples = service.get_overview()

    return render_template(
        "sample.html",
        products=products,
        samples=samples,
        form_data=form_data,
        active_tab=active_tab
    )

@sample_bp.route("/mix_batches", methods=["GET", "POST"])
@permission_required("karl_fischer.manage")
def mix_batches():
    mix_form_data = {}
    products = service.get_products()
    raw_product_id = request.args.get("product_id", "").strip()
    selected_product_id = None

    if raw_product_id:
        try:
            selected_product_id = int(raw_product_id)
        except ValueError:
            selected_product_id = None

        if (
            selected_product_id is None
            or selected_product_id <= 0
            or not any(
                int(product["product_id"]) == selected_product_id
                for product in products
            )
        ):
            flash("Selecteer een geldig product.", "error")
            return redirect(url_for(".mix_batches"))

    if request.method == "POST":
        error = service.register_mix_batch(request.form)
        if error:
            flash(error, "error")
            mix_form_data = request.form
        else:
            flash("Masterbatch met succes aangemaakt.", "success")
            return redirect(
                url_for(
                    ".mix_batches",
                    product_id=selected_product_id
                )
            )

    return render_template(
        "mix_batches.html",
        products=products,
        mix_batches=service.get_recent_mix_batches(selected_product_id),
        selected_product_id=selected_product_id,
        mix_form_data=mix_form_data,
    )

@sample_bp.route("/sample/append_remark", methods=["POST"])
@permission_required("batches.manage")
def sample_append_remark():
    sample_id = request.form.get("sample_id")
    remark = request.form.get("remark")

    user = (
        session.get("name")
        or session.get("username")
        or "unknown"
    )

    service.append_remark(
        sample_id=sample_id,
        remark=remark,
        user=user
    )

    return redirect(
        url_for(".sample", tab="append")
    )

@sample_bp.route("/get_samples/<int:product_id>")
@permission_required("batches.manage")
def get_samples(product_id):
    samples = service.get_samples_by_product(product_id)

    return jsonify(samples)

@sample_bp.route("/get_mix_batches")
@permission_required("batches.manage")
def get_mix_batches():
    product_id = request.args.get("product_id", type=int)
    if not product_id or product_id <= 0:
        return jsonify({"error": "Selecteer een geldig product."}), 400

    return jsonify(service.get_mix_batches_by_product(product_id))