from models.initial_tack import InitialTackResult
from services.limit_processing_service import get_limit_processing_service

class InitialTackService:
    def __init__(self, repository):
        self.repository = repository

    def submit_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.initial_tack_exists(sample_id):
            raise ValueError("Initial Tack bestaat al voor deze batch!")

        result = InitialTackResult(
            sample_id=form["sample_id"],
            operator_id=operator_id,
            remark=form["remark"],
            area=float(form["area"]),
            area_weight=float(form["area_weight"]),
            added_weight=float(form["added_weight"]),
            humidity=form["humidity"], 
        )
        initial_tack = result.calculate_initial_tack()
        self.repository.add_result(result, initial_tack)
        get_limit_processing_service().process_test(
            sample_id=sample_id,
            test_key="initial_tack",
            results={"initial_tack": initial_tack}
        )

    def get_overview(self):
        samples = self.get_available_samples()
        results = self.repository.get_latest_results()

        return samples, results

    def get_available_samples(self):
        samples = self.repository.get_available_samples()

        return [
            {
                "sample_id": sample["sample_id"],
                "display_name": sample["display_name"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]
