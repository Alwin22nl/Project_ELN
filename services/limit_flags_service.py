class LimitFlagService:
    def __init__(self, flag_repository, notification_service):
        self.flag_repository = flag_repository
        self.notification_service = notification_service

    def process_evaluations(
            self,
            sample_id,
            test_key,
            evaluations,
            test_stage="initial"
    ):
        changes = []

        for field_name, evaluation in evaluations.items():
            status = evaluation["status"]

            if evaluation["field_name"] != field_name:
                raise ValueError(
                    "Resultaatveld komt niet overeen "
                    "met de evaluatie."
                )

            if status == "outside":
                result = self.flag_repository.open_or_update_flag(
                    sample_id=sample_id,
                    test_key=test_key,
                    test_stage=test_stage,
                    evaluation=evaluation
                )
                
                flag_id = result["flag_id"]

                if result["created"]:
                    self.create_batch_notifications(sample_id)

                changes.append({
                    "field": field_name,
                    "action": (
                        "created"
                        if result["created"]
                        else "updated"
                    ),
                    "flag_id": flag_id
                })

            elif status in ("within", "not_evaluated", "no_limit"):
                continue

            else:
                raise ValueError(
                    f"Onbekende evaluatie status: {status}"
                )

        return changes

    def create_batch_notifications(self, sample_id):
        batch_nr = self.flag_repository.get_batch_number(sample_id)
        users = self.notification_service.get_limit_notification_recipients()

        for user in users:
            self.notification_service.upsert_limit_batch_notification(
                user_id=user["user_id"],
                sample_id=sample_id,
                batch_nr=batch_nr
            )

    def get_breaches(self):
        return self.flag_repository.get_breaches()
    