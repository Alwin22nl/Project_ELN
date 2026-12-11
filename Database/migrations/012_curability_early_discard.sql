BEGIN;

ALTER TABLE curability_stage_attempt
    ADD COLUMN discarded_at TIMESTAMP WITHOUT TIME ZONE,
    ADD COLUMN discarded_by INTEGER REFERENCES users(user_id),
    ADD COLUMN discard_reason TEXT,
    ADD CONSTRAINT curability_stage_attempt_discard_details
        CHECK (
            (
                discarded_at IS NULL
                AND discarded_by IS NULL
                AND discard_reason IS NULL
            )
            OR (
                discarded_at IS NOT NULL
                AND discarded_by IS NOT NULL
                AND NULLIF(BTRIM(discard_reason), '') IS NOT NULL
            )
        ),
    ADD CONSTRAINT curability_stage_attempt_discard_before_removal
        CHECK (
            discarded_at IS NULL
            OR (
                removed_at IS NULL
                AND failed_at IS NULL
            )
        );

DROP INDEX curability_stage_attempt_one_active_stage;

CREATE UNIQUE INDEX curability_stage_attempt_one_active_stage
ON curability_stage_attempt (curability_preparation_id, stage)
WHERE failed_at IS NULL
AND discarded_at IS NULL;

COMMIT;
