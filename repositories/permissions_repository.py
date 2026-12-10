from database import get_connection, get_dict_cursor
from psycopg2.errors import UniqueViolation


class PermissionsRepository:
    def get_roles(self):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT role_name
                FROM app_roles
                ORDER BY lower(role_name), role_name
                """
            )
            return [row["role_name"] for row in cursor.fetchall()]
        finally:
            cursor.close()
            connection.close()

    def role_exists(self, role_name):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM app_roles
                    WHERE lower(role_name) = lower(%s)
                )
                """,
                (role_name,)
            )
            return cursor.fetchone()[0]
        finally:
            cursor.close()
            connection.close()

    def get_permissions_for_role(self, role_name):
        connection = get_connection()
        cursor = get_dict_cursor(connection)

        try:
            cursor.execute(
                """
                SELECT permission_key
                FROM role_permissions
                WHERE role_name = %s
                """,
                (role_name,)
            )
            return {
                row["permission_key"]
                for row in cursor.fetchall()
            }
        finally:
            cursor.close()
            connection.close()

    def create_role(self, role_name):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                INSERT INTO app_roles (role_name)
                VALUES (%s)
                ON CONFLICT DO NOTHING
                RETURNING role_name
                """,
                (role_name,)
            )
            if cursor.fetchone() is None:
                raise ValueError("Deze rol bestaat al.")

            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def rename_role(self, role_name, new_role_name):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            try:
                cursor.execute(
                    """
                    UPDATE app_roles
                    SET role_name = %s
                    WHERE role_name = %s
                    """,
                    (new_role_name, role_name)
                )
            except UniqueViolation as error:
                raise ValueError("Deze rol bestaat al.") from error

            if cursor.rowcount != 1:
                raise ValueError("Onbekende rol.")

            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def delete_role(self, role_name, replacement_role):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                """
                UPDATE users
                SET user_role = %s
                WHERE user_role = %s
                """,
                (replacement_role, role_name)
            )
            cursor.execute(
                """
                DELETE FROM app_roles
                WHERE role_name = %s
                """,
                (role_name,)
            )
            if cursor.rowcount != 1:
                raise ValueError("Onbekende rol.")

            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()

    def replace_role_permissions(self, role_name, permission_keys):
        connection = get_connection()
        cursor = connection.cursor()

        try:
            cursor.execute(
                "DELETE FROM role_permissions WHERE role_name = %s",
                (role_name,)
            )

            if permission_keys:
                cursor.executemany(
                    """
                    INSERT INTO role_permissions (role_name, permission_key)
                    VALUES (%s, %s)
                    """,
                    [
                        (role_name, permission_key)
                        for permission_key in permission_keys
                    ]
                )

            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
            connection.close()
