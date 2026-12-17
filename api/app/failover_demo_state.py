"""Persist demonstration runs and immutable observations in the management database."""  # 모의 장애 기록의 용도와 사용 조건을 설명한다

import os  # 모의 장애 기록에 필요한 os 모듈을 불러온다
from datetime import datetime  # datetime에서 datetime를 가져온다
from functools import lru_cache  # functools에서 lru_cache를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import psycopg  # 모의 장애 기록에 필요한 psycopg 모듈을 불러온다
from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다
from pydantic import BaseModel, Field, PrivateAttr  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다

CONFIG = Path("/etc/albatross/failover-demo.json")  # Path 호출 결과를 설정 값으로 사용한다
DemoKind = Literal["service", "ec2"]  # 지정한 위치에서 모의 장애 유형을 읽는다
DemoWorkload = Literal["web", "api", "db"]  # 지정한 위치에서 모의 장애 워크로드를 읽는다
WORKLOADS: tuple[DemoWorkload, ...] = ("web", "api", "db")  # 모의 장애 기록의 워크로드 목록을 정한다
DemoPhase = Literal["requested", "running", "restoring", "completed", "unverified", "failed"]  # 지정한 위치에서 모의 장애 단계를 읽는다
ACTIVE = frozenset(("requested", "running", "restoring"))  # frozenset 호출 결과를 활성 값으로 사용한다


class DemoNode(BaseModel):  # 모의 장애 기록 요청이나 응답에서 DemoNode를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    zone: str  # 영역 필드의 자료형을 지정한다


class DemoResponse(BaseModel):  # 모의 장애 기록 요청이나 응답에서 DemoResponse를 검증할 기준을 정한다
    node: DemoNode  # 노드 필드의 자료형을 지정한다
    http_status: int  # HTTP 상태 필드의 자료형을 지정한다
    requested_at: datetime  # 요청 시각 필드의 자료형을 지정한다


class DemoWrite(BaseModel):  # 모의 장애 기록 요청이나 응답에서 DemoWrite를 검증할 기준을 정한다
    node: DemoNode  # 노드 필드의 자료형을 지정한다
    via: DemoNode  # via 필드의 자료형을 지정한다
    observed_at: datetime  # 관측 시각 필드의 자료형을 지정한다


class DemoRun(BaseModel):  # 모의 장애 기록 요청이나 응답에서 DemoRun을 검증할 기준을 정한다
    run_id: UUID  # 실행 ID 필드의 자료형을 지정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    edge_arn: str  # 외부 진입점 ARN 필드의 자료형을 지정한다
    group_arn: str  # 그룹 ARN 필드의 자료형을 지정한다
    target: DemoNode  # 대상 필드의 자료형을 지정한다
    kind: DemoKind  # 유형 필드의 자료형을 지정한다
    manual_start: bool = False  # 수동 시작을 거짓으로 설정한다
    replica_target: bool = False  # 복제본 대상을 거짓으로 설정한다
    workload: DemoWorkload = "web"  # 모의 장애 기록의 워크로드를 정한다
    standby: DemoNode | None = None  # Standby 값이 아직 없음을 나타낸다
    fis_template_id: str | None = None  # FIS 템플릿 ID 값이 아직 없음을 나타낸다
    automatic: bool = False  # 자동을 거짓으로 설정한다
    autonomous: bool = False  # autonomous을 거짓으로 설정한다
    monitors: dict[str, str] = Field(default_factory=dict)  # monitors 필드의 허용값과 기본 동작을 지정한다
    monitor_start_at: datetime | None = None  # monitor_start_at 값이 아직 없음을 나타낸다
    monitor_zone: str | None = None  # monitor_zone 값이 아직 없음을 나타낸다
    systemd_restart_at: datetime | None = None  # systemd_restart_at 값이 아직 없음을 나타낸다
    db_primary_returned_at: datetime | None = None  # db_primary_returned_at 값이 아직 없음을 나타낸다
    phase: DemoPhase = "requested"  # 모의 장애 기록의 단계를 정한다
    started_at: datetime  # 시작 시각 필드의 자료형을 지정한다
    provider_id: str | None = None  # provider_id 값이 아직 없음을 나타낸다
    accepted_at: datetime | None = None  # 접수 시각 값이 아직 없음을 나타낸다
    outage_at: datetime | None = None  # outage_at 값이 아직 없음을 나타낸다
    ec2_running_at: datetime | None = None  # EC2 실행 중인 시각 값이 아직 없음을 나타낸다
    other_response: DemoResponse | None = None  # other_response 값이 아직 없음을 나타낸다
    recovered_response: DemoResponse | None = None  # recovered_response 값이 아직 없음을 나타낸다
    db_promoted_at: datetime | None = None  # db_promoted_at 값이 아직 없음을 나타낸다
    db_write: DemoWrite | None = None  # db_write 값이 아직 없음을 나타낸다
    db_replica_rejoined_at: datetime | None = None  # db_replica_rejoined_at 값이 아직 없음을 나타낸다
    restore_requested_at: datetime | None = None  # 복원 요청 시각 값이 아직 없음을 나타낸다
    finished_at: datetime | None = None  # 종료 시각 값이 아직 없음을 나타낸다
    message: str | None = None  # 메시지 값이 아직 없음을 나타낸다
    _stored_record: dict | None = PrivateAttr(default=None)  # PrivateAttr 호출 결과를 저장된 기록 값으로 사용한다

    @classmethod  # 모의 장애 기록에 classmethod 데코레이터를 적용한다
    def from_record(cls, record: dict) -> "DemoRun":  # 모의 장애 기록의 from_record 결과를 "DemoRun" 형식으로 반환한다
        run = cls.model_validate(record)  # model_validate 호출 결과를 실행 값으로 사용한다
        run._stored_record = record  # 모의 장애 기록의 run._stored_record를 정한다
        return run  # 실행을 호출부에 반환한다


