

class DashboardService:
    def __init__(self, repository):
        self.repository = repository

    def get_dashboard_context(self):
        data = self.repository.get_dashboard_data()

        return {
            key: value
            for key, value in data.items()
            if value
        }

    def get_after_storage_schedule(self):
        return self.repository.get_after_storage_schedule()

    def place_afterstorage(self, sample_ids, oven_location, remark=""):
        sample_ids = self._parse_afterstorage_ids(sample_ids)
        oven_location = (oven_location or "").strip()

        remark = (remark or "").strip() or None
        self.repository.place_afterstorage_batches(
            sample_ids,
            oven_location,
            remark
        )
        return len(sample_ids)

    def remove_afterstorage(self, afterstorage_ids, remark=""):
        afterstorage_ids = self._parse_afterstorage_ids(afterstorage_ids)
        remark = (remark or "").strip() or None
        self.repository.remove_afterstorage_batches(
            afterstorage_ids,
            remark
        )
        return len(afterstorage_ids)
            
    @staticmethod
    def _parse_afterstorage_ids(raw_ids):
        if not raw_ids:
            raise ValueError("Selecteer minimaal één batch.")

        try:
            ids = [int(value) for value in raw_ids]
        except (TypeError, ValueError):
            raise ValueError("Een of meer geselecteerde batches zijn ongeldig.")

        if any(value <= 0 for value in ids):
            raise ValueError("Een of meer geselecteerde batches zijn ongeldig.")

        if len(ids) != len(set(ids)):
            raise ValueError("Dezelfde batch is meerdere keren geselecteerd.")

        return ids
        