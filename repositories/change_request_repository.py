from database import get_connection, get_dict_cursor

from psycopg2 import sql
from psycopg2.errors import UniqueViolation
from psycopg2.extras import Json
from services.mix_batch_changes import MIX_CHANGE_FIELDS, prepare_mix_change
from services.sample_product_limit_review import review_sample_limits


class ChangeRequestRepository:
    def get_sample_product(self, sample_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute(
                """SELECT s.sample_id, s.batch_nr, s.prod_date, s.product_id, s.mix_batch_id,
                          p.product_name, m.batch_nr AS mix_batch_nr
                   FROM samples s JOIN products p ON p.product_id = s.product_id
                   LEFT JOIN mix_batches m ON m.mix_batch_id = s.mix_batch_id
                   WHERE s.sample_id = %s""",
                (sample_id,),
            )
            return cursor.fetchone()
        finally:
            cursor.close()
            connection.close()

    def create_sample_product_request(self, requested_by, sample_id, reason, context):
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute(
                """INSERT INTO change_requests
                   (requested_by, sample_id, table_name, record_id, field_name,
                    old_value, new_value, reason, sample_product_context)
                   VALUES (%s, %s, 'samples', %s, 'product_id', %s, %s, %s, %s)
                   RETURNING change_request_id""",
                (requested_by, sample_id, sample_id, context["old_product_name"],
                 context["new_product_name"], reason, Json(context)),
            )
            request_id = cursor.fetchone()[0]
            connection.commit()
            return request_id
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def approve_sample_product_request(self, change_request_id, reviewer_id, review_comment):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute("SELECT * FROM change_requests WHERE change_request_id = %s FOR UPDATE",
                           (change_request_id,))
            change = cursor.fetchone()
            if not change or change["status"] != "pending":
                raise ValueError("Deze wijzigingsaanvraag bestaat niet of is al behandeld.")
            if change["requested_by"] == reviewer_id:
                raise ValueError("Je kunt je eigen wijzigingsaanvraag niet goedkeuren.")
            context = change["sample_product_context"]
            if (change["table_name"] != "samples" or change["field_name"] != "product_id"
                    or change["record_id"] != change["sample_id"] or not isinstance(context, dict)):
                raise ValueError("Ongeldige productwijzigingsaanvraag.")
            old_product = context.get("old_product_id")
            new_product = context.get("new_product_id")
            old_mix = context.get("old_mix_batch_id")
            new_mix = context.get("new_mix_batch_id")
            if (type(old_product) is not int or old_product <= 0
                    or type(new_product) is not int or new_product <= 0 or old_product == new_product
                    or (old_mix is not None and (type(old_mix) is not int or old_mix <= 0))
                    or (new_mix is not None and (type(new_mix) is not int or new_mix <= 0))):
                raise ValueError("De opgeslagen productwijziging is ongeldig.")

            for product_id in sorted((old_product, new_product)):
                cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (192780, product_id))
            sample_id = change["sample_id"]
            cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (192781, sample_id))
            cursor.execute(
                """SELECT sample_id, batch_nr, product_id, mix_batch_id, prod_date
                   FROM samples WHERE sample_id = %s FOR UPDATE""", (sample_id,)
            )
            sample = cursor.fetchone()
            if (not sample or sample["product_id"] != old_product
                    or sample["mix_batch_id"] != old_mix
                    or sample["prod_date"].isoformat() != context.get("prod_date")):
                raise ValueError("De batch is inmiddels gewijzigd. Dien een nieuwe aanvraag in.")
            cursor.execute("SELECT product_id FROM products WHERE product_id = %s", (new_product,))
            if cursor.fetchone() is None:
                raise ValueError("Het gekozen product bestaat niet meer.")
            if new_mix is not None:
                cursor.execute("SELECT product_id FROM mix_batches WHERE mix_batch_id = %s FOR UPDATE", (new_mix,))
                mix = cursor.fetchone()
                if not mix or mix["product_id"] != new_product:
                    raise ValueError("De gekozen mix-batch hoort niet meer bij het nieuwe product.")

            cursor.execute(
                """SELECT sample_id, product_id, batch_sequence, prod_date, mix_batch_id
                   FROM samples WHERE product_id IN (%s, %s)
                   ORDER BY product_id, prod_date, sample_id FOR UPDATE""",
                (old_product, new_product),
            )
            original = {row["sample_id"]: dict(row) for row in cursor.fetchall()}
            cursor.execute("UPDATE samples SET product_id = %s, mix_batch_id = %s WHERE sample_id = %s",
                           (new_product, new_mix, sample_id))
            cursor.execute(
                """SELECT sample_id, product_id, batch_sequence, prod_date, mix_batch_id
                   FROM samples WHERE product_id IN (%s, %s)
                   ORDER BY product_id, prod_date, sample_id""",
                (old_product, new_product),
            )
            rows = cursor.fetchall()
            counters = {}
            for row in rows:
                product_id = row["product_id"]
                counters[product_id] = counters.get(product_id, 0) + 1
                new_sequence = counters[product_id]
                before = original[row["sample_id"]]
                old_values = {}
                new_values = {}
                if before["batch_sequence"] != new_sequence:
                    cursor.execute("UPDATE samples SET batch_sequence = %s WHERE sample_id = %s",
                                   (new_sequence, row["sample_id"]))
                    old_values["batch_sequence"] = before["batch_sequence"]
                    new_values["batch_sequence"] = new_sequence
                if row["sample_id"] == sample_id:
                    old_values.update(product_id=old_product, mix_batch_id=old_mix)
                    new_values.update(product_id=new_product, mix_batch_id=new_mix)
                if old_values:
                    cursor.execute(
                        """INSERT INTO audit_log
                           (table_name, record_id, changed_by, changed_at, old_values, new_values, reason)
                           VALUES ('samples', %s, %s, CURRENT_TIMESTAMP, %s, %s, %s)""",
                        (row["sample_id"], reviewer_id, Json(old_values), Json(new_values), change["reason"]),
                    )

            context["limit_evaluations"] = review_sample_limits(
                cursor, sample_id, new_product, sample["batch_nr"], change_request_id
            )
            cursor.execute(
                """UPDATE change_requests SET status = 'approved', reviewed_by = %s,
                   reviewed_at = CURRENT_TIMESTAMP, review_comment = %s, sample_product_context = %s
                   WHERE change_request_id = %s""",
                (reviewer_id, review_comment, Json(context), change_request_id),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def get_mix_batches(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute(
                """SELECT mix_batch_id, batch_nr FROM mix_batches
                   WHERE product_id = %s ORDER BY mix_date DESC, mix_batch_id DESC""",
                (product_id,)
            )
            return cursor.fetchall()
        finally:
            cursor.close()
            connection.close()

    def get_mix_batch(self, mix_batch_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        try:
            cursor.execute(
                """SELECT m.*, p.product_name,
                          EXISTS (SELECT 1 FROM samples s WHERE s.mix_batch_id = m.mix_batch_id)
                              AS has_linked_samples
                   FROM mix_batches m JOIN products p ON p.product_id = m.product_id
                   WHERE m.mix_batch_id = %s""",
                (mix_batch_id,)
            )
            return cursor.fetchone()
        finally:
            cursor.close()
            connection.close()

    def get_product_name(self, product_id):
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute("SELECT product_name FROM products WHERE product_id = %s", (product_id,))
            result = cursor.fetchone()
            return result[0] if result else None
        finally:
            cursor.close()
            connection.close()

    def mix_batch_number_exists(self, batch_nr, mix_batch_id):
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute(
                "SELECT EXISTS (SELECT 1 FROM mix_batches WHERE batch_nr = %s AND mix_batch_id <> %s)",
                (batch_nr, mix_batch_id)
            )
            return cursor.fetchone()[0]
        finally:
            cursor.close()
            connection.close()

    def create_mix_request(self, requested_by, mix_batch_id, field, reason, context):
        connection = get_connection()
        cursor = connection.cursor()
        try:
            cursor.execute(
                """INSERT INTO change_requests
                   (requested_by, sample_id, table_name, record_id, field_name,
                    old_value, new_value, reason, mix_batch_id, mix_context)
                   VALUES (%s, NULL, 'mix_batches', %s, %s, %s, %s, %s, %s, %s)
                   RETURNING change_request_id""",
                (requested_by, mix_batch_id, field, context["old_display"],
                 context["new_display"], reason, mix_batch_id, Json(context))
            )
            request_id = cursor.fetchone()[0]
            connection.commit()
            return request_id
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def approve_mix_request(self, change_request_id, reviewer_id, review_comment):
        connection = get_connection()
        cursor = get_dict_cursor(connection)
        field = None
        try:
            cursor.execute(
                "SELECT * FROM change_requests WHERE change_request_id = %s FOR UPDATE",
                (change_request_id,)
            )
            change = cursor.fetchone()
            if not change or change["status"] != "pending":
                raise ValueError("Deze wijzigingsaanvraag bestaat niet of is al behandeld.")
            if change["requested_by"] == reviewer_id:
                raise ValueError("Je kunt je eigen wijzigingsaanvraag niet goedkeuren.")
            if (change["table_name"] != "mix_batches" or change["mix_batch_id"] is None
                    or change["record_id"] != change["mix_batch_id"]
                    or change["field_name"] not in MIX_CHANGE_FIELDS):
                raise ValueError("Ongeldige mix-batchaanvraag.")

            cursor.execute(
                "SELECT * FROM mix_batches WHERE mix_batch_id = %s FOR UPDATE",
                (change["mix_batch_id"],)
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError("De mix-batch bestaat niet meer.")
            context = change["mix_context"]
            if not isinstance(context, dict) or not isinstance(context.get("raw_value"), str):
                raise ValueError("De opgeslagen mix-batchaanvraag is ongeldig.")
            field = change["field_name"]
            try:
                current = prepare_mix_change(row, field, context["raw_value"])
            except ValueError:
                raise ValueError(
                    "De oorspronkelijke waarde is inmiddels gewijzigd. Dien een nieuwe aanvraag in."
                ) from None
            if any(current[key] != context.get(key) for key in ("snapshot", "updates", "preview")):
                raise ValueError(
                    "De oorspronkelijke waarde is inmiddels gewijzigd. Dien een nieuwe aanvraag in."
                )
            updates = current["updates"]
            if field == "product_id":
                cursor.execute("SELECT 1 FROM products WHERE product_id = %s", (updates[field],))
                if cursor.fetchone() is None:
                    raise ValueError("Het gekozen product bestaat niet meer.")
                cursor.execute("SELECT 1 FROM samples WHERE mix_batch_id = %s LIMIT 1", (change["mix_batch_id"],))
                if cursor.fetchone() is not None:
                    raise ValueError("Het product kan niet worden gewijzigd: testbatches zijn gekoppeld.")
            if field == "batch_nr":
                cursor.execute(
                    "SELECT 1 FROM mix_batches WHERE batch_nr = %s AND mix_batch_id <> %s",
                    (updates[field], change["mix_batch_id"])
                )
                if cursor.fetchone() is not None:
                    raise ValueError("Dit mix-batchnummer bestaat al.")

            assignments = sql.SQL(", ").join(
                sql.SQL("{} = %s").format(sql.Identifier(name)) for name in updates
            )
            cursor.execute(
                sql.SQL("UPDATE mix_batches SET {} WHERE mix_batch_id = %s").format(assignments),
                tuple(updates.values()) + (change["mix_batch_id"],)
            )
            old_values = {name: None if row[name] is None else str(row[name]) for name in updates}
            cursor.execute(
                """INSERT INTO audit_log
                   (table_name, record_id, changed_by, changed_at, old_values, new_values, reason)
                   VALUES ('mix_batches', %s, %s, CURRENT_TIMESTAMP, %s, %s, %s)""",
                (change["mix_batch_id"], reviewer_id, Json(old_values), Json(updates), change["reason"])
            )
            cursor.execute(
                """UPDATE change_requests SET status='approved', reviewed_by=%s,
                   reviewed_at=CURRENT_TIMESTAMP, review_comment=%s WHERE change_request_id=%s""",
                (reviewer_id, review_comment, change_request_id)
            )
            connection.commit()
        except UniqueViolation as error:
            connection.rollback()
            if field == "batch_nr" and error.diag.table_name == "mix_batches":
                raise ValueError("Dit mix-batchnummer bestaat al.") from None
            raise
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def create_request(self, change_request):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO change_requests
                (
                    requested_by,
                    sample_id,
                    table_name,
                    record_id,
                    field_name,
                    old_value,
                    new_value,
                    reason
                )
                VALUES
                (%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING change_request_id
                """,
                (
                    change_request.requested_by,
                    change_request.sample_id,
                    change_request.table_name,
                    change_request.record_id,
                    change_request.field_name,
                    change_request.old_value,
                    change_request.new_value,
                    change_request.reason
                )
            )

            change_request_id = cursor.fetchone()[0]

            connection.commit()

            return change_request_id

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_batch_nr(self, sample_id):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT batch_nr
                FROM samples
                WHERE sample_id = %s
                """,
                (sample_id,)
            )

            result = cursor.fetchone()

            if result is None:
                return None

            return result[0]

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


    def get_batches(self, product_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    sample_id,
                    batch_nr
                FROM samples
                WHERE product_id = %s
                ORDER BY sample_id DESC
                """,
                (product_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_tensile_specimens(self, sample_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    specimen_id,
                    specimen_no
                FROM tensile_specimen
                WHERE sample_id = %s
                ORDER BY specimen_no
                """,
                (sample_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_test_records(
        self,
        table_name,
        id_column,
        sample_id,
        has_afterstorage
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            if has_afterstorage:
                query = sql.SQL(
                    """
                    SELECT
                        {id_column} AS record_id,
                        afterstorage_id
                    FROM {table_name}
                    WHERE sample_id = %s
                    ORDER BY {id_column}
                    """
                ).format(
                    id_column=sql.Identifier(id_column),
                    table_name=sql.Identifier(table_name)
                )

            else:

                query = sql.SQL(
                    """
                    SELECT
                        {id_column} AS record_id,
                        NULL::INTEGER AS afterstorage_id
                    FROM {table_name}
                    WHERE sample_id = %s
                    ORDER BY {id_column}
                    """
                ).format(
                    id_column=sql.Identifier(id_column),
                    table_name=sql.Identifier(table_name)
                )

            cursor.execute(
                query,
                (sample_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_test_fields(
        self,
        table_name,
        id_column,
        record_id,
        field_names
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            columns = sql.SQL(", ").join(
                sql.Identifier(field)
                for field in field_names
            )

            query = sql.SQL(
                """
                SELECT {columns}
                FROM {table_name}
                WHERE {id_column} = %s
                """
            ).format(
                columns=columns,
                table_name=sql.Identifier(table_name),
                id_column=sql.Identifier(id_column)
            )

            cursor.execute(
                query,
                (record_id,)
            )

            return cursor.fetchone()

        finally:
            cursor.close()
            connection.close()


    def get_current_value(
        self,
        table_name,
        id_column,
        record_id,
        sample_id,
        field_name
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            query = sql.SQL(
                """
                SELECT {field_name} AS current_value
                FROM {table_name}
                WHERE {id_column} = %s
                  AND sample_id = %s
                """
            ).format(
                field_name=sql.Identifier(field_name),
                table_name=sql.Identifier(table_name),
                id_column=sql.Identifier(id_column)
            )

            cursor.execute(
                query,
                (
                    record_id,
                    sample_id
                )
            )

            result = cursor.fetchone()

            if result is None:
                return None

            return result["current_value"]

        finally:
            cursor.close()
            connection.close()

    def get_requests_by_user(self, user_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    cr.change_request_id,
                    cr.table_name,
                    cr.sample_id,
                    COALESCE(m.batch_nr, s.batch_nr) AS batch_nr,
                    cr.mix_batch_id,
                    cr.mix_context,
                    cr.sample_product_context,
                    cr.record_id,
                    cr.field_name,
                    cr.old_value,
                    cr.new_value,
                    cr.reason,
                    cr.status,
                    cr.requested_at,
                    cr.reviewed_at,
                    cr.review_comment
                FROM change_requests AS cr
                LEFT JOIN samples AS s
                ON s.sample_id = cr.sample_id
                LEFT JOIN mix_batches AS m
                ON m.mix_batch_id = cr.mix_batch_id
                WHERE cr.requested_by = %s
                ORDER BY cr.requested_at DESC, cr.change_request_id DESC
                """,
                (user_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def get_pending_requests(self, reviewer_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    cr.change_request_id,
                    cr.sample_id,
                    COALESCE(m.batch_nr, s.batch_nr) AS batch_nr,
                    cr.mix_batch_id,
                    cr.mix_context,
                    cr.sample_product_context,
                    cr.requested_by,
                    u.name AS requested_by_name,
                    cr.table_name,
                    cr.record_id,
                    cr.field_name,
                    cr.old_value,
                    cr.new_value,
                    cr.reason,
                    cr.status,
                    cr.requested_at
                FROM change_requests AS cr
                JOIN users AS u
                ON u.user_id = cr.requested_by
                LEFT JOIN samples AS s
                ON s.sample_id = cr.sample_id
                LEFT JOIN mix_batches AS m
                ON m.mix_batch_id = cr.mix_batch_id
                WHERE cr.status = 'pending'
                  AND cr.requested_by <> %s
                ORDER BY cr.requested_at ASC
                """,
                (reviewer_id,)
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def review_request(
        self,
        change_request_id,
        status,
        reviewed_by,
        review_comment
    ):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                UPDATE change_requests
                SET
                    status = %s,
                    reviewed_by = %s,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_comment = %s
                WHERE change_request_id = %s
                  AND status = 'pending'
                  AND requested_by <> %s
                RETURNING change_request_id
                """,
                (
                    status,
                    reviewed_by,
                    review_comment,
                    change_request_id,
                    reviewed_by
                )
            )

            updated = cursor.fetchone()

            if updated is None:
                connection.rollback()
                return False

            connection.commit()

            return True

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def get_request(self, change_request_id):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    change_request_id,
                    requested_by,
                    sample_id,
                    table_name,
                    record_id,
                    field_name,
                    old_value,
                    new_value,
                    reason,
                    status,
                    mix_batch_id
                FROM change_requests
                WHERE change_request_id = %s
                """,
                (change_request_id,)
            )

            return cursor.fetchone()

        finally:
            cursor.close()
            connection.close()

    def approve_and_apply_change(
        self,
        change_request_id,
        reviewer_id,
        table_name,
        id_column,
        field_name,
        review_comment,
        recalculate=None
    ):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    change_request_id,
                    requested_by,
                    sample_id,
                    table_name,
                    record_id,
                    field_name,
                    old_value,
                    new_value,
                    reason,
                    status
                FROM change_requests
                WHERE change_request_id = %s
                FOR UPDATE
                """,
                (change_request_id,)
            )

            change = cursor.fetchone()

            if change is None:
                raise ValueError(
                    "Wijzigingsaanvraag bestaat niet."
                )

            if change["status"] != "pending":
                raise ValueError(
                    "Deze wijzigingsaanvraag is al behandeld."
                )

            if change["requested_by"] == reviewer_id:
                raise ValueError(
                    "Je kunt je eigen wijzigingsaanvraag niet goedkeuren."
                )

            if change["table_name"] != table_name:
                raise ValueError(
                    "Ongeldige tabel voor deze wijziging."
                )

            if change["field_name"] != field_name:
                raise ValueError(
                    "Ongeldig veld voor deze wijziging."
                )

            if change["sample_id"] is not None and table_name != "samples":
                cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", (192781, change["sample_id"]))

            query = sql.SQL(
                """
                SELECT {field}
                FROM {table}
                WHERE {id_column} = %s
                FOR UPDATE
                """
            ).format(
                field=sql.Identifier(field_name),
                table=sql.Identifier(table_name),
                id_column=sql.Identifier(id_column)
            )

            cursor.execute(
                query,
                (change["record_id"],)
            )

            current_record = cursor.fetchone()

            if current_record is None:
                raise ValueError(
                    "Het oorspronkelijke testresultaat bestaat niet meer."
                )

            current_value = current_record[field_name]

            current_text = (
                None
                if current_value is None
                else str(current_value)
            )

            stored_old_text = (
                None
                if change["old_value"] is None
                else str(change["old_value"])
            )

            if current_text != stored_old_text:
                raise ValueError(
                    "De oorspronkelijke waarde is inmiddels gewijzigd. "
                    "De aanvraag kan daarom niet automatisch worden uitgevoerd."
                )

            old_values = {
                field_name: current_text
            }

            new_values = {
                field_name: change["new_value"]
            }

            calculated_field = None
            source_fields = None
            calculation_group = None

            if recalculate:
                if (
                    "field" in recalculate
                    and "source_fields" in recalculate
                ):

                    if field_name in recalculate["source_fields"]:

                        calculated_field = recalculate["field"]
                        source_fields = recalculate["source_fields"]

                else:

                    for group_name, rule in recalculate.items():

                        trigger_fields = rule.get(
                            "trigger_fields",
                            []
                        )

                        if field_name in trigger_fields:

                            calculated_field = rule["result_field"]
                            source_fields = trigger_fields
                            calculation_group = group_name

                            break

            if calculated_field is not None:

                calculated_query = sql.SQL(
                    """
                    SELECT {calculated_field}
                    FROM {table}
                    WHERE {id_column} = %s
                    """
                ).format(
                    calculated_field=sql.Identifier(
                        calculated_field
                    ),
                    table=sql.Identifier(table_name),
                    id_column=sql.Identifier(id_column)
                )

                cursor.execute(
                    calculated_query,
                    (change["record_id"],)
                )

                calculated_record = cursor.fetchone()

                if calculated_record is None:
                    raise ValueError(
                        "De berekende waarde kon niet worden gevonden."
                    )

                old_calculated_value = calculated_record[
                    calculated_field
                ]

                old_values[calculated_field] = (
                    None
                    if old_calculated_value is None
                    else str(old_calculated_value)
                )

            update_query = sql.SQL(
                """
                UPDATE {table}
                SET {field} = %s
                WHERE {id_column} = %s
                """
            ).format(
                table=sql.Identifier(table_name),
                field=sql.Identifier(field_name),
                id_column=sql.Identifier(id_column)
            )

            cursor.execute(
                update_query,
                (
                    change["new_value"],
                    change["record_id"]
                )
            )

            if calculated_field is not None:

                columns = sql.SQL(", ").join(
                    sql.Identifier(field)
                    for field in source_fields
                )

                source_query = sql.SQL(
                    """
                    SELECT {columns}
                    FROM {table}
                    WHERE {id_column} = %s
                    """
                ).format(
                    columns=columns,
                    table=sql.Identifier(table_name),
                    id_column=sql.Identifier(id_column)
                )

                cursor.execute(
                    source_query,
                    (change["record_id"],)
                )

                result = cursor.fetchone()

                if result is None:
                    raise ValueError(
                        "De waarden voor herberekening "
                        "konden niet worden gevonden."
                    )

                if table_name == "shore_a":

                    values = [
                        float(result[field])
                        for field in source_fields
                    ]

                    new_calculated_value = round(
                        sum(values) / len(values),
                        0
                    )

                elif table_name == "density":

                    vessel_full = float(
                        result["vessel_full"]
                    )

                    vessel_empty = float(
                        result["vessel_empty"]
                    )

                    vessel_volume = float(
                        result["vessel_volume"]
                    )

                    if vessel_volume == 0:
                        raise ValueError(
                            "Vessel volume kan niet 0 zijn."
                        )

                    new_calculated_value = round(
                        (
                            vessel_full
                            - vessel_empty
                        )
                        / vessel_volume,
                        2
                    )

                elif table_name == "initial_tack":

                    area = float(
                        result["area"]
                    )

                    area_weight = float(
                        result["area_weight"]
                    )

                    added_weight = float(
                        result["added_weight"]
                    )

                    if area == 0:
                        raise ValueError(
                            "Oppervlakte kan niet 0 zijn."
                        )

                    new_calculated_value = round(
                        (
                            area_weight
                            + added_weight
                        )
                        / area,
                        2
                    )

                elif table_name == "tensile_specimen":

                    values = [
                        float(result[field])
                        for field in source_fields
                    ]

                    tensile_rule = recalculate[
                        calculation_group
                    ]

                    decimal_places = tensile_rule.get(
                        "round",
                        2
                    )

                    new_calculated_value = round(
                        sum(values) / len(values),
                        decimal_places
                    )

                else:
                    raise ValueError(
                        f"Geen herberekening ingesteld voor "
                        f"tabel '{table_name}'."
                    )

                calculated_update = sql.SQL(
                    """
                    UPDATE {table}
                    SET {calculated_field} = %s
                    WHERE {id_column} = %s
                    """
                ).format(
                    table=sql.Identifier(table_name),
                    calculated_field=sql.Identifier(
                        calculated_field
                    ),
                    id_column=sql.Identifier(id_column)
                )

                cursor.execute(
                    calculated_update,
                    (
                        new_calculated_value,
                        change["record_id"]
                    )
                )

                new_values[calculated_field] = str(
                    new_calculated_value
                )

            cursor.execute(
                """
                INSERT INTO audit_log
                (
                    table_name,
                    record_id,
                    changed_by,
                    changed_at,
                    old_values,
                    new_values,
                    reason
                )
                VALUES
                (
                    %s,
                    %s,
                    %s,
                    CURRENT_TIMESTAMP,
                    %s,
                    %s,
                    %s
                )
                """,
                (
                    table_name,
                    change["record_id"],
                    reviewer_id,
                    Json(old_values),
                    Json(new_values),
                    change["reason"]
                )
            )

            if change["sample_id"] is not None and table_name != "samples":
                cursor.execute(
                    """SELECT s.product_id, s.batch_nr
                       FROM samples s WHERE s.sample_id = %s AND EXISTS (
                           SELECT 1 FROM change_requests cr
                           WHERE cr.sample_id = s.sample_id AND cr.status = 'approved'
                             AND cr.sample_product_context IS NOT NULL
                       )""",
                    (change["sample_id"],),
                )
                corrected_sample = cursor.fetchone()
                if corrected_sample:
                    review_sample_limits(
                        cursor, change["sample_id"], corrected_sample["product_id"],
                        corrected_sample["batch_nr"], change_request_id, event="resultaatcorrectie",
                    )

            cursor.execute(
                """
                UPDATE change_requests
                SET
                    status = 'approved',
                    reviewed_by = %s,
                    reviewed_at = CURRENT_TIMESTAMP,
                    review_comment = %s
                WHERE change_request_id = %s
                """,
                (
                    reviewer_id,
                    review_comment,
                    change_request_id
                )
            )

            connection.commit()


        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def has_open_requests_for_user(self, user_id):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM change_requests
                    WHERE status = 'pending'
                    AND requested_by <> %s
                )
                """,
                (user_id,)
            )

            return cursor.fetchone()[0]

        finally:
            cursor.close()
            connection.close()