import re
import secrets
from datetime import datetime

import psycopg2
from flask import Blueprint, abort, current_app, jsonify, render_template, request, session

from helper import has_permission, permission_required
from repositories import ambient_import_requests, ambient_logbook_repository
from services.ambient_logbook_import import start_manual_import


graphs_bp = Blueprint("graphs", __name__, url_prefix="/graphs")


@graphs_bp.route("")
@permission_required("graphs.view")
def index():
    return render_template("graphs/index.html")


@graphs_bp.route("/ambient")
@permission_required("graphs.view")
def ambient():
    raw_year = request.args.get("year", str(datetime.now().year))
    if not re.fullmatch(r"[0-9]{1,4}", raw_year) or not 1 <= int(raw_year) <= 9999:
        abort(400, description="Selecteer een geldig jaar.")
    year = int(raw_year)
    years, rows = ambient_logbook_repository.get_graph_data(year)
    years = sorted(set(years) | {datetime.now().year, year}, reverse=True)
    readings = [
        {
            "recorded_at": row["recorded_at"].isoformat(),
            "recorded_at_display": row["recorded_at"].strftime(
                "%d-%m-%Y %H:%M:%S.%f"
            ).rstrip("0").rstrip("."),
            "temperature": str(row["temperature_c"]),
            "humidity": str(row["humidity_percent"]),
        }
        for row in rows
    ]
    if has_permission("graphs.import") and "ambient_import_csrf" not in session:
        session["ambient_import_csrf"] = secrets.token_urlsafe(32)
    return render_template(
        "graphs/ambient.html", year=year, years=years, readings=readings
    )


@graphs_bp.route("/ambient/import/status")
@permission_required("graphs.view")
def import_status():
    return jsonify(ambient_import_requests.get_status())


@graphs_bp.route("/ambient/import", methods=["POST"])
@permission_required("graphs.view")
def import_logbook():
    if not has_permission("graphs.import"):
        abort(403)
    expected = session.get("ambient_import_csrf", "")
    supplied = request.headers.get("X-CSRF-Token", "")
    if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
        abort(403)
    try:
        request_id = start_manual_import(session["user_id"])
    except ambient_import_requests.ImportAlreadyRunning:
        return jsonify({"error": "Er is al een logboekimport actief."}), 409
    except (OSError, psycopg2.Error, RuntimeError):
        current_app.logger.exception("Manual logbook import could not start")
        return jsonify({"error": "De logboekimport kon niet worden gestart."}), 503
    return jsonify({"message": "Import gestart.", "request_id": request_id}), 202
