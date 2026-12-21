BEGIN;

CREATE TABLE public.skinformation_draft (
    skinformation_draft_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operator_id INTEGER NOT NULL UNIQUE
        REFERENCES public.users(user_id) ON DELETE CASCADE,
    draft_data JSONB NOT NULL DEFAULT '[]'::jsonb
        CHECK (jsonb_typeof(draft_data) = 'array'),
    timer_elapsed_seconds INTEGER NOT NULL DEFAULT 0
        CHECK (timer_elapsed_seconds >= 0),
    timer_started_at TIMESTAMP WITH TIME ZONE,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

GRANT SELECT, INSERT, UPDATE, DELETE
ON public.skinformation_draft
TO eln_app;

GRANT USAGE, SELECT
ON SEQUENCE public.skinformation_draft_skinformation_draft_id_seq
TO eln_app;

COMMIT;
