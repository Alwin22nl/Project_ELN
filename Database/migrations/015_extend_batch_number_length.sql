BEGIN;

ALTER TABLE public.samples
    ALTER COLUMN batch_nr TYPE character varying(25);

COMMIT;
