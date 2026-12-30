from datetime import datetime

from models.curability import CurabilityPrep, CurabilityTest
from services.limit_processing_service import get_limit_processing_service

class CurabilityService:
    def __init__(self, repository):
        self.repository = repository

    def submit_prep_results(self, form, operator_id):
        try:
            prepared_date = datetime.strptime(
                form["prepared_date"],
                "%Y-%m-%dT%H:%M"
            )
        except (KeyError, TypeError, ValueError):
            raise ValueError("Voer een geldige datum en tijd in.")

        selected_batches = form.getlist("batch[]")
        if not selected_batches:
            raise ValueError("Selecteer minimaal één batch.")

        eligible_samples = self.repository.get_samples_for_prep()
        eligible_by_token = {}
        for sample in eligible_samples:
            if sample["afterstorage_id"] is None:
                token = "sample:{}".format(sample["sample_id"])
            else:
                token = "afterstorage:{}".format(sample["afterstorage_id"])
            eligible_by_token[token] = sample

        if len(set(selected_batches)) != len(selected_batches):
            raise ValueError("Dezelfde batch is meerdere keren geselecteerd!")

        if any(token not in eligible_by_token for token in selected_batches):
            raise ValueError(
                "Een of meer geselecteerde batches zijn niet meer beschikbaar. "
                "Verwijder deze uit de selectie en probeer het opnieuw."
            )

        remark = form.get("remark", "")
        results = [
            CurabilityPrep(
                sample_id=str(eligible_by_token[token]["sample_id"]),
                operator_id=operator_id,
                afterstorage_id=(
                    str(eligible_by_token[token]["afterstorage_id"])
                    if eligible_by_token[token]["afterstorage_id"] is not None
                    else None
                ),
                remark=remark,
                prepared_date=prepared_date,
            )
            for token in selected_batches
        ]
        self.repository.add_curability_preps(results)
        return len(results)

    def curability_remove_stage(
        self,
        curability_preparation_id,
        stage,
        operator_id
    ):
        self.repository.curability_remove_stage(
            curability_preparation_id,
            stage,
            operator_id
        )

    def repeat_curability_stages(
        self,
        curability_preparation_id,
        form,
        operator_id
    ):
        stages, reason, prepared_at = self._parse_stage_replacement(form)

        self.repository.repeat_curability_stages(
            curability_preparation_id,
            stages,
            reason,
            prepared_at,
            operator_id
        )

    def discard_and_repeat_curability_stages(
        self,
        curability_preparation_id,
        form,
        operator_id
    ):
        stages, reason, prepared_at = self._parse_stage_replacement(form)

        self.repository.discard_and_repeat_curability_stages(
            curability_preparation_id,
            stages,
            reason,
            prepared_at,
            operator_id
        )

    @staticmethod
    def _parse_stage_replacement(form):
        stages = form.getlist("stage[]")
        allowed_stages = {"24h", "7d"}
        if not stages:
            raise ValueError("Selecteer minimaal één stap om te herhalen.")
        if len(set(stages)) != len(stages) or any(
            stage not in allowed_stages for stage in stages
        ):
            raise ValueError("Selecteer een geldige stap om te herhalen.")

        reason = (form.get("reason") or "").strip()
        if not reason:
            raise ValueError("Vul een reden voor de herhaling in.")

        try:
            prepared_at = datetime.strptime(
                form["prepared_at"],
                "%Y-%m-%dT%H:%M"
            )
        except (KeyError, TypeError, ValueError):
            raise ValueError("Voer een geldige startdatum en -tijd in.")

        return stages, reason, prepared_at

    def submit_test_result(self, form, operator_id):
        sample_ids = form.getlist("sample_id[]")
        afterstorage_ids = form.getlist("afterstorage_id[]")
        remarks = form.getlist("remark[]")
        day_1s = form.getlist("day_1[]")
        day_7s = form.getlist("day_7[]")
        conditions_tokens = form.getlist("conditions_token[]")

        if not sample_ids:
            raise ValueError("Selecteer minimaal één batch.")
        if any(len(values) != len(sample_ids) for values in (
            afterstorage_ids, remarks, day_1s, day_7s, conditions_tokens
        )):
            raise ValueError("Controleer de ingevoerde resultaten en berekeningen.")

        results = []
        seen_results = set()

        for i in range(len(sample_ids)):
            if sample_ids[i] == "":
                continue

            try:
                sample_id = int(sample_ids[i])
                afterstorage_id = (
                    int(afterstorage_ids[i]) if afterstorage_ids[i] else None
                )
                day_1 = float(day_1s[i])
                day_7 = float(day_7s[i])
            except ValueError:
                raise ValueError("Controleer de ingevoerde resultaten.") from None
            if sample_id <= 0 or (afterstorage_id is not None and afterstorage_id <= 0):
                raise ValueError("Selecteer een geldige batch.")

            result_key = (sample_id, afterstorage_id)
            if result_key in seen_results:
                raise ValueError("Dezelfde batch is meerdere keren geselecteerd!")

            seen_results.add(result_key)

            result = CurabilityTest(
                sample_id=sample_ids[i],
                operator_id=operator_id,
                afterstorage_id=afterstorage_id,
                remark=remarks[i],
                day_1=day_1,
                day_7=day_7,
                conditions_token=conditions_tokens[i],
            )

            results.append(result)

        if not results:
            raise ValueError("Selecteer minimaal één batch.")
        self.repository.add_results(results)

        for result in results:
            get_limit_processing_service().process_test(
                sample_id=int(result.sample_id),
                test_key="curability",
                results={
                    "day_1": result.day_1,
                    "day_7": result.day_7
                },
                test_stage=(
                    "after_storage"
                    if result.afterstorage_id is not None
                    else "initial"
                )
            )

    def get_prep_overview(self):
        samples = self.get_samples_for_prep()
        results = self.repository.get_prep_list()
        preparation_ids = [
            result["curability_preparation_id"]
            for result in results
        ]
        attempt_history = self.repository.get_stage_attempt_history(
            preparation_ids
        )
        history_by_preparation = {}
        for attempt in attempt_history:
            history = history_by_preparation.setdefault(
                attempt["curability_preparation_id"],
                {"24h": [], "7d": []}
            )
            history[attempt["stage"]].append(attempt)

        for result in results:
            result["attempt_history"] = history_by_preparation.get(
                result["curability_preparation_id"],
                {"24h": [], "7d": []}
            )

        return samples, results

    def get_test_overview(self):
        samples = self.repository.get_samples_for_test()
        results = self.repository.get_latest_results()

        return samples, results

    def get_samples_for_prep(self):
        samples = self.repository.get_samples_for_prep()

        return [
            {
                "sample_id": sample["sample_id"],
                "afterstorage_id": sample["afterstorage_id"],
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
                "afterstorage_id": sample["afterstorage_id"],
                "display_name": sample["display_name"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]