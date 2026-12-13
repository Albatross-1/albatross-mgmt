"""Store console fix plans and backups independently of the current report."""

from datetime import timedelta
from uuid import uuid4

from psycopg.types.json import Jsonb

from .audit_models import AuditRun, FixJob, is_dbms

FIX_SCHEMA = """
CREATE TABLE IF NOT EXISTS albatross_audit_fix (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL,
    node_id text NOT NULL,
    node_name text NOT NULL,
    enrollment_hash text NOT NULL,
    revision text NOT NULL,
    code text NOT NULL,
    operation text NOT NULL CHECK (operation IN ('preview', 'apply', 'rollback')),
    state text NOT NULL CHECK (state IN ('queued', 'running', 'ready', 'failed', 'succeeded')),
    consent boolean NOT NULL DEFAULT false,
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    preview jsonb,
    result jsonb,
    backup_id text,
    error text,
    UNIQUE (node_id, code)
);
CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_fix_one_pending
    ON albatross_audit_fix (node_id) WHERE state IN ('queued', 'running');
"""

FIX_COLUMNS = "id, source_id, node_id, code, operation, state, preview, result, backup_id, error"


class StaleFix(Exception):
    pass


def pending_fix(connection, node_id):
    return connection.execute("""
        SELECT 1 FROM albatross_audit_fix WHERE node_id=%s AND state IN ('queued', 'running')
    """, (node_id,)).fetchone() is not None


def actionable(preview):
    return bool(preview and preview["plan"] and (preview.get("before") or {}).get("status") == "fail")


class FixStore:
    def __init__(self, connect):
        self.connect = connect

    def get(self, node_id, fingerprint, revision, code):
        with self.connect() as conn:
            row = conn.execute(f"""
                SELECT {FIX_COLUMNS} FROM albatross_audit_fix
                WHERE node_id=%s AND enrollment_hash=%s AND revision=%s AND code=%s
            """, (node_id, fingerprint, revision, code)).fetchone()
        return FixJob.model_validate(row) if row else None

    def queue(self, node_id, node, revision, code, operation, *, source_id=None, job_id=None, consent=False):
        fingerprint = node.fingerprint()
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (node_id,))
            busy = conn.execute("""
                SELECT 1 FROM albatross_audit_run WHERE node_id=%s AND state IN ('queued', 'running')
                UNION ALL
                SELECT 1 FROM albatross_web16_plan plan JOIN albatross_audit_run run ON plan.source_id=run.id
                WHERE run.node_id=%s AND plan.state IN ('queued', 'running')
            """, (node_id, node_id)).fetchone()
            if busy or pending_fix(conn, node_id):
                raise StaleFix("대상 노드의 실행 중인 작업이 끝난 뒤 다시 요청하세요.")
            job = conn.execute("""
                SELECT * FROM albatross_audit_fix WHERE node_id=%s AND code=%s FOR UPDATE
            """, (node_id, code)).fetchone()
            if operation != "rollback":
                source = conn.execute("""
                    SELECT id, report FROM albatross_audit_run
                    WHERE node_id=%s AND enrollment_hash=%s AND revision=%s AND state='succeeded'
                """, (node_id, fingerprint, revision)).fetchone()
                if not source or source["id"] != source_id or not any(
                    row["code"] == code and row["status"] == "fail"
                    for row in source["report"]["findings"]
                ):
                    raise StaleFix("현재 스냅샷으로 점검한 최신 취약 결과가 필요합니다.")
            if operation == "preview":
                if job and job["enrollment_hash"] == fingerprint and job["backup_id"]:
                    raise StaleFix("이 항목에는 복구할 백업이 있습니다. 기존 적용 결과를 확인하세요.")
                row = conn.execute(f"""
                    INSERT INTO albatross_audit_fix (id, source_id, node_id, node_name, enrollment_hash, revision,
                                                    code, operation, state)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'preview','queued')
                    ON CONFLICT (node_id, code) DO UPDATE SET id=excluded.id, source_id=excluded.source_id,
                        node_name=excluded.node_name, enrollment_hash=excluded.enrollment_hash,
                        revision=excluded.revision, operation='preview', state='queued', consent=false,
                        preview=NULL, result=NULL, backup_id=NULL, error=NULL, requested_at=now(), started_at=NULL
                    RETURNING {FIX_COLUMNS}
                """, (uuid4(), source_id, node_id, node.name, fingerprint, revision, code)).fetchone()
            else:
                if not job or (job["id"], job["enrollment_hash"], job["revision"]) != (job_id, fingerprint, revision):
                    raise StaleFix("대상, 백업 또는 점검 버전이 변경되었습니다.")
                if operation == "apply" and (
                    job["source_id"] != source_id or job["operation"] != "preview"
                    or job["state"] != "ready" or not actionable(job["preview"])
                ):
                    raise StaleFix("현재 점검 결과에서 유효한 미리보기 계획이 필요합니다.")
                if operation == "rollback" and not job["backup_id"]:
                    raise StaleFix("롤백할 백업 ID가 없습니다.")
                row = conn.execute(f"""
                    UPDATE albatross_audit_fix SET state='queued', operation=%s, consent=%s,
                        requested_at=now(), started_at=NULL, error=NULL WHERE id=%s RETURNING {FIX_COLUMNS}
                """, (operation, consent, job_id)).fetchone()
        return FixJob.model_validate(row)

    def claim(self):
        with self.connect() as conn:
            conn.execute("""
                UPDATE albatross_audit_fix SET state='failed', error='조치 작업이 중단되었습니다. 대상 상태를 확인하세요.'
                WHERE state='running' AND started_at < now() - %s
            """, (timedelta(minutes=16),))
            return conn.execute("""
                UPDATE albatross_audit_fix SET state='running', started_at=now() WHERE id=(
                    SELECT id FROM albatross_audit_fix WHERE state='queued'
                    ORDER BY requested_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                ) RETURNING *
            """).fetchone()

    def finish(self, job, result=None, error=None):
        operation = job["operation"]
        state = "failed" if error else ("ready" if operation == "preview" else "succeeded")
        backup = job["backup_id"]
        if result and operation == "apply" and result.changed and result.rollback != "restored":
            backup = result.backup_id
        if result and operation == "rollback" and result.rollback == "restored":
            backup = None
        data = Jsonb(result.model_dump(mode="json")) if result is not None else None
        field = "preview" if operation == "preview" else "result"
        with self.connect() as conn:
            conn.execute(f"""
                UPDATE albatross_audit_fix SET state=%s, {field}=%s, backup_id=%s, error=%s
                WHERE id=%s AND state='running'
            """, (state, data, backup, error, job["id"]))

    @staticmethod
    def audit_run(job):
        return AuditRun(id=job["source_id"], node_id=job["node_id"], node_name=job["node_name"],
                        revision=job["revision"], kind="scan", state="succeeded",
                        audit_scope="postgresql" if is_dbms(job["code"]) else "linux",
                        requested_at=job["requested_at"], started_at=None, finished_at=None, error=None)
