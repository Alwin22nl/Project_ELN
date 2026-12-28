from psycopg2 import sql
from config.limit_result_config import LIMIT_RESULT_CONFIG
from config.test import TEST_CONFIG
from services.limit_evaluation_service import LimitEvaluationService


class _CurrentLimits:
    def __init__(self, rows):
        self.rows = {
            (row["test_key"], row["field_name"], row["test_stage"]): row
            for row in rows
        }

    def get_active_limit(self, product_id, test_key, field_name, test_stage):
        return self.rows.get((test_key, field_name, test_stage))


def review_sample_limits(cursor, sample_id, product_id, batch_nr, request_id, event="productcorrectie"):
    cursor.execute(
        """SELECT limit_id, test_key, field_name, test_stage, min_value, max_value
           FROM limits WHERE product_id = %s AND is_active = TRUE""",
        (product_id,),
    )
    evaluator = LimitEvaluationService(_CurrentLimits(cursor.fetchall()))
    evaluations = {}
    for test_key, config in LIMIT_RESULT_CONFIG.items():
        fields = list(config["fields"])
        if test_key == "tensile":
            cursor.execute(
                """SELECT specimen_id, remark, t_50, t_100, t_max, e_max
                   FROM tensile_specimen WHERE sample_id = %s ORDER BY specimen_no, specimen_id""",
                (sample_id,),
            )
            specimens = cursor.fetchall()
            if not specimens:
                continue
            for field, evaluation in evaluator.evaluate_tensile(product_id, specimens).items():
                evaluations[(test_key, field, "initial")] = (evaluation, None)
            continue

        test = TEST_CONFIG[test_key]
        columns = [sql.Identifier(field) for field in fields]
        if test["has_afterstorage"]:
            columns.append(sql.Identifier("afterstorage_id"))
        query = sql.SQL("SELECT {id}, {fields} FROM {table} WHERE sample_id = %s ORDER BY {id}").format(
            id=sql.Identifier(test["id_column"]),
            fields=sql.SQL(", ").join(columns),
            table=sql.Identifier(test["table"]),
        )
        cursor.execute(query, (sample_id,))
        for row in cursor.fetchall():
            stage = "after_storage" if test["has_afterstorage"] and row["afterstorage_id"] is not None else "initial"
            for field, evaluation in evaluator.evaluate_test(product_id, test_key, row, stage).items():
                if evaluation["value"] is None:
                    continue
                key = (test_key, field, stage)
                previous = evaluations.get(key)
                if previous is None or (
                    evaluation["status"] == "outside" and previous[0]["status"] != "outside"
                ):
                    evaluations[key] = (evaluation, row[test["id_column"]])

    cursor.execute(
        """UPDATE limit_flags SET status = 'resolved', resolved_at = CURRENT_TIMESTAMP,
               resolution_reason = %s, last_evaluated_at = CURRENT_TIMESTAMP
           WHERE sample_id = %s AND status = 'open'""",
        (f"Vervangen na {event} #{request_id}", sample_id),
    )
    summary = []
    outside_count = 0
    for (test_key, field, stage), (evaluation, record_id) in evaluations.items():
        if evaluation["value"] is None:
            continue
        entry = {
            "test": LIMIT_RESULT_CONFIG[test_key]["label"],
            "field": LIMIT_RESULT_CONFIG[test_key]["fields"][field],
            "stage": stage,
            "status": evaluation["status"],
            "record_id": record_id,
            "value": str(evaluation["value"]),
        }
        summary.append(entry)
        if evaluation["status"] != "outside":
            continue
        outside_count += 1
        cursor.execute(
            """INSERT INTO limit_flags
               (sample_id, limit_id, test_key, field_name, test_stage, measured_value, min_value, max_value)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (sample_id, evaluation["limit_id"], test_key, field, stage,
             evaluation["value"], evaluation["min_value"], evaluation["max_value"]),
        )

    cursor.execute(
        """UPDATE notifications SET is_active = FALSE
           WHERE notification_type = 'limit_exceeded' AND reference_type = 'limit_batch'
             AND reference_id = %s AND is_active = TRUE""",
        (sample_id,),
    )
    if outside_count:
        cursor.execute(
            """INSERT INTO notifications
               (user_id, notification_type, title, message, reference_type, reference_id, link)
               SELECT user_id, 'limit_exceeded', %s, %s, 'limit_batch', %s, '/limits/exceedances'
               FROM users""",
            (f"Limietoverschrijding — {batch_nr}",
             "Deze batch bevat meetresultaten buiten de ingestelde productlimieten. "
             "Bekijk de geregistreerde overschrijdingen.", sample_id),
        )
    return summary
