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

    @staticmethod
    def _parse_condition_value(value):
        value = value.strip()
        parts = value.split("±")
        if len(parts) not in (1, 2):
            raise ValueError("Voer een getal in, eventueel met ± en een afwijking.")
        try:
            for part in parts:
                float(part)
        except ValueError:
            raise ValueError(
                "Voer een getal in, eventueel met ± en een afwijking."
            ) from None
        return value

    def submit_test_result(self, form, operator_id):
        sample_ids = form.getlist("sample_id[]")
        afterstorage_ids = form.getlist("afterstorage_id[]")
        remarks = form.getlist("remark[]")
        day_1s = form.getlist("day_1[]")
        temp_day1s = form.getlist("temp_day1[]")
        rh_day1s = form.getlist("rh_day1[]")
        day_7s = form.getlist("day_7[]")
        temp_day7s = form.getlist("temp_day7[]")
        rh_day7s = form.getlist("rh_day7[]")

        results = []
        seen_results = set()

        for i in range(len(sample_ids)):
            if sample_ids[i] == "":
                continue

            sample_id = int(sample_ids[i])
            afterstorage_id = None

            if i < len(afterstorage_ids):
                value = afterstorage_ids[i]

                if value != "":
                    afterstorage_id = value

            result_key = (sample_id, afterstorage_id)
            if result_key in seen_results:
                raise ValueError("Dezelfde batch is meerdere keren geselecteerd!")

            seen_results.add(result_key)

            result = CurabilityTest(
                sample_id=sample_ids[i],
                operator_id=operator_id,
                afterstorage_id=afterstorage_id,
                remark=remarks[i],
                day_1=float(day_1s[i]),
                temp_day1=self._parse_condition_value(temp_day1s[i]),
                rh_day1=self._parse_condition_value(rh_day1s[i]),
                day_7=float(day_7s[i]),
                temp_day7=self._parse_condition_value(temp_day7s[i]),
                rh_day7=self._parse_condition_value(rh_day7s[i])
            )

            results.append(result)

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