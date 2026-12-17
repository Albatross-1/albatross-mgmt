BEGIN; -- 실행 이력 스키마 변경을 하나의 트랜잭션으로 묶는다

SELECT pg_advisory_xact_lock(42, 4); -- 여러 프로세스의 실행 이력 초기화가 겹치지 않도록 직렬화한다

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run ( -- public.albatross_terraform_run 테이블이 없으면 만든다
    run_id uuid PRIMARY KEY, -- 실행 ID를 저장할 열을 정의한다
    stack_id text NOT NULL, -- 스택 ID를 저장할 열을 정의한다
    source text NOT NULL, -- 원본을 저장할 열을 정의한다
    external_run_id text NOT NULL, -- external_run_id를 저장할 열을 정의한다
    revision text NOT NULL, -- 리비전을 저장할 열을 정의한다
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'canceled')), -- 상태를 저장할 열을 정의한다
    started_at timestamptz, -- 시작 시각을 저장할 열을 정의한다
    updated_at timestamptz NOT NULL, -- 실행 이력 갱신할 행을 지정한다
    finished_at timestamptz, -- 종료 시각을 저장할 열을 정의한다
    UNIQUE (stack_id, source, external_run_id), -- 실행 이력에서 같은 값의 중복 저장을 막는다
    CHECK (started_at IS NULL OR started_at <= updated_at), -- 실행 이력에서 저장할 수 있는 값의 범위를 정한다
    CHECK (finished_at IS NULL OR finished_at <= updated_at) -- 실행 이력에서 저장할 수 있는 값의 범위를 정한다
); -- 실행 이력에서 스키마 정의를 마친다

CREATE INDEX IF NOT EXISTS albatross_terraform_run_stack_updated -- albatross_terraform_run_stack_updated 조회용 인덱스를 정의한다
    ON public.albatross_terraform_run (stack_id, updated_at DESC, run_id DESC); -- 실행 이력에서 인덱스나 조인의 기준 열을 정한다

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run_result ( -- public.albatross_terraform_run_result 테이블이 없으면 만든다
    run_id uuid PRIMARY KEY REFERENCES public.albatross_terraform_run (run_id) ON DELETE CASCADE, -- 실행 ID를 저장할 열을 정의한다
    revision text NOT NULL CHECK (revision ~ '^[0-9a-f]{64}$') -- 리비전을 저장할 열을 정의한다
); -- 실행 이력에서 스키마 정의를 마친다

CREATE TABLE IF NOT EXISTS public.albatross_terraform_run_event ( -- public.albatross_terraform_run_event 테이블이 없으면 만든다
    run_id uuid NOT NULL REFERENCES public.albatross_terraform_run (run_id) ON DELETE CASCADE, -- 실행 ID를 저장할 열을 정의한다
    seq integer NOT NULL CHECK (seq > 0), -- seq를 저장할 열을 정의한다
    source text NOT NULL, -- 원본을 저장할 열을 정의한다
    step text NOT NULL, -- 단계를 저장할 열을 정의한다
    status text NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'canceled', 'skipped')), -- 상태를 저장할 열을 정의한다
    observed_at timestamptz NOT NULL, -- 관측 시각을 저장할 열을 정의한다
    resource_address text, -- 리소스 주소를 저장할 열을 정의한다
    aws_id text, -- AWS ID를 저장할 열을 정의한다
    evidence text, -- 판정 근거를 저장할 열을 정의한다
    PRIMARY KEY (run_id, seq) -- 실행 이력에서 한 행을 식별할 기본 키를 정한다
); -- 실행 이력에서 스키마 정의를 마친다

COMMIT; -- 실행 이력 스키마 변경을 확정한다
