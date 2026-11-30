BEGIN;

SELECT pg_advisory_xact_lock(42, 3);

CREATE TABLE IF NOT EXISTS public.albatross_incident (
    id uuid PRIMARY KEY,
    environment text NOT NULL CHECK (environment IN ('dev', 'prod')),
    region text NOT NULL,
    project text NOT NULL,
    vpc_id text NOT NULL,
    primary_id text NOT NULL,
    target_id text NOT NULL CHECK (target_id <> primary_id),
    outage_at timestamptz,
    detected_at timestamptz NOT NULL CHECK (outage_at IS NULL OR outage_at <= detected_at),
    target_rto_seconds integer CHECK (target_rto_seconds >= 0),
    target_rpo_seconds integer CHECK (target_rpo_seconds >= 0),
    backup_id text,
    backup_created_at timestamptz,
    phase text NOT NULL CHECK (phase IN (
        'detected', 'restore_started', 'restore_verified', 'dns_started', 'dns_confirmed', 'app_verified', 'failed'
    )),
    dns_ready_at timestamptz,
    recovered_at timestamptz,
    CHECK ((phase = 'app_verified') = (recovered_at IS NOT NULL)),
    CHECK (recovered_at IS NULL OR (dns_ready_at IS NOT NULL AND recovered_at >= dns_ready_at))
);

CREATE UNIQUE INDEX IF NOT EXISTS albatross_incident_one_open
    ON public.albatross_incident (region, project, vpc_id, primary_id, target_id)
    WHERE environment = 'prod' AND recovered_at IS NULL;

CREATE INDEX IF NOT EXISTS albatross_incident_scope
    ON public.albatross_incident (environment, region, project, detected_at DESC);

CREATE TABLE IF NOT EXISTS public.albatross_incident_event (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id uuid NOT NULL REFERENCES public.albatross_incident (id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN (
        'outage', 'detected', 'restore_started', 'restore_verified', 'dns_started', 'dns_confirmed', 'app_verified', 'failed'
    )),
    occurred_at timestamptz NOT NULL,
    source text NOT NULL,
    subject text NOT NULL,
    evidence text
);

CREATE INDEX IF NOT EXISTS albatross_incident_event_timeline
    ON public.albatross_incident_event (incident_id, occurred_at, id);

COMMIT;
