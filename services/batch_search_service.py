from datetime import datetime, timedelta


class AmbiguousMixBatchError(ValueError):
    pass


class BatchSearchService:
    TEST_NAMES = {
        1: "Rheology", 2: "Curability", 3: "Hardheid", 4: "Density",
        5: "Tensile", 6: "Adhesion", 7: "EPDM Adhesion",
        8: "Initial Tack", 9: "Huidvorming",
    }
    AFTERSTORAGE_TESTS = {1, 2, 9}
    MEASUREMENT_LABELS = {
        "yield_stress": "Yield stress", "vis_at_1": "Viscositeit @ 1",
        "vis_at_5": "Viscositeit @ 5", "vis_at_10": "Viscositeit @ 10",
        "humidity": "Luchtvochtigheid", "temperature": "Temperatuur",
        "day_1": "24h", "day_7": "7d", "temp_day1": "Temperatuur 24h",
        "rh_day1": "Luchtvochtigheid 24h", "temp_day7": "Temperatuur 7d",
        "rh_day7": "Luchtvochtigheid 7d", "shore_a_1": "Hardheid 1",
        "shore_a_2": "Hardheid 2", "shore_a_3": "Hardheid 3",
        "shore_a_avg": "Gemiddelde hardheid", "vessel_empty": "Leeg vat",
        "vessel_full": "Vol vat", "density_product": "Density",
        "t_50": "T50", "t_100": "T100", "t_max": "Tmax", "e_max": "Emax",
        "area": "Oppervlak", "area_weight": "Oppervlaktegewicht",
        "added_weight": "Toegevoegd gewicht", "initial_tack": "Initial tack",
        "skinformation_time": "Huidvorming", "tack_free_time": "Tack free",
        "temp_skinformation_time": "Temperatuur huidvorming",
        "rh_skinformation_time": "Luchtvochtigheid huidvorming",
        "temp_tack_free_time": "Temperatuur tack free",
        "rh_tack_free_time": "Luchtvochtigheid tack free",
    }

    def __init__(self, repository):
        self.repository = repository

    def search_batch(self, batch_nr):
        mix_batches = self.repository.get_mix_batches(batch_nr)
        if len(mix_batches) > 1:
            raise AmbiguousMixBatchError(
                "Meerdere mix-batches hebben hetzelfde nummer met verschillende "
                "hoofdletters. Neem contact op met de beheerder."
            )

        mix_batch = mix_batches[0] if mix_batches else None

        if mix_batch:
            batches = self.repository.get_batch_group(
                batch_nr, mix_batch_id=mix_batch["mix_batch_id"]
            )
        else:
            batches = self.repository.get_batch_group(batch_nr)

        if not batches:
            if mix_batch:
                return {
                    "batch_nr": mix_batch["batch_nr"],
                    "product_name": mix_batch["product_name"],
                    "mix_batch": mix_batch,
                    "matched_count": 0,
                }, [], [], []
            return None, [], [], []

        sample_ids = [
            batch["sample_id"]
            for batch in batches
        ]

        batch_by_sample = {
            batch["sample_id"]: batch["batch_nr"]
            for batch in batches
        }

        product_ids = {
            batch["product_id"]
            for batch in batches
        }

        required_tests = set()

        for product_id in product_ids:
            required_tests.update(
                self.repository.get_required_tests(
                    product_id
                )
            )

        results = []

        if 1 in required_tests:
            self._add_rheology(
                results,
                sample_ids
            )

        if 8 in required_tests:
            self._add_initial_tack(
                results,
                sample_ids
            )

        if 9 in required_tests:
            self._add_skinformation(
                results,
                sample_ids
            )

        if 4 in required_tests:
            self._add_density(
                results,
                sample_ids
            )

        if 3 in required_tests:
            self._add_shore_a(
                results,
                sample_ids
            )

        if 2 in required_tests:
            self._add_curability(
                results,
                sample_ids
            )

        if 5 in required_tests:
            self._add_tensile(
                results,
                sample_ids
            )

        if 6 in required_tests:
            self._add_adhesion(
                results,
                sample_ids,
                batch_by_sample
            )

        if 7 in required_tests:
            self._add_epdm_adhesion(
                results,
                sample_ids,
                batch_by_sample
            )

        remarks = []

        for batch in batches:
            remark = batch.get("remark")
            if remark:
                remarks.append({
                    "sample_id":
                        batch["sample_id"],

                    "batch_nr":
                        batch["batch_nr"],

                    "remark":
                        remark
                })

        product_names = sorted({
            batch["product_name"]
            for batch in batches
        })

        batch_summary = {
            "sample_id":
                batches[0]["sample_id"],

            "batch_nr":
                batch_nr,

            "prod_date":
                batches[0]["prod_date"],

            "product_id":
                batches[0]["product_id"],

            "product_name":
                " / ".join(product_names),

            "remark":
                None,

            "matched_count":
                len(batches)
        }

        if mix_batch:
            batch_summary["mix_batch"] = mix_batch

        return (
            batch_summary,
            batches,
            results,
            remarks
        )

    def get_workspace(self, batches, results):
        if not batches:
            return {
                "initial": [], "afterstorage": [], "progress": None,
                "due_count": 0, "complete_count": 0, "unknown_count": 0,
                "show_afterstorage": False,
            }

        context = self.repository.get_search_status_context(batches)
        requirements = {
            (row["product_id"], row["test_type_id"]): row["frequency"]
            for row in context["requirements"]
        }
        states = {}
        for row in context["results"]:
            key = (row["sample_id"], row["test_type_id"], row["afterstorage_id"])
            previous = states.get(key, {"has_value": False, "complete": False})
            states[key] = {
                "has_value": previous["has_value"] or bool(row["has_value"]),
                "complete": previous["complete"] or bool(row["complete"]),
            }
        preparations = {}
        for row in context["preparations"]:
            key = (row["sample_id"], row["test_type_id"], row["afterstorage_id"])
            if key not in preparations:
                preparations[key] = dict(row)
            elif row["test_type_id"] == 2:
                preparations[key]["stages_ready"] = (
                    preparations[key]["stages_ready"] or row["stages_ready"]
                )
            elif row["prepared_date"] is not None and (
                preparations[key]["prepared_date"] is None
                or row["prepared_date"] < preparations[key]["prepared_date"]
            ):
                preparations[key]["prepared_date"] = row["prepared_date"]
        stored_by_sample = {}
        for row in context["afterstorage"]:
            stored_by_sample.setdefault(row["sample_id"], []).append(row)

        # Existing result builders retain the established averaging and per-batch adhesion.
        existing_names = {item["test_name"] for item in results}
        recorded_types = {
            row["test_type_id"] for row in context["results"] if row["has_value"]
        }
        sample_ids = [batch["sample_id"] for batch in batches]
        batch_by_sample = {batch["sample_id"]: batch["batch_nr"] for batch in batches}
        partial_keys = {
            key for key, state in states.items()
            if state["has_value"] and not state["complete"]
        }
        partial_measurements = {}
        if partial_keys:
            partial_rows = self.repository.get_partial_measurements(
                sample_ids, {key[1] for key in partial_keys}
            )
            for row in partial_rows:
                key = (row["sample_id"], row["test_type_id"], row["afterstorage_id"])
                if key not in partial_keys:
                    continue
                values = [
                    (label, row[field]) for field, label in self.MEASUREMENT_LABELS.items()
                    if field in row and row[field] is not None
                    and (not isinstance(row[field], str) or row[field].strip())
                ]
                if values:
                    partial_measurements.setdefault(key, []).append({
                        "specimen_no": row.get("specimen_no"), "values": values,
                    })
        builders = {
            1: self._add_rheology, 2: self._add_curability, 3: self._add_shore_a,
            4: self._add_density, 5: self._add_tensile, 8: self._add_initial_tack,
            9: self._add_skinformation,
        }
        for test_id in recorded_types:
            name = self.TEST_NAMES.get(test_id)
            if not name or any(
                item == name or item.startswith(name + " (") or item.startswith(name + " - ")
                for item in existing_names
            ):
                continue
            if test_id == 6:
                self._add_adhesion(results, sample_ids, batch_by_sample)
            elif test_id == 7:
                self._add_epdm_adhesion(results, sample_ids, batch_by_sample)
            else:
                builders[test_id](results, sample_ids)

        today = context["today"]
        if isinstance(today, datetime):
            today = today.date()
        initial = {test_id: [] for test_id in self.TEST_NAMES}
        after = {test_id: [] for test_id in self.AFTERSTORAGE_TESTS}
        due_count = complete_count = unknown_count = 0
        show_afterstorage = False

        for batch in batches:
            sample_id = batch["sample_id"]
            product_id = batch["product_id"]
            sequence = batch["batch_sequence"]
            updated = batch["use_updated_test_eligibility"]
            batch["search_statuses"] = []
            unknown_count += sum(
                1 for requirement in context["requirements"]
                if requirement["product_id"] == product_id
                and requirement["test_type_id"] not in self.TEST_NAMES
            )
            storage_rows = stored_by_sample.get(sample_id, [])
            if batch["after_storage_required"] or storage_rows:
                show_afterstorage = True
            for test_id, name in self.TEST_NAMES.items():
                required = (product_id, test_id) in requirements
                frequency = requirements.get((product_id, test_id))
                due = self._test_due(test_id, sequence, updated, required, frequency)
                state = states.get((sample_id, test_id, None), {})
                if due is None:
                    unknown_count += 1
                elif due:
                    due_count += 1
                    if state.get("complete"):
                        complete_count += 1
                if due is not False or state.get("has_value"):
                    status = self._search_status(
                        due, state, batch, today,
                        preparations.get((sample_id, test_id, None)),
                    )
                    item = {
                        "batch_nr": batch["batch_nr"], "status": status, "due": due,
                        "details": partial_measurements.get((sample_id, test_id, None), []),
                    }
                    initial[test_id].append(item)
                    batch["search_statuses"].append({"name": name, **item})

                if test_id not in self.AFTERSTORAGE_TESTS:
                    continue
                candidates = storage_rows or (
                    [{"afterstorage_id": None, "removed_from_oven": None}]
                    if batch["after_storage_required"] else []
                )
                for storage in candidates:
                    storage_id = storage["afterstorage_id"]
                    after_state = (
                        states.get((sample_id, test_id, storage_id), {})
                        if storage_id is not None else {}
                    )
                    after_due = self._test_due(
                        test_id, sequence, updated, required, frequency, afterstorage=True,
                    )
                    if after_due is not False or after_state.get("has_value"):
                        status = self._search_status(
                            after_due, after_state, batch, today,
                            preparations.get((sample_id, test_id, storage_id)),
                            afterstorage=storage,
                        )
                        after[test_id].append({
                            "batch_nr": batch["batch_nr"], "status": status,
                            "due": after_due, "afterstorage_id": storage_id,
                            "details": partial_measurements.get((sample_id, test_id, storage_id), []),
                        })

        def cards(groups, is_afterstorage):
            output = []
            for test_id, statuses in groups.items():
                if not statuses:
                    continue
                name = self.TEST_NAMES[test_id]
                matching = []
                for result in results:
                    result_name = result["test_name"]
                    is_after = result_name.endswith("(after storage)") or result_name.endswith("(na opslag)")
                    if is_after != is_afterstorage:
                        continue
                    if (
                        result_name == name or result_name.startswith(name + " (")
                        or result_name.startswith(name + " - ")
                    ):
                        if result["values"] == {"Status": "No result recorded"} and any(
                            status["details"] for status in statuses
                        ):
                            continue
                        matching.append(result)
                output.append({"name": name, "test_id": test_id, "statuses": statuses, "results": matching})
            return output

        return {
            "initial": cards(initial, False),
            "afterstorage": cards(after, True),
            "progress": round(100 * complete_count / due_count) if due_count and not unknown_count else None,
            "due_count": due_count,
            "complete_count": complete_count,
            "unknown_count": unknown_count,
            "show_afterstorage": show_afterstorage or any(after.values()),
        }

    @staticmethod
    def _test_due(test_id, sequence, updated, required, frequency, afterstorage=False):
        if afterstorage and test_id == 9 and updated is False:
            return True
        if not required:
            return False
        if updated not in (True, False) or not isinstance(sequence, int) or sequence < 1:
            return None
        if not isinstance(frequency, int) or frequency < 1:
            return None
        if afterstorage and not updated:
            return True
        first_batch_due = updated or test_id in {2, 3, 4, 6, 7}
        return sequence % frequency == 0 or (sequence == 1 and first_batch_due)

    @staticmethod
    def _search_status(due, state, batch, today, preparation, afterstorage=None):
        if state.get("complete"):
            return "Geregistreerd" if due else (
                "Geregistreerd (vereiste onbekend)" if due is None else "Geregistreerd (niet vereist)"
            )
        if state.get("has_value"):
            return "Gedeeltelijk" if due else (
                "Gedeeltelijk (vereiste onbekend)" if due is None else "Gedeeltelijk (niet vereist)"
            )
        if due is None:
            return "Instellingen controleren"
        if afterstorage is not None and not afterstorage["removed_from_oven"]:
            return "Gepland"
        prod_date = batch["prod_date"]
        if isinstance(prod_date, datetime):
            prod_date = prod_date.date()
        if prod_date is None or today is None:
            return "Instellingen controleren"
        if afterstorage is None and prod_date > today - timedelta(days=7):
            return "Gepland"
        if preparation:
            if preparation["test_type_id"] == 2 and not preparation["stages_ready"]:
                return "Gepland"
            prepared_date = preparation["prepared_date"]
            if isinstance(prepared_date, datetime):
                prepared_date = prepared_date.date()
            if preparation["test_type_id"] in {3, 5, 6, 7} and (
                prepared_date is None or prepared_date > today - timedelta(days=7)
            ):
                return "Gepland"
        return "Nog geen resultaat"

    def _average_rows(
        self,
        rows,
        fields
    ):
        averages = {}

        for field in fields:
            values = []
            for row in rows:
                value = row.get(field)

                if value is None:
                    continue

                try:
                    values.append(
                        float(value)
                    )

                except (TypeError, ValueError):
                    continue

            if values:
                averages[field] = round(
                    sum(values) / len(values),
                    3
                )

            else:
                averages[field] = None

        return averages

    def _contains_result(self, values):
        return any(
            value is not None
            for value in values.values()
        )

    def _result(
        self,
        test_name,
        values
    ):
        return {
            "test_name": test_name,
            "operator": "",
            "test_date": "",
            "values": values
        }


    def _no_result(self, test_name):
        return {
            "test_name": test_name,
            "operator": "",
            "test_date": "",
            "values": {
                "Status": "No result recorded"
            }
        }

    def _add_rheology(
        self,
        results,
        sample_ids
    ):

        normal_rows = self.repository.get_rheology(
            sample_ids,
            afterstorage=False
        )

        as_rows = self.repository.get_rheology(
            sample_ids,
            afterstorage=True
        )


        normal = self._average_rows(
            normal_rows,
            [
                "yield_stress",
                "vis_at_1",
                "vis_at_5",
                "vis_at_10",
                "humidity"
            ]
        )

        afterstorage = self._average_rows(
            as_rows,
            [
                "yield_stress",
                "vis_at_1",
                "vis_at_5",
                "vis_at_10",
                "humidity"
            ]
        )

        if self._contains_result(normal):

            results.append(
                self._result(
                    "Rheology",
                    {
                        "Yield stress": normal["yield_stress"],
                        "Viscositeit @ 1": normal["vis_at_1"],
                        "Viscositeit @ 5": normal["vis_at_5"],
                        "Viscositeit @ 10": normal["vis_at_10"],
                        "Luchtvochtigheid": normal["humidity"]
                    }
                )
            )

        if self._contains_result(afterstorage):
            results.append(
                self._result(
                    "Rheology (after storage)",
                    {
                        "Yield stress": afterstorage["yield_stress"],
                        "Viscositeit @ 1": afterstorage["vis_at_1"],
                        "Viscositeit @ 5": afterstorage["vis_at_5"],
                        "Viscositeit @ 10": afterstorage["vis_at_10"],
                        "Luchtvochtigheid": afterstorage["humidity"]
                    }
                )
            )

        if (
            not self._contains_result(normal)
            and
            not self._contains_result(afterstorage)
        ):
            results.append(
                self._no_result(
                    "Rheology"
                )
            )

    def _add_initial_tack(
        self,
        results,
        sample_ids
    ):

        rows = self.repository.get_initial_tack(
            sample_ids
        )

        averages = self._average_rows(
            rows,
            [
                "initial_tack",
                "humidity"
            ]
        )

        if not self._contains_result(averages):
            results.append(
                self._no_result(
                    "Initial Tack"
                )
            )
            return

        results.append(
            self._result(
                "Initial Tack",
                {
                    "Initial tack": averages["initial_tack"],
                    "Luchtvochtigheid": averages["humidity"]
                }
            )
        )

    def _add_skinformation(
        self,
        results,
        sample_ids
    ):

        normal_rows = (
            self.repository.get_skinformation(
                sample_ids,
                afterstorage=False
            )
        )

        as_rows = (
            self.repository.get_skinformation(
                sample_ids,
                afterstorage=True
            )
        )

        normal = self._average_rows(
            normal_rows,
            [
                "tack_free_time",
                "skinformation_time"
            ]
        )

        afterstorage = self._average_rows(
            as_rows,
            [
                "tack_free_time",
                "skinformation_time"
            ]
        )

        if self._contains_result(normal):

            results.append(
                self._result(
                    "Huidvorming",
                    {
                        "Tack free":
                            normal["tack_free_time"],

                        "Huidvorming":
                            normal["skinformation_time"]
                    }
                )
            )

        if self._contains_result(afterstorage):
            results.append(
                self._result(
                    "Huidvorming (na opslag)",
                    {
                        "Tack free":
                            afterstorage["tack_free_time"],

                        "Huidvorming":
                            afterstorage[
                                "skinformation_time"
                            ]
                    }
                )
            )

        if (
            not self._contains_result(normal)
            and
            not self._contains_result(afterstorage)
        ):
            results.append(
                self._no_result(
                    "Huidvorming"
                )
            )

    def _add_density(
        self,
        results,
        sample_ids
    ):

        rows = self.repository.get_density(
            sample_ids
        )

        averages = self._average_rows(
            rows,
            ["density_product"]
        )

        if not self._contains_result(averages):
            results.append(
                self._no_result(
                    "Density"
                )
            )
            return

        results.append(
            self._result(
                "Density",
                {
                    "Density": averages["density_product"]
                }
            )
        )

    def _add_shore_a(
        self,
        results,
        sample_ids
    ):

        rows = self.repository.get_shore_a(
            sample_ids
        )

        averages = self._average_rows(
            rows,
            [
                "shore_a_avg",
                "temperature",
                "humidity"
            ]
        )

        if not self._contains_result(averages):
            results.append(
                self._no_result(
                    "Hardheid"
                )
            )
            return

        results.append(
            self._result(
                "Hardheid",
                {
                    "Average": averages["shore_a_avg"],
                    "Temperatuur": averages["temperature"],
                    "Luchtvochtigheid": averages["humidity"]
                }
            )
        )

    def _add_curability(
        self,
        results,
        sample_ids
    ):

        normal_rows = self.repository.get_curability(
            sample_ids,
            afterstorage=False
        )

        as_rows = self.repository.get_curability(
            sample_ids,
            afterstorage=True
        )

        normal = self._average_rows(
            normal_rows,
            [
                "day_1",
                "day_7"
            ]
        )

        afterstorage = self._average_rows(
            as_rows,
            [
                "day_1",
                "day_7"
            ]
        )

        if self._contains_result(normal):
            results.append(
                self._result(
                    "Curability",
                    {
                        "24h": normal["day_1"],
                        "7d": normal["day_7"]
                    }
                )
            )

        if self._contains_result(afterstorage):

            results.append(
                self._result(
                    "Curability (after storage)",
                    {
                        "24h": afterstorage["day_1"],
                        "7d": afterstorage["day_7"]
                    }
                )
            )

        if (
            not self._contains_result(normal)
            and
            not self._contains_result(afterstorage)
        ):
            results.append(
                self._no_result(
                    "Curability"
                )
            )

    def _add_tensile(
        self,
        results,
        sample_ids
    ):

        sample_averages = (
            self.repository
            .get_tensile_sample_averages(
                sample_ids
            )
        )

        averages = self._average_rows(
            sample_averages,
            [
                "t_50",
                "t_100",
                "t_max",
                "e_max"
            ]
        )

        if not self._contains_result(averages):
            results.append(
                self._no_result(
                    "Tensile"
                )
            )
            return

        results.append(
            self._result(
                "Tensile",
                {
                    "T50": averages["t_50"],
                    "T100": averages["t_100"],
                    "Tmax": averages["t_max"],
                    "Emax": averages["e_max"]
                }
            )
        )

    def _add_adhesion(
        self,
        results,
        sample_ids,
        batch_by_sample
    ):

        rows = self.repository.get_adhesion(
            sample_ids
        )

        if not rows:
            results.append(
                self._no_result(
                    "Adhesion"
                )
            )
            return

        for row in rows:
            batch_nr = batch_by_sample.get(
                row["sample_id"],
                ""
            )

            results.append(
                self._result(
                    f"Adhesion - {batch_nr}",
                    {
                        "Rubber":row["rubber"],
                        "Copper": row["copper"],
                        "Wood": row["wood"],
                        "Aluminium": row["aluminium"],
                        "Aluminium Anod.": row["aluminium_anod"],
                        "Lead": row["lead"],
                        "RVS": row["rvs"],
                        "Concrete": row["concrete"],
                        "Glass": row["glass"],
                        "PVC": row["pvc"],
                        "PMMA": row["pmma"],
                        "PC": row["pc"]
                    }
                )
            )

    def _add_epdm_adhesion(
        self,
        results,
        sample_ids,
        batch_by_sample
    ):

        rows = self.repository.get_epdm_adhesion(
            sample_ids
        )

        if not rows:
            results.append(
                self._no_result(
                    "EPDM Adhesion"
                )
            )
            return

        for row in rows:
            batch_nr = batch_by_sample.get(
                row["sample_id"],
                ""
            )

            results.append(
                self._result(
                    f"EPDM Adhesion - {batch_nr}",
                    {
                        "Eu-EPDM": row["europees"],
                        "TRC-EPDM": row["trc"],
                        "CL-EPDM": row["carlisle"],
                        "Rubber": row["rubber"],
                        "Copper": row["copper"],
                        "Wood": row["wood"],
                        "Aluminium": row["aluminium"],
                        "Aluminium Anod.": row["aluminium_anod"],
                        "Lead": row["lead"],
                        "RVS": row["rvs"],
                        "Concrete": row["concrete"],
                        "Glass": row["glass"],
                        "PVC": row["pvc"],
                        "PMMA": row["pmma"],
                        "PC": row["pc"]
                    }
                )
            )