from models.curability import CurabilityPrep, CurabilityTest
from database import get_connection, get_dict_cursor
from psycopg2.errors import UniqueViolation
from repositories.ambient_logbook_repository import LOGBOOK_RECONCILE_LOCK
from services.curability_conditions import calculate_conditions

class CurabilityRepository:
    @staticmethod
    def _conditions_for_preparation(cursor, preparation_id):
        cursor.execute(
            """
            SELECT attempt.curability_stage_attempt_id, attempt.stage,
                   attempt.prepared_at, attempt.removed_at,
                   reading.recorded_at, reading.temperature_c, reading.humidity_percent
            FROM curability_stage_attempt AS attempt
            LEFT JOIN ambient_logbook_readings AS reading
              ON reading.present_in_source = TRUE
             AND reading.recorded_at >= attempt.prepared_at
             AND reading.recorded_at <= attempt.prepared_at +
                 CASE WHEN attempt.stage = '24h' THEN INTERVAL '24 hours'
                      ELSE INTERVAL '7 days' END
            WHERE attempt.curability_preparation_id = %s
              AND attempt.failed_at IS NULL
              AND attempt.discarded_at IS NULL
            ORDER BY attempt.stage, reading.recorded_at
            """,
            (preparation_id,)
        )
        return calculate_conditions(cursor.fetchall())

    def get_conditions_preview(self, sample_id, afterstorage_id):
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute(
                """
                SELECT curability_preparation_id
                FROM curability_preparation
                WHERE sample_id = %s AND afterstorage_id IS NOT DISTINCT FROM %s
                """,
                (sample_id, afterstorage_id)
            )
            preparation = cursor.fetchone()
            if preparation is None or self._curability_result_exists(
                cursor, sample_id, afterstorage_id
            ):
                raise ValueError("Deze batch is niet beschikbaar voor resultaten.")
            return self._conditions_for_preparation(cursor, preparation[0])
        finally:
            cursor.close()
            connection.close()

    def add_curability_preps(self, results: list[CurabilityPrep]):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            for result in results:
                if result.afterstorage_id is None:
                    cursor.execute(
                        """
                        SELECT 1
                        FROM curability_preparation
                        WHERE sample_id = %s
                        AND afterstorage_id IS NULL
                        LIMIT 1
                        """,
                        (result.sample_id,)
                    )
                else:
                    cursor.execute(
                        """
                        SELECT 1
                        FROM curability_preparation
                        WHERE sample_id = %s
                        AND afterstorage_id = %s
                        LIMIT 1
                        """,
                        (result.sample_id, result.afterstorage_id)
                    )

                if cursor.fetchone() is not None:
                    raise ValueError("Een of meer batches zijn al ingezet.")

                cursor.execute(
                    """
                    INSERT INTO curability_preparation
                    (
                        sample_id,
                        operator_id,
                        afterstorage_id,
                        remark,
                        prepared_date
                    )
                    VALUES
                    (%s,%s,%s,%s,%s)
                    RETURNING curability_preparation_id
                    """,
                    (
                        result.sample_id,
                        result.operator_id,
                        result.afterstorage_id,
                        result.remark,
                        result.prepared_date,
                    )
                )
                curability_preparation_id = cursor.fetchone()[0]

                for stage in ("24h", "7d"):
                    cursor.execute(
                        """
                        INSERT INTO curability_stage_attempt
                        (
                            curability_preparation_id,
                            stage,
                            attempt_number,
                            prepared_at,
                            prepared_by
                        )
                        VALUES (%s, %s, 1, %s, %s)
                        """,
                        (
                            curability_preparation_id,
                            stage,
                            result.prepared_date,
                            result.operator_id,
                        )
                    )

            connection.commit()

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally: 
            cursor.close()
            connection.close()

    def add_results(self, results: list[CurabilityTest]):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            # Coordinate with logbook reconciliation until the result commits.
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", LOGBOOK_RECONCILE_LOCK)
            for result in results:
                if result.afterstorage_id is None:
                    cursor.execute(
                        """
                        SELECT curability_preparation_id
                        FROM curability_preparation
                        WHERE sample_id = %s
                        AND afterstorage_id IS NULL
                        FOR UPDATE
                        """,
                        (result.sample_id,)
                    )
                else:
                    cursor.execute(
                        """
                        SELECT curability_preparation_id
                        FROM curability_preparation
                        WHERE sample_id = %s
                        AND afterstorage_id = %s
                        FOR UPDATE
                        """,
                        (result.sample_id, result.afterstorage_id)
                    )

                preparation = cursor.fetchone()
                if preparation is None:
                    raise ValueError("Batch is niet voorbereid voor Uitharding in diepte.")

                curability_preparation_id = preparation[0]
                if self._curability_result_exists(
                    cursor,
                    result.sample_id,
                    result.afterstorage_id
                ):
                    raise ValueError("Resultaten voor (1 of meerdere) batch bestaat al!")

                cursor.execute(
                    """
                    SELECT stage
                    FROM curability_stage_attempt
                    WHERE curability_preparation_id = %s
                    AND failed_at IS NULL
                    AND discarded_at IS NULL
                    AND removed_at IS NOT NULL
                    FOR UPDATE
                    """,
                    (curability_preparation_id,)
                )
                completed_stages = {
                    row[0] for row in cursor.fetchall()
                }
                if completed_stages != {"24h", "7d"}:
                    raise ValueError(
                        "Beide actieve Uitharding in diepte-stappen moeten "
                        "zijn afgerond voordat resultaten kunnen worden opgeslagen."
                    )

                conditions = self._conditions_for_preparation(
                    cursor, curability_preparation_id
                )
                if any(conditions[stage]["count"] < 2 for stage in ("24h", "7d")):
                    raise ValueError(
                        "Minimaal twee logboekmetingen per periode zijn vereist."
                    )
                if conditions["token"] != result.conditions_token:
                    raise ValueError(
                        "De logboekgegevens of voorbereiding zijn gewijzigd. "
                        "Controleer de berekening opnieuw voordat u opslaat."
                    )

                cursor.execute(
                    """
                    INSERT INTO curability
                    (
                        sample_id,
                        afterstorage_id,
                        operator_id,
                        remark,
                        day_1,
                        temp_day1,
                        rh_day1,
                        day_7,
                        temp_day7,
                        rh_day7
                    )
                    VALUES
                    (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        result.sample_id,
                        result.afterstorage_id,
                        result.operator_id,
                        result.remark,
                        result.day_1,
                        conditions["24h"]["temperature"],
                        conditions["24h"]["humidity"],
                        result.day_7,
                        conditions["7d"]["temperature"],
                        conditions["7d"]["humidity"],
                    )
                )

            connection.commit()

        except UniqueViolation:
            connection.rollback()
            raise ValueError("Batch is meerdere keren ingevoerd!")
        
        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    @staticmethod
    def _curability_result_exists(cursor, sample_id, afterstorage_id):
        if afterstorage_id is None:
            cursor.execute(
                """
                SELECT 1
                FROM curability
                WHERE sample_id = %s
                AND afterstorage_id IS NULL
                LIMIT 1
                """,
                (sample_id,)
            )
        else:
            cursor.execute(
                """
                SELECT 1
                FROM curability
                WHERE sample_id = %s
                AND afterstorage_id = %s
                LIMIT 1
                """,
                (sample_id, afterstorage_id)
            )

        return cursor.fetchone() is not None

    def curability_remove_stage(
        self,
        curability_preparation_id,
        stage,
        operator_id
    ):
        if stage not in ("24h", "7d"):
            raise ValueError("Selecteer een geldige Uitharding in diepte-stap.")

        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT sample_id, afterstorage_id
                FROM curability_preparation
                WHERE curability_preparation_id = %s
                FOR UPDATE
                """,
                (curability_preparation_id,)
            )
            preparation = cursor.fetchone()
            if preparation is None:
                raise ValueError("De voorbereiding bestaat niet meer.")

            if self._curability_result_exists(
                cursor,
                preparation[0],
                preparation[1]
            ):
                raise ValueError("Een opgeslagen resultaat kan niet opnieuw worden voorbereid.")

            cursor.execute(
                """
                SELECT
                    curability_stage_attempt_id,
                    removed_at,
                    CASE
                        WHEN stage = '24h'
                            THEN prepared_at + INTERVAL '1 day'
                                <= clock_timestamp()::timestamp
                        WHEN stage = '7d'
                            THEN prepared_at + INTERVAL '7 days'
                                <= clock_timestamp()::timestamp
                        ELSE FALSE
                    END AS is_due
                FROM curability_stage_attempt
                WHERE curability_preparation_id = %s
                AND stage = %s
                AND failed_at IS NULL
                AND discarded_at IS NULL
                FOR UPDATE
                """,
                (curability_preparation_id, stage)
            )
            attempt = cursor.fetchone()
            if attempt is None or attempt[1] is not None:
                raise ValueError(
                    "Deze stap is niet beschikbaar om als uitgehaald te registreren."
                )
            if not attempt[2]:
                raise ValueError(
                    "Deze stap kan nog niet als uitgehaald worden geregistreerd."
                )

            cursor.execute(
                """
                UPDATE curability_stage_attempt
                SET removed_at = CURRENT_TIMESTAMP,
                    removed_by = %s
                WHERE curability_stage_attempt_id = %s
                """,
                (operator_id, attempt[0])
            )

            connection.commit()

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally: 
            cursor.close()
            connection.close()

    def repeat_curability_stages(
        self,
        curability_preparation_id,
        stages,
        reason,
        prepared_at,
        operator_id
    ):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT sample_id, afterstorage_id
                FROM curability_preparation
                WHERE curability_preparation_id = %s
                FOR UPDATE
                """,
                (curability_preparation_id,)
            )
            preparation = cursor.fetchone()
            if preparation is None:
                raise ValueError("De voorbereiding bestaat niet meer.")

            if self._curability_result_exists(
                cursor,
                preparation[0],
                preparation[1]
            ):
                raise ValueError("Een opgeslagen resultaat kan niet opnieuw worden voorbereid.")

            attempts = {}
            for stage in stages:
                cursor.execute(
                    """
                    SELECT curability_stage_attempt_id, attempt_number, removed_at
                    FROM curability_stage_attempt
                    WHERE curability_preparation_id = %s
                    AND stage = %s
                    AND failed_at IS NULL
                    AND discarded_at IS NULL
                    FOR UPDATE
                    """,
                    (curability_preparation_id, stage)
                )
                attempt = cursor.fetchone()
                if attempt is None or attempt[2] is None:
                    raise ValueError(
                        "Herhaal alleen een stap die al als uitgehaald is geregistreerd."
                    )
                attempts[stage] = attempt

            for stage, attempt in attempts.items():
                cursor.execute(
                    """
                    UPDATE curability_stage_attempt
                    SET failed_at = CURRENT_TIMESTAMP,
                        failed_by = %s,
                        repeat_reason = %s
                    WHERE curability_stage_attempt_id = %s
                    """,
                    (operator_id, reason, attempt[0])
                )
                cursor.execute(
                    """
                    INSERT INTO curability_stage_attempt
                    (
                        curability_preparation_id,
                        stage,
                        attempt_number,
                        prepared_at,
                        prepared_by
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        curability_preparation_id,
                        stage,
                        attempt[1] + 1,
                        prepared_at,
                        operator_id,
                    )
                )

            connection.commit()

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def discard_and_repeat_curability_stages(
        self,
        curability_preparation_id,
        stages,
        reason,
        prepared_at,
        operator_id
    ):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT sample_id, afterstorage_id
                FROM curability_preparation
                WHERE curability_preparation_id = %s
                FOR UPDATE
                """,
                (curability_preparation_id,)
            )
            preparation = cursor.fetchone()
            if preparation is None:
                raise ValueError("De voorbereiding bestaat niet meer.")

            if self._curability_result_exists(
                cursor,
                preparation[0],
                preparation[1]
            ):
                raise ValueError("Een opgeslagen resultaat kan niet opnieuw worden voorbereid.")

            attempts = {}
            for stage in stages:
                cursor.execute(
                    """
                    SELECT
                        curability_stage_attempt_id,
                        attempt_number,
                        removed_at,
                        discarded_at
                    FROM curability_stage_attempt
                    WHERE curability_preparation_id = %s
                    AND stage = %s
                    AND failed_at IS NULL
                    AND discarded_at IS NULL
                    FOR UPDATE
                    """,
                    (curability_preparation_id, stage)
                )
                attempt = cursor.fetchone()
                if (
                    attempt is None
                    or attempt[2] is not None
                    or attempt[3] is not None
                ):
                    raise ValueError(
                        "Weggooien en herhalen kan alleen voor een actieve stap "
                        "die nog niet is uitgehaald."
                    )
                attempts[stage] = attempt

            for stage, attempt in attempts.items():
                cursor.execute(
                    """
                    UPDATE curability_stage_attempt
                    SET discarded_at = CURRENT_TIMESTAMP,
                        discarded_by = %s,
                        discard_reason = %s
                    WHERE curability_stage_attempt_id = %s
                    """,
                    (operator_id, reason, attempt[0])
                )
                cursor.execute(
                    """
                    INSERT INTO curability_stage_attempt
                    (
                        curability_preparation_id,
                        stage,
                        attempt_number,
                        prepared_at,
                        prepared_by
                    )
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        curability_preparation_id,
                        stage,
                        attempt[1] + 1,
                        prepared_at,
                        operator_id
                    )
                )

            connection.commit()

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_samples_for_prep(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    samples.sample_id,
                    NULL::INTEGER AS afterstorage_id,
                    samples.batch_nr AS display_name,
                    products.product_name
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                JOIN product_test_requirements AS ptr
                ON ptr.product_id = products.product_id
                LEFT JOIN curability_preparation AS curability_prep
                ON curability_prep.sample_id = samples.sample_id
                WHERE ptr.test_type_id = 2
                AND curability_prep.sample_id IS NULL
                AND samples.prod_date <= CURRENT_DATE - 7
                AND
                (
                    samples.batch_sequence = 1
                    OR
                    MOD(
                        samples.batch_sequence,
                        ptr.frequency
                    ) = 0
                )
                UNION ALL
                SELECT
                    samples.sample_id,
                    after_storage.afterstorage_id,
                    samples.batch_nr || ' AS' AS display_name,
                    products.product_name
                FROM after_storage
                JOIN samples
                ON samples.sample_id = after_storage.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                JOIN product_test_requirements AS ptr
                ON ptr.product_id = products.product_id
                LEFT JOIN curability_preparation AS curability_prep
                ON curability_prep.afterstorage_id = after_storage.afterstorage_id
                WHERE ptr.test_type_id = 2
                AND after_storage.removed_from_oven IS NOT NULL
                AND curability_prep.afterstorage_id IS NULL
                AND (
                    NOT samples.use_updated_test_eligibility
                    OR samples.batch_sequence = 1
                    OR MOD(samples.batch_sequence, ptr.frequency) = 0
                )
                ORDER BY product_name, sample_id
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_samples_for_test(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    samples.sample_id,
                    NULL::INTEGER AS afterstorage_id,
                    samples.batch_nr AS display_name,
                    products.product_name
                FROM curability_preparation AS curability_prep
                JOIN samples
                ON samples.sample_id = curability_prep.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                WHERE curability_prep.afterstorage_id IS NULL
                AND NOT EXISTS (
                    SELECT 1
                    FROM curability
                    WHERE curability.sample_id = curability_prep.sample_id
                    AND curability.afterstorage_id IS NULL
                )
                AND EXISTS (
                    SELECT 1
                    FROM curability_stage_attempt
                    WHERE curability_stage_attempt.curability_preparation_id =
                        curability_prep.curability_preparation_id
                    AND curability_stage_attempt.stage = '24h'
                    AND curability_stage_attempt.failed_at IS NULL
                    AND curability_stage_attempt.discarded_at IS NULL
                    AND curability_stage_attempt.removed_at IS NOT NULL
                )
                AND EXISTS (
                    SELECT 1
                    FROM curability_stage_attempt
                    WHERE curability_stage_attempt.curability_preparation_id =
                        curability_prep.curability_preparation_id
                    AND curability_stage_attempt.stage = '7d'
                    AND curability_stage_attempt.failed_at IS NULL
                    AND curability_stage_attempt.discarded_at IS NULL
                    AND curability_stage_attempt.removed_at IS NOT NULL
                )
                UNION ALL
                SELECT
                    samples.sample_id,
                    after_storage.afterstorage_id,
                    samples.batch_nr || ' AS' AS display_name,
                    products.product_name
                FROM after_storage
                JOIN samples
                ON samples.sample_id = after_storage.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                JOIN curability_preparation AS curability_prep
                ON curability_prep.afterstorage_id = after_storage.afterstorage_id
                WHERE NOT EXISTS (
                    SELECT 1
                    FROM curability
                    WHERE curability.afterstorage_id = curability_prep.afterstorage_id
                )
                AND EXISTS (
                    SELECT 1
                    FROM curability_stage_attempt
                    WHERE curability_stage_attempt.curability_preparation_id =
                        curability_prep.curability_preparation_id
                    AND curability_stage_attempt.stage = '24h'
                    AND curability_stage_attempt.failed_at IS NULL
                    AND curability_stage_attempt.discarded_at IS NULL
                    AND curability_stage_attempt.removed_at IS NOT NULL
                )
                AND EXISTS (
                    SELECT 1
                    FROM curability_stage_attempt
                    WHERE curability_stage_attempt.curability_preparation_id =
                        curability_prep.curability_preparation_id
                    AND curability_stage_attempt.stage = '7d'
                    AND curability_stage_attempt.failed_at IS NULL
                    AND curability_stage_attempt.discarded_at IS NULL
                    AND curability_stage_attempt.removed_at IS NOT NULL
                )
                ORDER BY sample_id
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_required_products(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 
                    products.product_id,
                    products.product_name
                FROM products
                JOIN product_test_requirements AS ptr
                ON ptr.product_id = products.product_id
                WHERE ptr.test_type_id = 2
                ORDER BY products.product_name
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_prep_list(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 
                    curability_prep.curability_preparation_id,
                    samples.sample_id,
                    curability_prep.afterstorage_id,
                    curability_prep.curability_preparation_id,
                    CASE
                        WHEN curability_prep.afterstorage_id IS NOT NULL
                        THEN samples.batch_nr || ' AS'
                        ELSE samples.batch_nr
                        END AS display_name,
                    products.product_name,
                        curability_prep.prepared_date,
                    attempt_24h.attempt_number AS day1_attempt_number,
                    attempt_24h.prepared_at AS day1_prepared_at,
                    attempt_24h.removed_at AS day1_removed_at,
                    attempt_7d.attempt_number AS day7_attempt_number,
                    attempt_7d.prepared_at AS day7_prepared_at,
                    attempt_7d.removed_at AS day7_removed_at
                FROM curability_preparation AS curability_prep
                JOIN samples
                ON samples.sample_id = curability_prep.sample_id
                JOIN products
                ON products.product_id = samples.product_id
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
                ON(
                    curability_prep.afterstorage_id IS NULL
                    AND curability.sample_id = samples.sample_id
                )
                OR (
                    curability_prep.afterstorage_id IS NOT NULL
                    AND curability.afterstorage_id = curability_prep.afterstorage_id
                )
                WHERE curability.cureability_id IS NULL
                ORDER BY
                    CASE
                        WHEN attempt_24h.removed_at IS NULL THEN 0
                        WHEN attempt_7d.removed_at IS NULL THEN 1
                        ELSE 2
                    END,
                    COALESCE(attempt_24h.prepared_at, attempt_7d.prepared_at) ASC
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_stage_attempt_history(self, preparation_ids):
        if not preparation_ids:
            return []

        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    curability_preparation_id,
                    stage,
                    attempt_number,
                    prepared_at,
                    prepared_by,
                    prepared_user.name AS prepared_by_name,
                    removed_at,
                    removed_by,
                    removed_user.name AS removed_by_name,
                    discarded_at,
                    discarded_by,
                    discarded_user.name AS discarded_by_name,
                    discard_reason,
                    failed_at,
                    failed_by,
                    failed_user.name AS failed_by_name,
                    repeat_reason
                FROM curability_stage_attempt
                JOIN users AS prepared_user
                ON prepared_user.user_id = curability_stage_attempt.prepared_by
                LEFT JOIN users AS removed_user
                ON removed_user.user_id = curability_stage_attempt.removed_by
                LEFT JOIN users AS discarded_user
                ON discarded_user.user_id = curability_stage_attempt.discarded_by
                LEFT JOIN users AS failed_user
                ON failed_user.user_id = curability_stage_attempt.failed_by
                WHERE curability_preparation_id = ANY(%s)
                ORDER BY curability_preparation_id, stage, attempt_number
                """,
                (preparation_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_latest_results(self, limit=25):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    CASE
                        WHEN curability.afterstorage_id IS NOT NULL
                        THEN samples.batch_nr || ' AS'
                        ELSE samples.batch_nr
                    END AS display_name,
                    curability.day_1,
                    curability.temp_day1,
                    curability.rh_day1,
                    curability.day_7,
                    curability.temp_day7,
                    curability.rh_day7
                FROM curability
                JOIN samples
                ON samples.sample_id = curability.sample_id
                ORDER BY curability.cureability_id DESC
                LIMIT %s
                """,
                (limit,),
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def curability_prep_exists(self, sample_id, afterstorage_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage_id is None:
                cursor.execute(
                    """
                    SELECT 1
                    FROM curability_preparation
                    WHERE sample_id = %s
                    AND afterstorage_id IS NULL
                    LIMIT 1
                    """,
                    (sample_id,)
                )

            else:
                cursor.execute(
                    """
                    SELECT 1 
                    FROM curability_preparation
                    WHERE sample_id = %s
                    AND afterstorage_id = %s
                    LIMIT 1
                    """,
                    (sample_id, afterstorage_id)
                )

            return cursor.fetchone() is not None

        finally:
            cursor.close()
            connection.close()

    def curability_exists(self, sample_id, afterstorage_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage_id is None:
                cursor.execute(
                    """
                    SELECT 1 
                    FROM curability
                    WHERE sample_id = %s
                    AND afterstorage_id IS NULL
                    LIMIT 1
                    """,
                    (sample_id,)
                )

            else:
                cursor.execute(
                    """
                    SELECT 1
                    FROM curability
                    WHERE sample_id = %s
                    AND afterstorage_id = %s
                    LIMIT 1
                    """,
                    (sample_id, afterstorage_id)
                )

            return cursor.fetchone() is not None

        finally:
            cursor.close()
            connection.close()