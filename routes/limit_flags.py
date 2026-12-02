from flask import Blueprint, render_template

from helper import login_required

from config.limit_result_config import LIMIT_RESULT_CONFIG

from repositories.limits_repository import LimitsRepository
from repositories.Limit_flag_repository import LimitFlagRepository
from repositories.notifications_repository import NotificationsRepository

from services.limit_flags_service import LimitFlagService
from services.notifications_service import NotificationsService

limit_flags_bp = Blueprint(
    "limit_flags",
    __name__  
)

flag_repository = LimitFlagRepository()
notification_repository = NotificationsRepository()

limits_repository = LimitsRepository()

notification_service = NotificationsService(NotificationsRepository())
flag_service = LimitFlagService(flag_repository, notification_service)

@limit_flags_bp.route("/limits/exceedances")
@login_required
def exceedances():
    rows = flag_service.get_open_flags()
    products = limits_repository.get_products_for_limits()

    product_names = {
        product["product_id"]: product["display_name"]
        for product in products
    }

    flags = []

    for row in rows:
        test_key = row["test_key"]
        field_name = row["field_name"]

        config = LIMIT_RESULT_CONFIG.get(test_key, {})

        test_label = config.get("label", test_key)
        field_label = config.get("fields", {}).get(field_name, field_name)

        measured = row["measured_value"]
        minimum = row["min_value"]
        maximum = row["max_value"]

        if minimum is not None and measured < minimum:
            deviation = "Onder minimum."

        elif maximum is not None and measured > maximum:
            deviation = "Boven maximum"

        else:
            deviation = "Controleren"

        flags.append({
            **dict(row),

            "product_name": product_names.get(
                row["product_id"],
                "Product {}".format(row["product_id"])
            ),

            "test_label": test_label,
            "field_label": field_label,

            "stage_label": (
                "After Storage"
                if row["test_stage"] == "after_storage"
                else "Normaal"
            ),

            "deviation": deviation
        })

    return render_template(
        "limit_exceedances.html",
        flags=flags
    )