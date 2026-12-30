from functools import wraps
import json
import string
import secrets
from flask import abort, g, session, redirect, url_for, request, jsonify
from decimal import Decimal
from repositories.authentication_repository import AuthenticationRepository
from repositories.permissions_repository import PermissionsRepository
from services.permissions_service import PermissionsService
from config.permissions import ADMIN_ROLE, POST_LOGIN_DESTINATIONS

authentication_repository = AuthenticationRepository()
permissions_service = PermissionsService(PermissionsRepository())

def convert_decimal(obj):
    if isinstance(obj, Decimal):
        return float(obj)
    raise TypeError

def login_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if "user_id" not in session:
            return redirect(
                url_for("authentication.login")
            )

        user_access = authentication_repository.get_user_access(
            session["user_id"]
        )
        if not user_access or not user_access["active"]:
            session.clear()
            if request.endpoint == "notifications.get_notifications":
                return jsonify({"session_expired": True}), 401
            return redirect(url_for("authentication.login"))

        session["role"] = user_access["user_role"]
        return function(*args, **kwargs)

    return wrapper

def admin_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if session.get("role") != "admin":
            abort(403)

        return function(*args, **kwargs)

    return wrapper

def has_permission(permission_key):
    if not hasattr(g, "role_permissions"):
        role_name = session.get("role")
        g.role_permissions = (
            permissions_service.get_permissions_for_role(role_name)
            if role_name
            else set()
        )

    return permission_key in g.role_permissions

def get_post_login_endpoint(role_name):
    if not role_name:
        return "authentication.login"

    role_permissions = permissions_service.get_permissions_for_role(role_name)
    for permission_key, endpoint in POST_LOGIN_DESTINATIONS:
        if permission_key == "graphs.import" and "graphs.view" not in role_permissions:
            continue
        if permission_key in role_permissions:
            return endpoint

    if role_name == ADMIN_ROLE:
        return "admin.admin_page"

    return "authentication.no_permissions"

def permission_required(permission_key):
    return permission_required_any(permission_key)

def permission_required_any(*permission_keys):
    def decorator(function):
        @wraps(function)
        @login_required
        def wrapper(*args, **kwargs):
            if not any(has_permission(key) for key in permission_keys):
                abort(403)

            return function(*args, **kwargs)

        return wrapper

    return decorator

def generate_temp_password(length=10):

    characters = (
        string.ascii_letters +
        string.digits +
        "!@#$%"
    )

    password = "".join(
        secrets.choice(characters)
        for _ in range(length)
    )

    return password

def format_datetime(value):
    if value:
        return value.strftime("%d-%m-%Y %H:%M")
    return ""

def log_change(
        cursor,
        table_name,
        record_id,
        old_values,
        new_values,
        reason
    ):

    cursor.execute("""
        INSERT INTO audit_log (
            table_name,
            record_id,
            changed_by,
            old_values,
            new_values,
            reason
        )
        VALUES (%s,%s,%s,%s,%s,%s)
    """,
    (
        table_name,
        record_id,
        session["user_id"],
        json.dumps(old_values, default=convert_decimal),
        json.dumps(new_values, default=convert_decimal),
        reason
    ))