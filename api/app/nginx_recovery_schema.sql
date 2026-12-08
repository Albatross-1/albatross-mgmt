CREATE TABLE IF NOT EXISTS public.albatross_nginx_recovery_event (
    id uuid PRIMARY KEY,
    stack_id text NOT NULL,
    vpc_id text NOT NULL,
    observed_at timestamptz NOT NULL,
    record jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS albatross_nginx_recovery_recent
    ON public.albatross_nginx_recovery_event (stack_id, vpc_id, observed_at DESC, id);

CREATE TABLE IF NOT EXISTS public.albatross_nginx_recovery_sample (
    stack_id text NOT NULL,
    vpc_id text NOT NULL,
    node_id text NOT NULL,
    sample jsonb NOT NULL,
    event_id uuid REFERENCES public.albatross_nginx_recovery_event (id),
    PRIMARY KEY (stack_id, vpc_id, node_id)
);
