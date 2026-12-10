from models.density import DensityResult
from services.limit_processing_service import get_limit_processing_service

DENSITY_VESSEL_VOLUME_ML = 50.0

class DensityService:
    def __init__(self, repository):
        self.repository = repository

    def submit_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.density_exists(sample_id):
            raise ValueError("Dichtheid voor deze batch is al geregistreed")

        result = DensityResult(
            sample_id=form["sample_id"],
            operator_id=operator_id,
            remark=form["remark"],
            vessel_empty=float(form["vessel_empty"]),
            vessel_full=float(form["vessel_full"]),
            vessel_volume=DENSITY_VESSEL_VOLUME_ML,
        )
        density_product = result.calculate_density()
        self.repository.add_result(result, density_product)
        get_limit_processing_service().process_test(
            sample_id=sample_id,
            test_key="density",
            results={"density_product": density_product}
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
