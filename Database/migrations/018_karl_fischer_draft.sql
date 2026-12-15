BEGIN;

CREATE TABLE public.karl_fischer_draft (
    singleton_id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (singleton_id = 1),
    revision BIGINT NOT NULL DEFAULT 0 CHECK (revision >= 0),
    draft_data JSONB NOT NULL DEFAULT '{}'::jsonb
        CHECK (jsonb_typeof(draft_data) = 'object'),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO public.karl_fischer_draft (singleton_id) VALUES (1);

GRANT SELECT, UPDATE ON public.karl_fischer_draft TO eln_app;

COMMIT;
