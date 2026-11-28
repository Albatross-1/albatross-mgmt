CREATE TABLE IF NOT EXISTS albatross_auth_account (
    username text PRIMARY KEY CHECK (username = 'albatross'),
    password_salt bytea NOT NULL,
    password_hash bytea NOT NULL,
    failed_attempts integer NOT NULL DEFAULT 0,
    retry_after timestamptz
);

CREATE TABLE IF NOT EXISTS albatross_auth_session (
    token_hash bytea PRIMARY KEY,
    username text NOT NULL REFERENCES albatross_auth_account (username) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS albatross_auth_session_expiry ON albatross_auth_session (expires_at);
