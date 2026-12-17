CREATE TABLE IF NOT EXISTS public.albatross_failover_demo_run ( -- public.albatross_failover_demo_run 테이블이 없으면 만든다
    run_id uuid PRIMARY KEY, -- 실행 ID를 저장할 열을 정의한다
    stack_id text NOT NULL, -- 스택 ID를 저장할 열을 정의한다
    vpc_id text NOT NULL, -- VPC ID를 저장할 열을 정의한다
    started_at timestamptz NOT NULL, -- 시작 시각을 저장할 열을 정의한다
    active boolean NOT NULL, -- 활성을 저장할 열을 정의한다
    record jsonb NOT NULL -- 기록을 저장할 열을 정의한다
); -- 모의 장애 이력에서 스키마 정의를 마친다

CREATE UNIQUE INDEX IF NOT EXISTS albatross_failover_demo_active_stack -- albatross_failover_demo_active_stack 중복 등록을 막는 인덱스를 정의한다
    ON public.albatross_failover_demo_run (stack_id) WHERE active; -- 모의 장애 이력에서 인덱스나 조인의 기준 열을 정한다
CREATE UNIQUE INDEX IF NOT EXISTS albatross_failover_demo_active_vpc -- albatross_failover_demo_active_vpc 중복 등록을 막는 인덱스를 정의한다
    ON public.albatross_failover_demo_run (vpc_id) WHERE active; -- 모의 장애 이력에서 인덱스나 조인의 기준 열을 정한다
CREATE INDEX IF NOT EXISTS albatross_failover_demo_scope -- albatross_failover_demo_scope 조회용 인덱스를 정의한다
    ON public.albatross_failover_demo_run (stack_id, vpc_id, started_at DESC); -- 모의 장애 이력에서 인덱스나 조인의 기준 열을 정한다

CREATE TABLE IF NOT EXISTS public.albatross_failover_demo_event ( -- public.albatross_failover_demo_event 테이블이 없으면 만든다
    run_id uuid NOT NULL REFERENCES public.albatross_failover_demo_run (run_id), -- 실행 ID를 저장할 열을 정의한다
    kind text NOT NULL, -- 유형을 저장할 열을 정의한다
    observed_at timestamptz NOT NULL, -- 관측 시각을 저장할 열을 정의한다
    evidence jsonb NOT NULL, -- 판정 근거를 저장할 열을 정의한다
    PRIMARY KEY (run_id, kind) -- 모의 장애 이력에서 한 행을 식별할 기본 키를 정한다
); -- 모의 장애 이력에서 스키마 정의를 마친다
