BEGIN;

ALTER TABLE change_requests
    ADD COLUMN mix_batch_id integer REFERENCES mix_batches(mix_batch_id),
    ADD COLUMN mix_context jsonb;

ALTER TABLE change_requests
    ADD CONSTRAINT change_requests_mix_target_check CHECK (
        mix_batch_id IS NULL OR (
            sample_id IS NULL AND table_name = 'mix_batches'
            AND record_id = mix_batch_id AND mix_context IS NOT NULL
        )
    );

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'eln_app') THEN
        GRANT UPDATE (
            batch_nr, product_id, mix_date, initial_weight_kg, initial_weight_expression,
            initial_vtmo_kg, moisture_ppm, remark, vtmo_kg, total_vtmo_kg, new_total_weight_kg
        ) ON mix_batches TO eln_app;
    END IF;
END
$$;

COMMIT;
