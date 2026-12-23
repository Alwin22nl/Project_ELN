from functools import lru_cache
from functools import wraps
from contextlib import contextmanager, nullcontext


@contextmanager
def sample_result_lock(sample_id):
    from database import get_connection

    connection = get_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock_shared(%s, %s)", (192781, int(sample_id)))
        yield
    finally:
        connection.close()


def synchronized_result(method):
    @wraps(method)
    def wrapped(self, sample_id, *args, **kwargs):
        with self.result_lock(sample_id):
            return method(self, sample_id, *args, **kwargs)
    return wrapped


class LimitProcessingService:
    def __init__(self, evaluation_service, flag_service, limits_repository, result_lock=None):
        self.evaluation_service = evaluation_service
        self.flag_service = flag_service
        self.limits_repository = limits_repository
        self.result_lock = result_lock or (lambda sample_id: nullcontext())

    @synchronized_result
    def process_test(
            self,
            sample_id,
            test_key,
            results,
            test_stage="initial"
    ):
        if test_key == "tensile":
            raise ValueError(
                "Gebruik process_tensile "
                "voor Tensile-resultaten."
            )

        product_id = self.limits_repository.get_product_id_for_sample(sample_id)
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

    @synchronized_result
    def process_tensile(
            self,
            sample_id,
            specimens
    ):
        product_id = self.limits_repository.get_product_id_for_sample(sample_id)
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


@lru_cache(maxsize=1)
def get_limit_processing_service():
    from repositories.Limit_flag_repository import LimitFlagRepository
    from repositories.limits_repository import LimitsRepository
    from repositories.notifications_repository import NotificationsRepository
    from services.limit_evaluation_service import LimitEvaluationService
    from services.limit_flags_service import LimitFlagService
    from services.limit_service import LimitsService
    from services.notifications_service import NotificationsService

    limits_repository = LimitsRepository()
    evaluation_service = LimitEvaluationService(
        LimitsService(limits_repository)
    )
    notification_service = NotificationsService(NotificationsRepository())
    flag_service = LimitFlagService(
        LimitFlagRepository(),
        notification_service
    )

    return LimitProcessingService(
        evaluation_service,
        flag_service,
        limits_repository,
        result_lock=sample_result_lock
    )