"""Store console fix plans and backups independently of the current report."""  # Unix 조치의 용도와 사용 조건을 설명한다

from datetime import timedelta  # datetime에서 timedelta를 가져온다
from uuid import uuid4  # uuid에서 uuid4를 가져온다

from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다

from .audit_queue import queue_positions
from .audit_models import AuditRun, FixJob, is_dbms  # audit_models에서 AuditRun 등 3개 이름을 가져온다

# 본문 1행 · Unix 조치에 원문 줄바꿈을 유지한다
# 본문 2행 · albatross_audit_fix 테이블이 없으면 만든다
# 본문 3행 · ID를 저장할 열을 정의한다
# 본문 4행 · 원본 ID를 저장할 열을 정의한다
# 본문 5행 · 노드 ID를 저장할 열을 정의한다
# 본문 6행 · 노드 이름을 저장할 열을 정의한다
# 본문 7행 · enrollment_hash을 저장할 열을 정의한다
# 본문 8행 · 리비전을 저장할 열을 정의한다
# 본문 9행 · 코드를 저장할 열을 정의한다
# 본문 10행 · operation을 저장할 열을 정의한다
# 본문 11행 · 상태를 저장할 열을 정의한다
# 본문 12행 · consent을 저장할 열을 정의한다
# 본문 13행 · 요청 시각을 저장할 열을 정의한다
# 본문 14행 · 시작 시각을 저장할 열을 정의한다
# 본문 15행 · 미리보기를 저장할 열을 정의한다
# 본문 16행 · 결과를 저장할 열을 정의한다
# 본문 17행 · 백업 ID를 저장할 열을 정의한다
# 본문 18행 · 오류를 저장할 열을 정의한다
# 본문 19행 · Unix 조치에서 같은 값의 중복 저장을 막는다
# 본문 20행 · Unix 조치에서 스키마 정의를 마친다
# 본문 21행 · albatross_audit_fix_one_pending 중복 등록을 막는 인덱스를 정의한다
# 본문 22행 · Unix 조치에서 인덱스나 조인의 기준 열을 정한다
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
ALTER TABLE albatross_audit_fix ADD COLUMN IF NOT EXISTS stage text;
ALTER TABLE albatross_audit_fix ADD COLUMN IF NOT EXISTS recheck_id uuid;
CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_fix_one_pending
    ON albatross_audit_fix (node_id) WHERE state IN ('queued', 'running');
