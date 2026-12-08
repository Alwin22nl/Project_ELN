from models.adhesion import AdhesionPrep, AdhesionTest
from services.limit_processing_service import get_limit_processing_service

class AdhesionService:
    def __init__(self, repository):
        self.repository = repository

    def submit_prep_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.adhesion_prep_exists(sample_id):
            raise ValueError("Deze batch is al ingezet!")
        
        result = AdhesionPrep(
            sample_id=sample_id,
            operator_id=operator_id,
            remark=form["remark"],
        )
        self.repository.add_adhesion_prep(result)

    def submit_test_result(self, form, operator_id):
        sample_id = int(form["sample_id"])

        if self.repository.adhesion_exists(sample_id):
            raise ValueError("Resultaat voor deze batch bestaat al!")

        result = AdhesionTest(
            sample_id=sample_id,
            operator_id=operator_id,
            remark=form["remark"],
            rubber=form["rubber"],
            copper=form["copper"],
            wood=form["wood"],
            aluminium=form["aluminium"],
            aluminium_anod=form["aluminium_anod"],
            lead=form["lead"],
            rvs=form["rvs"],
            concrete=form["concrete"],
            glass=form["glass"],
            pvc=form["pvc"],
            pmma=form["pmma"],
            pc=form["pc"],
        )
        self.repository.submit_test_results(result)
        get_limit_processing_service().process_test(
            sample_id=sample_id,
            test_key="adhesion",
            results={
                field_name: getattr(result, field_name)
                for field_name in (
                    "rubber", "copper", "wood", "aluminium",
                    "aluminium_anod", "lead", "rvs", "concrete",
                    "glass", "pvc", "pmma", "pc"
                )
            }
        )

    def get_prep_overview(self):
        samples = self.get_samples_for_prep()
        results = self.repository.get_prep_list()

        return samples, results

    def get_test_overview(self):
        samples = self.get_samples_for_test()
        results = self.repository.get_latest_results()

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