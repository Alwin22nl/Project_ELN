from uuid import uuid4

from database import get_connection, get_dict_cursor


class ImportAlreadyRunning(RuntimeError):
    pass


def get_status():
    connection = get_connection()
    cursor = get_dict_cursor(connection)
    try:
        cursor.execute("""
            SELECT COALESCE((
                SELECT heartbeat_at > now() - interval '30 seconds'
                FROM public.ambient_logbook_worker WHERE singleton = TRUE
            ), FALSE) AS available
        """)
        available = cursor.fetchone()["available"]
        cursor.execute("""
            SELECT request_id, status, progress, message
            FROM public.ambient_logbook_import_requests
            ORDER BY CASE WHEN status IN ('queued', 'running') THEN 0 ELSE 1 END,
                     requested_at DESC, request_id DESC LIMIT 1
        """)
        return {"available": available, "request": cursor.fetchone()}
    finally:
        cursor.close()
        connection.close()


def start_request(requested_by):
    connection = get_connection()
    try:
        with connection:
            with connection.cursor() as cursor:
                request_id = str(uuid4())
                cursor.execute("""
                    INSERT INTO public.ambient_logbook_import_requests
                        (request_id, requested_by, status)
                    VALUES (%s, %s, 'running')
                """, (request_id, requested_by))
                return request_id
    finally:
        connection.close()


def start_worker(connection, worker_id):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", (192782, 2))
        if not cursor.fetchone()[0]:
            raise ImportAlreadyRunning("Er is al een logboekimport actief.")
        cursor.execute("""
            UPDATE public.ambient_logbook_import_requests
            SET status = 'failed', message = 'Import onderbroken; probeer opnieuw.',
                finished_at = now()
            WHERE status IN ('queued', 'running')
        """)
        cursor.execute("""
            INSERT INTO public.ambient_logbook_worker (singleton, worker_id, heartbeat_at)
            VALUES (TRUE, %s, now())
            ON CONFLICT (singleton) DO UPDATE
            SET worker_id = EXCLUDED.worker_id, heartbeat_at = EXCLUDED.heartbeat_at
        """, (worker_id,))


def heartbeat(connection, worker_id):
    with connection.cursor() as cursor:
        cursor.execute("""
            UPDATE public.ambient_logbook_worker SET heartbeat_at = now()
            WHERE singleton = TRUE AND worker_id = %s
        """, (worker_id,))
        if cursor.rowcount != 1:
            raise RuntimeError("De logboekimporter heeft zijn werkerslot verloren.")


def stop_worker(connection, worker_id):
    with connection.cursor() as cursor:
        cursor.execute("""
            DELETE FROM public.ambient_logbook_worker
            WHERE singleton = TRUE AND worker_id = %s
        """, (worker_id,))


def set_progress(request_id, progress):
    connection = get_connection()
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE public.ambient_logbook_import_requests
                    SET progress = %s WHERE request_id = %s AND status = 'running'
                """, (progress, request_id))
                if cursor.rowcount != 1:
                    raise RuntimeError("De importaanvraag is niet meer actief.")
    finally:
        connection.close()


def finish_request(cursor, request_id, worker_id):
    cursor.execute("""
        UPDATE public.ambient_logbook_import_requests
        SET status = 'succeeded', progress = 100, message = NULL, finished_at = now()
        WHERE request_id = %s AND status = 'running'
          AND EXISTS (
              SELECT 1 FROM public.ambient_logbook_worker
              WHERE singleton = TRUE AND worker_id = %s
          )
    """, (request_id, worker_id))
    if cursor.rowcount != 1:
        raise RuntimeError("De importaanvraag is niet meer actief.")


def fail_request(request_id, message):
    connection = get_connection()
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE public.ambient_logbook_import_requests
                    SET status = 'failed', message = %s, finished_at = now()
                    WHERE request_id = %s AND status = 'running'
                """, (message, request_id))
    finally:
        connection.close()
