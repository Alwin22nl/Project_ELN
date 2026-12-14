from datetime import date, datetime
from models.samples import Samples

class SamplesService:
    def __init__(self, repository):
        self.repository = repository

    def register_sample(self, form):
        batch_nr = form["batch_nr"]
        raw_product_id = form.get("product_id", "").strip()

        if len(batch_nr) > 25:
            return "Batch Nummer mag maximaal 25 tekens bevatten."

        try:
            product_id = int(raw_product_id)
        except (TypeError, ValueError):
            return "Selecteer een geldig product."

        if product_id <= 0 or not self.repository.product_exists(product_id):
            return "Selecteer een geldig product."

        if self.repository.batch_exists(batch_nr):
            return f"Batch Nummer '{batch_nr}' bestaat al."

        sample = Samples(
            batch_nr=batch_nr,
            prod_date=date.fromisoformat(form["prod_date"]),
            product_id=product_id,
            afterstorage_required=(form.get("after_storage_required") == "true"),
            remark=form["remark"],
        )

        next_sequence = self.repository.get_next_sequence(sample.product_id)

        self.repository.add_sample(sample, next_sequence)

        return None

    def get_overview(self):
        products = self.repository.get_products()
        samples = self.repository.get_recent_samples()

        sample_list = [
            {
                "batch_nr": sample["batch_nr"],
                "product": sample["product_name"],
                "prod_date": sample["prod_date"],
                "after_storage_required": sample["after_storage_required"],
            }
            for sample in samples
        ]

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