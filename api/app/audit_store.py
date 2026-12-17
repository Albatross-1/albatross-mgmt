from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from uuid import UUID, uuid4  # uuid에서 UUID, uuid4를 가져온다

import psycopg  # 점검 이력에 필요한 psycopg 모듈을 불러온다
from psycopg.rows import dict_row  # psycopg.rows에서 dict_row를 가져온다
from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다

from .audit_fixes import FIX_SCHEMA, FixStore, pending_fix  # audit_fixes에서 FIX_SCHEMA 등 3개 이름을 가져온다
from .audit_models import AuditDetail, AuditProgress, AuditRun, AuditScope, CurrentObservation, NodeSettings, Observation  # audit_models에서 AuditDetail 등 7개 이름을 가져온다

# 본문 1행 · 점검 이력에 원문 줄바꿈을 유지한다
# 본문 2행 · albatross_audit_run 테이블이 없으면 만든다
# 본문 3행 · ID를 저장할 열을 정의한다
# 본문 4행 · 노드 ID를 저장할 열을 정의한다
# 본문 5행 · 노드 이름을 저장할 열을 정의한다
# 본문 6행 · enrollment_hash을 저장할 열을 정의한다
# 본문 7행 · 리비전을 저장할 열을 정의한다
# 본문 8행 · 유형을 저장할 열을 정의한다
# 본문 9행 · 상태를 저장할 열을 정의한다
# 본문 10행 · 요청 시각을 저장할 열을 정의한다
# 본문 11행 · 시작 시각을 저장할 열을 정의한다
# 본문 12행 · 종료 시각을 저장할 열을 정의한다
# 본문 13행 · 보고서를 저장할 열을 정의한다
# 본문 14행 · 오류를 저장할 열을 정의한다
# 본문 15행 · 점검 이력에서 저장할 수 있는 값의 범위를 정한다
# 본문 16행 · 점검 이력에서 스키마 정의를 마친다
# 본문 17행 · albatross_audit_run 테이블 구조를 맞춘다
# 본문 18행 · 점검 이력에서 저장할 수 있는 값의 범위를 정한다
# 본문 19행 · albatross_audit_run 테이블 구조를 맞춘다
# 본문 20행 · albatross_audit_run 테이블 구조를 맞춘다
# 본문 21행 · albatross_web16_plan 테이블이 없으면 만든다
# 본문 22행 · ID를 저장할 열을 정의한다
# 본문 23행 · 원본 ID를 저장할 열을 정의한다
# 본문 24행 · 상태를 저장할 열을 정의한다
# 본문 25행 · 요청 시각을 저장할 열을 정의한다
# 본문 26행 · 시작 시각을 저장할 열을 정의한다
# 본문 27행 · 변경을 저장할 열을 정의한다
# 본문 28행 · 오류를 저장할 열을 정의한다
# 본문 29행 · 점검 이력에서 저장할 수 있는 값의 범위를 정한다
# 본문 30행 · 점검 이력에서 스키마 정의를 마친다
# 본문 31행 · albatross_audit_one_pending 중복 등록을 막는 인덱스를 정의한다
# 본문 32행 · 점검 이력에서 인덱스나 조인의 기준 열을 정한다
# 본문 33행 · 상태 조건에 맞는 행을 가려낸다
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
"""  # 점검 이력 본문을 구분한다

# 본문 1행 · 점검 이력에 원문 줄바꿈을 유지한다
# 본문 2행 · ID, 노드 ID, 노드 이름을 점검 이력 본문에 포함한다
# 본문 3행 · 요청 시각, 시작 시각, 종료 시각을 점검 이력 본문에 포함한다
RUN_COLUMNS = """
id, node_id, node_name, revision, audit_scope, kind, state,
requested_at, started_at, finished_at, error, web16_plan_id, progress
"""  # 점검 이력 본문을 구분한다

# 본문 1행 · 점검 이력에 원문 줄바꿈을 유지한다
# 본문 2행 · 하위 조회와 일치하는 행만 선택한다
ENROLLED = """
(node_id, enrollment_hash) IN (SELECT * FROM unnest(%s::text[], %s::text[]))
"""  # 점검 이력 본문을 구분한다

SERVICE_SCOPES = {"Nginx": "nginx", "FastAPI": "fastapi", "PostgreSQL": "postgresql"}  # 점검 이력의 SERVICE_SCOPES을 정한다


class PendingRun(Exception):  # 점검 이력 관련 데이터와 동작을 PendingRun 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


class StaleRepair(Exception):  # 점검 이력 관련 데이터와 동작을 StaleRepair 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


class StaleRecheck(Exception):  # 점검 이력 관련 데이터와 동작을 StaleRecheck 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def snapshot(report: Observation, finished_at: datetime, current: dict | None = None) -> CurrentObservation:  # 점검 이력의 snapshot 결과를 CurrentObservation 형식으로 반환한다
    findings = [item.model_copy(update={"checked_at": finished_at}) for item in report.findings]  # 항목별 판정 값을 결정할 조건을 비교한다
    role = report.dbms_role  # 점검 이력의 역할을 정한다
    if current and report.audit_scope != "auto":  # 현재 값이 비교 기준과 일치하는지 확인한다
        baseline = CurrentObservation.model_validate(current["report"])  # model_validate 호출 결과를 기준값 값으로 사용한다
        if baseline.platform == report.platform:  # baseline.platform 값이 비교 기준과 일치하는지 확인한다
            # DBMS를 다시 점검하지 않았으면 이어 붙인 DBMS 항목과 함께 그때의 역할을 유지한다.
            if report.audit_scope != "postgresql":  # report.audit_scope 값이 비교 기준과 일치하는지 확인한다
                role = baseline.dbms_role  # 점검 이력의 역할을 정한다
            observed_keys = {(item.scope, item.code) for item in findings}  # observed_keys 값을 결정할 조건을 비교한다
            findings.extend(  # 항목별 판정에 항목을 추가한다
                item.model_copy(update={"checked_at": item.checked_at or current["finished_at"] or current["requested_at"]})  # 점검 이력에서 model_copy를 호출한다
                for item in baseline.findings  # 점검 이력에서 항목을 하나씩 처리한다
                if SERVICE_SCOPES.get(item.scope, "linux") != report.audit_scope  # linux 값이 비교 기준과 일치하는지 확인한다
                and (item.scope, item.code) not in observed_keys  # item.scope 조건도 함께 만족해야 한다
            )  # snapshot의 인수 구성을 마친다
    return CurrentObservation.model_validate({  # model_validate 호출 결과를 반환한다
        **report.model_dump(exclude={"findings"}),  # 보고서를 snapshot 처리에 사용한다
        "findings": findings,  # 항목별 판정 항목에 대응하는 값을 지정한다
        "dbms_role": role,  # DBMS 역할 항목에 대응하는 값을 지정한다
    })  # snapshot의 처리 범위를 닫는다


def enrolled_keys(targets: dict[str, NodeSettings]) -> tuple[list[str], list[str]]:  # 점검 이력의 enrolled_keys 결과를 tuple[list[str], list[str]] 형식으로 반환한다
    return list(targets), [node.fingerprint() for node in targets.values()]  # list 호출 결과를 반환한다


def migrate_history(connection):  # 연결을 받아 점검 이력의 migrate_history 작업을 처리한다
    # 본문 1행 · 연결을 점검 이력 본문에 포함한다
    # 본문 2행 · 점검 이력 조회 결과에 포함할 열을 선택한다
    # 본문 3행 · 점검 이력에 필요한 열과 조회 대상을 정한다
    # 본문 4행 · attrelid 조건에 맞는 행을 가려낸다
    # 본문 5행 · attname 조건에 맞는 행을 가려낸다
    # 본문 6행 · 점검 이력 쿼리에 열이나 매개변수를 연결한다
    legacy = connection.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_attribute
            WHERE attrelid = 'albatross_audit_run'::regclass
              AND attname = 'previous_id' AND NOT attisdropped
        ) AS present
    """).fetchone()  # 점검 이력 쿼리에 열이나 매개변수를 연결한다
    if not legacy["present"]:  # present 조건이 성립하지 않는 경우를 처리한다
        return  # 점검 이력 처리를 여기서 끝낸다

    connection.execute("ALTER TABLE albatross_audit_run DROP COLUMN previous_id")  # albatross_audit_run 테이블 구조를 맞춘다
    current = {}  # 현재 항목을 모을 빈 공간을 준비한다
    # 본문 1행 · 조회한 행, 연결을 점검 이력 본문에 포함한다
    # 본문 2행 · 점검 이력 조회 결과에 포함할 열을 선택한다
    # 본문 3행 · albatross_audit_run 테이블에서 조회한다
    # 본문 4행 · 상태 조건에 맞는 행을 가려낸다
    # 본문 5행 · 점검 이력에서 조회 결과의 정렬 순서를 정한다
    rows = connection.execute("""
        SELECT id, node_id, enrollment_hash, revision, report, requested_at, finished_at
        FROM albatross_audit_run
        WHERE state = 'succeeded'
        ORDER BY node_id, finished_at NULLS FIRST, requested_at, id
    """)  # 점검 이력 쿼리에 열이나 매개변수를 연결한다
    for row in rows:  # 점검 이력에서 행을 하나씩 처리한다
        previous = current.get(row["node_id"])  # 노드 ID 항목을 읽어 이전 값으로 사용한다
        if previous and (previous["enrollment_hash"], previous["revision"]) != (row["enrollment_hash"], row["revision"]):  # enrollment_hash 값이 비교 기준과 일치하는지 확인한다
            previous = None  # 이전 값이 아직 없음을 나타낸다
        report = Observation.model_validate(row["report"])  # model_validate 호출 결과를 보고서 값으로 사용한다
        updated = snapshot(report, row["finished_at"] or row["requested_at"], previous)  # 수정 값을 결정할 조건을 비교한다
        current[row["node_id"]] = {**row, "report": updated.model_dump(mode="json")}  # 현재에 키별 값을 기록한다

    for row in current.values():  # 점검 이력에서 행을 하나씩 처리한다
        connection.execute("UPDATE albatross_audit_run SET report = %s WHERE id = %s", (Jsonb(row["report"]), row["id"]))  # albatross_audit_run 갱신할 행을 지정한다
    connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
        "DELETE FROM albatross_audit_run WHERE state = 'succeeded' AND NOT (id = ANY(%s::uuid[]))",  # albatross_audit_run 삭제할 행을 지정한다
        ([row["id"] for row in current.values()],),  # 점검 이력의 각 항목을 조건에 맞춰 변환한다
    )  # migrate_history의 인수 구성을 마친다
    # 본문 1행 · 연결을 점검 이력 본문에 포함한다
    # 본문 2행 · albatross_audit_run 삭제할 행을 지정한다
    # 본문 3행 · 상태 조건에 맞는 행을 가려낸다
    # 본문 4행 · 점검 이력에 필요한 열과 조회 대상을 정한다
    # 본문 5행 · 노드 ID 조건에 맞는 행을 가려낸다
    # 본문 6행 · 점검 이력 조건에 맞는 행을 가려낸다
    # 본문 7행 · 점검 이력에서 스키마 정의를 마친다
    # 본문 8행 · albatross_audit_node_history를 점검 이력 본문에 포함한다
    connection.execute("""
        DELETE FROM albatross_audit_run failed
        WHERE failed.state = 'failed' AND EXISTS (
            SELECT 1 FROM albatross_audit_run newer
            WHERE newer.node_id = failed.node_id
              AND (newer.requested_at, newer.id) > (failed.requested_at, failed.id)
        );
        DROP INDEX IF EXISTS albatross_audit_node_history;
    """)  # 점검 이력 쿼리에 열이나 매개변수를 연결한다


