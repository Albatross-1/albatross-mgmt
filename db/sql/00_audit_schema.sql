-- Clean bootstrap matching mgmt-fastapi's current audit schema.
-- For an older database with retained history, run the application's --init-only.
BEGIN;

SELECT pg_advisory_xact_lock(42, 1);

CREATE TABLE IF NOT EXISTS public.albatross_audit_run (
    id uuid PRIMARY KEY,
    node_id text NOT NULL,
    node_name text NOT NULL,
    enrollment_hash text NOT NULL,
    revision text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('scan', 'repair')),
    state text NOT NULL CHECK (state IN ('queued', 'running', 'succeeded', 'failed')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    report jsonb,
    error text,
    CHECK ((state = 'succeeded') = (report IS NOT NULL))
);

ALTER TABLE public.albatross_audit_run
    ADD COLUMN IF NOT EXISTS audit_scope text NOT NULL DEFAULT 'auto'
    CHECK (audit_scope IN ('auto', 'linux', 'nginx', 'fastapi', 'postgresql'));

ALTER TABLE public.albatross_audit_run ADD COLUMN IF NOT EXISTS web16_plan_id uuid;
ALTER TABLE public.albatross_audit_run ADD COLUMN IF NOT EXISTS progress jsonb;
ALTER TABLE public.albatross_audit_run ADD COLUMN IF NOT EXISTS recheck_code text;

CREATE TABLE IF NOT EXISTS public.albatross_web16_plan (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL UNIQUE REFERENCES public.albatross_audit_run (id) ON DELETE CASCADE,
    state text NOT NULL CHECK (state IN ('queued', 'running', 'ready', 'failed', 'used')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    change jsonb,
    error text,
    CHECK ((state IN ('ready', 'used')) = (change IS NOT NULL))
);

CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_one_pending
    ON public.albatross_audit_run (node_id)
    WHERE state IN ('queued', 'running');

CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_one_current
    ON public.albatross_audit_run (node_id)
    WHERE state = 'succeeded';

COMMIT;
