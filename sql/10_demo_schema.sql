BEGIN;

CREATE SCHEMA IF NOT EXISTS albatross_demo;

CREATE TABLE IF NOT EXISTS albatross_demo.fixture_document (
    fixture_key text PRIMARY KEY CHECK (fixture_key IN ('environment', 'metrics')),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object')
);

COMMIT;
