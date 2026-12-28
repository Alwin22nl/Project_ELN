from models.change_request import ChangeRequest
from config.test import TEST_CONFIG
from services.mix_batch_changes import MIX_CHANGE_FIELDS, prepare_mix_change


class ChangeRequestService:

    def __init__(self, repository, notification_service):
        self.repository = repository
        self.notification_service = notification_service

    def create_request(self, form, requested_by):
        request_type = form.get("request_type", "test")
        if request_type == "mix_batch":
            return self.create_mix_request(form, requested_by)
        if request_type == "sample_product":
            return self.create_sample_product_request(form, requested_by)
        if request_type != "test":
            raise ValueError("Onbekend type wijzigingsaanvraag.")

        sample_id = int(form["sample_id"])
        test_key = form["test_target"]
        record_id = int(form["record_id"])
        field_name = form["field_name"]

        new_value = form["new_value"]
        reason = form["reason"]

        if test_key not in TEST_CONFIG:
            raise ValueError(
                "Onbekende test."
            )

        config = TEST_CONFIG[test_key]

        table_name = config["table"]

        if field_name not in config["fields"]:
            raise ValueError(
                "Dit veld mag niet worden gewijzigd."
            )

        old_value = self.get_current_value(
            test_key=test_key,
            record_id=record_id,
            field_name=field_name,
            sample_id=sample_id
        )

        if str(old_value) == str(new_value):
            raise ValueError(
                "De nieuwe waarde is hetzelfde als de huidige waarde."
            )

        if not reason.strip():
            raise ValueError(
                "Een reden voor de wijziging is verplicht!"
            )

        change_request = ChangeRequest(
            requested_by=requested_by,
            sample_id=sample_id,
            table_name=table_name,
            record_id=record_id,
            field_name=field_name,
            old_value=str(old_value),
            new_value=new_value,
            reason=reason.strip()
        )

        change_request_id = self.repository.create_request(change_request)

        users = self.notification_service.get_other_users(requested_by)

        config = TEST_CONFIG[test_key]

        test_label = config["label"]
        field_label = config["fields"][field_name]
        batch_nr = self.repository.get_batch_nr(sample_id)

        for user in users:
            self.notification_service.create_notification(
                user_id=user["user_id"],
                notification_type="change_request",
                title="Nieuwe Wijzigingsaanvraag",
                message=(
                    f"batch {batch_nr} - "
                    f"{test_label} - "
                    f"{field_label}"
                ),
                reference_type="change_request",
                reference_id=change_request_id,
                link="/change_request/approvals"
            )

        return change_request_id

    def get_mix_batches(self, product_id):
        if not product_id or product_id <= 0:
            raise ValueError("Selecteer een geldig product.")
        return self.repository.get_mix_batches(product_id)

    def get_mix_fields(self, mix_batch_id):
        row = self.repository.get_mix_batch(mix_batch_id)
        if not row:
            raise ValueError("De geselecteerde mix-batch bestaat niet.")
        fields = []
        for field, label in MIX_CHANGE_FIELDS.items():
            value = row[field]
            if field == "product_id":
                value = row["product_name"]
            elif field == "initial_weight_kg":
                expression = row["initial_weight_expression"]
                value = (
                    f"{expression} = {value} kg"
                    if expression else f"{value} kg (berekening niet beschikbaar)"
                )
            fields.append({"field": field, "label": label, "value": str(value) if value is not None else ""})
        return fields

    def create_mix_request(self, form, requested_by):
        try:
            product_id = int(form.get("mix_product_id", ""))
            mix_batch_id = int(form.get("mix_batch_id", ""))
        except (TypeError, ValueError):
            raise ValueError("Selecteer een geldig product en een geldige mix-batch.") from None
        row = self.repository.get_mix_batch(mix_batch_id)
        if not row or row["product_id"] != product_id:
            raise ValueError("De geselecteerde mix-batch hoort niet bij dit product.")
        field = form.get("mix_field_name", "")
        reason = form.get("reason", "").strip()
        if not reason:
            raise ValueError("Een reden voor de wijziging is verplicht!")
        context = prepare_mix_change(row, field, form.get("mix_new_value", ""))
        if field == "product_id":
            product_name = self.repository.get_product_name(int(context["updates"][field]))
            if product_name is None:
                raise ValueError("Selecteer een geldig product.")
            if row["has_linked_samples"]:
                raise ValueError("Het product kan niet worden gewijzigd: testbatches zijn gekoppeld.")
            context["old_display"] = row["product_name"]
            context["new_display"] = product_name
        elif field == "batch_nr" and self.repository.mix_batch_number_exists(
            context["updates"][field], mix_batch_id
        ):
            raise ValueError("Dit mix-batchnummer bestaat al.")

        request_id = self.repository.create_mix_request(
            requested_by, mix_batch_id, field, reason, context
        )
        for user in self.notification_service.get_other_users(requested_by):
            self.notification_service.create_notification(
                user_id=user["user_id"], notification_type="change_request",
                title="Nieuwe Wijzigingsaanvraag",
                message=f'Mix-batch {row["batch_nr"]} - {MIX_CHANGE_FIELDS[field]}',
                reference_type="change_request", reference_id=request_id,
                link="/change_request/approvals"
            )
        return request_id

    def create_sample_product_request(self, form, requested_by):
        try:
            current_product = int(form.get("sample_current_product_id", ""))
            sample_id = int(form.get("sample_product_id", ""))
            new_product = int(form.get("sample_new_product_id", ""))
        except (ValueError, TypeError):
            raise ValueError("Selecteer een geldige batch en een geldig product.") from None
        if min(current_product, sample_id, new_product) <= 0:
            raise ValueError("Selecteer een geldige batch en een geldig product.")
        sample = self.repository.get_sample_product(sample_id)
        if not sample or sample["product_id"] != current_product:
            raise ValueError("De geselecteerde batch hoort niet meer bij dit product.")
        if new_product == current_product:
            raise ValueError("Selecteer een ander product.")
        new_name = self.repository.get_product_name(new_product)
        if new_name is None:
            raise ValueError("Het gekozen product bestaat niet.")
        mix_value = form.get("sample_new_mix_id", "")
        new_mix = None
        new_mix_name = "Geen mix-batch"
        if mix_value != "none":
            try:
                new_mix = int(mix_value)
            except (TypeError, ValueError):
                raise ValueError("Selecteer een mix-batch of kies geen mix-batch.") from None
            mix = self.repository.get_mix_batch(new_mix) if new_mix > 0 else None
            if not mix or mix["product_id"] != new_product:
                raise ValueError("De gekozen mix-batch hoort niet bij het nieuwe product.")
            new_mix_name = mix["batch_nr"]
        reason = form.get("reason", "").strip()
        if not reason:
            raise ValueError("Een reden voor de wijziging is verplicht!")
        context = {
            "old_product_id": current_product, "new_product_id": new_product,
            "old_product_name": sample["product_name"], "new_product_name": new_name,
            "old_mix_batch_id": sample["mix_batch_id"], "new_mix_batch_id": new_mix,
            "old_mix_batch_name": sample["mix_batch_nr"] or "Geen mix-batch",
            "new_mix_batch_name": new_mix_name, "prod_date": sample["prod_date"].isoformat(),
        }
        request_id = self.repository.create_sample_product_request(
            requested_by, sample_id, reason, context
        )
        for user in self.notification_service.get_other_users(requested_by):
            self.notification_service.create_notification(
                user_id=user["user_id"], notification_type="change_request",
                title="Nieuwe Wijzigingsaanvraag",
                message=f'Batch {sample["batch_nr"]} - Product',
                reference_type="change_request", reference_id=request_id,
                link="/change_request/approvals",
            )
        return request_id

    def get_products(self):
        return self.repository.get_products()

    def get_batches(self, product_id):
        return self.repository.get_batches(
            product_id
        )

    def get_available_tests(self, sample_id):

        available_tests = []

        for test_key, config in TEST_CONFIG.items():

            if config.get("special_type") == "specimens":

                specimens = (
                    self.repository.get_tensile_specimens(
                        sample_id
                    )
                )

                for specimen in specimens:

                    available_tests.append({
                        "test_key": test_key,
                        "record_id": specimen[
                            "specimen_id"
                        ],
                        "label": (
                            f'{config["label"]} - '
                            f'Specimen {specimen["specimen_no"]}'
                        )
                    })

                continue

            records = self.repository.get_test_records(
                table_name=config["table"],
                id_column=config["id_column"],
                sample_id=sample_id,
                has_afterstorage=config[
                    "has_afterstorage"
                ]
            )

            for record in records:

                label = config["label"]

                if record["afterstorage_id"] is not None:
                    label += " - AS"

                available_tests.append({
                    "test_key": test_key,
                    "record_id": record["record_id"],
                    "label": label
                })

        return available_tests

    def get_changeable_fields(
        self,
        test_key,
        record_id
    ):

        if test_key not in TEST_CONFIG:
            raise ValueError(
                "Onbekende test."
            )

        config = TEST_CONFIG[test_key]

        field_names = list(
            config["fields"].keys()
        )

        result = self.repository.get_test_fields(
            table_name=config["table"],
            id_column=config["id_column"],
            record_id=record_id,
            field_names=field_names
        )

        if result is None:
            raise ValueError(
                "Het geselecteerde testresultaat bestaat niet."
            )

        fields = []

        for field_name, label in config[
            "fields"
        ].items():

            fields.append({
                "field": field_name,
                "label": label,
                "value": result[field_name]
            })

        return fields

    def get_current_value(
        self,
        test_key,
        record_id,
        field_name,
        sample_id
    ):

        if test_key not in TEST_CONFIG:
            raise ValueError(
                "Onbekende test."
            )

        config = TEST_CONFIG[test_key]

        if field_name not in config["fields"]:
            raise ValueError(
                "Dit veld mag niet worden gewijzigd."
            )

        value = self.repository.get_current_value(
            table_name=config["table"],
            id_column=config["id_column"],
            record_id=record_id,
            sample_id=sample_id,
            field_name=field_name
        )

        if value is None:
            raise ValueError(
                "Het geselecteerde resultaat kon niet worden gevonden."
            )

        return value

    def get_requests_by_user(self, user_id):

        rows = self.repository.get_requests_by_user(
            user_id
        )

        requests = []

        for row in rows:

            item = dict(row)

            item["test_label"] = item[
                "table_name"
            ]

            item["field_label"] = item[
                "field_name"
            ]

            if item["table_name"] == "mix_batches":
                item["test_label"] = "Mix-batch"
                item["field_label"] = MIX_CHANGE_FIELDS.get(item["field_name"], item["field_name"])
                requests.append(item)
                continue
            if item["table_name"] == "samples" and item["field_name"] == "product_id":
                item["test_label"] = "Testbatch"
                item["field_label"] = "Product"
                requests.append(item)
                continue

            for test_key, config in TEST_CONFIG.items():

                if (
                    config["table"]
                    == item["table_name"]
                ):

                    item["test_label"] = config[
                        "label"
                    ]

                    item["field_label"] = (
                        config["fields"].get(
                            item["field_name"],
                            item["field_name"]
                        )
                    )

                    break

            requests.append(item)

        return requests

    def get_pending_requests(
        self,
        reviewer_id
    ):

        rows = (
            self.repository.get_pending_requests(
                reviewer_id
            )
        )

        requests = []

        for row in rows:

            item = dict(row)

            item["test_label"] = item[
                "table_name"
            ]

            item["field_label"] = item[
                "field_name"
            ]

            if item["table_name"] == "mix_batches":
                item["test_label"] = "Mix-batch"
                item["field_label"] = MIX_CHANGE_FIELDS.get(item["field_name"], item["field_name"])
                requests.append(item)
                continue
            if item["table_name"] == "samples" and item["field_name"] == "product_id":
                item["test_label"] = "Testbatch"
                item["field_label"] = "Product"
                requests.append(item)
                continue

            for test_key, config in TEST_CONFIG.items():

                if (
                    config["table"]
                    == item["table_name"]
                ):

                    item["test_label"] = config[
                        "label"
                    ]

                    item["field_label"] = (
                        config["fields"].get(
                            item["field_name"],
                            item["field_name"]
                        )
                    )

                    break

            requests.append(item)

        return requests
    
    def reject_request(
        self,
        change_request_id,
        reviewer_id,
        review_comment
    ):

        if not review_comment.strip():
            raise ValueError(
                "Geef een reden voor het afwijzen "
                "van de aanvraag."
            )

        success = self.repository.review_request(
            change_request_id=change_request_id,
            status="rejected",
            reviewed_by=reviewer_id,
            review_comment=review_comment.strip()
        )

        if not success:
            raise ValueError(
                "Deze aanvraag kan niet worden afgewezen. "
                "Mogelijk is deze al behandeld of is het "
                "je eigen aanvraag."
            )

        if self.notification_service:
            self.notification_service.close_change_request_notifications(change_request_id)

    def approve_request(
        self,
        change_request_id,
        reviewer_id,
        review_comment=""
    ):

        change = self.repository.get_request(
            change_request_id
        )

        if change is None:
            raise ValueError(
                "Wijzigingsaanvraag bestaat niet."
            )

        if change["status"] != "pending":
            raise ValueError(
                "Deze wijzigingsaanvraag is al behandeld."
            )

        if change["requested_by"] == reviewer_id:
            raise ValueError(
                "Je kunt je eigen wijzigingsaanvraag "
                "niet goedkeuren."
            )

        if change["table_name"] == "mix_batches":
            self.repository.approve_mix_request(change_request_id, reviewer_id, review_comment)
            if self.notification_service:
                self.notification_service.close_change_request_notifications(change_request_id)
            return
        if change["table_name"] == "samples" and change["field_name"] == "product_id":
            self.repository.approve_sample_product_request(change_request_id, reviewer_id, review_comment)
            if self.notification_service:
                self.notification_service.close_change_request_notifications(change_request_id)
            return

        config = None

        for test_key, test_config in TEST_CONFIG.items():

            if (
                test_config["table"]
                == change["table_name"]
            ):

                config = test_config
                break

        if config is None:
            raise ValueError(
                "Deze test mag niet automatisch "
                "worden gewijzigd."
            )

        if change["field_name"] not in config["fields"]:
            raise ValueError(
                "Dit veld mag niet worden gewijzigd."
            )

        self.repository.approve_and_apply_change(
            change_request_id=change_request_id,
            reviewer_id=reviewer_id,
            table_name=config["table"],
            id_column=config["id_column"],
            field_name=change["field_name"],
            review_comment=review_comment,
            recalculate=config.get(
                "recalculate"
            )
        )

        if self.notification_service:
            self.notification_service.close_change_request_notifications(change_request_id)

    def has_open_requests_for_user(self, user_id):
        return self.repository.has_open_requests_for_user(user_id)
    