DemoEventKind = Literal["monitor_start", "systemd_restart", "db_primary_returned",  # 모의 장애 기록의 모의 장애 이벤트 유형을 정한다
                        "requested", "accepted", "service_down", "ec2_down", "ec2_running", "other_response",  # 요청을 모의 장애 기록 처리에 사용한다
                        "restore_requested", "service_up", "web_rejoined", "api_rejoined", "db_promoted",  # 복원 요청을 모의 장애 기록 처리에 사용한다
                        "db_writer_verified", "db_replica_rejoined", "completed", "unverified", "failed"]  # db_writer_verified를 모의 장애 기록 처리에 사용한다


class DemoEvent(BaseModel):  # 모의 장애 기록 요청이나 응답에서 DemoEvent을 검증할 기준을 정한다
    run_id: UUID  # 실행 ID 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    kind: DemoEventKind  # 유형 필드의 자료형을 지정한다
    action: DemoKind  # 작업 필드의 자료형을 지정한다
    manual_start: bool = False  # 수동 시작을 거짓으로 설정한다
    replica_target: bool = False  # 복제본 대상을 거짓으로 설정한다
    workload: DemoWorkload = "web"  # 모의 장애 기록의 워크로드를 정한다
    observed_at: datetime  # 관측 시각 필드의 자료형을 지정한다
    monitor_zone: str | None = None  # monitor_zone 값이 아직 없음을 나타낸다
    target: DemoNode  # 대상 필드의 자료형을 지정한다
    response: DemoResponse | None = None  # 응답 값이 아직 없음을 나타낸다
    standby: DemoNode | None = None  # Standby 값이 아직 없음을 나타낸다
    db_write: DemoWrite | None = None  # db_write 값이 아직 없음을 나타낸다
    message: str | None = None  # 메시지 값이 아직 없음을 나타낸다


