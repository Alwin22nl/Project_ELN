from datetime import datetime

from models.shore_a import ShoreAPrepResult, ShoreATestResult
from services.limit_processing_service import get_limit_processing_service

class ShoreAService:
    def __init__(self, repository):
        self.repository = repository

    def submit_test_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.shore_a_exists(sample_id):
            raise ValueError("Resultaat voor deze batch bestaat al!")

        result = ShoreATestResult(
            sample_id=sample_id,
            operator_id=operator_id,
            remark=form["remark"],
            shore_a_1=float(form["shore_a_1"]),
            shore_a_2=float(form["shore_a_2"]),
            shore_a_3=float(form["shore_a_3"]),
            temperature=form["temperature"],
            humidity=form["humidity"],
        )
        shore_a_avg = result.calculate_avg_shore_a()
        self.repository.submit_test_result(result, shore_a_avg)
        get_limit_processing_service().process_test(
            sample_id=sample_id,
            test_key="shore_a",
            results={"shore_a_avg": shore_a_avg}
        )

    def submit_prep_results(self, form, operator_id):
        sample_ids = self._get_prep_sample_ids(form)
        prepared_date = self._get_prepared_date(form)
        remark = form.get("remark", "")

        results = [
            ShoreAPrepResult(
                sample_id=str(sample_id),
                operator_id=operator_id,
                remark=remark,
                prepared_date=prepared_date,
            )
            for sample_id in sample_ids
        ]
        self.repository.add_prep_results(results)
        return len(results)

    def get_test_overview(self):
        samples = self.get_samples_for_test()
        results = self.repository.get_latest_results()

        return samples, results

    def get_prep_overview(self):
        samples = self.get_samples_for_prep()
        results = self.repository.get_prep_list()

        return samples, results
    
    def get_samples_for_prep(self):
        samples = self.repository.get_samples_for_prep()

        return [
            {
                "sample_id": sample["sample_id"],
                "display_name": sample["display_name"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]

    @staticmethod
    def _get_prep_sample_ids(form):
        raw_sample_ids = form.getlist("sample_id[]")
        if not raw_sample_ids:
            raise ValueError("Selecteer minimaal één batch.")

        try:
            sample_ids = [int(value) for value in raw_sample_ids]
        except (TypeError, ValueError):
            raise ValueError("Een of meer geselecteerde batches zijn ongeldig.")

        if len(sample_ids) != len(set(sample_ids)):
            raise ValueError("Dezelfde batch is meerdere keren geselecteerd.")

        return sample_ids

    @staticmethod
    def _get_prepared_date(form):
        try:
            return datetime.strptime(
                form["prepared_date"],
                "%Y-%m-%dT%H:%M"
            )
        except (KeyError, TypeError, ValueError):
            raise ValueError("Voer een geldige datum en tijd in.")

    def get_samples_for_test(self):
        samples = self.repository.get_samples_for_test()

        return [
            {
                "sample_id": sample["sample_id"],
                "display_name": sample["display_name"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]  