import json

from database import get_connection, get_dict_cursor
from psycopg2.errors import UniqueViolation

class SkinformationRepository:
    def get_or_create_draft(self, operator_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                INSERT INTO skinformation_draft (operator_id)
                VALUES (%s)
                ON CONFLICT (operator_id) DO NOTHING
                """,
                (operator_id,)
            )
            cursor.execute(
                """
                SELECT
                    skinformation_draft_id,
                    draft_data,
                    timer_elapsed_seconds,
                    timer_started_at,
                    updated_at,
                    clock_timestamp() AS server_now
                FROM skinformation_draft
                WHERE operator_id = %s
                """,
                (operator_id,)
            )
            draft = cursor.fetchone()
            connection.commit()
            return draft

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def has_active_draft(self, operator_id):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM skinformation_draft
                    WHERE operator_id = %s
                    AND (
                        jsonb_array_length(draft_data) > 0
                        OR timer_elapsed_seconds > 0
                        OR timer_started_at IS NOT NULL
                    )
                )
                """,
                (operator_id,)
            )
            return cursor.fetchone()[0]

        finally:
            cursor.close()
            connection.close()

    def save_draft(self, draft_id, operator_id, draft_data):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                UPDATE skinformation_draft
                SET draft_data = %s::jsonb,
                    updated_at = CURRENT_TIMESTAMP
                WHERE skinformation_draft_id = %s
                AND operator_id = %s
                RETURNING skinformation_draft_id
                """,
                (json.dumps(draft_data), draft_id, operator_id)
            )
            saved_draft = cursor.fetchone()
            if saved_draft is None:
                raise ValueError(
                    "Het concept is niet meer beschikbaar. Open de pagina opnieuw."
                )

            connection.commit()
            return saved_draft["skinformation_draft_id"]

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def update_draft_timer(self, draft_id, operator_id, action):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT
                    timer_elapsed_seconds,
                    timer_started_at
                FROM skinformation_draft
                WHERE skinformation_draft_id = %s
                AND operator_id = %s
                FOR UPDATE
                """,
                (draft_id, operator_id)
            )
            draft = cursor.fetchone()
            if draft is None:
                raise ValueError(
                    "Het concept is niet meer beschikbaar. Open de pagina opnieuw."
                )

            if action == "start":
                cursor.execute(
                    """
                    UPDATE skinformation_draft
                    SET timer_started_at = COALESCE(
                            timer_started_at,
                            clock_timestamp()
                        ),
                        updated_at = CURRENT_TIMESTAMP
                    WHERE skinformation_draft_id = %s
                    """,
                    (draft_id,)
                )
            elif action == "stop":
                cursor.execute(
                    """
                    UPDATE skinformation_draft
                    SET timer_elapsed_seconds = timer_elapsed_seconds
                        + CASE
                            WHEN timer_started_at IS NULL THEN 0
                            ELSE GREATEST(
                                0,
                                FLOOR(EXTRACT(
                                    EPOCH FROM (
                                        clock_timestamp() - timer_started_at
                                    )
                                ))::INTEGER
                            )
                        END,
                        timer_started_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE skinformation_draft_id = %s
                    """,
                    (draft_id,)
                )
            elif action == "reset":
                cursor.execute(
                    """
                    UPDATE skinformation_draft
                    SET timer_elapsed_seconds = 0,
                        timer_started_at = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE skinformation_draft_id = %s
                    """,
                    (draft_id,)
                )
            else:
                raise ValueError("Selecteer een geldige timeractie.")

            cursor.execute(
                """
                SELECT
                    timer_elapsed_seconds,
                    timer_started_at,
                    clock_timestamp()
                FROM skinformation_draft
                WHERE skinformation_draft_id = %s
                """,
                (draft_id,)
            )
            timer_state = cursor.fetchone()
            connection.commit()
            return {
                "timer_elapsed_seconds": timer_state[0],
                "timer_started_at": timer_state[1],
                "server_now": timer_state[2]
            }

        except ValueError:
            connection.rollback()
            raise

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def add_results(self, results, draft_id=None, operator_id=None):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            for result in results:
                cursor.execute(
                    """
                    INSERT INTO skinformation
                    (
                        sample_id,
                        afterstorage_id,
                        operator_id,
                        remark,
                        skinformation_time,
                        temp_skinformation_time,
                        rh_skinformation_time,
                        tack_free_time,
                        temp_tack_free_time,
                        rh_tack_free_time
                    )
                    VALUES
                    (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """,
                    (
                        result.sample_id,
                        result.afterstorage_id,
                        result.operator_id,
                        result.remark,
                        result.skinformation_time,
                        result.temp_skinformation_time,
                        result.rh_skinformation_time,
                        result.tack_free_time,
                        result.temp_tack_free_time,
                        result.rh_tack_free_time
                    ),
                )

            if draft_id is not None and operator_id is not None:
                cursor.execute(
                    """
                    DELETE FROM skinformation_draft
                    WHERE skinformation_draft_id = %s
                    AND operator_id = %s
                    RETURNING skinformation_draft_id
                    """,
                    (draft_id, operator_id)
                )
                if cursor.fetchone() is None:
                    raise ValueError(
                        "Het concept is niet meer beschikbaar. Open de pagina opnieuw."
                    )

            connection.commit()

        except UniqueViolation:
            connection.rollback()
            raise ValueError("Batch is meerdere keren ingevoerd")

        except Exception: 
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_available_samples(self):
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
                JOIN product_test_requirements
                    ON product_test_requirements.product_id = products.product_id
                LEFT JOIN skinformation
                    ON skinformation.sample_id = samples.sample_id
                WHERE samples.prod_date <= CURRENT_DATE -7
                    AND skinformation.sample_id IS NULL
                    AND product_test_requirements.test_type_id = 9
                    AND (
                        MOD(
                            samples.batch_sequence,
                            product_test_requirements.frequency
                        ) = 0
                        OR (
                            samples.use_updated_test_eligibility
                            AND samples.batch_sequence = 1
                        )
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
                LEFT JOIN skinformation
                    ON skinformation.afterstorage_id = after_storage.afterstorage_id
                JOIN products
                    ON products.product_id = samples.product_id
                WHERE after_storage.removed_from_oven IS NOT NULL
                    AND skinformation.afterstorage_id IS NULL
                    AND (
                        NOT samples.use_updated_test_eligibility
                        OR EXISTS (
                            SELECT 1
                            FROM product_test_requirements AS ptr
                            WHERE ptr.product_id = samples.product_id
                            AND ptr.test_type_id = 9
                            AND (
                                samples.batch_sequence = 1
                                OR MOD(samples.batch_sequence, ptr.frequency) = 0
                            )
                        )
                    )
                ORDER BY sample_id
                """    
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def skinformation_exists(self, sample_id, afterstorage_id=None):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if afterstorage_id is None:
                cursor.execute(
                    """
                    SELECT 1
                    FROM skinformation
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
                    FROM skinformation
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