def observations(run: DemoRun):  # 실행을 받아 모의 장애 기록의 observations 작업을 처리한다
    candidates = [  # 모의 장애 기록의 candidates을 정한다
        ("requested", run.started_at, None), ("accepted", run.accepted_at, None),  # 요청을 observations 처리에 사용한다
        ("ec2_down" if run.kind == "ec2" else "service_down", run.outage_at, None),  # 모의 장애 기록 값과 기대값을 비교한다
        ("other_response", run.other_response.requested_at if run.other_response else None, run.other_response),  # other_response를 observations 처리에 사용한다
        ("monitor_start", run.monitor_start_at, None),  # monitor_start을 observations 처리에 사용한다
        ("systemd_restart", run.systemd_restart_at, None),  # systemd_restart을 observations 처리에 사용한다
        ("db_primary_returned", run.db_primary_returned_at, None),  # db_primary_returned를 observations 처리에 사용한다
        ("restore_requested", run.restore_requested_at, None), ("ec2_running", run.ec2_running_at, None),  # 복원 요청을 observations 처리에 사용한다
        (("api_rejoined" if run.workload == "api" else "web_rejoined") if run.kind == "ec2" else "service_up",  # 모의 장애 기록 값과 기대값을 비교한다
         run.recovered_response.requested_at if run.recovered_response else None, run.recovered_response),  # 실행을 observations 처리에 사용한다
        ("db_promoted", run.db_promoted_at, None),  # db_promoted를 observations 처리에 사용한다
        ("db_writer_verified", run.db_write.observed_at if run.db_write else None, None),  # db_writer_verified를 observations 처리에 사용한다
        ("db_replica_rejoined", run.db_replica_rejoined_at, None),  # db_replica_rejoined를 observations 처리에 사용한다
        (run.phase, run.finished_at, None),  # 실행을 observations 처리에 사용한다
    ]  # observations의 값 구성을 마친다
    for kind, observed_at, response in candidates:  # 모의 장애 기록에서 kind, observed_at, response를 하나씩 처리한다
        if observed_at is not None:  # 관측 시각 값이 있는지 확인한다
            yield DemoEvent(run_id=run.run_id, vpc_id=run.vpc_id, action=run.kind, workload=run.workload, kind=kind,  # 모의 장애 기록 결과를 하나씩 넘기고 다음 호출을 기다린다
                            manual_start=run.manual_start, replica_target=run.replica_target,  # 모의 장애 기록의 수동 시작을 정한다
                            observed_at=observed_at, target=run.target, response=response,  # 모의 장애 기록의 관측 시각을 정한다
                            monitor_zone=run.monitor_zone if kind == "monitor_start" else None,  # monitor_zone 값을 결정할 조건을 비교한다
                            standby=run.standby if kind == "db_promoted" else None,  # Standby 값을 결정할 조건을 비교한다
                            db_write=run.db_write if kind == "db_writer_verified" else None,  # db_write 값을 결정할 조건을 비교한다
                            message=run.message if kind in {"failed", "unverified"} else None)  # 메시지 값을 결정할 조건을 비교한다


def connect(dsn: str):  # 모의 장애 기록에서 저장소에 접속할 연결을 준비한다
    return psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000")  # connect 호출 결과를 반환한다


