BEGIN;

CREATE TABLE curability_stage_attempt (
    curability_stage_attempt_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    curability_preparation_id INTEGER NOT NULL
        REFERENCES curability_preparation(curability_preparation_id)
        ON DELETE CASCADE,
    stage VARCHAR(3) NOT NULL CHECK (stage IN ('24h', '7d')),
    attempt_number INTEGER NOT NULL CHECK (attempt_number > 0),
    prepared_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    prepared_by INTEGER NOT NULL REFERENCES users(user_id),
    removed_at TIMESTAMP WITHOUT TIME ZONE,
    removed_by INTEGER REFERENCES users(user_id),
    failed_at TIMESTAMP WITHOUT TIME ZONE,
    failed_by INTEGER REFERENCES users(user_id),
    repeat_reason TEXT,
    CONSTRAINT curability_stage_attempt_number_unique
        UNIQUE (curability_preparation_id, stage, attempt_number),
    CONSTRAINT curability_stage_attempt_removal_details
        CHECK (removed_by IS NULL OR removed_at IS NOT NULL),
    CONSTRAINT curability_stage_attempt_failure_after_removal
        CHECK (failed_at IS NULL OR removed_at IS NOT NULL),
    CONSTRAINT curability_stage_attempt_failure_details
        CHECK (
            (
                failed_at IS NULL
                AND failed_by IS NULL
                AND repeat_reason IS NULL
            )
            OR (
                failed_at IS NOT NULL
                AND failed_by IS NOT NULL
                AND NULLIF(BTRIM(repeat_reason), '') IS NOT NULL
            )
        )
);

CREATE UNIQUE INDEX curability_stage_attempt_one_active_stage
ON curability_stage_attempt (curability_preparation_id, stage)
WHERE failed_at IS NULL;

INSERT INTO curability_stage_attempt (
    curability_preparation_id,
    stage,
    attempt_number,
    prepared_at,
    prepared_by,
    removed_at
)
SELECT
    curability_preparation_id,
    '24h',
    1,
    prepared_date,
    operator_id,
    removed_24h_at
FROM curability_preparation
UNION ALL
SELECT
    curability_preparation_id,
    '7d',
    1,
    prepared_date,
    operator_id,
    removed_7d_at
FROM curability_preparation;

GRANT SELECT, INSERT, UPDATE
ON curability_stage_attempt
TO eln_app;

GRANT USAGE, SELECT
ON SEQUENCE curability_stage_attempt_curability_stage_attempt_id_seq
TO eln_app;

COMMIT;
