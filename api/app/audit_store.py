from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .audit_fixes import FIX_SCHEMA, FixStore, pending_fix
from .audit_models import AuditDetail, AuditProgress, AuditRun, AuditScope, CurrentObservation, NodeSettings, Observation

SCHEMA = """
CREATE TABLE IF NOT EXISTS albatross_audit_run (
    id uuid PRIMARY KEY,
    node_id text NOT NULL,
    node_name text NOT NULL,
    enrollment_hash text NOT NULL,
    revision text NOT NULL,
    kind text NOT NULL CHECK (kind IN ('scan', 'repair')),
    state text NOT NULL CHECK (state IN ('queued', 'running', 'succeeded', 'failed')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    report jsonb,
    error text,
    CHECK ((state = 'succeeded') = (report IS NOT NULL))
);
ALTER TABLE albatross_audit_run ADD COLUMN IF NOT EXISTS audit_scope text NOT NULL DEFAULT 'auto'
    CHECK (audit_scope IN ('auto', 'linux', 'nginx', 'fastapi', 'postgresql'));
ALTER TABLE albatross_audit_run ADD COLUMN IF NOT EXISTS web16_plan_id uuid;
ALTER TABLE albatross_audit_run ADD COLUMN IF NOT EXISTS progress jsonb;
CREATE TABLE IF NOT EXISTS albatross_web16_plan (
    id uuid PRIMARY KEY,
    source_id uuid NOT NULL UNIQUE REFERENCES albatross_audit_run (id) ON DELETE CASCADE,
    state text NOT NULL CHECK (state IN ('queued', 'running', 'ready', 'failed', 'used')),
    requested_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    change jsonb,
    error text,
    CHECK ((state IN ('ready', 'used')) = (change IS NOT NULL))
);
CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_one_pending
    ON albatross_audit_run (node_id)
    WHERE state IN ('queued', 'running');
"""

RUN_COLUMNS = """
id, node_id, node_name, revision, audit_scope, kind, state,
requested_at, started_at, finished_at, error, web16_plan_id, progress
"""

ENROLLED = """
(node_id, enrollment_hash) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
"""

SERVICE_SCOPES = {"Nginx": "nginx", "FastAPI": "fastapi", "PostgreSQL": "postgresql"}


class PendingRun(Exception):
    pass


class StaleRepair(Exception):
    pass


class StaleRecheck(Exception):
    pass


def snapshot(report: Observation, finished_at: datetime, current: dict | None = None) -> CurrentObservation:
    findings = [item.model_copy(update={"checked_at": finished_at}) for item in report.findings]
    role = report.dbms_role
    if current and report.audit_scope != "auto":
        baseline = CurrentObservation.model_validate(current["report"])
        if baseline.platform == report.platform:
            # DBMS를 다시 점검하지 않았으면 이어 붙인 DBMS 항목과 함께 그때의 역할을 유지한다.
            if report.audit_scope != "postgresql":
                role = baseline.dbms_role
            observed_keys = {(item.scope, item.code) for item in findings}
            findings.extend(
                item.model_copy(update={"checked_at": item.checked_at or current["finished_at"] or current["requested_at"]})
                for item in baseline.findings
                if SERVICE_SCOPES.get(item.scope, "linux") != report.audit_scope
                and (item.scope, item.code) not in observed_keys
            )
    return CurrentObservation.model_validate({
        **report.model_dump(exclude={"findings"}),
        "findings": findings,
        "dbms_role": role,
    })


def enrolled_keys(targets: dict[str, NodeSettings]) -> tuple[list[str], list[str]]:
    return list(targets), [node.fingerprint() for node in targets.values()]


