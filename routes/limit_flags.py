from flask import Blueprint, render_template

from helper import permission_required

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

limits_repository = LimitsRepository()

notification_service = NotificationsService(NotificationsRepository())
flag_service = LimitFlagService(flag_repository, notification_service)

@limit_flags_bp.route("/limits/exceedances")
@permission_required("limit_flags.view")
def exceedances():
    rows = flag_service.get_breaches()
    products = limits_repository.get_products_for_limits()

    product_names = {
        product["product_id"]: product["display_name"]
        for product in products
    }

    breaches_by_sample = {}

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

        sample_id = row["sample_id"]
        if sample_id not in breaches_by_sample:
            breaches_by_sample[sample_id] = {
                "sample_id": sample_id,
                "batch_nr": row["batch_nr"],
                "product_name": product_names.get(
                    row["product_id"],
                    "Product {}".format(row["product_id"])
                ),
                "breaches": []
            }

        breaches_by_sample[sample_id]["breaches"].append({
            "test_label": test_label,
            "field_label": field_label,
            "stage_label": (
                "After Storage"
                if row["test_stage"] == "after_storage"
                else "Normaal"
            ),
            "measured_value": row["measured_value"],
            "min_value": row["min_value"],
            "max_value": row["max_value"],
            "detected_at": row["detected_at"],
            "deviation": deviation
        })

    batch_breaches = list(breaches_by_sample.values())

    return render_template(
        "limit_exceedances.html",
        batch_breaches=batch_breaches
    )