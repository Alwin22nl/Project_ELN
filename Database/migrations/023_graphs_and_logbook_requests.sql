BEGIN;

INSERT INTO role_permissions (role_name, permission_key)
VALUES ('admin', 'graphs.view'), ('admin', 'graphs.import')
ON CONFLICT DO NOTHING;

CREATE TABLE public.ambient_logbook_worker (
    singleton boolean PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    worker_id text NOT NULL,
    heartbeat_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.ambient_logbook_import_requests (
    request_id text PRIMARY KEY,
    requested_by integer NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    progress integer NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
    message text,
    requested_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);

CREATE UNIQUE INDEX ambient_logbook_one_active_request
ON public.ambient_logbook_import_requests ((TRUE))
WHERE status IN ('queued', 'running');

GRANT SELECT, INSERT, UPDATE, DELETE ON public.ambient_logbook_worker TO eln_app;
GRANT SELECT, INSERT, UPDATE ON public.ambient_logbook_import_requests TO eln_app;

COMMIT;