def migrate_history(connection):
    legacy = connection.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_attribute
            WHERE attrelid = 'albatross_audit_run'::regclass
              AND attname = 'previous_id' AND NOT attisdropped
        ) AS present
    """).fetchone()
    if not legacy["present"]:
        return

    connection.execute("ALTER TABLE albatross_audit_run DROP COLUMN previous_id")
    current = {}
    rows = connection.execute("""
        SELECT id, node_id, enrollment_hash, revision, report, requested_at, finished_at
        FROM albatross_audit_run
        WHERE state = 'succeeded'
        ORDER BY node_id, finished_at NULLS FIRST, requested_at, id
    """)
    for row in rows:
        previous = current.get(row["node_id"])
        if previous and (previous["enrollment_hash"], previous["revision"]) != (row["enrollment_hash"], row["revision"]):
            previous = None
        report = Observation.model_validate(row["report"])
        updated = snapshot(report, row["finished_at"] or row["requested_at"], previous)
        current[row["node_id"]] = {**row, "report": updated.model_dump(mode="json")}

    for row in current.values():
        connection.execute("UPDATE albatross_audit_run SET report = %s WHERE id = %s", (Jsonb(row["report"]), row["id"]))
    connection.execute(
        "DELETE FROM albatross_audit_run WHERE state = 'succeeded' AND NOT (id = ANY(%s::uuid[]))",
        ([row["id"] for row in current.values()],),
    )
    connection.execute("""
        DELETE FROM albatross_audit_run failed
        WHERE failed.state = 'failed' AND EXISTS (
            SELECT 1 FROM albatross_audit_run newer
            WHERE newer.node_id = failed.node_id
              AND (newer.requested_at, newer.id) > (failed.requested_at, failed.id)
        );
        DROP INDEX IF EXISTS albatross_audit_node_history;
    """)


class AuditStore:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.fixes = FixStore(self.connect)

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)

    def initialize(self):
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(42, 1)")
            connection.execute(SCHEMA)
            connection.execute(FIX_SCHEMA)
            migrate_history(connection)
            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_one_current
                    ON albatross_audit_run (node_id)
                    WHERE state = 'succeeded';
            """)

    def has_pending_jobs(self) -> bool:
        with self.connect() as connection:
            return connection.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM albatross_audit_run WHERE state IN ('queued', 'running')
                    UNION ALL
                    SELECT 1 FROM albatross_audit_fix WHERE state IN ('queued', 'running')
                ) AS pending
            """).fetchone()["pending"]

    def enqueue(
        self, targets: dict[str, NodeSettings], revision: str, repair_of: UUID | None = None,
        *, audit_scope: AuditScope = "auto", recheck_of: UUID | None = None,
    ) -> list[AuditRun]:
        if sum(value is not None for value in (repair_of, recheck_of)) > 1:
            raise ValueError("A job can only reference one current result")
        jobs = []
        with self.connect() as connection:
            for node_id, node in sorted(targets.items()):
                connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (node_id,))
                if pending_fix(connection, node_id):
                    raise PendingRun
                fingerprint = node.fingerprint()
                scope = audit_scope
                if repair_of or recheck_of:
                    current = connection.execute("""
                        SELECT id, audit_scope, report FROM albatross_audit_run
                        WHERE node_id = %s AND enrollment_hash = %s AND revision = %s AND state = 'succeeded'
                    """, (node_id, fingerprint, revision)).fetchone()
                    if recheck_of is not None and (not current or current["id"] != recheck_of or current["audit_scope"] != scope):
                        raise StaleRecheck
                    if repair_of is not None:
                        if not current or current["id"] != repair_of or not node.allow_auditd_repair:
                            raise StaleRepair
                        if not any(
                            item["code"] == "linux.auditd.service" and item["status"] == "fail"
                            and item.get("remedy") == "enable_auditd"
                            for item in current["report"]["findings"]
                        ):
                            raise StaleRepair
                        scope = "auto" if current["audit_scope"] == "auto" else "linux"

                job = connection.execute(
                    f"""
                    INSERT INTO albatross_audit_run (
                        id, node_id, node_name, enrollment_hash, revision, audit_scope, kind, state
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
                    ON CONFLICT (node_id) WHERE state IN ('queued', 'running') DO NOTHING
                    RETURNING {RUN_COLUMNS}
                    """,
                    (uuid4(), node_id, node.name, fingerprint, revision, scope,
                     "repair" if repair_of else "scan"),
                ).fetchone()
                if job is None:
                    raise PendingRun
                connection.execute("DELETE FROM albatross_audit_run WHERE node_id = %s AND state = 'failed'", (node_id,))
                jobs.append(AuditRun.model_validate(job))
        return jobs

    def current_runs(self, targets: dict[str, NodeSettings]) -> list[AuditRun]:
        with self.connect() as connection:
            runs = connection.execute(
                f"SELECT {RUN_COLUMNS} FROM albatross_audit_run WHERE {ENROLLED} ORDER BY requested_at DESC, id DESC",
                enrolled_keys(targets),
            )
            return [AuditRun.model_validate(row) for row in runs]

    def detail(self, run_id: UUID, targets: dict[str, NodeSettings]) -> AuditDetail | None:
        with self.connect() as connection:
            row = connection.execute(
                f"SELECT {RUN_COLUMNS}, report FROM albatross_audit_run WHERE id = %s AND {ENROLLED}",
                (run_id, *enrolled_keys(targets)),
            ).fetchone()
            return AuditDetail.model_validate(row) if row else None

    def current_detail(self, node_id: str, node: NodeSettings) -> AuditDetail | None:
        with self.connect() as connection:
            row = connection.execute(f"""
                SELECT {RUN_COLUMNS}, report FROM albatross_audit_run
                WHERE node_id = %s AND enrollment_hash = %s AND state = 'succeeded'
            """, (node_id, node.fingerprint())).fetchone()
            return AuditDetail.model_validate(row) if row else None

    def claim(self) -> tuple[AuditRun, str] | None:
        with self.connect() as connection:
            connection.execute(
                """
                UPDATE albatross_audit_run
                SET state = 'failed', finished_at = now(), error = '작업이 중단되었습니다. 현재 상태를 다시 점검하세요.'
                WHERE state = 'running' AND started_at < now() - %s
                """,
                (timedelta(minutes=8),),
            )
            row = connection.execute(
                f"""
                UPDATE albatross_audit_run SET state = 'running', started_at = now()
                WHERE id = (
                    SELECT id FROM albatross_audit_run WHERE state = 'queued'
                    ORDER BY requested_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING {RUN_COLUMNS}, enrollment_hash
                """,
            ).fetchone()
            return (AuditRun.model_validate(row), row["enrollment_hash"]) if row else None

    def record_progress(self, run_id: UUID, progress: AuditProgress):
        with self.connect() as connection:
            connection.execute("""
                UPDATE albatross_audit_run SET progress = %s WHERE id = %s AND state = 'running'
            """, (Jsonb(progress.model_dump(mode="json")), run_id))

    def finish(self, run: AuditRun, report: Observation | None, error: str | None = None):
        with self.connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (run.node_id,))
            job = connection.execute("""
                SELECT enrollment_hash FROM albatross_audit_run
                WHERE id = %s AND node_id = %s AND state = 'running' FOR UPDATE
            """, (run.id, run.node_id)).fetchone()
            if job is None:
                return

            finished_at = datetime.now(UTC)
            stored = None
            if report is not None:
                current = connection.execute("""
                    SELECT report, requested_at, finished_at FROM albatross_audit_run
                    WHERE node_id = %s AND enrollment_hash = %s AND revision = %s AND state = 'succeeded'
                """, (run.node_id, job["enrollment_hash"], run.revision)).fetchone()
                stored = Jsonb(snapshot(report, finished_at, current).model_dump(mode="json"))
                connection.execute("DELETE FROM albatross_audit_run WHERE node_id = %s AND state = 'succeeded'", (run.node_id,))

            connection.execute(
                "UPDATE albatross_audit_run SET state = %s, report = %s, error = %s, finished_at = %s WHERE id = %s",
                ("succeeded" if stored is not None else "failed", stored, error, finished_at, run.id),
            )
