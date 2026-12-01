class LimitProcessingService:
    def __init__(self, evaluation_service, flag_service):
        self.evaluation_service = evaluation_service
        self.flag_service = flag_service

    def process_test(
            self,
            sample_id,
            product_id,
            test_key,
            results,
            test_stage="initial"
    ):
        if test_key == "tensile":
            raise ValueError(
                "Gebruik process_tensile "
                "voor Tensile-resultaten."
            )

        evaluations = self.evaluation_service.evaluate_test(
            product_id=product_id,
            test_key=test_key,
            results=results,
            test_stage=test_stage
        )

        return self.flag_service.process_evaluations(
            sample_id=sample_id,
            test_key=test_key,
            evaluations=evaluations,
            test_stage=test_stage
        )

    def process_tensile(
            self,
            sample_id,
            product_id,
            specimens
    ):
        evaluations = self.evaluation_service.evaluate_tensile(
            product_id=product_id,
            specimens=specimens
        )

        return self.flag_service.process_evaluations(
            sample_id=sample_id,
            test_key="tensile",
            evaluations=evaluations,
            test_stage="initial"
        )