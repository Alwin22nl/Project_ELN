from datetime import date, timedelta, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import math
import re
from models.mix_batch import MixBatch
from models.samples import Samples


def parse_initial_weight_expression(expression):
    text = expression.strip()
    plain_number = r"(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:e[+-]?[0-9]+)?"
    decimal_number = r"(?:[0-9]+(?:[.,][0-9]+)?|[.,][0-9]+)"

    try:
        if re.fullmatch(plain_number, text, re.IGNORECASE):
            total = Decimal(text.replace(",", "."))
        else:
            terms = re.sub(r"^=\s*", "", text).split("+")
            terms = [term.strip() for term in terms]
            if not all(re.fullmatch(decimal_number, term) for term in terms):
                raise ValueError
            with localcontext() as context:
                context.prec = len(text) + 1
                total = sum((Decimal(term.replace(",", ".")) for term in terms), Decimal(0))

        numeric_total = float(total)
        if not math.isfinite(numeric_total) or numeric_total <= 0:
            raise ValueError
        return total
    except (InvalidOperation, OverflowError, ValueError):
        raise ValueError("Vul een geldige berekening voor het begingewicht in.") from None


def calculate_mix_totals(initial_weight_kg, initial_vtmo_kg, moisture_ppm):
    calculated_vtmo_kg = (
        Decimal("0.0000054815")
        * (moisture_ppm + Decimal("500"))
        * initial_weight_kg
    )
    vtmo_kg = (
        (calculated_vtmo_kg * Decimal("2")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        / Decimal("2")
    )
    return {
        "vtmo_kg": vtmo_kg,
        "total_vtmo_kg": initial_vtmo_kg + vtmo_kg,
        "new_total_weight_kg": initial_weight_kg + vtmo_kg,
    }


class SamplesService:
    MIX_DRAFT_FIELDS = frozenset({
        "batch_nr", "product_id", "mix_date", "initial_weight_kg",
        "initial_weight_expression", "initial_vtmo_kg", "moisture_ppm", "remark",
    })

    def __init__(self, repository):
        self.repository = repository

    @staticmethod
    def parse_mix_draft_revision(value):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("Het concept is ongeldig. Open de pagina opnieuw.")
        if isinstance(value, str) and not value.isascii():
            raise ValueError("Het concept is ongeldig. Open de pagina opnieuw.")
        if isinstance(value, str) and not value.isdigit():
            raise ValueError("Het concept is ongeldig. Open de pagina opnieuw.")
        revision = int(value)
        if revision < 0 or revision >= 9223372036854775807:
            raise ValueError("Het concept is ongeldig. Open de pagina opnieuw.")
        return revision

    def get_mix_draft(self):
        return self.repository.get_mix_draft()

    def save_mix_draft(self, revision, data):
        revision = self.parse_mix_draft_revision(revision)
        if (
            not isinstance(data, dict)
            or set(data) != self.MIX_DRAFT_FIELDS
            or any(not isinstance(value, str) for value in data.values())
        ):
            raise ValueError("De conceptgegevens zijn ongeldig.")

        other_fields_empty = all(
            not data[field].strip()
            for field in self.MIX_DRAFT_FIELDS
            if field != "initial_vtmo_kg"
        )
        if other_fields_empty and data["initial_vtmo_kg"].strip() in {"", "0"}:
            data = {}

        return self.repository.save_mix_draft(revision, data)

    def register_sample(self, form):
        batch_nr = form.get("batch_nr", "").strip()
        raw_product_id = form.get("product_id", "").strip()

        try:
            product_id = int(raw_product_id)
        except (TypeError, ValueError):
            return "Selecteer een geldig product."

        if product_id <= 0 or not self.repository.product_exists(product_id):
            return "Selecteer een geldig product."

        if not batch_nr:
            return "Vul een batchnummer in."

        if self.repository.batch_exists(batch_nr):
            return f"Batch Nummer '{batch_nr}' bestaat al."

        mix_batch_id, error = self._get_mix_batch_id(
            form.get("mix_batch_id", "").strip(),
            product_id,
            batch_nr
        )
        if error:
            return error

        try:
            prod_date = date.fromisoformat(form.get("prod_date", ""))
        except ValueError:
            return "Vul een geldige vuldatum in."

        sample = Samples(
            batch_nr=batch_nr,
            prod_date=prod_date,
            product_id=product_id,
            afterstorage_required=(form.get("after_storage_required") == "true"),
            remark=form.get("remark", ""),
            mix_batch_id=mix_batch_id,
        )

        next_sequence = self.repository.get_next_sequence(sample.product_id)

        try:
            self.repository.add_sample(sample, next_sequence)
        except ValueError as exc:
            return str(exc)

        return None

    def _get_mix_batch_id(self, raw_mix_batch_id, product_id, batch_nr):
        if raw_mix_batch_id == "none":
            return None, None

        if raw_mix_batch_id:
            try:
                mix_batch_id = int(raw_mix_batch_id)
            except ValueError:
                return None, "Selecteer een geldige masterbatch."

            if mix_batch_id <= 0 or not self.repository.get_mix_batch_for_product(
                mix_batch_id,
                product_id
            ):
                return None, "De gekozen masterbatch hoort niet bij dit product."

            return mix_batch_id, None

        matches = self.repository.find_matching_mix_batches(
            product_id,
            batch_nr
        )
        if len(matches) > 1:
            return (
                None,
                "Meerdere masterbatches passen bij dit batchnummer. "
                "Selecteer de juiste masterbatch."
            )
        if matches:
            return matches[0]["mix_batch_id"], None

        if self.repository.get_mix_batches_by_product(product_id):
            return (
                None,
                "Er is geen automatische masterbatchmatch. "
                "Selecteer de juiste masterbatch of kies 'Geen masterbatch'."
            )

        return None, None

    def register_mix_batch(self, form):
        batch_nr = form.get("batch_nr", "").strip()
        raw_product_id = form.get("product_id", "").strip()
        raw_mix_date = form.get("mix_date", "").strip()

        try:
            product_id = int(raw_product_id)
        except (TypeError, ValueError):
            return "Selecteer een geldig product."

        if product_id <= 0 or not self.repository.product_exists(product_id):
            return "Selecteer een geldig product."

        if not batch_nr:
            return "Vul een masterbatchnummer in."
        if len(batch_nr) > 20:
            return "Het masterbatchnummer mag maximaal 20 tekens bevatten."
        if self.repository.mix_batch_exists(batch_nr):
            return f"Masterbatch '{batch_nr}' bestaat al."

        try:
            mix_date = date.fromisoformat(raw_mix_date)
        except ValueError:
            return "Vul een geldige mixdatum in."

        try:
            initial_weight_kg = Decimal(
                form.get("initial_weight_kg", "").strip()
            )
            initial_vtmo_kg = Decimal(
                form.get("initial_vtmo_kg", "0").strip() or "0"
            )
            moisture_ppm = Decimal(
                form.get("moisture_ppm", "").strip()
            )
        except (InvalidOperation, TypeError, ValueError):
            return "Vul een geldige beginmassa, initiële VTMO en vochtwaarde in."

        if not initial_weight_kg.is_finite() or initial_weight_kg <= 0:
            return "De beginmassa moet groter zijn dan 0 kg."
        initial_weight_expression = form.get("initial_weight_expression", "")
        if initial_weight_expression:
            try:
                calculated_weight = parse_initial_weight_expression(initial_weight_expression)
            except ValueError as exc:
                return str(exc)
            if calculated_weight != initial_weight_kg:
                return "De berekening komt niet overeen met het begingewicht."
        if not initial_vtmo_kg.is_finite() or initial_vtmo_kg < 0:
            return "De initiële VTMO mag niet negatief zijn."
        if not moisture_ppm.is_finite() or moisture_ppm < 0:
            return "Het vochtgehalte in ppm mag niet negatief zijn."

        totals = calculate_mix_totals(initial_weight_kg, initial_vtmo_kg, moisture_ppm)

        mix_batch = MixBatch(
            batch_nr=batch_nr,
            mix_date=mix_date,
            product_id=product_id,
            initial_weight_kg=initial_weight_kg,
            initial_weight_expression=initial_weight_expression or None,
            initial_vtmo_kg=initial_vtmo_kg,
            moisture_ppm=moisture_ppm,
            remark=form.get("remark", "").strip(),
            **totals,
        )
        draft_revision = form.get("draft_revision")
        if draft_revision is None:
            self.repository.add_mix_batch(mix_batch)
        else:
            self.repository.add_mix_batch(
                mix_batch, draft_revision=self.parse_mix_draft_revision(draft_revision)
            )

        return None

    def get_recent_mix_batches(self, product_id=None):
        return self.repository.get_recent_mix_batches(product_id=product_id)

    def get_products(self):
        return self.repository.get_products()

    def get_mix_batches_by_product(self, product_id):
        rows = self.repository.get_mix_batches_by_product(product_id)
        return [
            {
                "mix_batch_id": row["mix_batch_id"],
                "batch_nr": row["batch_nr"],
                "mix_date": (
                    row["mix_date"].isoformat()
                    if row.get("mix_date")
                    else None
                ),
            }
            for row in rows
        ]

    def get_overview(self):
        products = self.repository.get_products()
        samples = self.repository.get_recent_samples()

        if not samples:
            return products, []

        sample_ids = [
            sample["sample_id"]
            for sample in samples
        ]

        product_ids = list([
            sample["product_id"]
            for sample in samples
        ])

        requirements = self.repository.get_required_tests(
            product_ids
        )

        completed_tests = {}

        completed_rows = self.repository.get_completed_tests(
            sample_ids
        )

        required_tests = {}

        for row in requirements:
            required_tests.setdefault(
                row["product_id"],
                set()
            ).add(
                row["test_type_id"]
            )

        sample_list = []
        current_date = date.today()

        for sample in samples:
            due_date = (
                sample["prod_date"]
                + timedelta(days=7)
            )

            required = required_tests.get(
                sample["sample_id"],
                set()
            )

            completed = completed_tests.get(
                sample["sample_id"],
                set()
            )

            all_tests_completed = (
                bool(required)
                and required.issubset(completed)
            )

            if all_tests_completed:
                status = "🟢 Completed"

            elif current_date < due_date:
                status = "🔴 Wait with Testing"

            else: 
                status = "🟠 Available for Testing / in progress"

            sample_list.append({
                "batch_nr": sample["batch_nr"],
                "product": sample["product_name"],
                "mix_batch_nr": sample.get("mix_batch_nr"),
                "prod_date": sample["prod_date"],
                "due_date": due_date,
                "status": status,
            })

        return products, sample_list

    def append_remark(self, sample_id, remark, user):
        if not sample_id or not remark:
            return False
        timestamp = datetime.now().strftime("%d-%m-%Y %H-%M")

        appended = (
            f"{remark} "
            f"({timestamp} by {user})"
        )

        self.repository.append_remark(sample_id, appended)

        return True

    def get_samples_by_product(self, product_id):
        rows = self.repository.get_samples_by_product(product_id)

        results = []

        for row in rows:
            display = row["batch_nr"] or ""

            if row.get("prod_date"):
                formatted_date = row["prod_date"].strftime("%d-%m-%y")

                if display:
                    display = f"{display} - {formatted_date}"
                else:
                    display = formatted_date

            results.append({
                "sample_id": row["sample_id"],
                "display": display,
                "remark": row.get("remakr")
            })

        return results