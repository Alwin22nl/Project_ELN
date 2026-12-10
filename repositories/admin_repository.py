from database import get_connection, get_dict_cursor

class AdminRepository:
    def get_all_users(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT
                    user_id,
                    username,
                    name,
                    user_role,
                    active
                FROM users
                ORDER BY username
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def update_user_role(self, user_id, role, admin_role):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT user_id
                FROM users
                WHERE active = TRUE
                  AND user_role = %s
                ORDER BY user_id
                FOR UPDATE
                """,
                (admin_role,)
            )
            active_admin_ids = {
                row["user_id"]
                for row in cursor.fetchall()
            }

            cursor.execute(
                """
                SELECT user_id, user_role, active
                FROM users
                WHERE user_id = %s
                FOR UPDATE
                """,
                (user_id,)
            )
            user = cursor.fetchone()
            if not user:
                raise ValueError("Gebruiker niet gevonden.")

            if (
                user["active"]
                and user["user_role"] == admin_role
                and role != admin_role
                and len(active_admin_ids) <= 1
            ):
                raise ValueError(
                    "De laatste actieve admin kan niet worden gedegradeerd."
                )

            cursor.execute(
                """
                UPDATE users
                SET user_role = %s
                WHERE user_id = %s
                """,
                (role, user_id)
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def set_user_active(self, user_id, active, admin_role):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT user_id
                FROM users
                WHERE active = TRUE
                  AND user_role = %s
                ORDER BY user_id
                FOR UPDATE
                """,
                (admin_role,)
            )
            active_admin_ids = {
                row["user_id"]
                for row in cursor.fetchall()
            }

            cursor.execute(
                """
                SELECT user_id, user_role, active
                FROM users
                WHERE user_id = %s
                FOR UPDATE
                """,
                (user_id,)
            )
            user = cursor.fetchone()
            if not user:
                raise ValueError("Gebruiker niet gevonden.")

            if user["active"] == active:
                connection.commit()
                return False

            if (
                user["active"]
                and user["user_role"] == admin_role
                and not active
                and len(active_admin_ids) <= 1
            ):
                raise ValueError(
                    "De laatste actieve admin kan niet worden gedeactiveerd."
                )

            cursor.execute(
                """
                UPDATE users
                SET active = %s
                WHERE user_id = %s
                """,
                (active, user_id)
            )
            connection.commit()
            return True
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def get_audit_logs(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try: 
            cursor.execute(
                """
                SELECT
                    audit_log.audit_id,
                    audit_log.table_name,
                    audit_log.record_id,
                    audit_log.changed_at,
                    audit_log.old_values,
                    audit_log.new_values,
                    audit_log.reason,
                    users.username
                FROM audit_log
                JOIN users 
                ON users.user_id = audit_log.changed_by
                ORDER BY audit_log.changed_at DESC
                """
            )

            return cursor.fetchall()

        finally:
            cursor.close()
            connection.close()

    def reset_user_password(self, user_id, password_hash):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                UPDATE users
                SET
                    password_hash = %s,
                    must_change_password = TRUE
                WHERE user_id = %s
                """,
                (password_hash, user_id,)
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()

    def create_user(self, username, name, password_hash, role):
        connection = get_connection()
        cursor = connection.cursor()

        try: 
            cursor.execute(
                """
                INSERT INTO users
                (
                    username,
                    name,
                    password_hash,
                    user_role,
                    must_change_password,
                    active
                )
                VALUES 
                (%s,%s,%s,%s, TRUE, TRUE)
                """,
                (
                    username,
                    name,
                    password_hash,
                    role
                )
            )

            connection.commit()

        except Exception:
            connection.rollback()
            raise

        finally:
            cursor.close()
            connection.close()