from config.limit_result_config import LIMIT_RESULT_CONFIG
from services.limit_evaluation_service import LimitEvaluationService


def parse_adhesion_measurements(form, test_key):
    measurements = {}
    for field, label in LIMIT_RESULT_CONFIG[test_key]["fields"].items():
        raw_value = form[field].strip()
        try:
            value = LimitEvaluationService.to_decimal(raw_value)
        except ValueError as exc:
            raise ValueError(f"{label}: {exc}") from exc

        if value is not None and not 0 <= value <= 100:
            raise ValueError(f"{label}: de meetwaarde moet tussen 0 en 100 liggen.")
        measurements[field] = value

    if not any(value is not None for value in measurements.values()):
        raise ValueError("Vul minimaal één hechtingsresultaat in.")

    return measurements
