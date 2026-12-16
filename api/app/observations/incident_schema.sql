-- 관리 DB의 DB 복구 사고와 독립적이다. 복구 대상·복구 실행 ID가 없어도 관측을 저장한다.
CREATE TABLE IF NOT EXISTS public.albatross_watch_state (
    stack_id text NOT NULL, region text NOT NULL, account text NOT NULL, vpc_id text NOT NULL,
    sampled_at timestamptz NOT NULL, snapshot jsonb NOT NULL,
    PRIMARY KEY (stack_id, region, account, vpc_id)
);

CREATE TABLE IF NOT EXISTS public.albatross_observed_incident (
    id uuid PRIMARY KEY,
    stack_id text NOT NULL, region text NOT NULL, account text NOT NULL, vpc_id text NOT NULL,
    instance_id text NOT NULL, name text NOT NULL, role text NOT NULL, az text NOT NULL,
    signal text NOT NULL, category text NOT NULL CHECK (category IN ('incident', 'planned', 'telemetry')),
    detected_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, recovered_at timestamptz,
    phase text NOT NULL CHECK (phase IN ('open', 'terminated', 'recovered', 'planned')),
    pressure jsonb NOT NULL, events jsonb NOT NULL,
    CHECK (updated_at >= detected_at AND (phase = 'recovered') = (recovered_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS albatross_observed_history ON public.albatross_observed_incident
    (stack_id, region, vpc_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS albatross_observed_open ON public.albatross_observed_incident
    (stack_id, region, account, vpc_id, instance_id, signal) WHERE phase = 'open';
