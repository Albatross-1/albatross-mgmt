CREATE TABLE IF NOT EXISTS albatross_aws_free_tier_snapshot ( -- albatross_aws_free_tier_snapshot 테이블이 없으면 만든다
    account_id text NOT NULL CHECK (account_id ~ '^[0-9]{12}$'), -- 계정 ID를 저장할 열을 정의한다
    billing_month date NOT NULL CHECK (EXTRACT(DAY FROM billing_month) = 1), -- billing_month을 저장할 열을 정의한다
    collected_at timestamptz NOT NULL, -- 수집 시각을 저장할 열을 정의한다
    usages jsonb NOT NULL CHECK (jsonb_typeof(usages) = 'array'), -- usages을 저장할 열을 정의한다
    PRIMARY KEY (account_id, billing_month) -- 무료 한도 스냅샷에서 한 행을 식별할 기본 키를 정한다
); -- 무료 한도 스냅샷에서 스키마 정의를 마친다

ALTER TABLE albatross_aws_free_tier_snapshot -- albatross_aws_free_tier_snapshot 테이블 구조를 맞춘다
    ADD COLUMN IF NOT EXISTS credit jsonb CHECK (jsonb_typeof(credit) = 'object'); -- credit을 저장할 열을 정의한다
