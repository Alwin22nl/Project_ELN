from flask import(
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    abort,
    session
)

from helper import login_required, admin_required, permission_required
from config.permissions import ADMIN_ROLE, PERMISSION_GROUPS

from repositories.admin_repository import AdminRepository
from repositories.permissions_repository import PermissionsRepository
from services.admin_service import AdminService
from services.permissions_service import PermissionsService

admin_bp = Blueprint(
    "admin",
    __name__,
    url_prefix="/admin"
)

repository = AdminRepository()
service = AdminService(repository)
permissions_service = PermissionsService(PermissionsRepository())

@admin_bp.route("/")
@login_required
@admin_required
def admin_page():

    users = service.get_admin_overview()

    return render_template(
        "admin/admin.html",
        users=users,
        roles=permissions_service.get_roles(),
        current_user_id=session["user_id"]
    )

@admin_bp.route("/audit_logs")
@permission_required("audit_logs.view")
def audit_logs_admin():

    logs = service.get_audit_logs()

    return render_template(
        "admin/audit_logs.html",
        logs=logs
    )

@admin_bp.route("/permissions", methods=["GET", "POST"])
@login_required
@admin_required
def manage_permissions():
    roles = permissions_service.get_roles()
    if not roles:
        abort(500)
    default_role = (
        "QC"
        if "QC" in roles
        else next(
            (role for role in roles if role != ADMIN_ROLE),
            roles[0]
        )
    )
    role_name = request.values.get("role") or default_role
    if role_name not in roles:
        abort(404)

    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "create_role":
                role_name = permissions_service.create_role(
                    request.form.get("new_role_name")
                )
                flash("Rol aangemaakt. Wijs de gewenste rechten toe.", "success")
            elif action == "rename_role":
                role_name = permissions_service.rename_role(
                    role_name,
                    request.form.get("new_role_name")
                )
                flash(
                    "Rol hernoemd. Betrokken gebruikers moeten opnieuw inloggen.",
                    "success"
                )
            elif action == "delete_role":
                replacement_role = request.form.get("replacement_role")
                role_name = permissions_service.delete_role(
                    role_name,
                    replacement_role
                )
                flash(
                    "Rol verwijderd en gebruikers overgezet. "
                    "Betrokken gebruikers moeten opnieuw inloggen.",
                    "success"
                )
            elif action == "save_permissions":
                permissions_service.replace_role_permissions(
                    role_name,
                    request.form.getlist("permissions")
                )
                flash("Rechten voor de rol opgeslagen.", "success")
            else:
                abort(400)
        except ValueError as error:
            flash(str(error), "error")

        return redirect(url_for(".manage_permissions", role=role_name))

    return render_template(
        "admin/permissions.html",
        roles=roles,
        admin_role=ADMIN_ROLE,
        selected_role=role_name,
        permission_groups=PERMISSION_GROUPS,
        selected_permissions=permissions_service.get_permissions_for_role(
            role_name
        )
    )

@admin_bp.route("/reset_password/<int:user_id>", methods=["POST"])
@login_required
@admin_required
def reset_password(user_id):
    temp_password = service.reset_password(user_id)

    return render_template(
        "admin/password_reset.html",
        password=temp_password
    )

@admin_bp.route("/users/<int:user_id>/role", methods=["POST"])
@login_required
@admin_required
def update_user_role(user_id):
    role = request.form.get("user_role")
    if role not in permissions_service.get_roles():
        flash("Selecteer een bestaande rol.", "error")
        return redirect(url_for(".admin_page"))

    try:
        service.update_user_role(
            user_id,
            role,
            session["user_id"]
        )
    except ValueError as error:
        flash(str(error), "error")
    else:
        flash("Gebruikersrol bijgewerkt.", "success")

    return redirect(url_for(".admin_page"))

@admin_bp.route("/users/<int:user_id>/status", methods=["POST"])
@login_required
@admin_required
def update_user_status(user_id):
    action = request.form.get("action")
    if action not in {"activate", "deactivate"}:
        abort(400)

    try:
        changed = service.set_user_active(
            user_id,
            active=(action == "activate"),
            actor_id=session["user_id"]
        )
    except ValueError as error:
        flash(str(error), "error")
    else:
        if changed:
            flash(
                "Accountstatus bijgewerkt. De wijziging is direct actief.",
                "success"
            )
        else:
            flash("De accountstatus was al bijgewerkt.", "success")

    return redirect(url_for(".admin_page"))

@admin_bp.route("/create_user", methods=["GET", "POST"])
@login_required
@admin_required
def create_user():
    roles = permissions_service.get_roles()
    if request.method == "POST":
        username = request.form["username"]
        name = request.form["name"]
        role = request.form["user_role"]

        if role not in roles:
            flash("Selecteer een bestaande rol.", "error")
            return render_template("admin/create_user.html", roles=roles)

        temp_password = service.create_user(
            username=username,
            name=name,
            role=role
        )

        return render_template(
            "admin/user_created.html",
            username=username,
            password=temp_password
        )
    return render_template("admin/create_user.html", roles=roles)