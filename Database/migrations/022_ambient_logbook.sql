BEGIN;

CREATE TABLE public.ambient_logbook_readings (
    recorded_at timestamp without time zone PRIMARY KEY,
    temperature_c numeric NOT NULL,
    humidity_percent numeric NOT NULL,
    present_in_source boolean NOT NULL DEFAULT TRUE
);

GRANT SELECT, INSERT, UPDATE ON public.ambient_logbook_readings TO eln_app;

COMMIT;
