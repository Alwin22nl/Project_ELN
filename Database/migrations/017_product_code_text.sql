BEGIN;

ALTER TABLE public.products
    ALTER COLUMN product_code TYPE text USING product_code::text;

COMMIT;

BEGIN;
SELECT product_id, product_code, product_name
FROM public.products WHERE product_id = 13;

UPDATE public.products SET product_code = '01'
WHERE product_id = 13 AND product_code = '1'
RETURNING product_id, product_code, product_name;

COMMIT;