CREATE TABLE IF NOT EXISTS albatross_auth_account ( -- albatross_auth_account 테이블이 없으면 만든다
    username text PRIMARY KEY CHECK (username = 'albatross'), -- 사용자 이름을 저장할 열을 정의한다
    password_salt bytea NOT NULL, -- 비밀번호 솔트를 저장할 열을 정의한다
    password_hash bytea NOT NULL, -- 비밀번호 해시를 저장할 열을 정의한다
    failed_attempts integer NOT NULL DEFAULT 0, -- failed_attempts을 저장할 열을 정의한다
    retry_after timestamptz -- retry_after을 저장할 열을 정의한다
); -- 인증 세션에서 스키마 정의를 마친다

CREATE TABLE IF NOT EXISTS albatross_auth_session ( -- albatross_auth_session 테이블이 없으면 만든다
    token_hash bytea PRIMARY KEY, -- 토큰 해시를 저장할 열을 정의한다
    username text NOT NULL REFERENCES albatross_auth_account (username) ON DELETE CASCADE, -- 사용자 이름을 저장할 열을 정의한다
    expires_at timestamptz NOT NULL -- 만료 시각을 저장할 열을 정의한다
); -- 인증 세션에서 스키마 정의를 마친다

CREATE INDEX IF NOT EXISTS albatross_auth_session_expiry ON albatross_auth_session (expires_at); -- albatross_auth_session_expiry 조회용 인덱스를 정의한다
