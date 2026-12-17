CREATE TABLE IF NOT EXISTS public.albatross_nginx_recovery_event ( -- public.albatross_nginx_recovery_event 테이블이 없으면 만든다
    id uuid PRIMARY KEY, -- ID를 저장할 열을 정의한다
    stack_id text NOT NULL, -- 스택 ID를 저장할 열을 정의한다
    vpc_id text NOT NULL, -- VPC ID를 저장할 열을 정의한다
    observed_at timestamptz NOT NULL, -- 관측 시각을 저장할 열을 정의한다
    record jsonb NOT NULL -- 기록을 저장할 열을 정의한다
); -- Nginx 복구 이력에서 스키마 정의를 마친다

CREATE INDEX IF NOT EXISTS albatross_nginx_recovery_recent -- albatross_nginx_recovery_recent 조회용 인덱스를 정의한다
    ON public.albatross_nginx_recovery_event (stack_id, vpc_id, observed_at DESC, id); -- Nginx 복구 이력에서 인덱스나 조인의 기준 열을 정한다

CREATE TABLE IF NOT EXISTS public.albatross_nginx_recovery_sample ( -- public.albatross_nginx_recovery_sample 테이블이 없으면 만든다
    stack_id text NOT NULL, -- 스택 ID를 저장할 열을 정의한다
    vpc_id text NOT NULL, -- VPC ID를 저장할 열을 정의한다
    node_id text NOT NULL, -- 노드 ID를 저장할 열을 정의한다
    sample jsonb NOT NULL, -- 측정값을 저장할 열을 정의한다
    event_id uuid REFERENCES public.albatross_nginx_recovery_event (id), -- 이벤트 ID를 저장할 열을 정의한다
    PRIMARY KEY (stack_id, vpc_id, node_id) -- Nginx 복구 이력에서 한 행을 식별할 기본 키를 정한다
); -- Nginx 복구 이력에서 스키마 정의를 마친다