@lru_cache(maxsize=4)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def ensure_schema(dsn: str):  # dsn을 받아 모의 장애 기록의 ensure_schema 작업을 처리한다
    with connect(dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.execute("SELECT pg_advisory_xact_lock(42, 5)")  # 여러 프로세스의 모의 장애 기록 초기화가 겹치지 않도록 직렬화한다
        connection.execute(Path(__file__).with_name("failover_demo_schema.sql").read_text(encoding="utf-8"))  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다


def save_observations(connection, run: DemoRun):  # 모의 장애 기록에서 관측 목록을 저장한다
    with connection.cursor() as cursor:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
        cursor.executemany(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · public.albatross_failover_demo_event 기록을 추가한다
            """INSERT INTO public.albatross_failover_demo_event (run_id, kind, observed_at, evidence)
               VALUES (%s, %s, %s, %s) ON CONFLICT (run_id, kind) DO NOTHING""",  # 모의 장애 기록에서 열 순서에 맞춰 저장할 값을 바인딩한다
            [(run.run_id, event.kind, event.observed_at, Jsonb(event.model_dump(mode="json"))) for event in observations(run)],  # 모의 장애 기록의 각 항목을 조건에 맞춰 변환한다
        )  # save_observations의 인수 구성을 마친다


class DemoStore:  # 모의 장애 기록 관련 데이터와 동작을 DemoStore 클래스에 모은다
    def __init__(self):  # 모의 장애 기록 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = database_dsn()  # database_dsn 호출 결과를 dsn 값으로 사용한다
        ensure_schema(self.dsn)  # 모의 장애 기록에서 ensure_schema를 호출한다

    def read(self, stack_id: str, run_id: UUID | None = None) -> DemoRun | None:  # 모의 장애 기록의 read 결과를 DemoRun | None 형식으로 반환한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            row = (connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                "SELECT record FROM public.albatross_failover_demo_run WHERE stack_id = %s AND run_id = %s",  # 모의 장애 기록 조회 결과에 포함할 열을 선택한다
                (stack_id, run_id),  # 스택 ID를 read 처리에 사용한다
            ) if run_id else connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · 모의 장애 기록 조회 결과에 포함할 열을 선택한다
                """SELECT record FROM public.albatross_failover_demo_run
                   WHERE stack_id = %s ORDER BY started_at DESC, run_id DESC LIMIT 1""", (stack_id,),  # 스택 ID 조건에 맞는 행을 가려낸다
            )).fetchone()  # fetchone를 read 처리에 사용한다
        return DemoRun.from_record(row[0]) if row else None  # from_record 호출 결과를 반환한다

    def latest(self, stack_id: str, vpc_id: str, node_id: str | None = None) -> dict[DemoWorkload, DemoRun]:  # 모의 장애 기록의 latest 결과를 dict[DemoWorkload, DemoRun] 형식으로 반환한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            rows = connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · 모의 장애 기록 조회 결과에 포함할 열을 선택한다
                # 본문 2행 · public.albatross_failover_demo_run 테이블에서 조회한다
                # 본문 3행 · 문자열 조건에 맞는 행을 가려낸다
                """SELECT DISTINCT ON (COALESCE(record->>'workload', 'web')) record
                   FROM public.albatross_failover_demo_run WHERE stack_id = %s AND vpc_id = %s
                   AND (%s::text IS NULL OR record->'target'->>'id' = %s)
                   ORDER BY COALESCE(record->>'workload', 'web'), started_at DESC, run_id DESC""",  # 모의 장애 기록에서 조회 결과의 정렬 순서를 정한다
                (stack_id, vpc_id, node_id, node_id),  # 스택 ID를 latest 처리에 사용한다
            ).fetchall()  # fetchall을 latest 처리에 사용한다
        runs = [DemoRun.from_record(record) for (record,) in rows]  # 실행 목록 값을 결정할 조건을 비교한다
        return {run.workload: run for run in runs}  # 모의 장애 기록 처리 결과를 호출부에 반환한다

    def active_for(self, stack_id: str, vpc_id: str) -> DemoRun | None:  # 모의 장애 기록의 active_for 결과를 DemoRun | None 형식으로 반환한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            row = connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · 모의 장애 기록 조회 결과에 포함할 열을 선택한다
                """SELECT record FROM public.albatross_failover_demo_run
                   WHERE active AND (stack_id = %s OR vpc_id = %s) ORDER BY started_at DESC LIMIT 1""",  # 스택 ID, VPC ID 조건에 맞는 행을 가려낸다
                (stack_id, vpc_id),  # 스택 ID를 active_for 처리에 사용한다
            ).fetchone()  # fetchone를 active_for 처리에 사용한다
        return DemoRun.from_record(row[0]) if row else None  # from_record 호출 결과를 반환한다

    def active(self) -> list[DemoRun]:  # 모의 장애 기록에서 진행 중인 작업이 있는지 확인한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            return [DemoRun.from_record(record) for (record,) in connection.execute(  # 모의 장애 기록 처리 결과를 호출부에 반환한다
                "SELECT record FROM public.albatross_failover_demo_run WHERE active"  # 모의 장애 기록 조회 결과에 포함할 열을 선택한다
            )]  # active의 값 구성을 마친다

    def add(self, run: DemoRun):  # 실행을 받아 모의 장애 기록의 add 작업을 처리한다
        record = run.model_dump(mode="json")  # model_dump 호출 결과를 기록 값으로 사용한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · public.albatross_failover_demo_run 기록을 추가한다
                """INSERT INTO public.albatross_failover_demo_run (run_id, stack_id, vpc_id, started_at, active, record)
                   VALUES (%s, %s, %s, %s, %s, %s)""",  # 모의 장애 기록에서 열 순서에 맞춰 저장할 값을 바인딩한다
                (run.run_id, run.stack_id, run.vpc_id, run.started_at, run.phase in ACTIVE, Jsonb(record)),  # 실행을 add 처리에 사용한다
            )  # add의 인수 구성을 마친다
            save_observations(connection, run)  # 모의 장애 기록에서 save_observations을 호출한다
        run._stored_record = record  # 모의 장애 기록의 run._stored_record를 정한다

    def update(self, before: DemoRun, after: DemoRun) -> DemoRun:  # 모의 장애 기록의 update 결과를 DemoRun 형식으로 반환한다
        if after == before:  # 변경 후 값이 비교 기준과 일치하는지 확인한다
            return before  # 변경 전을 호출부에 반환한다
        record = after.model_dump(mode="json")  # model_dump 호출 결과를 기록 값으로 사용한다
        with connect(self.dsn) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            changed = connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · public.albatross_failover_demo_run 갱신할 행을 지정한다
                """UPDATE public.albatross_failover_demo_run SET record = %s, active = %s
                   WHERE run_id = %s AND record = %s""",  # 실행 ID, 기록 조건에 맞는 행을 가려낸다
                (Jsonb(record), after.phase in ACTIVE, before.run_id,  # Jsonb를 update 처리에 사용한다
                 Jsonb(before._stored_record if before._stored_record is not None else before.model_dump(mode="json"))),  # 모의 장애 기록에서 Jsonb를 호출한다
            ).rowcount  # rowcount을 update 처리에 사용한다
            if changed:  # 변경된 조건에 따라 모의 장애 기록 처리를 나눈다
                save_observations(connection, after)  # 모의 장애 기록에서 save_observations을 호출한다
        if not changed:  # 변경된 조건이 성립하지 않는 경우를 처리한다
            return self.read(before.stack_id, before.run_id) or before  # read 호출 결과를 반환한다
        after._stored_record = record  # 모의 장애 기록의 after._stored_record를 정한다
        return after  # 변경 후를 호출부에 반환한다


