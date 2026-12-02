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

    def submit_prep_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.shore_a_prep_exists(sample_id):
            raise ValueError("Deze batch is al geregistreerd!")

        result = ShoreAPrepResult(
            sample_id=sample_id,
            operator_id=operator_id,
            remark=form["remark"],
        )
        self.repository.add_prep_result(result)

    def get_test_overview(self):
        products = self.repository.get_required_products()
        results = self.repository.get_latest_results()

        return products, results

    def get_prep_overview(self):
        products = self.repository.get_required_products()
        results = self.repository.get_prep_list()

        return products, results
    
    def get_samples_for_prep(self, product_id):
        samples = self.repository.get_samples_for_prep(product_id)

        return [
            {
                "sample_id": sample["sample_id"],
                "display_name": sample["display_name"]
            }
            for sample in samples
        ]

    def get_samples_for_test(self, product_id):
        samples = self.repository.get_samples_for_test(product_id)

        return [
            {
                "sample_id": sample["sample_id"],
                "display_name": sample["display_name"]
            }
            for sample in samples
        ]  