from flask import (
    Blueprint,
    redirect,
    render_template,
    request,
    url_for,
    session,
    flash,
    jsonify
)
from helper import permission_required

from repositories.skinformation_repository import SkinformationRepository
from services.skinformation_service import SkinformationService

skinformation_bp = Blueprint(
    "skinformation",
    __name__,
    url_prefix="/test"
)

repository = SkinformationRepository()
service = SkinformationService(repository)

@skinformation_bp.route("/skinformation", methods=["GET", "POST"])
@permission_required("test.skinformation")
def skinformation():
    

    if request.method == "POST":

        try: 
            service.submit_result(
                request.form,
                operator_id=session["user_id"],
                draft_id=request.form.get("draft_id")
            )

            flash("Resultaat met succes opgeslagen!", "success")

        except ValueError as e:
            flash(str(e), "error")

        return redirect(
            url_for("skinformation.skinformation")
        )
        
    samples = service.get_available_samples()
    draft = service.get_or_create_draft(session["user_id"])

    return render_template(
        "tests/skinformation.html",
        samples=samples,
        draft=draft
    )


@skinformation_bp.route("/skinformation/draft", methods=["POST"])
@permission_required("test.skinformation")
def save_skinformation_draft():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Conceptgegevens ontbreken of zijn ongeldig."), 400

    try:
        draft_id = service.save_draft(
            payload.get("draft_id"),
            payload.get("rows"),
            session["user_id"]
        )
    except ValueError as e:
        return jsonify(error=str(e)), 400

    return jsonify(status="saved", draft_id=draft_id)


@skinformation_bp.route("/skinformation/draft/timer", methods=["POST"])
@permission_required("test.skinformation")
def update_skinformation_draft_timer():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Timeractie ontbreekt of is ongeldig."), 400

    try:
        timer_state = service.update_draft_timer(
            payload.get("draft_id"),
            payload.get("action"),
            session["user_id"]
        )
    except ValueError as e:
        return jsonify(error=str(e)), 400

    started_at = timer_state["timer_started_at"]
    server_now = timer_state["server_now"]
    return jsonify(
        timer_elapsed_seconds=timer_state["timer_elapsed_seconds"],
        timer_started_at=started_at.isoformat() if started_at else None,
        server_now=server_now.isoformat()
    )
