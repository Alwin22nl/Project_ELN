import json

from database import get_connection, get_dict_cursor
from models.mix_batch import MixBatch
from models.samples import Samples

class MixDraftConflict(Exception):
    pass


class SampleRepository:
    def get_mix_draft(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute(
                """
                SELECT revision, draft_data
                FROM karl_fischer_draft
                WHERE singleton_id = 1
                """
            )
            draft = cursor.fetchone()
            if draft is None:
                raise RuntimeError("Het Karl-Fischer concept ontbreekt in de database.")
            return draft
        finally:
            cursor.close()
            connection.close()

    def save_mix_draft(self, revision, draft_data):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute(
                """
                UPDATE karl_fischer_draft
                SET draft_data = %s::jsonb,
                    revision = revision + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE singleton_id = 1 AND revision = %s
                RETURNING revision
                """,
                (json.dumps(draft_data), revision)
            )
            saved = cursor.fetchone()
            if saved is None:
                raise MixDraftConflict()
            connection.commit()
            return saved["revision"]
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def batch_exists(self, batch_nr):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT count(*) AS count
                FROM samples
                WHERE batch_nr = %s
                """,
                (batch_nr,)
            )

            return cursor.fetchone()["count"] > 0

        finally: 
            cursor.close()
            connection.close()

    def mix_batch_exists(self, batch_nr):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM mix_batches
                    WHERE batch_nr = %s
                ) AS mix_batch_exists
                """,
                (batch_nr,)
            )

            return cursor.fetchone()["mix_batch_exists"]

        finally:
            cursor.close()
            connection.close()

    def add_mix_batch(self, mix_batch: MixBatch, draft_revision=None):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            if draft_revision is not None:
                cursor.execute(
                    """
                    UPDATE karl_fischer_draft
                    SET draft_data = '{}'::jsonb,
                        revision = revision + 1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE singleton_id = 1 AND revision = %s
                    RETURNING revision
                    """,
                    (draft_revision,)
                )
                if cursor.fetchone() is None:
                    raise MixDraftConflict()

            cursor.execute(
                """
                INSERT INTO mix_batches (
                    batch_nr,
                    mix_date,
                    product_id,
                    initial_weight_kg,
                    initial_weight_expression,
                    initial_vtmo_kg,
                    moisture_ppm,
                    vtmo_kg,
                    total_vtmo_kg,
                    new_total_weight_kg,
                    remark
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    mix_batch.batch_nr,
                    mix_batch.mix_date,
                    mix_batch.product_id,
                    mix_batch.initial_weight_kg,
                    mix_batch.initial_weight_expression,
                    mix_batch.initial_vtmo_kg,
                    mix_batch.moisture_ppm,
                    mix_batch.vtmo_kg,
                    mix_batch.total_vtmo_kg,
                    mix_batch.new_total_weight_kg,
                    mix_batch.remark
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_recent_mix_batches(self, limit=200, product_id=None):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            query = """
                SELECT
                    mix_batches.mix_batch_id,
                    mix_batches.batch_nr,
                    mix_batches.mix_date,
                    mix_batches.initial_weight_kg,
                    mix_batches.initial_vtmo_kg,
                    mix_batches.moisture_ppm,
                    mix_batches.vtmo_kg,
                    mix_batches.total_vtmo_kg,
                    mix_batches.new_total_weight_kg,
                    mix_batches.remark,
                    products.product_name,
                    STRING_AGG(
                        samples.batch_nr,
                        ', ' ORDER BY samples.sample_id
                    ) AS linked_batch_numbers
                FROM mix_batches
                JOIN products
                    ON products.product_id = mix_batches.product_id
                LEFT JOIN samples
                    ON samples.mix_batch_id = mix_batches.mix_batch_id
                """
            parameters = []
            if product_id is not None:
                query += """
                WHERE mix_batches.product_id = %s
                """
                parameters.append(product_id)

            query += """
                GROUP BY mix_batches.mix_batch_id, products.product_name
                ORDER BY mix_batches.mix_batch_id DESC
                LIMIT %s
                """
            parameters.append(limit)
            cursor.execute(query, tuple(parameters))

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_mix_batches_by_product(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    mix_batch_id,
                    batch_nr,
                    mix_date
                FROM mix_batches
                WHERE product_id = %s
                ORDER BY mix_date DESC, mix_batch_id DESC
                """,
                (product_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_mix_batch_for_product(self, mix_batch_id, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT mix_batch_id
                FROM mix_batches
                WHERE mix_batch_id = %s
                  AND product_id = %s
                """,
                (mix_batch_id, product_id)
            )

            return cursor.fetchone()

        finally:
            cursor.close()
            connection.close()

    def find_matching_mix_batches(self, product_id, batch_nr):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT mix_batch_id, batch_nr
                FROM mix_batches
                WHERE product_id = %s
                  AND CHAR_LENGTH(%s) > CHAR_LENGTH(batch_nr) + 1
                  AND LEFT(%s, CHAR_LENGTH(batch_nr)) = batch_nr
                  AND SUBSTRING(
                      %s FROM CHAR_LENGTH(batch_nr) + 1 FOR 1
                  ) IN (' ', '-', '_')
                  AND BTRIM(
                      SUBSTRING(%s FROM CHAR_LENGTH(batch_nr) + 2)
                  ) <> ''
                ORDER BY CHAR_LENGTH(batch_nr) DESC
                """,
                (
                    product_id,
                    batch_nr,
                    batch_nr,
                    batch_nr,
                    batch_nr
                )
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_next_sequence(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 
                    COALESCE(MAX(batch_sequence), 0) +1 AS next_sequence
                FROM samples
                WHERE product_id = %s
                """,
                (product_id,)
            )

            return cursor.fetchone()["next_sequence"]

        finally:
            cursor.close()
            connection.close()

    def add_sample(self, sample: Samples, batch_sequence):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            if sample.mix_batch_id is not None:
                cursor.execute(
                    "SELECT product_id FROM mix_batches WHERE mix_batch_id = %s FOR UPDATE",
                    (sample.mix_batch_id,)
                )
                mix_batch = cursor.fetchone()
                if mix_batch is None or mix_batch[0] != sample.product_id:
                    raise ValueError("De gekozen masterbatch hoort niet meer bij dit product.")
            cursor.execute(
                """
                INSERT INTO samples
                (
                    batch_nr,
                    prod_date,
                    product_id,
                    batch_sequence,
                    after_storage_required,
                    remark,
                    mix_batch_id
                )
                VALUES
                (%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    sample.batch_nr,
                    sample.prod_date,
                    sample.product_id,
                    batch_sequence,
                    sample.afterstorage_required,
                    sample.remark,
                    sample.mix_batch_id
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_products(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    product_id,
                    product_name
                FROM products
                ORDER BY product_name
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def product_exists(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM products
                    WHERE product_id = %s
                ) AS product_exists
                """,
                (product_id,)
            )

            return cursor.fetchone()["product_exists"]

        finally:
            cursor.close()
            connection.close()

    def get_recent_samples(self, limit=25):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    samples.sample_id,
                    samples.batch_nr,
                    samples.prod_date,
                    samples.product_id,
                    products.product_name,
                    mix_batches.batch_nr AS mix_batch_nr
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN mix_batches
                ON mix_batches.mix_batch_id = samples.mix_batch_id
                ORDER BY samples.sample_id DESC
                LIMIT %s
                """,
                (limit,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_required_tests(self, product_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    product_id,
                    test_type_id
                FROM product_test_requirements
                WHERE product_id = ANY(%s)
                """,
                (product_ids,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_completed_tests(self, sample_ids):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 1 AS test_type_id, sample_id
                FROM rheology
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 2 AS test_type_id, sample_id
                FROM curability
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 3 AS test_type_id, sample_id
                FROM shore_a
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 4 AS test_type_id, sample_id
                FROM density
                WHERE sample_id = ANY(%s)

                UNION    

                SELECT 5 AS test_type_id, sample_id
                FROM tensile_strength
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 6 AS test_type_id, sample_id
                FROM adhesion
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 7 AS test_type_id, sample_id
                FROM epdm_adhesion
                WHERE sample_id = ANY(%s)

                UNION

                SELECT 8 AS test_type_id, sample_id
                FROM initial_tack
                WHERE sample_id = ANY(%s)

                UNION 

                SELECT 9 AS test_type_id, sample_id
                FROM skinformation
                WHERE sample_id = ANY(%s)                           
                """,
                (
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                    sample_ids,
                )
            )

            return cursor.fetchall()

        finally: 
            cursor.close()
            connection.close()

    def append_remark(self, sample_id, appended_remark):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                UPDATE samples
                SET remark = 
                    CASE
                        WHEN remark IS NULL OR remark = ''
                        THEN %s
                        ELSE remark || E'\\n' || %s
                    END
                WHERE sample_id = %s
                """,
                (
                    appended_remark,
                    appended_remark,
                    sample_id,
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally: 
            cursor.close()
            connection.close()

    def get_samples_by_product(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    batch_nr,
                    prod_date,
                    remark
                FROM samples
                WHERE product_id = %s
                ORDER BY 
                    prod_date DESC NULLS LAST,
                    sample_id DESC
                """,
                (product_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()
    
