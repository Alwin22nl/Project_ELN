from datetime import datetime


def parse_preparation_date(value):
    try:
        selected = datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        raise ValueError("Voer een geldige voorbereidingsdatum in.") from None

    return datetime.combine(selected, datetime.now().time())
