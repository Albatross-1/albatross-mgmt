"""PostgreSQL에서 스택별 Terraform 실행과 이벤트를 함께 읽고 쓴다."""  # Terraform 저장소 모듈의 책임을 문서화한다

from __future__ import annotations  # 타입 이름의 평가를 미뤄 아직 정의되지 않은 형식도 참조한다

from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import psycopg  # Terraform 저장소에 필요한 psycopg 모듈을 불러온다
from psycopg.rows import dict_row  # psycopg.rows에서 dict_row를 가져온다
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator  # pydantic에서 BaseModel 등 5개 이름을 가져온다

from ..operations import UtcDatetime  # operations에서 UtcDatetime를 가져온다
from ..stacks import StackId  # stacks에서 StackId를 가져온다

RunStatus = Literal["queued", "running", "succeeded", "failed", "canceled"]  # 지정한 위치에서 실행 상태를 읽는다
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")]  # Terraform 저장소의 식별자를 정한다
EvidenceCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]  # Terraform 저장소의 판정 근거 코드를 정한다
ACTIVE = {"queued", "running"}  # Terraform 저장소의 활성을 정한다


class TerraformEvent(BaseModel):  # Terraform 저장소 요청이나 응답에서 TerraformEvent을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    seq: int = Field(gt=0)  # seq 필드의 허용값과 기본 동작을 지정한다
    source: Identifier  # 원본 필드의 자료형을 지정한다
    step: EvidenceCode  # 단계 필드의 자료형을 지정한다
    status: RunStatus | Literal["skipped"]  # 상태 필드의 자료형을 지정한다
    observed_at: UtcDatetime  # 관측 시각 필드의 자료형을 지정한다
    resource_address: str | None = Field(default=None, max_length=512)  # 리소스 주소 필드의 허용값과 기본 동작을 지정한다
    aws_id: Identifier | None = None  # AWS ID 값이 아직 없음을 나타낸다
    evidence: EvidenceCode | None = None  # 판정 근거 값이 아직 없음을 나타낸다


class TerraformRun(BaseModel):  # Terraform 저장소 요청이나 응답에서 TerraformRun을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    run_id: UUID  # 실행 ID 필드의 자료형을 지정한다
    stack_id: StackId  # 스택 ID 필드의 자료형을 지정한다
    source: Identifier  # 원본 필드의 자료형을 지정한다
    external_run_id: Identifier  # external_run_id 필드의 자료형을 지정한다
    revision: Identifier  # 리비전 필드의 자료형을 지정한다
    result_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")  # Terraform 저장소에서 허용하는 입력 형식을 정규식으로 제한한다
    status: RunStatus  # 상태 필드의 자료형을 지정한다
    started_at: UtcDatetime | None = None  # 시작 시각 값이 아직 없음을 나타낸다
    updated_at: UtcDatetime  # 수정 시각 필드의 자료형을 지정한다
    finished_at: UtcDatetime | None = None  # 종료 시각 값이 아직 없음을 나타낸다


class TerraformRunDetail(TerraformRun):  # Terraform 저장소 관련 데이터와 동작을 TerraformRunDetail 클래스에 모은다
    events: list[TerraformEvent] = Field(max_length=10_000)  # 이벤트 목록 필드의 허용값과 기본 동작을 지정한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def validate_timeline(self):  # Terraform 저장소 입력값이 모델의 조건에 맞는지 검증한다
        if self.result_revision is not None and (  # self.result_revision 값이 있는지 확인한다
            self.source != "dashboard" or self.status != "succeeded"  # Terraform 저장소 값과 기대값을 비교한다
            or not any(event.seq == 1 and event.step == "apply" for event in self.events)  # 앞 조건이 거짓이면 이 조건도 검사한다
        ):  # validate_timeline의 인수 구성을 마친다
            raise ValueError("A result revision requires a successful dashboard apply")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        if any(time is not None and time > self.updated_at for time in (self.started_at, self.finished_at)):  # Terraform 저장소에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise ValueError("Run timestamps must not be after updated_at")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        if self.started_at and self.finished_at and self.finished_at < self.started_at:  # self.started_at 조건에 따라 Terraform 저장소 처리를 나눈다
            raise ValueError("Run timestamps are out of order")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        if self.finished_at and self.status in ACTIVE:  # self.finished_at 조건에 따라 Terraform 저장소 처리를 나눈다
            raise ValueError("An active run cannot have a finish timestamp")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        if len({event.seq for event in self.events}) != len(self.events):  # Terraform 저장소에서 항목 수가 허용 범위에 있는지 확인한다
            raise ValueError("Duplicate event sequence")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        if any(event.observed_at > self.updated_at for event in self.events):  # Terraform 저장소에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise ValueError("Events must not be after updated_at")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


