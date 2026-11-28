CREATE TABLE IF NOT EXISTS albatross_aws_free_tier_snapshot (
    account_id text NOT NULL CHECK (account_id ~ '^[0-9]{12}$'),
    billing_month date NOT NULL CHECK (EXTRACT(DAY FROM billing_month) = 1),
    collected_at timestamptz NOT NULL,
    usages jsonb NOT NULL CHECK (jsonb_typeof(usages) = 'array'),
    PRIMARY KEY (account_id, billing_month)
);
