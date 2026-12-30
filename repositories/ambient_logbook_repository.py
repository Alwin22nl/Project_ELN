from psycopg2.extras import execute_values

from database import get_connection, get_dict_cursor

LOGBOOK_RECONCILE_LOCK = (192782, 1)


def get_graph_data(year):
    connection = get_connection()
    cursor = get_dict_cursor(connection)
    try:
        cursor.execute("""
            SELECT DISTINCT EXTRACT(YEAR FROM recorded_at)::integer AS year
            FROM public.ambient_logbook_readings
            WHERE present_in_source = TRUE
            ORDER BY year DESC
        """)
        years = [row["year"] for row in cursor.fetchall()]
        cursor.execute("""
            SELECT recorded_at, temperature_c, humidity_percent
            FROM public.ambient_logbook_readings
            WHERE present_in_source = TRUE
              AND recorded_at >= %s::timestamp
              AND recorded_at < %s::timestamp
            ORDER BY recorded_at
        """, (f"{year:04d}-01-01", f"{year + 1:04d}-01-01"))
        return years, cursor.fetchall()
    finally:
        cursor.close()
        connection.close()


def reconcile_readings(readings, ensure_source_unchanged, finish_import=None):
    connection = get_connection()
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", LOGBOOK_RECONCILE_LOCK)
                ensure_source_unchanged()
                cursor.execute("""
                    CREATE TEMP TABLE ambient_logbook_import (
                        recorded_at timestamp without time zone PRIMARY KEY,
                        temperature_c numeric NOT NULL,
                        humidity_percent numeric NOT NULL
                    ) ON COMMIT DROP
                """)
                execute_values(
                    cursor,
                    """INSERT INTO ambient_logbook_import
                       (recorded_at, temperature_c, humidity_percent) VALUES %s""",
                    readings,
                    page_size=1000,
                )
                cursor.execute("""
                    INSERT INTO public.ambient_logbook_readings
                        (recorded_at, temperature_c, humidity_percent, present_in_source)
                    SELECT recorded_at, temperature_c, humidity_percent, TRUE
                    FROM ambient_logbook_import
                    ON CONFLICT (recorded_at) DO UPDATE SET
                        temperature_c = EXCLUDED.temperature_c,
                        humidity_percent = EXCLUDED.humidity_percent,
                        present_in_source = TRUE
                """)
                cursor.execute("""
                    UPDATE public.ambient_logbook_readings AS reading
                    SET present_in_source = FALSE
                    WHERE reading.present_in_source = TRUE
                      AND NOT EXISTS (
                          SELECT 1 FROM ambient_logbook_import AS imported
                          WHERE imported.recorded_at = reading.recorded_at
                      )
                """)
                ensure_source_unchanged()
                if finish_import is not None:
                    finish_import(cursor)
    finally:
        connection.close()
