BEGIN;

ALTER TABLE change_requests ADD COLUMN sample_product_context jsonb;
ALTER TABLE change_requests ADD CONSTRAINT change_requests_sample_product_check CHECK (
    sample_product_context IS NULL OR (
        sample_id IS NOT NULL AND table_name = 'samples'
        AND record_id = sample_id AND field_name = 'product_id'
        AND mix_batch_id IS NULL
    )
);

GRANT UPDATE (product_id, batch_sequence, mix_batch_id) ON samples TO eln_app;

CREATE FUNCTION lock_sample_result_change() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    old_sample integer;
    new_sample integer;
BEGIN
    IF TG_OP <> 'INSERT' THEN old_sample := OLD.sample_id; END IF;
    IF TG_OP <> 'DELETE' THEN new_sample := NEW.sample_id; END IF;
    IF old_sample IS NOT NULL AND new_sample IS NOT NULL AND old_sample <> new_sample THEN
        PERFORM pg_advisory_xact_lock_shared(192781, LEAST(old_sample, new_sample));
        PERFORM pg_advisory_xact_lock_shared(192781, GREATEST(old_sample, new_sample));
    ELSE
        PERFORM pg_advisory_xact_lock_shared(192781, COALESCE(old_sample, new_sample));
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON rheology
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON curability
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON shore_a
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON density
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON tensile_specimen
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON tensile_strength
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON adhesion
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON epdm_adhesion
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON initial_tack
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();
CREATE TRIGGER lock_result_change BEFORE INSERT OR UPDATE OR DELETE ON skinformation
FOR EACH ROW EXECUTE FUNCTION lock_sample_result_change();

COMMIT;
