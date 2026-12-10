BEGIN;

ALTER TABLE public.mix_batches
ADD COLUMN IF NOT EXISTS initial_vtmo_kg numeric NOT NULL DEFAULT 0
    CHECK (initial_vtmo_kg >= 0);

ALTER TABLE public.mix_batches
ADD COLUMN IF NOT EXISTS total_vtmo_kg numeric;

UPDATE public.mix_batches
SET total_vtmo_kg = initial_vtmo_kg + vtmo_kg
WHERE total_vtmo_kg IS NULL
  AND vtmo_kg IS NOT NULL;

COMMIT;
