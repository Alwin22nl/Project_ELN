from datetime import datetime
from math import isfinite

from models.tensile import TensilePrep, TensileMeasure, TensileTest
from services.limit_processing_service import get_limit_processing_service

class TensileService:
    def __init__(self, repository):
        self.repository = repository

    def submit_prep_results(self, form, operator_id):
        raw_sample_ids = form.getlist("sample_id[]")
        if not raw_sample_ids:
            raise ValueError("Selecteer minimaal één batch.")

        try:
            sample_ids = [int(value) for value in raw_sample_ids]
            prepared_date = datetime.strptime(
                form["prepared_date"],
                "%Y-%m-%dT%H:%M"
            )
        except (KeyError, TypeError, ValueError):
            raise ValueError(
                "Selecteer geldige batches en voer een geldige datum en tijd in."
            )

        if len(sample_ids) != len(set(sample_ids)):
            raise ValueError("Dezelfde batch is meerdere keren geselecteerd.")

        remark = form.get("remark", "")
        results = [
            TensilePrep(
                sample_id=str(sample_id),
                operator_id=operator_id,
                remark=remark,
                prepared_date=prepared_date,
            )
            for sample_id in sample_ids
        ]
        self.repository.add_prep_results(results)
        return len(results)

    def submit_measurements(self, form):

        sample_id = form["sample_id"]
        specimen_numbers = form.getlist("specimen_no[]")

        width_1 = form.getlist("width_1[]")
        width_2 = form.getlist("width_2[]")
        width_3 = form.getlist("width_3[]")

        thickness_1 = form.getlist("thickness_1[]")
        thickness_2 = form.getlist("thickness_2[]")
        thickness_3 = form.getlist("thickness_3[]")

        if self.repository.tensile_measure_exists(sample_id):
            raise ValueError("Deze batch is al gemeten!")

        specimens = []

        for i in range(len(specimen_numbers)):
            
            specimen = TensileMeasure(
                sample_id=sample_id,
                specimen_no=int(specimen_numbers[i]),

                width_1=float(width_1[i]),
                width_2=float(width_2[i]),
                width_3=float(width_3[i]),


                thickness_1=float(thickness_1[i]),
                thickness_2=float(thickness_2[i]),
                thickness_3=float(thickness_3[i]),
            )

            specimens.append(specimen)

        self.repository.add_specimens(specimens)

    def submit_test_result(self, form, operator_id):
        sample_id = form.get("sample_id", "")
        specimen_ids = form.getlist("specimen_id[]")
        remarks = form.getlist("remark[]")

        t_50s = form.getlist("t_50[]")
        t_100s = form.getlist("t_100[]")
        t_maxs = form.getlist("t_max[]")
        e_maxs = form.getlist("e_max[]")

        if not sample_id or not specimen_ids:
            raise ValueError("Selecteer een batch met proefstukken.")
        if any(len(values) != len(specimen_ids) for values in (
            t_50s, t_100s, t_maxs, e_maxs
        )):
            raise ValueError("De meetwaarden komen niet overeen met de proefstukken.")

        def parse_measurement(value: str, name: str) -> float:
            value = value.strip()
            if not value:
                raise ValueError(f"{name} is verplicht voor elk proefstuk.")
            try:
                number = float(value)
            except ValueError:
                raise ValueError(f"Voer een geldige waarde in voor {name}.") from None
            if not isfinite(number):
                raise ValueError(f"Voer een geldige waarde in voor {name}.")
            return number

        if self.repository.tensile_test_exists(sample_id):
            raise ValueError("Resultaat voor deze batch bestaat al!")

        results = []

        for i in range(len(specimen_ids)):

            result = TensileTest(
                specimen_id=int(specimen_ids[i]),
                remark=remarks[i] if i < len(remarks) else "",

                t_50=parse_measurement(t_50s[i], "T50") if t_50s[i].strip() else None,
                t_100=parse_measurement(t_100s[i], "T100") if t_100s[i].strip() else None,
                t_max=parse_measurement(t_maxs[i], "T max"),
                e_max=parse_measurement(e_maxs[i], "E max")
            )

            results.append(result)

        self.repository.complete_test(
            sample_id,
            operator_id,
            results
        )
        get_limit_processing_service().process_tensile(
            sample_id=int(sample_id),
            specimens=[
                {
                    "remark": result.remark,
                    "t_50": result.t_50,
                    "t_100": result.t_100,
                    "t_max": result.t_max,
                    "e_max": result.e_max
                }
                for result in results
            ]
        )

    def get_prep_overview(self):
        samples = self.repository.get_samples_for_prep()
        prepared = self.repository.get_prep_list()

        return samples, prepared

    def get_test_overview(self):
        batches = self.repository.get_samples_for_test()
        results = self.repository.get_latest_results()

        return batches, results

    def get_samples_for_prep(self):
        samples = self.repository.get_samples_for_prep()

        return [
            {
                "sample_id": sample["sample_id"],
                "batch_nr": sample["batch_nr"]
            }
            for sample in samples
        ]

    def get_samples_for_measurement(self):
        samples = self.repository.get_samples_for_measurement()

        return [
            {
                "sample_id": sample["sample_id"],
                "batch_nr": sample["batch_nr"],
                "product_name": sample["product_name"] 
            }
            for sample in samples
        ]

    def get_samples_for_test(self):
        samples = self.repository.get_samples_for_test()

        return [
            {
                "sample_id": sample["sample_id"],
                "batch_nr": sample["batch_nr"],
                "product_name": sample["product_name"]
            }
            for sample in samples
        ]

    def get_tensile_specimens(self, sample_id):
        specimens = self.repository.get_tensile_specimens(sample_id)

        return [
            {
                "specimen_id": specimen["specimen_id"],
                "specimen_no": specimen["specimen_no"],
                "width_avg": specimen["width_avg"],
                "thickness_avg": specimen["thickness_avg"]
            }
            for specimen in specimens
        ]