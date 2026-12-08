from models.shore_a import ShoreAPrepResult, ShoreATestResult
from database import get_connection, get_dict_cursor

class ShoreARepository:
    def add_prep_result(self, result: ShoreAPrepResult):
        self.add_prep_results([result])

    def add_prep_results(self, results: list[ShoreAPrepResult]):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            sample_ids = [int(result.sample_id) for result in results]
            if len(sample_ids) != len(set(sample_ids)):
                raise ValueError("Dezelfde batch is meerdere keren geselecteerd.")

            eligible_ids = {
                row["sample_id"]
                for row in self._get_samples_for_prep(cursor)
            }
            if any(sample_id not in eligible_ids for sample_id in sample_ids):
                raise ValueError(
                    "Een of meer batches zijn niet meer beschikbaar. "
                    "Ververs de pagina en probeer het opnieuw."
                )

            for result in results:
                cursor.execute(
                    """
                    INSERT INTO shore_a_preparation
                    (
                        sample_id,
                        operator_id,
                        remark,
                        prepared_date
                    )
                    VALUES (%s,%s,%s,%s)
                    """,
                    (
                        result.sample_id,
                        result.operator_id,
                        result.remark,
                        result.prepared_date,
                    )
                )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def submit_test_result(self, result: ShoreATestResult, shore_a_avg: float):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO shore_a
                (
                    sample_id,
                    operator_id,
                    remark,
                    shore_a_1,
                    shore_a_2,
                    shore_a_3,
                    shore_a_avg,
                    temperature,
                    humidity
                )
                VALUES
                (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                (
                    result.sample_id,
                    result.operator_id,
                    result.remark,
                    result.shore_a_1,
                    result.shore_a_2,
                    result.shore_a_3,
                    shore_a_avg,
                    result.temperature,
                    result.humidity
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def _get_samples_for_prep(self, cursor, product_id=None):
        product_filter = ""
        params = ()
        if product_id is not None:
            product_filter = "AND samples.product_id = %s"
            params = (product_id,)

        cursor.execute(
            """
                SELECT
                    samples.sample_id,
                    samples.batch_nr AS display_name,
                    products.product_name
                FROM samples
                JOIN products
                ON products.product_id = samples.product_id
                JOIN product_test_requirements
                ON product_test_requirements.product_id = products.product_id
                LEFT JOIN shore_a_preparation AS shore_a_prep
                ON shore_a_prep.sample_id = samples.sample_id
                WHERE product_test_requirements.test_type_id = 3
                {product_filter}
                AND shore_a_prep.sample_id IS NULL
                AND samples.prod_date <= CURRENT_DATE - 7
                AND
                (
                    samples.batch_sequence = 1
                    OR
                    MOD(
                        samples.batch_sequence,
                        product_test_requirements.frequency
                    ) = 0
                )
                ORDER BY samples.product_id, samples.sample_id;
            """.format(product_filter=product_filter),
            params
        )
        return cursor.fetchall()

    def get_samples_for_prep(self, product_id=None):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            return self._get_samples_for_prep(cursor, product_id)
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
                    samples.batch_nr AS display_name,
                    products.product_name
                FROM shore_a_preparation AS shore_a_prep
                JOIN samples
                ON samples.sample_id = shore_a_prep.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN shore_a
                ON shore_a.sample_id = samples.sample_id
                WHERE shore_a.sample_id IS NULL
                AND shore_a_prep.prepared_date::date <= CURRENT_DATE - INTERVAL '7 days'
                ORDER BY products.product_name, samples.sample_id;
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
                JOIN product_test_requirements
                ON product_test_requirements.product_id = products.product_id
                WHERE product_test_requirements.test_type_id = 3
                ORDER BY products.product_name
                """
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
                    samples.batch_nr,
                    shore_a.shore_a_1,
                    shore_a.shore_a_2,
                    shore_a.shore_a_3,
                    shore_a.shore_a_avg,
                    shore_a.temperature,
                    shore_a.humidity
                FROM shore_a
                JOIN samples
                ON samples.sample_id = shore_a.sample_id
                ORDER BY shore_a.shore_a_id DESC
                LIMIT %s
                """,
                (limit,),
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
                    samples.batch_nr,
                    products.product_name,
                    shore_a_prep.prepared_date
                FROM shore_a_preparation AS shore_a_prep
                JOIN samples
                ON samples.sample_id = shore_a_prep.sample_id
                JOIN products
                ON products.product_id = samples.product_id
                LEFT JOIN shore_a
                ON shore_a.sample_id = samples.sample_id
                WHERE shore_a.sample_id IS NULL
                ORDER BY prepared_date DESC
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def shore_a_prep_exists(self, sample_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 1
                FROM shore_a_preparation
                WHERE sample_id = %s
                LIMIT 1
                """,
                (sample_id,)
            )

            return cursor.fetchone() is not None

        finally:
            cursor.close()
            connection.close()

    def shore_a_exists(self, sample_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT 1 
                FROM shore_a
                WHERE sample_id = %s
                LIMIT 1
                """,
                (sample_id,)
            )

            return cursor.fetchone() is not None

        finally:
            cursor.close()
            connection.close()