def demo_active(stack_id: str) -> bool:  # 모의 장애 기록에서 demo_active 조건을 판정한다
    # State-derived targets have no manual configuration. They share the same DB lock.
    if not (os.getenv("MGMT_DB_DSN") or os.getenv("MGMT_DB_HOST") or CONFIG.is_file()):  # os.getenv 조건이 성립하지 않는 경우를 처리한다
        return False  # 모의 장애 기록 조건의 판정 결과를 거짓으로 반환한다
    with connect(database_dsn()) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
        return bool(connection.execute("SELECT to_regclass('public.albatross_failover_demo_run')").fetchone()[0]  # bool 호출 결과를 반환한다
                    and connection.execute(  # connection.execute 조건도 함께 만족해야 한다
            "SELECT 1 FROM public.albatross_failover_demo_run WHERE stack_id = %s AND active LIMIT 1", (stack_id,)  # 모의 장애 기록 조회 결과에 포함할 열을 선택한다
        ).fetchone())  # fetchone를 demo_active 처리에 사용한다


def recent_events(stack_id: str, vpc_id: str | None) -> list[DemoEvent]:  # 모의 장애 기록의 recent_events 결과를 list[DemoEvent] 형식으로 반환한다
    with connect(database_dsn()) as connection:  # 모의 장애 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
        if not connection.execute("SELECT to_regclass('public.albatross_failover_demo_event')").fetchone()[0]:  # public.albatross_failover_demo_event 조건이 성립하지 않는 경우를 처리한다
            return []  # 모의 장애 기록 처리 결과를 호출부에 반환한다
        rows = connection.execute(  # 모의 장애 기록의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · 모의 장애 기록 조회 결과에 포함할 열을 선택한다
            # 본문 2행 · public.albatross_failover_demo_run 관계가 있는 행을 연결한다
            # 본문 3행 · 스택 ID, 문자열, VPC ID 조건에 맞는 행을 가려낸다
            """SELECT run.vpc_id, event.evidence FROM public.albatross_failover_demo_event AS event
               JOIN public.albatross_failover_demo_run AS run USING (run_id)
               WHERE run.stack_id = %s AND (%s::text IS NULL OR run.vpc_id = %s)
               ORDER BY event.observed_at DESC, event.run_id, event.kind LIMIT 50""",  # 모의 장애 기록에서 조회 결과의 정렬 순서를 정한다
            (stack_id, vpc_id, vpc_id),  # 스택 ID를 recent_events 처리에 사용한다
        ).fetchall()  # fetchall을 recent_events 처리에 사용한다
    return [DemoEvent.model_validate({**evidence, "vpc_id": run_vpc}) for run_vpc, evidence in rows]  # 모의 장애 기록 처리 결과를 호출부에 반환한다
