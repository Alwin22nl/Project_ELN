from models.skinformation import SkinformationResult
from services.limit_processing_service import get_limit_processing_service

class SkinformationService:
    def __init__(self, repository):
        self.repository = repository

    @staticmethod
    def _parse_draft_id(value):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise ValueError("Het concept-id is ongeldig.")
        if isinstance(value, str) and not value.isdigit():
            raise ValueError("Het concept-id is ongeldig.")

        draft_id = int(value)
        if draft_id <= 0:
            raise ValueError("Het concept-id is ongeldig.")
        return draft_id

    def get_or_create_draft(self, operator_id):
        return self.repository.get_or_create_draft(operator_id)

    def has_active_draft(self, operator_id):
        return self.repository.has_active_draft(operator_id)

    def save_draft(self, draft_id, rows, operator_id):
        draft_id = self._parse_draft_id(draft_id)

        if not isinstance(rows, list):
            raise ValueError("De conceptgegevens zijn ongeldig.")

        allowed_fields = {
            "sample_id",
            "afterstorage_id",
            "display_name",
            "remark",
            "skinformation_time",
            "temp_skinformation_time",
            "rh_skinformation_time",
            "tack_free_time",
            "temp_tack_free_time",
            "rh_tack_free_time"
        }
        normalized_rows = []
        for row in rows:
            if not isinstance(row, dict) or set(row) - allowed_fields:
                raise ValueError("Een conceptregel heeft een ongeldig formaat.")

            normalized = {}
            for field in allowed_fields:
                value = row.get(field, "")
                if value is None:
                    value = ""
                if isinstance(value, (dict, list, bool)):
                    raise ValueError("Een conceptwaarde heeft een ongeldig formaat.")
                normalized[field] = str(value)

            for field in ("sample_id", "afterstorage_id"):
                if normalized[field] and not normalized[field].isdigit():
                    raise ValueError("Een geselecteerde batch is ongeldig.")

            if any(
                normalized[field]
                for field in allowed_fields - {"display_name"}
            ):
                normalized_rows.append(normalized)

        return self.repository.save_draft(
            draft_id,
            operator_id,
            normalized_rows
        )

    def update_draft_timer(self, draft_id, action, operator_id):
        draft_id = self._parse_draft_id(draft_id)
        if not isinstance(action, str) or action not in {
            "start",
            "stop",
            "reset"
        }:
            raise ValueError("Selecteer een geldige timeractie.")

        return self.repository.update_draft_timer(
            draft_id,
            operator_id,
            action
        )

    def submit_result(self, form, operator_id, draft_id=None):
            if draft_id not in (None, ""):
                draft_id = self._parse_draft_id(draft_id)
            else:
                draft_id = None
            
            sample_ids = form.getlist("sample_id[]")
            afterstorage_ids = form.getlist("afterstorage_id[]")
            remarks = form.getlist("remark[]")
            skin_times = form.getlist("skinformation_time[]")
            skin_temps = form.getlist("temp_skinformation_time[]")
            skin_rhs = form.getlist("rh_skinformation_time[]")
            tack_times = form.getlist("tack_free_time[]")
            tack_temps = form.getlist("temp_tack_free_time[]")
            tack_rhs = form.getlist("rh_tack_free_time[]")

            results = []
            seen_results = set()
            available_keys = {
                (
                    str(sample["sample_id"]),
                    str(sample["afterstorage_id"] or "")
                )
                for sample in self.repository.get_available_samples()
            }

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
                    raise ValueError("Dezelfde batch is meerdere keren geselecteerd")

                seen_results.add(result_key)

                if (
                    str(sample_id),
                    str(afterstorage_id or "")
                ) not in available_keys:
                    raise ValueError(
                        "Een of meer geselecteerde batches zijn niet meer "
                        "beschikbaar. Controleer het concept."
                    )

                if self.repository.skinformation_exists(sample_id, afterstorage_id):
                    raise ValueError("Resultaten voor (1 of meerdere ) batch bestaan al!")

                result = SkinformationResult(
                    sample_id=sample_ids[i],
                    operator_id=operator_id,
                    afterstorage_id=afterstorage_id,
                    remark=remarks[i],
                    skinformation_time=skin_times[i],
                    temp_skinformation_time=skin_temps[i],
                    rh_skinformation_time=skin_rhs[i],
                    tack_free_time=tack_times[i],
                    temp_tack_free_time=tack_temps[i],
                    rh_tack_free_time=tack_rhs[i]
                )

                results.append(result)
            
            if not results:
                raise ValueError("Selecteer minimaal één batch om op te slaan.")

            if draft_id:
                self.repository.add_results(
                    results,
                    draft_id=draft_id,
                    operator_id=operator_id
                )
            else:
                self.repository.add_results(results)

            for result in results:
                get_limit_processing_service().process_test(
                    sample_id=int(result.sample_id),
                    test_key="skinformation",
                    results={
                        "skinformation_time": result.skinformation_time,
                        "tack_free_time": result.tack_free_time
                    },
                    test_stage=(
                        "after_storage"
                        if result.afterstorage_id is not None
                        else "initial"
                    )
                )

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