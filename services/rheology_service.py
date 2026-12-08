from models.rheology import RheologyResult
from services.limit_processing_service import get_limit_processing_service

class RheologyService:
    def __init__(self, repository):
        self.repository = repository

    def submit_result(self, form, operator_id):
        sample_id = int(form["sample_id"])
        afterstorage_id = form.get("afterstorage_id")
        if afterstorage_id:
            afterstorage_id = int(afterstorage_id)

        else: 
            afterstorage_id = None

        if self.repository.rheology_exists(sample_id, afterstorage_id):
            raise ValueError("Resultaat bestaat al voor deze batch!")

        result = RheologyResult(
            sample_id=sample_id,
            afterstorage_id=afterstorage_id,
            operator_id=operator_id,
            remark=form["remark"],
            yield_stress=form["yield_stress"],
            vis_at_1=form["vis_at_1"],
            vis_at_5=form["vis_at_5"],
            vis_at_10=form["vis_at_10"],   
            humidity=form["humidity"]
        )

        self.repository.add_result(result)
        get_limit_processing_service().process_test(
            sample_id=sample_id,
            test_key="rheology",
            results={
                "yield_stress": result.yield_stress,
                "vis_at_1": result.vis_at_1,
                "vis_at_5": result.vis_at_5,
                "vis_at_10": result.vis_at_10
            },
            test_stage=(
                "after_storage"
                if afterstorage_id is not None
                else "initial"
            )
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
                "afterstorage_id": sample["afterstorage_id"],
                "display_name": sample["display_name"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]