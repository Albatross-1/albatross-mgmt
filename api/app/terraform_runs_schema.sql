BEGIN;

SELECT pg_advisory_xact_lock(42, 4);

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run (
    run_id uuid PRIMARY KEY,
    stack_id text NOT NULL,
    source text NOT NULL,
    external_run_id text NOT NULL,
    revision text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'canceled')),
    started_at timestamptz,
    updated_at timestamptz NOT NULL,
    finished_at timestamptz,
    UNIQUE (stack_id, source, external_run_id),
    CHECK (started_at IS NULL OR started_at <= updated_at),
    CHECK (finished_at IS NULL OR finished_at <= updated_at)
);

CREATE INDEX IF NOT EXISTS albatross_terraform_run_stack_updated
    ON public.albatross_terraform_run (stack_id, updated_at DESC, run_id DESC);

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run_result (
    run_id uuid PRIMARY KEY REFERENCES public.albatross_terraform_run (run_id) ON DELETE CASCADE,
    revision text NOT NULL CHECK (revision ~ '^[0-9a-f]{64}$')
);

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run_event (
    run_id uuid NOT NULL REFERENCES public.albatross_terraform_run (run_id) ON DELETE CASCADE,
    seq integer NOT NULL CHECK (seq > 0),
    source text NOT NULL,
    step text NOT NULL,
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'canceled', 'skipped')),
    observed_at timestamptz NOT NULL,
    resource_address text,
    aws_id text,
    evidence text,
    PRIMARY KEY (run_id, seq)
);

COMMIT;