class TerraformRuns(BaseModel):  # Terraform 저장소 요청이나 응답에서 TerraformRuns을 검증할 기준을 정한다
    runs: list[TerraformRun]  # 실행 목록 필드의 자료형을 지정한다


class TerraformRunStore:  # Terraform 저장소 관련 데이터와 동작을 TerraformRunStore 클래스에 모은다
    def __init__(self, dsn: str):  # Terraform 저장소 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = dsn  # Terraform 저장소의 dsn을 정한다

    def connect(self):  # Terraform 저장소에서 저장소에 접속할 연결을 준비한다
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)  # connect 호출 결과를 반환한다

    def initialize(self):  # Terraform 저장소에서 initialize 작업을 처리한다
        with self.connect() as connection:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.autocommit = True  # connection.autocommit을 참으로 설정한다
            connection.execute((Path(__file__).parent.parent / "terraform_runs_schema.sql").read_text(encoding="utf-8"))  # Terraform 저장소의 SQL과 인수를 DB에 전달한다

    def list(self, stack_id: str, limit: int) -> list[TerraformRun]:  # Terraform 저장소에서 조건에 따라 항목 목록을 조회한다
        with self.connect() as connection:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 조회한 행, 연결을 Terraform 저장소 본문에 포함한다
            # 본문 2행 · Terraform 저장소 조회 결과에 포함할 열을 선택한다
            # 본문 3행 · albatross_terraform_run 테이블에서 조회한다
            # 본문 4행 · albatross_terraform_run_result 연결된 행이 없어도 기준 행은 남긴다
            # 본문 5행 · 스택 ID 조건에 맞는 행을 가려낸다
            # 본문 6행 · Terraform 저장소에서 조회 결과의 정렬 순서를 정한다
            rows = connection.execute("""
                SELECT run.*, result.revision AS result_revision
                FROM albatross_terraform_run AS run
                LEFT JOIN albatross_terraform_run_result AS result USING (run_id)
                WHERE run.stack_id = %s
                ORDER BY (run.status IN ('queued', 'running')) DESC, run.updated_at DESC, run.run_id DESC LIMIT %s
            """, (stack_id, limit))  # 스택 ID, 한도를 Terraform 저장소 본문에 포함한다
            return [TerraformRun.model_validate(row) for row in rows]  # Terraform 저장소 처리 결과를 호출부에 반환한다

    def detail(self, stack_id: str, run_id: UUID) -> TerraformRunDetail | None:  # Terraform 저장소에서 지정한 항목의 상세 정보를 불러온다
        with self.connect() as connection:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")  # Terraform 저장소에서 변경할 열과 값을 지정한다
            # 본문 1행 · 실행, 연결을 Terraform 저장소 본문에 포함한다
            # 본문 2행 · Terraform 저장소 조회 결과에 포함할 열을 선택한다
            # 본문 3행 · albatross_terraform_run 테이블에서 조회한다
            # 본문 4행 · albatross_terraform_run_result 연결된 행이 없어도 기준 행은 남긴다
            # 본문 5행 · 스택 ID, 실행 ID 조건에 맞는 행을 가려낸다
            run = connection.execute("""
                SELECT run.*, result.revision AS result_revision
                FROM albatross_terraform_run AS run
                LEFT JOIN albatross_terraform_run_result AS result USING (run_id)
                WHERE run.stack_id = %s AND run.run_id = %s
            """, (stack_id, run_id)).fetchone()  # 스택 ID, 실행 ID를 Terraform 저장소 본문에 포함한다
            if run is None:  # 실행 값이 있는지 확인한다
                return None  # Terraform 저장소 결과가 없음을 반환한다
            events = self.events(connection, run_id)  # events 호출 결과를 이벤트 목록 값으로 사용한다
        return TerraformRunDetail.model_validate({**run, "events": list(events.values())})  # model_validate 호출 결과를 반환한다

    def retained_backup_buckets(self, stack_id: str, *, incomplete_only: bool = False) -> list[str]:  # Terraform 저장소의 retained_backup_buckets 결과를 list[str] 형식으로 반환한다
        with self.connect() as connection:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 조회한 행, 연결을 Terraform 저장소 본문에 포함한다
            # 본문 2행 · Terraform 저장소 쿼리에 열이나 매개변수를 연결한다
            # 본문 3행 · Terraform 저장소 조회 결과에 포함할 열을 선택한다
            # 본문 4행 · albatross_terraform_run 테이블에서 조회한다
            # 본문 5행 · albatross_terraform_run_event 관계가 있는 행을 연결한다
            # 본문 6행 · 스택 ID, 원본 조건에 맞는 행을 가려낸다
            # 본문 7행 · 원본, 단계 조건에 맞는 행을 가려낸다
            # 본문 8행 · 상태, 판정 근거 조건에 맞는 행을 가려낸다
            # 본문 9행 · AWS ID 조건에 맞는 행을 가려낸다
            # 본문 10행 · Terraform 저장소 쿼리에 열이나 매개변수를 연결한다
            # 본문 11행 · Terraform 저장소에 필요한 열과 조회 대상을 정한다
            # 본문 12행 · 실행 ID 조건에 맞는 행을 가려낸다
            # 본문 13행 · Terraform 저장소에 필요한 열과 조회 대상을 정한다
            # 본문 14행 · Terraform 저장소 쿼리에 열이나 매개변수를 연결한다
            # 본문 15행 · 실행 상태 조건에 맞는 행을 가려낸다
            # 본문 16행 · Terraform 저장소에서 조회할 행 수를 제한한다
            rows = connection.execute("""
                WITH retained AS (
                    SELECT event.run_id, event.seq, event.observed_at, event.aws_id, run.status AS run_status
                    FROM albatross_terraform_run AS run
                    JOIN albatross_terraform_run_event AS event ON event.run_id = run.run_id
                    WHERE run.stack_id = %s AND run.source = 'dashboard'
                      AND event.source = 'dashboard' AND event.step = 'retain_backup'
                      AND event.status = 'succeeded' AND event.evidence = 'backup_bucket_retained'
                      AND event.aws_id IS NOT NULL
                )
                SELECT DISTINCT aws_id FROM retained
                WHERE run_id = (
                    SELECT run_id FROM retained ORDER BY observed_at DESC, run_id DESC, seq DESC LIMIT 1
                )
                AND (NOT %s OR run_status IN ('queued', 'running', 'failed'))
                LIMIT 2
            """, (stack_id, incomplete_only))  # 스택 ID, incomplete_only를 Terraform 저장소 본문에 포함한다
            return [row["aws_id"] for row in rows]  # Terraform 저장소 처리 결과를 호출부에 반환한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def events(connection, run_id: UUID) -> dict[int, TerraformEvent]:  # Terraform 저장소의 events 결과를 dict[int, TerraformEvent] 형식으로 반환한다
        # 본문 1행 · 조회한 행, 연결을 Terraform 저장소 본문에 포함한다
        # 본문 2행 · Terraform 저장소 조회 결과에 포함할 열을 선택한다
        # 본문 3행 · albatross_terraform_run_event 테이블에서 조회한다
        rows = connection.execute("""
            SELECT seq, source, step, status, observed_at, resource_address, aws_id, evidence
            FROM albatross_terraform_run_event WHERE run_id = %s ORDER BY seq
        """, (run_id,))  # 실행 ID를 Terraform 저장소 본문에 포함한다
        return {row["seq"]: TerraformEvent.model_validate(row) for row in rows}  # Terraform 저장소 처리 결과를 호출부에 반환한다

    def record(self, run: TerraformRunDetail):  # 실행을 받아 Terraform 저장소의 record 작업을 처리한다
        values = run.model_dump(exclude={"events"})  # model_dump 호출 결과를 값 목록 값으로 사용한다
        with self.connect() as connection:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 연결을 Terraform 저장소 본문에 포함한다
            # 본문 2행 · albatross_terraform_run 기록을 추가한다
            # 본문 3행 · 실행 ID, 스택 ID, 원본을 Terraform 저장소 본문에 포함한다
            # 본문 4행 · Terraform 저장소 쿼리에 열이나 매개변수를 연결한다
            # 본문 5행 · 실행 ID, 스택 ID, 원본을 Terraform 저장소 본문에 포함한다
            # 본문 6행 · 시작 시각, 수정 시각, 종료 시각을 Terraform 저장소 본문에 포함한다
            # 본문 7행 · 이미 존재하는 행의 처리 방식을 정한다
            connection.execute("""
                INSERT INTO albatross_terraform_run (
                    run_id, stack_id, source, external_run_id, revision, status, started_at, updated_at, finished_at
                ) VALUES (
                    %(run_id)s, %(stack_id)s, %(source)s, %(external_run_id)s, %(revision)s, %(status)s,
                    %(started_at)s, %(updated_at)s, %(finished_at)s
                ) ON CONFLICT (run_id) DO NOTHING
            """, values)  # Terraform 저장소에서 열 순서에 맞춰 저장할 값을 바인딩한다
            current = connection.execute("SELECT * FROM albatross_terraform_run WHERE run_id = %s FOR UPDATE",  # Terraform 저장소 조회 결과에 포함할 열을 선택한다
                                         (run.run_id,)).fetchone()  # 실행을 record 처리에 사용한다
            identity = ("stack_id", "source", "external_run_id", "revision")  # Terraform 저장소의 식별 정보를 정한다
            if any(current[key] != values[key] for key in identity):  # Terraform 저장소에서 항목 중 하나라도 조건을 만족하는지 확인한다
                raise ValueError("Run identity changed")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
            recorded = self.events(connection, run.run_id)  # events 호출 결과를 recorded 값으로 사용한다
            if any(event.seq in recorded and event != recorded[event.seq] for event in run.events):  # Terraform 저장소에서 항목 중 하나라도 조건을 만족하는지 확인한다
                raise ValueError("A recorded Terraform event cannot be replaced")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
            if run.updated_at >= current["updated_at"]:  # 수정 시각 조건에 따라 Terraform 저장소 처리를 나눈다
                if ((current["status"] not in ACTIVE and current["status"] != run.status)  # 상태 값이 비교 기준과 일치하는지 확인한다
                        or (current["status"] == "running" and run.status == "queued")):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    raise ValueError("A run cannot return to an earlier state")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
                if current["started_at"] and run.started_at and current["started_at"] != run.started_at:  # 시작 시각 값이 비교 기준과 일치하는지 확인한다
                    raise ValueError("Run start timestamp changed")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
                if current["finished_at"] and run.finished_at and current["finished_at"] != run.finished_at:  # 종료 시각 값이 비교 기준과 일치하는지 확인한다
                    raise ValueError("Run finish timestamp changed")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
                started_at = current["started_at"] or run.started_at  # 시작 시각 값을 결정할 조건을 비교한다
                finished_at = current["finished_at"] or run.finished_at  # 종료 시각 값을 결정할 조건을 비교한다
                if started_at and finished_at and finished_at < started_at:  # 시작 시각 조건에 따라 Terraform 저장소 처리를 나눈다
                    raise ValueError("Run timestamps are out of order")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
                # 본문 1행 · 연결을 Terraform 저장소 본문에 포함한다
                # 본문 2행 · albatross_terraform_run 갱신할 행을 지정한다
                # 본문 3행 · 시작 시각을 Terraform 저장소 본문에 포함한다
                # 본문 4행 · 종료 시각을 Terraform 저장소 본문에 포함한다
                # 본문 5행 · 실행 ID 조건에 맞는 행을 가려낸다
                connection.execute("""
                    UPDATE albatross_terraform_run SET status = %(status)s, updated_at = %(updated_at)s,
                        started_at = COALESCE(started_at, %(started_at)s),
                        finished_at = COALESCE(finished_at, %(finished_at)s)
                    WHERE run_id = %(run_id)s
                """, values)  # Terraform 저장소에서 열 순서에 맞춰 저장할 값을 바인딩한다
                if run.result_revision is not None:  # run.result_revision 값이 있는지 확인한다
                    stored = connection.execute(  # Terraform 저장소의 SQL과 인수를 DB에 전달한다
                        "SELECT revision FROM albatross_terraform_run_result WHERE run_id = %s", (run.run_id,),  # Terraform 저장소 조회 결과에 포함할 열을 선택한다
                    ).fetchone()  # fetchone를 record 처리에 사용한다
                    if stored is None:  # 저장된 값이 있는지 확인한다
                        connection.execute(  # Terraform 저장소의 SQL과 인수를 DB에 전달한다
                            "INSERT INTO albatross_terraform_run_result (run_id, revision) VALUES (%s, %s)",  # albatross_terraform_run_result 기록을 추가한다
                            (run.run_id, run.result_revision),  # 실행을 record 처리에 사용한다
                        )  # record의 인수 구성을 마친다
                    elif stored["revision"] != run.result_revision:  # 리비전 값이 비교 기준과 일치하는지 확인한다
                        raise ValueError("A recorded Terraform result revision cannot be replaced")  # Terraform 저장소에서 ValueError을 호출부에 전달한다
            with connection.cursor() as cursor:  # Terraform 저장소 처리 후 자원을 정리할 수 있게 범위를 정한다
                # 본문 1행 · Terraform 저장소 쿼리에 열이나 매개변수를 연결한다
                # 본문 2행 · albatross_terraform_run_event 기록을 추가한다
                # 본문 3행 · 실행 ID, 원본, 단계를 Terraform 저장소 본문에 포함한다
                # 본문 4행 · Terraform 저장소에서 열 순서에 맞춰 저장할 값을 바인딩한다
                # 본문 5행 · 리소스 주소, AWS ID, 판정 근거를 Terraform 저장소 본문에 포함한다
                cursor.executemany("""
                    INSERT INTO albatross_terraform_run_event
                        (run_id, seq, source, step, status, observed_at, resource_address, aws_id, evidence)
                    VALUES (%(run_id)s, %(seq)s, %(source)s, %(step)s, %(status)s, %(observed_at)s,
                            %(resource_address)s, %(aws_id)s, %(evidence)s)
                """, [{"run_id": run.run_id, **event.model_dump()} for event in run.events if event.seq not in recorded])  # 실행 ID, 실행, 이벤트를 Terraform 저장소 본문에 포함한다
