BEGIN;

ALTER TABLE public.mix_batches
ADD COLUMN initial_weight_expression text;

COMMIT;
