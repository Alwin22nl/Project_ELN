from database import get_dict_cursor, get_connection

class DashboardRepository:
    def get_dashboard_data(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            return {
                "curability_schedule": self.get_curability_schedule(cursor),
                "after_storage_schedule": self.get_after_storage_schedule(cursor),
                "rheology": self.get_rheology_tasks(cursor),
                "skinformation": self.get_skinformation_tasks(cursor),
                "initial_tack": self.get_initial_tack_tasks(cursor),
                "tensile": self.get_tensile_tasks(cursor),
                "shore_a": self.get_shore_a_tasks(cursor),
                "adhesion": self.get_adhesion_tasks(cursor),
                "epdm_adhesion": self.get_epdm_adhesion_tasks(cursor),
                "curability": self.get_curability_tasks(cursor),
                "density": self.get_density_tasks(cursor),
            }

        finally:
            cursor.close()
            connection.close()

    def get_curability_schedule(self, cursor):
        cursor.execute(
            """
            SELECT
                curability_schedule.*,
                curability_schedule.due_time <= LOCALTIMESTAMP AS can_remove
            FROM (
                SELECT
                    samples.sample_id,
                    curability_prep.curability_preparation_id,
                    CASE
                        WHEN attempt_24h.removed_at IS NULL THEN '24h'
                        WHEN attempt_7d.removed_at IS NULL THEN '7d'
                    END AS stage,
                    CASE
                        WHEN curability_prep.afterstorage_id IS NOT NULL
                            THEN samples.batch_nr || ' AS'
                        ELSE samples.batch_nr
                    END AS batch_nr,
                    products.product_name,
                    samples.prod_date,
                    CASE
                        WHEN attempt_24h.removed_at IS NULL
                            THEN '24h sample Uithalen'
                        WHEN attempt_7d.removed_at IS NULL
                            THEN '7d sample Uithalen'
                    END AS action,
                    CASE
                        WHEN attempt_24h.removed_at IS NULL
                            THEN attempt_24h.prepared_at + INTERVAL '1 day'
                        WHEN attempt_7d.removed_at IS NULL
                            THEN attempt_7d.prepared_at + INTERVAL '7 days'
                    END AS due_time
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN curability_preparation AS curability_prep
                ON curability_prep.sample_id = samples.sample_id
                LEFT JOIN curability_stage_attempt AS attempt_24h
                ON attempt_24h.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_24h.stage = '24h'
                AND attempt_24h.failed_at IS NULL
                AND attempt_24h.discarded_at IS NULL
                LEFT JOIN curability_stage_attempt AS attempt_7d
                ON attempt_7d.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_7d.stage = '7d'
                AND attempt_7d.failed_at IS NULL
                AND attempt_7d.discarded_at IS NULL
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
            ) curability_schedule
            WHERE
                due_time::date = CURRENT_DATE
            ORDER BY due_time;
            """
        )

        return cursor.fetchall()

    def get_after_storage_schedule(self, cursor):
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    products.product_name,
                    NULL AS afterstorage_id,
                    samples.prod_date + INTERVAL '7 days'
                        AS due_date,
                    'Place in oven' AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN after_storage a
                ON a.sample_id = samples.sample_id
                WHERE
                    samples.after_storage_required = TRUE
                    AND a.afterstorage_id IS NULL
                    AND samples.prod_date + INTERVAL '7 days' <= NOW()
                UNION ALL
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    products.product_name,
                    a.afterstorage_id,
                    a.placed_in_oven_at + INTERVAL '28 days'
                        AS due_date,
                    'Remove from oven' AS action
                FROM after_storage a
                JOIN samples
                ON samples.sample_id = a.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                WHERE
                    a.placed_in_oven_at IS NOT NULL
                    AND a.removed_from_oven IS NULL
                    AND a.placed_in_oven_at::date + INTERVAL '28 days'
                        <= NOW()
            ) AS after_storage_schedule
            ORDER BY due_date;
            """
        )

        return cursor.fetchall()

    def get_rheology_tasks(self, cursor):
        cursor.execute(
            """
            SELECT
                samples.sample_id,
                samples.batch_nr,
                samples.prod_date,
                products.product_name,
                NULL::integer AS afterstorage_id
            FROM samples
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN rheology
            ON rheology.sample_id = samples.sample_id
            WHERE
                samples.prod_date <= CURRENT_DATE - INTERVAL '7 DAY'
                AND EXISTS (
                    SELECT 1
                    FROM product_test_requirements ptr
                    WHERE ptr.product_id = samples.product_id
                    AND ptr.test_type_id = 1
                    AND (
                        MOD(samples.batch_sequence, ptr.frequency) = 0
                        OR (
                            samples.use_updated_test_eligibility
                            AND samples.batch_sequence = 1
                        )
                    )
                )
                AND rheology.sample_id IS NULL
            UNION ALL
            SELECT
                samples.sample_id,
                samples.batch_nr || ' AS' AS batch_nr,
                samples.prod_date,
                products.product_name,
                after_storage.afterstorage_id
            FROM after_storage
            JOIN samples
            ON samples.sample_id = after_storage.sample_id
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN rheology
            ON rheology.afterstorage_id = after_storage.afterstorage_id
            WHERE
            after_storage.removed_from_oven IS NOT NULL
            AND rheology.afterstorage_id IS NULL
            AND (
                NOT samples.use_updated_test_eligibility
                OR EXISTS (
                    SELECT 1
                    FROM product_test_requirements ptr
                    WHERE ptr.product_id = samples.product_id
                    AND ptr.test_type_id = 1
                    AND (
                        samples.batch_sequence = 1
                        OR MOD(samples.batch_sequence, ptr.frequency) = 0
                    )
                )
            )
            ORDER BY 
                prod_date,
                sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_skinformation_tasks(self, cursor):
        cursor.execute(
            """
            SELECT
                samples.sample_id,
                samples.batch_nr,
                samples.prod_date,
                products.product_name,
                NULL::integer AS afterstorage_id
            FROM samples
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN skinformation
            ON skinformation.sample_id = samples.sample_id
            WHERE
                samples.prod_date <= CURRENT_DATE - INTERVAL '7 DAY'
                AND EXISTS (
                    SELECT 1
                    FROM product_test_requirements ptr
                    WHERE ptr.product_id = samples.product_id
                    AND ptr.test_type_id = 9
                    AND (
                        MOD(samples.batch_sequence, ptr.frequency) = 0
                        OR (
                            samples.use_updated_test_eligibility
                            AND samples.batch_sequence = 1
                        )
                    )
                )
                AND skinformation.sample_id IS NULL
            UNION ALL
            SELECT
                samples.sample_id,
                samples.batch_nr || ' AS' AS batch_nr,
                samples.prod_date,
                products.product_name,
                after_storage.afterstorage_id
            FROM after_storage
            JOIN samples
            ON samples.sample_id = after_storage.sample_id
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN skinformation
            ON skinformation.afterstorage_id = after_storage.afterstorage_id
            WHERE
            after_storage.removed_from_oven IS NOT NULL
            AND skinformation.afterstorage_id IS NULL
            AND (
                NOT samples.use_updated_test_eligibility
                OR EXISTS (
                    SELECT 1
                    FROM product_test_requirements ptr
                    WHERE ptr.product_id = samples.product_id
                    AND ptr.test_type_id = 9
                    AND (
                        samples.batch_sequence = 1
                        OR MOD(samples.batch_sequence, ptr.frequency) = 0
                    )
                )
            )
            ORDER BY 
                prod_date,
                sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_initial_tack_tasks(self, cursor):
        cursor.execute(
            """
            SELECT
                samples.sample_id,
                samples.batch_nr,
                samples.prod_date,
                products.product_name
            FROM samples
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN initial_tack
            ON initial_tack.sample_id = samples.sample_id
            WHERE
            samples.prod_date <= CURRENT_DATE - INTERVAL '7 DAY'
            AND EXISTS (
                SELECT 1
                FROM product_test_requirements ptr
                WHERE ptr.product_id = samples.product_id
                AND ptr.test_type_id = 8
                AND (
                    MOD(samples.batch_sequence, ptr.frequency) = 0
                    OR (
                        samples.use_updated_test_eligibility
                        AND samples.batch_sequence = 1
                    )
                )
            )
            AND initial_tack.sample_id IS NULL
            ORDER BY samples.prod_date, samples.sample_id;
            """
        )

        return cursor.fetchall()

    def get_tensile_tasks(self, cursor):
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    products.product_name,
                    CASE
                        WHEN tensile_prep.sample_id IS NULL
                        AND samples.prod_date <= CURRENT_date - INTERVAL '7 days'
                            THEN 'Inzetten'
                        WHEN tensile_prep.sample_id IS NOT NULL
                            AND tensile_prep.prepared_date::date <= CURRENT_DATE - INTERVAL '7 days'
                            AND NOT EXISTS (
                            SELECT 1
                            FROM tensile_specimen ts
                            WHERE ts.sample_id = samples.sample_id
                            )
                            THEN 'Opmeten'
                        WHEN tensile_prep.sample_id IS NOT NULL
                            AND EXISTS (
                            SELECT 1
                            FROM tensile_specimen ts
                            WHERE ts.sample_id = samples.sample_id
                            )
                            AND tensile_strength.sample_id IS NULL
                            THEN 'Testen'
                        ELSE NULL
                    END AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN tensile_strength_preparation AS tensile_prep
                ON tensile_prep.sample_id = samples.sample_id
                LEFT JOIN tensile_strength 
                ON tensile_strength.sample_id = samples.sample_id
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND (
                        NOT samples.use_updated_test_eligibility
                        OR EXISTS (
                            SELECT 1
                            FROM product_test_requirements ptr
                            WHERE ptr.product_id = samples.product_id
                            AND ptr.test_type_id = 5
                        )
                    )
                    AND (
                        samples.batch_sequence = 1
                        OR MOD(
                            samples.batch_sequence,
                            (
                                SELECT frequency
                                FROM product_test_requirements
                                WHERE product_id = samples.product_id
                                AND test_type_id = 5
                            )
                        ) = 0
                    )
            ) tensile_tasks
            WHERE action IS NOT NULL        
            ORDER BY
                CASE action
                    WHEN 'Opmeten' THEN 0
                    WHEN 'Testen' THEN 1
                    WHEN 'Inzetten' THEN 2
                    ELSE 3
                END,
                prod_date,
                sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_shore_a_tasks(self, cursor):
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    products.product_name,
                    CASE
                        WHEN shore_a_prep.sample_id IS NULL
                        AND samples.prod_date <= CURRENT_date - INTERVAL '7 days'
                            THEN 'Inzetten'
                        WHEN shore_a_prep.sample_id IS NOT NULL    
                        AND shore_a_prep.prepared_date::date <= CURRENT_DATE - INTERVAL '7 days'
                        AND shore_a.sample_id IS NULL
                            THEN 'Testen'
                        ELSE NULL
                    END AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN shore_a_preparation AS shore_a_prep
                ON shore_a_prep.sample_id = samples.sample_id
                LEFT JOIN shore_a 
                ON shore_a.sample_id = samples.sample_id
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND EXISTS (
                        SELECT 1
                        FROM product_test_requirements ptr
                        WHERE ptr.product_id = samples.product_id
                        AND ptr.test_type_id = 3
                        AND (
                            MOD(samples.batch_sequence, ptr.frequency) = 0
                            OR (
                                samples.use_updated_test_eligibility
                                AND samples.batch_sequence = 1
                            )
                        )
                    )
            ) shore_a_tasks
            WHERE action IS NOT NULL
            ORDER BY
                CASE action
                    WHEN 'Testen' THEN 0
                    WHEN 'Inzetten' THEN 1
                    ELSE 2
                END,
                prod_date,
                sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_adhesion_tasks(self, cursor):
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    products.product_name,
                    CASE
                        WHEN adhesion_prep.sample_id IS NULL
                        AND samples.prod_date <= CURRENT_date - INTERVAL '7 days'
                            THEN 'Inzetten'
                        WHEN adhesion_prep.sample_id IS NOT NULL
                            AND adhesion_prep.prepared_date::date <= CURRENT_DATE - INTERVAL '7 days'
                            AND adhesion.sample_id IS NULL
                            THEN 'Testen'
                        ELSE NULL
                    END AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN adhesion_preparation AS adhesion_prep
                ON adhesion_prep.sample_id = samples.sample_id
                LEFT JOIN adhesion 
                ON adhesion.sample_id = samples.sample_id
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND EXISTS (
                        SELECT 1
                        FROM product_test_requirements ptr
                        WHERE ptr.product_id = samples.product_id
                        AND ptr.test_type_id = 6
                    )
                    AND(
                        samples.batch_sequence = 1
                        OR MOD(
                            samples.batch_sequence,
                            (
                                SELECT frequency
                                FROM product_test_requirements
                                WHERE product_id = samples.product_id
                                AND test_type_id = 6
                            )
                        ) = 0  
                    )             
            ) adhesion_tasks
            WHERE action IS NOT NULL
            ORDER BY prod_date, sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_epdm_adhesion_tasks(self, cursor):
        cursor.execute(
            """
            SELECT *
            FROM (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    products.product_name,
                    CASE
                        WHEN epdm_adhesion_prep.sample_id IS NULL
                        AND samples.prod_date <= CURRENT_date - INTERVAL '7 days'
                            THEN 'Inzetten'
                        WHEN epdm_adhesion_prep.prepared_date::date <= CURRENT_DATE - INTERVAL '7 days'
                        AND epdm_adhesion_prep.sample_id IS NOT NULL
                        AND epdm_adhesion.sample_id IS NULL
                            THEN 'Testen'
                        ELSE NULL
                    END AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN epdm_adhesion_preparation AS epdm_adhesion_prep
                ON epdm_adhesion_prep.sample_id = samples.sample_id
                LEFT JOIN epdm_adhesion 
                ON epdm_adhesion.sample_id = samples.sample_id
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND EXISTS (
                        SELECT 1
                        FROM product_test_requirements ptr
                        WHERE ptr.product_id = samples.product_id
                        AND ptr.test_type_id = 7
                    )

                    AND(
                        samples.batch_sequence = 1
                        OR MOD(
                            samples.batch_sequence,
                            (
                                SELECT frequency
                                FROM product_test_requirements
                                WHERE product_id = samples.product_id
                                AND test_type_id = 7
                            )
                        ) = 0  
                    )             
            ) epdm_adhesion_tasks
            WHERE action IS NOT NULL
            ORDER BY prod_date, sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_curability_tasks(self, cursor):
        cursor.execute(
            """
            SELECT * 
            FROM 
            (
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    products.product_name,
                    NULL::INTEGER AS afterstorage_id,
                    CASE
                        WHEN curability_prep.curability_preparation_id IS NULL
                            THEN 'Inzetten'
                        WHEN attempt_24h.removed_at IS NOT NULL
                        AND attempt_7d.removed_at IS NOT NULL
                        AND (
                            curability.day_1 IS NULL
                            OR curability.day_7 IS NULL
                        )
                            THEN 'Opmeten'
                        ELSE NULL
                    END AS action
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN curability_preparation AS curability_prep
                ON curability_prep.sample_id = samples.sample_id
                AND curability_prep.afterstorage_id IS NULL
                LEFT JOIN curability_stage_attempt AS attempt_24h
                ON attempt_24h.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_24h.stage = '24h'
                AND attempt_24h.failed_at IS NULL
                AND attempt_24h.discarded_at IS NULL
                LEFT JOIN curability_stage_attempt AS attempt_7d
                ON attempt_7d.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_7d.stage = '7d'
                AND attempt_7d.failed_at IS NULL
                AND attempt_7d.discarded_at IS NULL
                LEFT JOIN curability
                ON curability.sample_id = samples.sample_id
                AND curability.afterstorage_id IS NULL
                WHERE
                    samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND EXISTS (
                        SELECT 1
                        FROM product_test_requirements ptr
                        WHERE ptr.product_id = samples.product_id
                        AND ptr.test_type_id = 2
                        AND (
                            NOT samples.use_updated_test_eligibility
                            OR samples.batch_sequence = 1
                            OR MOD(samples.batch_sequence, ptr.frequency) = 0
                        )
                    )
            ) curability_measure_tasks
            WHERE action IS NOT NULL
            UNION ALL
            SELECT *
            FROM
                (
                SELECT
                    samples.sample_id,
                    samples.batch_nr || ' AS' AS batch_nr,
                    samples.prod_date,
                    products.product_name,
                    after_storage.afterstorage_id,
                        CASE
                            WHEN curability_prep.afterstorage_id IS NULL
                                THEN 'Inzetten'
                            WHEN attempt_24h.removed_at IS NOT NULL
                            AND attempt_7d.removed_at IS NOT NULL
                            AND (
                                curability.day_1 IS NULL
                                OR curability.day_7 IS NULL
                            )
                                THEN 'Opmeten'
                            ELSE NULL
                        END AS action
                FROM after_storage
                JOIN samples
                ON samples.sample_id = after_storage.sample_id
                LEFT JOIN curability
                ON curability.afterstorage_id = after_storage.afterstorage_id
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN curability_preparation AS curability_prep
                ON curability_prep.afterstorage_id = after_storage.afterstorage_id
                LEFT JOIN curability_stage_attempt AS attempt_24h
                ON attempt_24h.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_24h.stage = '24h'
                AND attempt_24h.failed_at IS NULL
                AND attempt_24h.discarded_at IS NULL
                LEFT JOIN curability_stage_attempt AS attempt_7d
                ON attempt_7d.curability_preparation_id =
                    curability_prep.curability_preparation_id
                AND attempt_7d.stage = '7d'
                AND attempt_7d.failed_at IS NULL
                AND attempt_7d.discarded_at IS NULL
                WHERE
                after_storage.removed_from_oven IS NOT NULL
                AND EXISTS (
                    SELECT 1
                    FROM product_test_requirements ptr
                    WHERE ptr.product_id = samples.product_id
                    AND ptr.test_type_id = 2
                    AND (
                        NOT samples.use_updated_test_eligibility
                        OR samples.batch_sequence = 1
                        OR MOD(samples.batch_sequence, ptr.frequency) = 0
                    )
                )
                ) curability_as_tasks 
                WHERE action IS NOT NULL
            ORDER BY action, prod_date, sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def get_density_tasks(self, cursor):
        cursor.execute(
            """
            SELECT
                samples.sample_id,
                samples.batch_nr,
                samples.prod_date,
                products.product_name
            FROM samples
            JOIN products
            ON products.product_id = samples.product_id
            LEFT JOIN density
            ON density.sample_id = samples.sample_id
            WHERE
            samples.prod_date <= CURRENT_DATE - INTERVAL '7 days'
                    AND EXISTS (
                        SELECT 1
                        FROM product_test_requirements ptr
                        WHERE ptr.product_id = samples.product_id
                        AND ptr.test_type_id = 4
                    )
                    AND(
                        samples.batch_sequence = 1
                        OR MOD(
                            samples.batch_sequence,
                            (
                                SELECT frequency
                                FROM product_test_requirements
                                WHERE product_id = samples.product_id
                                AND test_type_id = 4
                            )
                        ) = 0  
                    )
            AND density.sample_id IS NULL
            ORDER BY samples.prod_date, samples.sample_id
            LIMIT 25;
            """
        )

        return cursor.fetchall()

    def place_afterstorage_batches(self, sample_ids, oven_location, remark):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT sample_id
                FROM samples
                WHERE sample_id = ANY(%s)
                AND after_storage_required = TRUE
                AND prod_date + INTERVAL '7 days' <= NOW()
                AND NOT EXISTS (
                    SELECT 1
                    FROM after_storage
                    WHERE after_storage.sample_id = samples.sample_id
                )
                FOR UPDATE OF samples
                """,
                (sample_ids,)
            )

            eligible_sample_ids = {
                row[0]
                for row in cursor.fetchall()
            }

            if len(eligible_sample_ids) != len(sample_ids):
                raise ValueError(
                    "Een of meer geselecteerde batches zijn niet meer "
                    "beschikbaar om in de oven te plaatsen."
                )

            cursor.execute(
                """
                INSERT INTO after_storage
                    (
                        sample_id,
                        placed_in_oven_at,
                        oven_location,
                        remark
                    )
                SELECT
                    sample_id,
                    NOW(),
                    %s,
                    %s
                FROM samples
                WHERE sample_id = ANY(%s)
                ORDER BY sample_id
                """,
                (
                    oven_location,
                    remark,
                    sample_ids
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def remove_afterstorage_batches(self, afterstorage_ids, remark):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT afterstorage_id
                FROM after_storage
                WHERE afterstorage_id = ANY(%s)
                AND placed_in_oven_at IS NOT NULL
                AND removed_from_oven IS NULL
                AND placed_in_oven_at::date + INTERVAL '28 days' <= NOW()
                FOR UPDATE
                """,
                (afterstorage_ids,)
            )

            eligible_afterstorage_ids = {
                row[0]
                for row in cursor.fetchall()
            }

            if len(eligible_afterstorage_ids) != len(afterstorage_ids):
                raise ValueError(
                    "Een of meer geselecteerde batches zijn niet meer "
                    "beschikbaar om uit de oven te halen."
                )

            cursor.execute(
                """
                UPDATE after_storage
                SET removed_from_oven = NOW(),
                    remark = CASE
                        WHEN %s IS NULL THEN remark
                        WHEN remark IS NULL OR remark = '' THEN
                            'Removal: ' || %s
                        ELSE remark || E'\\nRemoval: ' || %s
                    END
                WHERE afterstorage_id = ANY(%s)
                """,
                (
                    remark,
                    remark,
                    remark,
                    afterstorage_ids
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()