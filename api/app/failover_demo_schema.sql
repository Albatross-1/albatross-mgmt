CREATE TABLE IF NOT EXISTS public.albatross_failover_demo_run (
    run_id uuid PRIMARY KEY,
    stack_id text NOT NULL,
    vpc_id text NOT NULL,
    started_at timestamptz NOT NULL,
    active boolean NOT NULL,
    record jsonb NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS albatross_failover_demo_active_stack
    ON public.albatross_failover_demo_run (stack_id) WHERE active;
CREATE UNIQUE INDEX IF NOT EXISTS albatross_failover_demo_active_vpc
    ON public.albatross_failover_demo_run (vpc_id) WHERE active;
CREATE INDEX IF NOT EXISTS albatross_failover_demo_scope
    ON public.albatross_failover_demo_run (stack_id, vpc_id, started_at DESC);

CREATE TABLE IF NOT EXISTS public.albatross_failover_demo_event (
    run_id uuid NOT NULL REFERENCES public.albatross_failover_demo_run (run_id),
    kind text NOT NULL,
    observed_at timestamptz NOT NULL,
    evidence jsonb NOT NULL,
    PRIMARY KEY (run_id, kind)
);
