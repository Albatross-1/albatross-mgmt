BEGIN;

CREATE TABLE IF NOT EXISTS albatross_demo.incident_cce (
    node_id text PRIMARY KEY,
    checked_at timestamptz NOT NULL,
    passed integer NOT NULL CHECK (passed >= 0),
    failed integer NOT NULL CHECK (failed >= 0),
    unknown integer NOT NULL CHECK (unknown >= 0)
);

WITH added AS (
    INSERT INTO public.albatross_incident (
        id, environment, region, project, vpc_id, primary_id, target_id, outage_at, detected_at,
        target_rto_seconds, target_rpo_seconds, backup_id, backup_created_at, phase, dns_ready_at, recovered_at
    ) VALUES (
        '93b5b2fc-f6a1-4b33-8dde-0042f916d001', 'dev', 'ap-northeast-2', 'albatross-demo', 'vpc-demo',
        'db-01', 'db-restore-01', '2026-12-16 14:02:10+09', '2026-12-16 14:02:15+09',
        600, 1800, 'demo-backup-1345', '2026-12-16 13:45:00+09', 'app_verified',
        '2026-12-16 14:08:30+09', '2026-12-16 14:09:22+09'
    ) ON CONFLICT (id) DO NOTHING
    RETURNING id
)
INSERT INTO public.albatross_incident_event (incident_id, kind, occurred_at, source, subject, evidence)
SELECT added.id, event.kind, event.occurred_at::timestamptz, event.source, event.subject, event.evidence
FROM added CROSS JOIN (VALUES
    ('outage', '2026-12-16 14:02:10+09', '복구 훈련', 'db-01', '운영 DB 중지'),
    ('detected', '2026-12-16 14:02:15+09', 'EC2', 'db-01', '운영 DB 중지 관측'),
    ('restore_started', '2026-12-16 14:02:40+09', 'Ansible', 'db-restore-01', 'demo-backup-1345'),
    ('restore_verified', '2026-12-16 14:07:55+09', 'S3', 'db-restore-01', '복구 확인서 검증'),
    ('dns_started', '2026-12-16 14:07:55+09', 'Route 53', 'db.internal', NULL),
    ('dns_confirmed', '2026-12-16 14:08:30+09', 'Route 53', 'db.internal', '복구 DB 레코드 확인'),
    ('app_verified', '2026-12-16 14:09:22+09', 'ALB · FastAPI', 'api-01', 'HTTP 200 · 복구 DB SQL 조회 성공')
) AS event(kind, occurred_at, source, subject, evidence);

INSERT INTO albatross_demo.incident_cce (node_id, checked_at, passed, failed, unknown)
VALUES ('db-restore-01', '2026-12-16 14:21:00+09', 11, 0, 1)
ON CONFLICT (node_id) DO NOTHING;

COMMIT;
