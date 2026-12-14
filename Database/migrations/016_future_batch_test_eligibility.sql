BEGIN;

ALTER TABLE public.samples
    ADD COLUMN use_updated_test_eligibility boolean NOT NULL DEFAULT false;

ALTER TABLE public.samples
    ALTER COLUMN use_updated_test_eligibility SET DEFAULT true;

COMMIT;