"""  # Unix 조치 본문을 구분한다

FIX_COLUMNS = "id, source_id, node_id, revision, code, operation, state, preview, result, backup_id, error, stage, recheck_id"  # Unix 조치의 조치 열 목록을 정한다


class StaleFix(Exception):  # Unix 조치 관련 데이터와 동작을 StaleFix 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def pending_fix(connection, node_id):  # 연결, 노드 ID를 받아 Unix 조치의 pending_fix 작업을 처리한다
    # 본문 1행 · 연결을 Unix 조치 본문에 포함한다
    # 본문 2행 · Unix 조치에 필요한 열과 조회 대상을 정한다
    return connection.execute("""
        SELECT 1 FROM albatross_audit_fix WHERE node_id=%s AND state IN ('queued', 'running')
    """, (node_id,)).fetchone() is not None  # 노드 ID을 Unix 조치 본문에 포함한다


def actionable(preview):  # 미리보기를 받아 Unix 조치의 actionable 작업을 처리한다
    return bool(preview and preview["plan"] and (preview.get("before") or {}).get("status") == "fail")  # bool 호출 결과를 반환한다


class FixStore:  # Unix 조치 관련 데이터와 동작을 FixStore 클래스에 모은다
    def __init__(self, connect):  # Unix 조치 객체의 초기 상태와 사용할 자원을 설정한다
        self.connect = connect  # Unix 조치의 connect을 정한다

    def get(self, node_id, fingerprint, code):
        # 조치 기록은 화면을 마지막으로 연 사용자의 브랜치와 무관하게 조회한다.
        with self.connect() as conn:
            row = conn.execute(f"""
                SELECT {FIX_COLUMNS},
                       (SELECT r.state FROM albatross_audit_run r WHERE r.id = recheck_id
                          AND r.node_id = albatross_audit_fix.node_id
                          AND r.enrollment_hash = albatross_audit_fix.enrollment_hash) AS recheck_state
                FROM albatross_audit_fix
                WHERE node_id=%s AND enrollment_hash=%s AND code=%s
            """, (node_id, fingerprint, code)).fetchone()
            if row and (row["state"] == "queued" or row["recheck_state"] == "queued"):
                pending_id = row["recheck_id"] or row["id"]
                row["queue_position"] = queue_positions(conn, [pending_id]).get(pending_id)
        return FixJob.model_validate(row) if row else None

    def queue(self, node_id, node, revision, code, operation, *, source_id=None, job_id=None, consent=False):  # 노드 ID, 노드를 받아 Unix 조치의 queue 작업을 처리한다
        fingerprint = node.fingerprint()  # fingerprint 호출 결과를 지문 값으로 사용한다
        with self.connect() as conn:  # Unix 조치 처리 후 자원을 정리할 수 있게 범위를 정한다
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (node_id,))  # 여러 프로세스의 Unix 조치 초기화가 겹치지 않도록 직렬화한다
            # 본문 1행 · 작업 진행 여부를 Unix 조치 본문에 포함한다
            # 본문 2행 · Unix 조치에 필요한 열과 조회 대상을 정한다
            busy = conn.execute("""
                SELECT 1 FROM albatross_audit_run WHERE node_id=%s AND state IN ('queued', 'running')
            """, (node_id,)).fetchone()  # 노드 ID를 Unix 조치 본문에 포함한다
            if busy or pending_fix(conn, node_id):  # 작업 진행 여부 조건에 따라 Unix 조치 처리를 나눈다
                raise StaleFix("대상 노드의 실행 중인 작업이 끝난 뒤 다시 요청하세요.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
            # 본문 1행 · 작업을 Unix 조치 본문에 포함한다
            # 본문 2행 · Unix 조치에 필요한 열과 조회 대상을 정한다
            job = conn.execute("""
                SELECT * FROM albatross_audit_fix WHERE node_id=%s AND code=%s FOR UPDATE
            """, (node_id, code)).fetchone()  # 노드 ID, 코드를 Unix 조치 본문에 포함한다
            if operation != "rollback":  # operation 값이 비교 기준과 일치하는지 확인한다
                # 본문 1행 · 원본을 Unix 조치 본문에 포함한다
                # 본문 2행 · Unix 조치에 필요한 열과 조회 대상을 정한다
                # 본문 3행 · 노드 ID, enrollment_hash, 리비전 조건에 맞는 행을 가려낸다
                source = conn.execute("""
                    SELECT id, report FROM albatross_audit_run
                    WHERE node_id=%s AND enrollment_hash=%s AND revision=%s AND state='succeeded'
                """, (node_id, fingerprint, revision)).fetchone()  # 노드 ID, 지문, 리비전을 Unix 조치 본문에 포함한다
                if not source or source["id"] != source_id or not any(  # ID 값이 비교 기준과 일치하는지 확인한다
                    row["code"] == code and row["status"] == "fail"  # Unix 조치 값과 기대값을 비교한다
                    and (not code.startswith("WEB-") or row["scope"] == "Nginx")  # WEB- 조건도 함께 만족해야 한다
                    for row in source["report"]["findings"]  # Unix 조치에서 행을 하나씩 처리한다
                ):  # queue의 인수 구성을 마친다
                    raise StaleFix("현재 스냅샷으로 점검한 최신 취약 결과가 필요합니다.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
            if operation == "preview":  # operation 값이 비교 기준과 일치하는지 확인한다
                if job and job["enrollment_hash"] == fingerprint and job["backup_id"]:  # enrollment_hash 값이 비교 기준과 일치하는지 확인한다
                    raise StaleFix("이 항목에는 복구할 백업이 있습니다. 기존 적용 결과를 확인하세요.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
                # 본문 1행 · 행을 Unix 조치 본문에 포함한다
                # 본문 2행 · albatross_audit_fix 기록을 추가한다
                # 본문 3행 · 코드, 상태를 Unix 조치 본문에 포함한다
                # 본문 4행 · Unix 조치에서 열 순서에 맞춰 저장할 값을 바인딩한다
                # 본문 5행 · Unix 조치에서 같은 키가 이미 있을 때의 처리 방법을 정한다
                # 본문 6행 · 노드 이름, enrollment_hash을 Unix 조치 본문에 포함한다
                # 본문 7행 · 리비전, 미리보기, 상태를 Unix 조치 본문에 포함한다
                # 본문 8행 · 미리보기, 결과, 백업 ID를 Unix 조치 본문에 포함한다
                # 본문 9행 · Unix 조치에서 변경한 행의 값을 호출부로 돌려준다
                row = conn.execute(f"""
                    INSERT INTO albatross_audit_fix (id, source_id, node_id, node_name, enrollment_hash, revision,
                                                    code, operation, state)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'preview','queued')
                    ON CONFLICT (node_id, code) DO UPDATE SET id=excluded.id, source_id=excluded.source_id,
                        node_name=excluded.node_name, enrollment_hash=excluded.enrollment_hash,
                        revision=excluded.revision, operation='preview', state='queued', consent=false,
                        stage=NULL, recheck_id=NULL, preview=NULL, result=NULL, backup_id=NULL, error=NULL, requested_at=now(), started_at=NULL
                    RETURNING {FIX_COLUMNS}
                """, (uuid4(), source_id, node_id, node.name, fingerprint, revision, code)).fetchone()  # 원본 ID, 노드 ID, 노드를 Unix 조치 본문에 포함한다
            else:  # Unix 조치에서 앞 조건에 해당하지 않는 경우를 처리한다
                if not job or (job["id"], job["enrollment_hash"], job["revision"]) != (job_id, fingerprint, revision):  # ID 값이 비교 기준과 일치하는지 확인한다
                    raise StaleFix("대상, 백업 또는 점검 버전이 변경되었습니다.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
                if operation == "apply" and (  # operation 값이 비교 기준과 일치하는지 확인한다
                    job["source_id"] != source_id or job["operation"] != "preview"  # Unix 조치 값과 기대값을 비교한다
                    or job["state"] != "ready" or not actionable(job["preview"])  # 앞 조건이 거짓이면 이 조건도 검사한다
                ):  # queue의 인수 구성을 마친다
                    raise StaleFix("현재 점검 결과에서 유효한 미리보기 계획이 필요합니다.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
                if operation == "rollback" and not job["backup_id"]:  # rollback 값이 비교 기준과 일치하는지 확인한다
                    raise StaleFix("롤백할 백업 ID가 없습니다.")  # Unix 조치에서 StaleFix을 호출부에 전달한다
                # 본문 1행 · 행을 Unix 조치 본문에 포함한다
                # 본문 2행 · albatross_audit_fix 갱신할 행을 지정한다
                # 본문 3행 · 요청 시각, 시작 시각, 오류를 Unix 조치 본문에 포함한다
                row = conn.execute(f"""
                    UPDATE albatross_audit_fix SET state='queued', stage=NULL, recheck_id=NULL, operation=%s, consent=%s,
                        requested_at=now(), started_at=NULL, error=NULL WHERE id=%s RETURNING {FIX_COLUMNS}
                """, (operation, consent, job_id)).fetchone()  # 작업 ID를 Unix 조치 본문에 포함한다
            row["queue_position"] = queue_positions(conn, [row["id"]]).get(row["id"])
        return FixJob.model_validate(row)

    def claim(self):  # Unix 조치에서 워커가 처리할 대기 작업을 가져온다
        with self.connect() as conn:  # Unix 조치 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · Unix 조치 쿼리에 열이나 매개변수를 연결한다
            # 본문 2행 · albatross_audit_fix 갱신할 행을 지정한다
            # 본문 3행 · 상태, 시작 시각 조건에 맞는 행을 가려낸다
            conn.execute("""
                UPDATE albatross_audit_fix SET state='failed', stage=NULL, error='조치 작업이 중단되었습니다. 대상 상태를 확인하세요.'
                WHERE state='running' AND started_at < now() - %s
            """, (timedelta(minutes=16),))  # 분을 Unix 조치 본문에 포함한다
            # 본문 1행 · Unix 조치 쿼리에 열이나 매개변수를 연결한다
            # 본문 2행 · albatross_audit_fix 갱신할 행을 지정한다
            # 본문 3행 · Unix 조치에 필요한 열과 조회 대상을 정한다
            # 본문 4행 · Unix 조치에서 조회 결과의 정렬 순서를 정한다
            # 본문 5행 · Unix 조치 쿼리에 열이나 매개변수를 연결한다
            return conn.execute("""
                UPDATE albatross_audit_fix SET state='running', started_at=now(),
                    stage=CASE WHEN operation='apply' THEN 'verifying' ELSE operation END WHERE id=(
                    SELECT id FROM albatross_audit_fix WHERE state='queued'
                    ORDER BY requested_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                ) RETURNING *
            """).fetchone()  # Unix 조치 쿼리에 열이나 매개변수를 연결한다

    def mark_applying(self, job):
        with self.connect() as conn:
            return conn.execute("""
                UPDATE albatross_audit_fix SET stage='applying'
                WHERE id=%s AND state='running' AND operation='apply' AND stage='verifying'
                  AND started_at=%s
            """, (job["id"], job["started_at"])).rowcount == 1

    def finish(self, job, result=None, error=None):  # 작업, 결과를 받아 Unix 조치의 finish 작업을 처리한다
        operation = job["operation"]  # 지정한 위치에서 operation을 읽는다
        state = "failed" if error else ("ready" if operation == "preview" else "succeeded")  # 상태 값을 결정할 조건을 비교한다
        backup = job["backup_id"]  # 지정한 위치에서 백업을 읽는다
        if result and operation == "apply" and result.changed and result.rollback != "restored":  # 결과 값이 비교 기준과 일치하는지 확인한다
            backup = result.backup_id  # Unix 조치의 백업을 정한다
        if result and operation == "rollback" and result.rollback == "restored":  # 결과 값이 비교 기준과 일치하는지 확인한다
            backup = None  # 백업 값이 아직 없음을 나타낸다
        data = Jsonb(result.model_dump(mode="json")) if result is not None else None  # 데이터 값을 결정할 조건을 비교한다
        field = "preview" if operation == "preview" else "result"  # field 값을 결정할 조건을 비교한다
        # 조치와 후속 점검 사이에 다른 요청이 끼어들지 않도록 한 트랜잭션으로 넘긴다.
        recheck_id = uuid4() if state == "succeeded" else None
        with self.connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (job["node_id"],))
            saved = conn.execute(f"""
                UPDATE albatross_audit_fix SET state=%s, {field}=%s, backup_id=%s, error=%s,
                    stage=NULL, recheck_id=%s
                WHERE id=%s AND state='running' AND started_at=%s
            """, (state, data, backup, error, recheck_id, job["id"], job["started_at"]))
            if saved.rowcount and recheck_id:
                conn.execute("""
                    INSERT INTO albatross_audit_run
                        (id, node_id, node_name, enrollment_hash, revision, audit_scope, recheck_code, kind, state)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,'scan','queued')
                """, (recheck_id, job["node_id"], job["node_name"], job["enrollment_hash"],
                      job["revision"], self.audit_run(job).audit_scope, job["code"]))
                conn.execute("DELETE FROM albatross_audit_run WHERE node_id=%s AND state='failed'", (job["node_id"],))

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def audit_run(job):  # 작업을 받아 Unix 조치의 audit_run 작업을 처리한다
        return AuditRun(id=job["source_id"], node_id=job["node_id"], node_name=job["node_name"],  # AuditRun 호출 결과를 반환한다
                        revision=job["revision"], kind="scan", state="succeeded",  # Unix 조치의 리비전을 정한다
                        audit_scope=("nginx" if job["code"].startswith("WEB-") else  # 조건에 맞춰 점검 범위를 선택한다
                                     "postgresql" if is_dbms(job["code"]) else "linux"),  # PostgreSQL을 audit_run 처리에 사용한다
                        requested_at=job["requested_at"], started_at=None, finished_at=None, error=None)  # Unix 조치의 요청 시각을 정한다
