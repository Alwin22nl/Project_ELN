from datetime import date
from decimal import Decimal, DecimalException

from services.samples_service import calculate_mix_totals, parse_initial_weight_expression


MIX_CHANGE_FIELDS = {
    "batch_nr": "Mix-batchnummer",
    "product_id": "Product",
    "mix_date": "Mixdatum",
    "initial_weight_kg": "Begingewicht en berekening",
    "initial_vtmo_kg": "Initiële VTMO (kg)",
    "moisture_ppm": "Vochtgehalte (ppm)",
    "remark": "Opmerking",
}

TOTAL_LABELS = {
    "vtmo_kg": "Toe te voegen VTMO (kg)",
    "total_vtmo_kg": "VTMO totaal (kg)",
    "new_total_weight_kg": "Nieuw totaal (kg)",
}

CALCULATION_FIELDS = (
    "initial_weight_kg", "initial_weight_expression", "initial_vtmo_kg",
    "moisture_ppm", "vtmo_kg", "total_vtmo_kg", "new_total_weight_kg",
)


def _text(value):
    return None if value is None else str(value)


def prepare_mix_change(row, field, raw_value):
    if field not in MIX_CHANGE_FIELDS:
        raise ValueError("Dit mix-batchveld mag niet worden gewijzigd.")
    if not isinstance(raw_value, str) or not raw_value.strip():
        raise ValueError("Vul een nieuwe waarde in.")

    value = raw_value.strip()
    updates = {}
    if field == "batch_nr":
        if len(value) > 20:
            raise ValueError("Het mix-batchnummer mag maximaal 20 tekens bevatten.")
        updates[field] = value
    elif field == "product_id":
        try:
            product_id = int(value)
        except ValueError:
            raise ValueError("Selecteer een geldig product.") from None
        if product_id <= 0:
            raise ValueError("Selecteer een geldig product.")
        updates[field] = str(product_id)
    elif field == "mix_date":
        try:
            updates[field] = date.fromisoformat(value).isoformat()
        except ValueError:
            raise ValueError("Vul een geldige mixdatum in.") from None
    elif field == "initial_weight_kg":
        updates[field] = str(parse_initial_weight_expression(raw_value))
        updates["initial_weight_expression"] = raw_value
    elif field in ("initial_vtmo_kg", "moisture_ppm"):
        try:
            number = Decimal(value)
            if not number.is_finite() or number < 0:
                raise ValueError
        except (DecimalException, ValueError):
            raise ValueError("Vul een geldig niet-negatief getal in.") from None
        updates[field] = str(number)
    else:
        updates[field] = value

    current = {name: _text(row[name]) for name in updates}
    if current == updates:
        raise ValueError("De nieuwe waarde is hetzelfde als de huidige waarde.")

    snapshot_fields = CALCULATION_FIELDS if field in (
        "initial_weight_kg", "initial_vtmo_kg", "moisture_ppm"
    ) else (field,)
    snapshot = {name: _text(row[name]) for name in snapshot_fields}
    preview = []
    if snapshot_fields == CALCULATION_FIELDS:
        try:
            totals = calculate_mix_totals(
                Decimal(updates.get("initial_weight_kg", _text(row["initial_weight_kg"]))),
                Decimal(updates.get("initial_vtmo_kg", _text(row["initial_vtmo_kg"]))),
                Decimal(updates.get("moisture_ppm", _text(row["moisture_ppm"]))),
            )
        except (DecimalException, ValueError, TypeError):
            raise ValueError("De mix-batchwaarden kunnen niet worden herberekend.") from None
        for name, result in totals.items():
            updates[name] = str(result)
            preview.append({
                "label": TOTAL_LABELS[name],
                "old": _text(row[name]),
                "new": str(result),
            })

    old_display = _text(row[field])
    new_display = updates[field]
    if field == "initial_weight_kg":
        old_expression = row["initial_weight_expression"]
        old_display = (
            f"{old_expression} = {row[field]} kg"
            if old_expression else f"{row[field]} kg (berekening niet beschikbaar)"
        )
        new_display = f'{raw_value} = {updates[field]} kg'

    return {
        "snapshot": snapshot,
        "updates": updates,
        "preview": preview,
        "old_display": old_display,
        "new_display": new_display,
        "raw_value": raw_value,
    }