class AuditStore:  # 점검 이력 관련 데이터와 동작을 AuditStore 클래스에 모은다
    def __init__(self, dsn: str):  # 점검 이력 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = dsn  # 점검 이력의 dsn을 정한다
        self.fixes = FixStore(self.connect)  # FixStore 호출 결과를 fixes 값으로 사용한다

    def connect(self):  # 점검 이력에서 저장소에 접속할 연결을 준비한다
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)  # connect 호출 결과를 반환한다

    def initialize(self):  # 점검 이력에서 initialize 작업을 처리한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute("SELECT pg_advisory_xact_lock(42, 1)")  # 여러 프로세스의 점검 이력 초기화가 겹치지 않도록 직렬화한다
            connection.execute(SCHEMA)  # 점검 이력의 SQL과 인수를 DB에 전달한다
            connection.execute(FIX_SCHEMA)  # 점검 이력의 SQL과 인수를 DB에 전달한다
            migrate_history(connection)  # 점검 이력에서 migrate_history를 호출한다
            # 본문 1행 · 연결을 점검 이력 본문에 포함한다
            # 본문 2행 · albatross_audit_one_current 중복 등록을 막는 인덱스를 정의한다
            # 본문 3행 · 점검 이력에서 인덱스나 조인의 기준 열을 정한다
            # 본문 4행 · 상태 조건에 맞는 행을 가려낸다
            connection.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS albatross_audit_one_current
                    ON albatross_audit_run (node_id)
                    WHERE state = 'succeeded';
            """)  # 점검 이력 쿼리에 열이나 매개변수를 연결한다

    def has_pending_jobs(self) -> bool:  # 점검 이력에서 pending_jobs 조건을 확인한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 연결을 점검 이력 본문에 포함한다
            # 본문 2행 · 점검 이력 조회 결과에 포함할 열을 선택한다
            # 본문 3행 · 점검 이력에 필요한 열과 조회 대상을 정한다
            # 본문 4행 · 점검 이력 쿼리에 열이나 매개변수를 연결한다
            # 본문 5행 · 점검 이력에 필요한 열과 조회 대상을 정한다
            # 본문 6행 · 대기 중인을 점검 이력 본문에 포함한다
            return connection.execute("""
                SELECT EXISTS (
                    SELECT 1 FROM albatross_audit_run WHERE state IN ('queued', 'running')
                    UNION ALL
                    SELECT 1 FROM albatross_audit_fix WHERE state IN ('queued', 'running')
                ) AS pending
            """).fetchone()["pending"]  # 대기 중인을 점검 이력 본문에 포함한다

    def enqueue(  # 점검 이력에서 검증한 요청을 작업 대기열에 추가한다
        self, targets: dict[str, NodeSettings], revision: str, repair_of: UUID | None = None,  # self을 관련 항목에 포함한다
        *, audit_scope: AuditScope = "auto", recheck_of: UUID | None = None,  # 점검 범위를 enqueue 처리에 사용한다
    ) -> list[AuditRun]:  # enqueue 호출부에서 받을 반환 형식을 지정한다
        if sum(value is not None for value in (repair_of, recheck_of)) > 1:  # sum 값이 있는지 확인한다
            raise ValueError("A job can only reference one current result")  # 점검 이력에서 ValueError을 호출부에 전달한다
        jobs = []  # 작업 목록 항목을 모을 빈 공간을 준비한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            for node_id, node in sorted(targets.items()):  # 점검 이력에서 node_id, node를 하나씩 처리한다
                connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (node_id,))  # 여러 프로세스의 점검 이력 초기화가 겹치지 않도록 직렬화한다
                if pending_fix(connection, node_id):  # 대기 중인 조치 조건에 따라 점검 이력 처리를 나눈다
                    raise PendingRun  # 점검 이력에서 PendingRun을 호출부에 전달한다
                fingerprint = node.fingerprint()  # fingerprint 호출 결과를 지문 값으로 사용한다
                scope = audit_scope  # 점검 이력의 범위를 정한다
                if repair_of or recheck_of:  # repair_of 조건에 따라 점검 이력 처리를 나눈다
                    # 본문 1행 · 현재, 연결을 점검 이력 본문에 포함한다
                    # 본문 2행 · 점검 이력에 필요한 열과 조회 대상을 정한다
                    # 본문 3행 · 노드 ID, enrollment_hash, 리비전 조건에 맞는 행을 가려낸다
                    current = connection.execute("""
                        SELECT id, audit_scope, report FROM albatross_audit_run
                        WHERE node_id = %s AND enrollment_hash = %s AND revision = %s AND state = 'succeeded'
                    """, (node_id, fingerprint, revision)).fetchone()  # 노드 ID, 지문, 리비전을 점검 이력 본문에 포함한다
                    if recheck_of is not None and (not current or current["id"] != recheck_of or current["audit_scope"] != scope):  # ID 값이 있는지 확인한다
                        raise StaleRecheck  # 점검 이력에서 StaleRecheck을 호출부에 전달한다
                    if repair_of is not None:  # repair_of 값이 있는지 확인한다
                        if not current or current["id"] != repair_of or not node.allow_auditd_repair:  # ID 값이 비교 기준과 일치하는지 확인한다
                            raise StaleRepair  # 점검 이력에서 StaleRepair을 호출부에 전달한다
                        if not any(  # 점검 이력에서 조건을 만족하는 항목이 없는지 확인한다
                            item["code"] == "linux.auditd.service" and item["status"] == "fail"  # 점검 이력 값과 기대값을 비교한다
                            and item.get("remedy") == "enable_auditd"  # remedy 조건도 함께 만족해야 한다
                            for item in current["report"]["findings"]  # 점검 이력에서 항목을 하나씩 처리한다
                        ):  # enqueue의 인수 구성을 마친다
                            raise StaleRepair  # 점검 이력에서 StaleRepair을 호출부에 전달한다
                        scope = "auto" if current["audit_scope"] == "auto" else "linux"  # 범위 값을 결정할 조건을 비교한다

                job = connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                    # 본문 1행 · 점검 이력에 원문 줄바꿈을 유지한다
                    # 본문 2행 · albatross_audit_run 기록을 추가한다
                    # 본문 3행 · ID, 노드 ID, 노드 이름을 점검 이력 본문에 포함한다
                    # 본문 4행 · 점검 이력에 원문 줄바꿈을 유지한다
                    # 본문 5행 · 점검 이력에서 열 순서에 맞춰 저장할 값을 바인딩한다
                    # 본문 6행 · 점검 이력에서 같은 키가 이미 있을 때의 처리 방법을 정한다
                    # 본문 7행 · 점검 이력에서 변경한 행의 값을 호출부로 돌려준다
                    f"""
                    INSERT INTO albatross_audit_run (
                        id, node_id, node_name, enrollment_hash, revision, audit_scope, kind, state
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
                    ON CONFLICT (node_id) WHERE state IN ('queued', 'running') DO NOTHING
                    RETURNING {RUN_COLUMNS}
                    """,  # 점검 이력 본문을 구분한다
                    (uuid4(), node_id, node.name, fingerprint, revision, scope,  # uuid4를 enqueue 처리에 사용한다
                     "repair" if repair_of else "scan"),  # repair을 enqueue 처리에 사용한다
                ).fetchone()  # fetchone를 enqueue 처리에 사용한다
                if job is None:  # 작업 값이 있는지 확인한다
                    raise PendingRun  # 점검 이력에서 PendingRun을 호출부에 전달한다
                connection.execute("DELETE FROM albatross_audit_run WHERE node_id = %s AND state = 'failed'", (node_id,))  # albatross_audit_run 삭제할 행을 지정한다
                jobs.append(AuditRun.model_validate(job))  # 작업 목록에 항목을 추가한다
        return jobs  # 작업 목록을 호출부에 반환한다

    def current_runs(self, targets: dict[str, NodeSettings]) -> list[AuditRun]:  # 점검 이력의 current_runs 결과를 list[AuditRun] 형식으로 반환한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            runs = connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                f"SELECT {RUN_COLUMNS} FROM albatross_audit_run WHERE {ENROLLED} ORDER BY requested_at DESC, id DESC",  # SELECT을 current_runs 처리에 사용한다
                enrolled_keys(targets),  # 점검 이력에서 enrolled_keys을 호출한다
            )  # current_runs의 인수 구성을 마친다
            return [AuditRun.model_validate(row) for row in runs]  # 점검 이력 처리 결과를 호출부에 반환한다

    def detail(self, run_id: UUID, targets: dict[str, NodeSettings]) -> AuditDetail | None:  # 점검 이력에서 지정한 항목의 상세 정보를 불러온다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            row = connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                f"SELECT {RUN_COLUMNS}, report FROM albatross_audit_run WHERE id = %s AND {ENROLLED}",  # SELECT을 detail 처리에 사용한다
                (run_id, *enrolled_keys(targets)),  # 실행 ID를 detail 처리에 사용한다
            ).fetchone()  # fetchone를 detail 처리에 사용한다
            return AuditDetail.model_validate(row) if row else None  # model_validate 호출 결과를 반환한다

    def current_detail(self, node_id: str, node: NodeSettings) -> AuditDetail | None:  # 점검 이력의 current_detail 결과를 AuditDetail | None 형식으로 반환한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 행, 연결을 점검 이력 본문에 포함한다
            # 본문 2행 · 점검 이력에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · 노드 ID, enrollment_hash, 상태 조건에 맞는 행을 가려낸다
            row = connection.execute(f"""
                SELECT {RUN_COLUMNS}, report FROM albatross_audit_run
                WHERE node_id = %s AND enrollment_hash = %s AND state = 'succeeded'
            """, (node_id, node.fingerprint())).fetchone()  # 노드 ID, 노드, 지문을 점검 이력 본문에 포함한다
            return AuditDetail.model_validate(row) if row else None  # model_validate 호출 결과를 반환한다

    def claim(self) -> tuple[AuditRun, str] | None:  # 점검 이력에서 워커가 처리할 대기 작업을 가져온다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · 점검 이력 본문을 구분한다
                # 본문 2행 · albatross_audit_run 갱신할 행을 지정한다
                # 본문 3행 · 점검 이력에서 변경할 열과 값을 지정한다
                # 본문 4행 · 상태, 시작 시각 조건에 맞는 행을 가려낸다
                """
                UPDATE albatross_audit_run
                SET state = 'failed', finished_at = now(), error = '작업이 중단되었습니다. 현재 상태를 다시 점검하세요.'
                WHERE state = 'running' AND started_at < now() - %s
                """,  # 점검 이력 본문을 구분한다
                (timedelta(minutes=8),),  # timedelta를 claim 처리에 사용한다
            )  # claim의 인수 구성을 마친다
            row = connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · 점검 이력에 원문 줄바꿈을 유지한다
                # 본문 2행 · albatross_audit_run 갱신할 행을 지정한다
                # 본문 3행 · ID 조건에 맞는 행을 가려낸다
                # 본문 4행 · 점검 이력에 필요한 열과 조회 대상을 정한다
                # 본문 5행 · 점검 이력에서 조회 결과의 정렬 순서를 정한다
                # 본문 6행 · 점검 이력에 원문 줄바꿈을 유지한다
                # 본문 7행 · 점검 이력에서 변경한 행의 값을 호출부로 돌려준다
                f"""
                UPDATE albatross_audit_run SET state = 'running', started_at = now()
                WHERE id = (
                    SELECT id FROM albatross_audit_run WHERE state = 'queued'
                    ORDER BY requested_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING {RUN_COLUMNS}, enrollment_hash
                """,  # 점검 이력 본문을 구분한다
            ).fetchone()  # fetchone를 claim 처리에 사용한다
            return (AuditRun.model_validate(row), row["enrollment_hash"]) if row else None  # 점검 이력 처리 결과를 호출부에 반환한다

    def record_progress(self, run_id: UUID, progress: AuditProgress):  # 점검 이력에서 진행률을 기록한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 연결을 점검 이력 본문에 포함한다
            # 본문 2행 · albatross_audit_run 갱신할 행을 지정한다
            connection.execute("""
                UPDATE albatross_audit_run SET progress = %s WHERE id = %s AND state = 'running'
            """, (Jsonb(progress.model_dump(mode="json")), run_id))  # 진행률, model_dump, 실행 모드를 점검 이력 본문에 포함한다

    def finish(self, run: AuditRun, report: Observation | None, error: str | None = None):  # 실행, 보고서를 받아 점검 이력의 finish 작업을 처리한다
        with self.connect() as connection:  # 점검 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))", (run.node_id,))  # 여러 프로세스의 점검 이력 초기화가 겹치지 않도록 직렬화한다
            # 본문 1행 · 작업, 연결을 점검 이력 본문에 포함한다
            # 본문 2행 · 점검 이력에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · ID, 노드 ID, 상태 조건에 맞는 행을 가려낸다
            job = connection.execute("""
                SELECT enrollment_hash FROM albatross_audit_run
                WHERE id = %s AND node_id = %s AND state = 'running' FOR UPDATE
            """, (run.id, run.node_id)).fetchone()  # 실행, ID, 노드 ID를 점검 이력 본문에 포함한다
            if job is None:  # 작업 값이 있는지 확인한다
                return  # 점검 이력 처리를 여기서 끝낸다

            finished_at = datetime.now(UTC)  # 현재 시점을 종료 시각 값으로 기록한다
            stored = None  # 저장된 값이 아직 없음을 나타낸다
            if report is not None:  # 보고서 값이 있는지 확인한다
                # 본문 1행 · 현재, 연결을 점검 이력 본문에 포함한다
                # 본문 2행 · 점검 이력에 필요한 열과 조회 대상을 정한다
                # 본문 3행 · 노드 ID, enrollment_hash, 리비전 조건에 맞는 행을 가려낸다
                current = connection.execute("""
                    SELECT report, requested_at, finished_at FROM albatross_audit_run
                    WHERE node_id = %s AND enrollment_hash = %s AND revision = %s AND state = 'succeeded'
                """, (run.node_id, job["enrollment_hash"], run.revision)).fetchone()  # 실행, 노드 ID, 작업을 점검 이력 본문에 포함한다
                stored = Jsonb(snapshot(report, finished_at, current).model_dump(mode="json"))  # Jsonb 호출 결과를 저장된 값으로 사용한다
                connection.execute("DELETE FROM albatross_audit_run WHERE node_id = %s AND state = 'succeeded'", (run.node_id,))  # albatross_audit_run 삭제할 행을 지정한다

            connection.execute(  # 점검 이력의 SQL과 인수를 DB에 전달한다
                "UPDATE albatross_audit_run SET state = %s, report = %s, error = %s, finished_at = %s WHERE id = %s",  # albatross_audit_run 갱신할 행을 지정한다
                ("succeeded" if stored is not None else "failed", stored, error, finished_at, run.id),  # succeeded를 finish 처리에 사용한다
            )  # finish의 인수 구성을 마친다
