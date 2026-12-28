from database import get_connection, get_dict_cursor


class BatchSearchRepository:

    def get_mix_batches(self, batch_nr):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    mix_batches.mix_batch_id,
                    mix_batches.batch_nr,
                    mix_batches.mix_date,
                    mix_batches.product_id,
                    mix_batches.initial_weight_kg,
                    mix_batches.initial_weight_expression,
                    mix_batches.moisture_ppm,
                    mix_batches.remark,
                    products.product_name
                FROM mix_batches
                JOIN products
                    ON products.product_id = mix_batches.product_id
                WHERE LOWER(mix_batches.batch_nr) = LOWER(%s)
                LIMIT 2
                """,
                (batch_nr,)
            )
            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_batch_group(self, batch_nr, mix_batch_id=None):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        if mix_batch_id is None:
            condition = """
                samples.batch_nr ILIKE %s
                OR samples.batch_nr ILIKE %s
            """
            parameters = (batch_nr, f"{batch_nr} %")
        else:
            condition = "samples.mix_batch_id = %s"
            parameters = (mix_batch_id,)

        try:
            cursor.execute(
                f"""
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    samples.product_id,
                    samples.batch_sequence,
                    samples.use_updated_test_eligibility,
                    samples.after_storage_required,
                    products.product_name,
                    samples.remark
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                WHERE
                    {condition}
                ORDER BY
                    samples.prod_date,
                    samples.sample_id
                """,
                parameters
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_search_status_context(self, batches):
        sample_ids = [batch["sample_id"] for batch in batches]
        product_ids = list({batch["product_id"] for batch in batches})
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute("SELECT CURRENT_DATE AS today")
            today = cursor.fetchone()["today"]
            cursor.execute(
                """
                SELECT product_id, test_type_id, frequency
                FROM product_test_requirements
                WHERE product_id = ANY(%s)
                """,
                (product_ids,),
            )
            requirements = cursor.fetchall()
            cursor.execute(
                """
                SELECT sample_id, afterstorage_id, placed_in_oven_at, removed_from_oven
                FROM after_storage
                WHERE sample_id = ANY(%s)
                ORDER BY afterstorage_id
                """,
                (sample_ids,),
            )
            afterstorage = cursor.fetchall()
            cursor.execute(
                """
                SELECT sample_id, 1 AS test_type_id, afterstorage_id,
                    (yield_stress IS NOT NULL OR vis_at_1 IS NOT NULL OR vis_at_5 IS NOT NULL OR vis_at_10 IS NOT NULL OR humidity IS NOT NULL) AS has_value,
                    (yield_stress IS NOT NULL AND vis_at_1 IS NOT NULL AND vis_at_5 IS NOT NULL AND vis_at_10 IS NOT NULL AND humidity IS NOT NULL) AS complete
                FROM rheology WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 2, afterstorage_id,
                    (day_1 IS NOT NULL OR day_7 IS NOT NULL OR NULLIF(TRIM(temp_day1), '') IS NOT NULL OR NULLIF(TRIM(rh_day1), '') IS NOT NULL OR NULLIF(TRIM(temp_day7), '') IS NOT NULL OR NULLIF(TRIM(rh_day7), '') IS NOT NULL),
                    (day_1 IS NOT NULL AND day_7 IS NOT NULL AND NULLIF(TRIM(temp_day1), '') IS NOT NULL AND NULLIF(TRIM(rh_day1), '') IS NOT NULL AND NULLIF(TRIM(temp_day7), '') IS NOT NULL AND NULLIF(TRIM(rh_day7), '') IS NOT NULL)
                FROM curability WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 3, NULL,
                    (shore_a_1 IS NOT NULL OR shore_a_2 IS NOT NULL OR shore_a_3 IS NOT NULL OR shore_a_avg IS NOT NULL OR temperature IS NOT NULL OR humidity IS NOT NULL),
                    (shore_a_1 IS NOT NULL AND shore_a_2 IS NOT NULL AND shore_a_3 IS NOT NULL AND temperature IS NOT NULL AND humidity IS NOT NULL)
                FROM shore_a WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 4, NULL,
                    (density_product IS NOT NULL OR vessel_empty IS NOT NULL OR vessel_full IS NOT NULL),
                    (density_product IS NOT NULL AND vessel_empty IS NOT NULL AND vessel_full IS NOT NULL)
                FROM density WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT s.sample_id, 5, NULL,
                    (COUNT(ts.t_max) > 0 OR COUNT(ts.e_max) > 0 OR COUNT(ts.t_50) > 0 OR COUNT(ts.t_100) > 0),
                    (COUNT(DISTINCT ts.specimen_no) = 4
                     AND COUNT(DISTINCT CASE WHEN ts.t_max IS NOT NULL AND ts.e_max IS NOT NULL THEN ts.specimen_id END) = 4
                     AND COUNT(DISTINCT t.sample_id) > 0)
                FROM samples s
                LEFT JOIN tensile_specimen ts ON ts.sample_id = s.sample_id
                LEFT JOIN tensile_strength t ON t.sample_id = s.sample_id
                WHERE s.sample_id = ANY(%s)
                GROUP BY s.sample_id
                UNION ALL
                SELECT sample_id, 6, NULL,
                    (rubber IS NOT NULL OR copper IS NOT NULL OR wood IS NOT NULL OR aluminium IS NOT NULL OR aluminium_anod IS NOT NULL OR lead IS NOT NULL OR rvs IS NOT NULL OR concrete IS NOT NULL OR glass IS NOT NULL OR pvc IS NOT NULL OR pmma IS NOT NULL OR pc IS NOT NULL),
                    (rubber IS NOT NULL OR copper IS NOT NULL OR wood IS NOT NULL OR aluminium IS NOT NULL OR aluminium_anod IS NOT NULL OR lead IS NOT NULL OR rvs IS NOT NULL OR concrete IS NOT NULL OR glass IS NOT NULL OR pvc IS NOT NULL OR pmma IS NOT NULL OR pc IS NOT NULL)
                FROM adhesion WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 7, NULL,
                    (europees IS NOT NULL OR trc IS NOT NULL OR carlisle IS NOT NULL OR rubber IS NOT NULL OR copper IS NOT NULL OR wood IS NOT NULL OR aluminium IS NOT NULL OR aluminium_anod IS NOT NULL OR lead IS NOT NULL OR rvs IS NOT NULL OR concrete IS NOT NULL OR glass IS NOT NULL OR pvc IS NOT NULL OR pmma IS NOT NULL OR pc IS NOT NULL),
                    (europees IS NOT NULL OR trc IS NOT NULL OR carlisle IS NOT NULL OR rubber IS NOT NULL OR copper IS NOT NULL OR wood IS NOT NULL OR aluminium IS NOT NULL OR aluminium_anod IS NOT NULL OR lead IS NOT NULL OR rvs IS NOT NULL OR concrete IS NOT NULL OR glass IS NOT NULL OR pvc IS NOT NULL OR pmma IS NOT NULL OR pc IS NOT NULL)
                FROM epdm_adhesion WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 8, NULL,
                    (initial_tack IS NOT NULL OR area IS NOT NULL OR area_weight IS NOT NULL OR added_weight IS NOT NULL OR humidity IS NOT NULL),
                    (initial_tack IS NOT NULL AND area IS NOT NULL AND area_weight IS NOT NULL AND added_weight IS NOT NULL AND humidity IS NOT NULL)
                FROM initial_tack WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 9, afterstorage_id,
                    (skinformation_time IS NOT NULL OR tack_free_time IS NOT NULL OR temp_skinformation_time IS NOT NULL OR rh_skinformation_time IS NOT NULL OR temp_tack_free_time IS NOT NULL OR rh_tack_free_time IS NOT NULL),
                    (skinformation_time IS NOT NULL AND temp_skinformation_time IS NOT NULL AND rh_skinformation_time IS NOT NULL AND tack_free_time IS NOT NULL AND temp_tack_free_time IS NOT NULL AND rh_tack_free_time IS NOT NULL)
                FROM skinformation WHERE sample_id = ANY(%s)
                """,
                tuple([sample_ids] * 9),
            )
            results = cursor.fetchall()
            cursor.execute(
                """
                SELECT sample_id, 3 AS test_type_id, NULL::integer AS afterstorage_id, prepared_date, NULL::boolean AS stages_ready
                FROM shore_a_preparation WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 5, NULL, prepared_date, NULL
                FROM tensile_strength_preparation WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 6, NULL, prepared_date, NULL
                FROM adhesion_preparation WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT sample_id, 7, NULL, prepared_date, NULL
                FROM epdm_adhesion_preparation WHERE sample_id = ANY(%s)
                UNION ALL
                SELECT cp.sample_id, 2, cp.afterstorage_id, cp.prepared_date,
                    (EXISTS (
                        SELECT 1 FROM curability_stage_attempt a
                        WHERE a.curability_preparation_id = cp.curability_preparation_id
                        AND a.stage = '24h' AND a.failed_at IS NULL
                        AND a.discarded_at IS NULL AND a.removed_at IS NOT NULL
                    ) AND EXISTS (
                        SELECT 1 FROM curability_stage_attempt a
                        WHERE a.curability_preparation_id = cp.curability_preparation_id
                        AND a.stage = '7d' AND a.failed_at IS NULL
                        AND a.discarded_at IS NULL AND a.removed_at IS NOT NULL
                    ))
                FROM curability_preparation cp WHERE cp.sample_id = ANY(%s)
                """,
                tuple([sample_ids] * 5),
            )
            preparations = cursor.fetchall()
            return {
                "today": today,
                "requirements": requirements,
                "afterstorage": afterstorage,
                "results": results,
                "preparations": preparations,
            }
        finally:
            cursor.close()
            connection.close()

    def get_partial_measurements(self, sample_ids, test_ids):
        definitions = {
            1: ("rheology", True, ("yield_stress", "vis_at_1", "vis_at_5", "vis_at_10", "humidity")),
            2: ("curability", True, ("day_1", "day_7", "temp_day1", "rh_day1", "temp_day7", "rh_day7")),
            3: ("shore_a", False, ("shore_a_1", "shore_a_2", "shore_a_3", "shore_a_avg", "temperature", "humidity")),
            4: ("density", False, ("vessel_empty", "vessel_full", "density_product")),
            5: ("tensile_specimen", False, ("specimen_no", "t_50", "t_100", "t_max", "e_max")),
            8: ("initial_tack", False, ("area", "area_weight", "added_weight", "initial_tack", "humidity")),
            9: ("skinformation", True, ("skinformation_time", "temp_skinformation_time", "rh_skinformation_time", "tack_free_time", "temp_tack_free_time", "rh_tack_free_time")),
        }
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            results = []
            for test_id in sorted(test_ids):
                if test_id not in definitions:
                    continue
                table, has_afterstorage, fields = definitions[test_id]
                storage_column = "afterstorage_id" if has_afterstorage else "NULL AS afterstorage_id"
                cursor.execute(
                    f"SELECT sample_id, {storage_column}, {', '.join(fields)} "
                    f"FROM {table} WHERE sample_id = ANY(%s)",
                    (sample_ids,),
                )
                results.extend({"test_type_id": test_id, **row} for row in cursor.fetchall())
            return results
        finally:
            cursor.close()
            connection.close()


    def get_required_tests(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT test_type_id
                FROM product_test_requirements
                WHERE product_id = %s
                ORDER BY test_type_id
                """,
                (product_id,)
            )

            return [
                row["test_type_id"]
                for row in cursor.fetchall()
            ]

        finally:
            cursor.close()
            connection.close()

    def get_rheology(
        self,
        sample_ids,
        afterstorage=False
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage:
                afterstorage_condition = """
                    AND afterstorage_id IS NOT NULL
                """
            else:
                afterstorage_condition = """
                    AND afterstorage_id IS NULL
                """

            cursor.execute(
                f"""
                SELECT
                    sample_id,
                    yield_stress,
                    vis_at_1,
                    vis_at_5,
                    vis_at_10,
                    humidity
                FROM rheology
                WHERE sample_id = ANY(%s)
                {afterstorage_condition}
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_initial_tack(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    initial_tack,
                    humidity
                FROM initial_tack
                WHERE sample_id = ANY(%s)
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_skinformation(
        self,
        sample_ids,
        afterstorage=False
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage:
                afterstorage_condition = """
                    AND afterstorage_id IS NOT NULL
                """
            else:
                afterstorage_condition = """
                    AND afterstorage_id IS NULL
                """

            cursor.execute(
                f"""
                SELECT
                    sample_id,
                    tack_free_time,
                    skinformation_time
                FROM skinformation
                WHERE sample_id = ANY(%s)
                {afterstorage_condition}
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_density(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    density_product
                FROM density
                WHERE sample_id = ANY(%s)
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_shore_a(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    shore_a_avg,
                    temperature,
                    humidity
                FROM shore_a
                WHERE sample_id = ANY(%s)
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_curability(
        self,
        sample_ids,
        afterstorage=False
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage:
                afterstorage_condition = """
                    AND afterstorage_id IS NOT NULL
                """
            else:
                afterstorage_condition = """
                    AND afterstorage_id IS NULL
                """

            cursor.execute(
                f"""
                SELECT
                    sample_id,
                    day_1,
                    day_7
                FROM curability
                WHERE sample_id = ANY(%s)
                {afterstorage_condition}
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_tensile_sample_averages(
        self,
        sample_ids
    ):

        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    tensile_specimen.sample_id,
                    ROUND(
                        AVG(tensile_specimen.t_50),
                        3
                    ) AS t_50,
                    ROUND(
                        AVG(tensile_specimen.t_100),
                        3
                    ) AS t_100,
                    ROUND(
                        AVG(tensile_specimen.t_max),
                        3
                    ) AS t_max,
                    ROUND(
                        AVG(tensile_specimen.e_max),
                        3
                    ) AS e_max
                FROM tensile_specimen
                WHERE
                    tensile_specimen.sample_id = ANY(%s)
                    AND EXISTS (
                        SELECT 1
                        FROM tensile_strength
                        WHERE
                            tensile_strength.sample_id =
                            tensile_specimen.sample_id
                    )
                GROUP BY
                    tensile_specimen.sample_id
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_adhesion(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    rubber,
                    copper,
                    wood,
                    aluminium,
                    aluminium_anod,
                    lead,
                    rvs,
                    concrete,
                    glass,
                    pvc,
                    pmma,
                    pc
                FROM adhesion
                WHERE sample_id = ANY(%s)
                ORDER BY sample_id
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_epdm_adhesion(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    europees,
                    trc,
                    carlisle,
                    rubber,
                    copper,
                    wood,
                    aluminium,
                    aluminium_anod,
                    lead,
                    rvs,
                    concrete,
                    glass,
                    pvc,
                    pmma,
                    pc
                FROM epdm_adhesion
                WHERE sample_id = ANY(%s)
                ORDER BY sample_id
                """,
                (sample_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()