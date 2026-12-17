-- 관리 DB의 DB 복구 사고와 독립적이다. 복구 대상·복구 실행 ID가 없어도 관측을 저장한다.
CREATE TABLE IF NOT EXISTS public.albatross_watch_state ( -- public.albatross_watch_state 테이블이 없으면 만든다
    stack_id text NOT NULL, region text NOT NULL, account text NOT NULL, vpc_id text NOT NULL, -- 스택 ID, 리전, 계정을 저장할 열을 정의한다
    sampled_at timestamptz NOT NULL, snapshot jsonb NOT NULL, -- sampled_at, 스냅샷을 저장할 열을 정의한다
    PRIMARY KEY (stack_id, region, account, vpc_id) -- 장애 기록에서 한 행을 식별할 기본 키를 정한다
); -- 장애 기록에서 스키마 정의를 마친다

CREATE TABLE IF NOT EXISTS public.albatross_observed_incident ( -- public.albatross_observed_incident 테이블이 없으면 만든다
    id uuid PRIMARY KEY, -- ID를 저장할 열을 정의한다
    stack_id text NOT NULL, region text NOT NULL, account text NOT NULL, vpc_id text NOT NULL, -- 스택 ID, 리전, 계정을 저장할 열을 정의한다
    instance_id text NOT NULL, name text NOT NULL, role text NOT NULL, az text NOT NULL, -- 인스턴스 ID, 이름, 역할을 저장할 열을 정의한다
    signal text NOT NULL, category text NOT NULL CHECK (category IN ('incident', 'planned', 'telemetry')), -- 신호, category를 저장할 열을 정의한다
    detected_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, recovered_at timestamptz, -- 감지 시각, 수정 시각, recovered_at을 저장할 열을 정의한다
    phase text NOT NULL CHECK (phase IN ('open', 'terminated', 'recovered', 'planned')), -- 단계를 저장할 열을 정의한다
    pressure jsonb NOT NULL, events jsonb NOT NULL, -- pressure, 이벤트 목록을 저장할 열을 정의한다
    CHECK (updated_at >= detected_at AND (phase = 'recovered') = (recovered_at IS NOT NULL)) -- 장애 기록에서 저장할 수 있는 값의 범위를 정한다
); -- 장애 기록에서 스키마 정의를 마친다
CREATE INDEX IF NOT EXISTS albatross_observed_history ON public.albatross_observed_incident -- albatross_observed_history 조회용 인덱스를 정의한다
    (stack_id, region, vpc_id, updated_at DESC); -- 장애 기록 저장 규칙에 따라 열과 제약 조건을 지정한다
CREATE UNIQUE INDEX IF NOT EXISTS albatross_observed_open ON public.albatross_observed_incident -- albatross_observed_open 중복 등록을 막는 인덱스를 정의한다
    (stack_id, region, account, vpc_id, instance_id, signal) WHERE phase = 'open'; -- 장애 기록 저장 규칙에 따라 열과 제약 조건을 지정한다
