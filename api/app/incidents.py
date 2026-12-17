import logging  # 사고 기록에 필요한 logging 모듈을 불러온다
import math  # 사고 기록에 필요한 math 모듈을 불러온다
import os  # 사고 기록에 필요한 os 모듈을 불러온다
from datetime import datetime  # datetime에서 datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID, uuid4  # uuid에서 UUID, uuid4를 가져온다

import psycopg  # 사고 기록에 필요한 psycopg 모듈을 불러온다
from psycopg.rows import dict_row  # psycopg.rows에서 dict_row를 가져온다
from pydantic import BaseModel, computed_field  # pydantic에서 BaseModel, computed_field를 가져온다

Phase = Literal['detected', 'restore_started', 'restore_verified', 'dns_started', 'dns_confirmed', 'app_verified', 'failed']  # 지정한 위치에서 단계를 읽는다
Scope = tuple[Literal['dev', 'prod'], str, str]  # 사고 기록의 범위를 정한다
logger = logging.getLogger(__name__)  # 모듈 이름으로 사고 기록 로그를 구분한다


def scoped_incidents(scope: Scope, vpc_id: str | None) -> tuple[str, tuple[str, ...]]:  # 사고 기록의 scoped_incidents 결과를 tuple[str, tuple[str, ...]] 형식으로 반환한다
    environment, region, project = scope  # 실행 환경, 리전, 프로젝트를 결과에서 나누어 받는다
    conditions, values = ["environment = %s"], [environment]  # conditions, 값 목록을 결과에서 나누어 받는다
    if environment == "prod" or project:  # 실행 환경 값이 비교 기준과 일치하는지 확인한다
        conditions.extend(("region = %s", "project = %s"))  # conditions에 항목을 추가한다
        values.extend((region, project))  # 값 목록에 항목을 추가한다
    if vpc_id is not None:  # VPC ID 값이 있는지 확인한다
        conditions.append("vpc_id = %s")  # conditions에 항목을 추가한다
        values.append(vpc_id)  # 값 목록에 항목을 추가한다
    return " AND ".join(conditions), tuple(values)  # 사고 기록 처리 결과를 호출부에 반환한다


def elapsed(start: datetime, end: datetime | None) -> int | None:  # 사고 기록에서 시작 이후 경과한 시간을 계산한다
    if end is None or end < start:  # 종료 값이 있는지 확인한다
        return None  # 사고 기록 결과가 없음을 반환한다
    return math.ceil((end - start).total_seconds())  # ceil 호출 결과를 반환한다


def recovery_objective(name: str) -> int | None:  # 사고 기록의 recovery_objective 결과를 int | None 형식으로 반환한다
    value = os.getenv(name, '').strip()  # 값을 실행 환경에서 읽는다
    if not value:  # 값 조건이 성립하지 않는 경우를 처리한다
        return None  # 사고 기록 결과가 없음을 반환한다
    try:  # 사고 기록 작업 중 발생할 예외를 이 범위에서 처리한다
        seconds = int(value)  # 사고 기록의 초를 정한다
        if 0 <= seconds <= 2_147_483_647:  # 0 조건에 따라 사고 기록 처리를 나눈다
            return seconds  # 초를 호출부에 반환한다
    except ValueError:  # 사고 기록에서 ValueError을 받아 처리한다
        pass  # 이 분기에서는 추가 처리 없이 진행한다
    logger.warning('%s must be a non-negative number of seconds', name)  # 사고 기록 처리 중 확인한 내용을 로그에 남긴다
    return None  # 사고 기록 결과가 없음을 반환한다


class Incident(BaseModel):  # 사고 기록 요청이나 응답에서 Incident을 검증할 기준을 정한다
    id: UUID  # ID 필드의 자료형을 지정한다
    environment: Literal['dev', 'prod']  # 실행 환경 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    primary_id: str  # Primary ID 필드의 자료형을 지정한다
    target_id: str  # 대상 ID 필드의 자료형을 지정한다
    outage_at: datetime | None  # outage_at 필드의 자료형을 지정한다
    detected_at: datetime  # 감지 시각 필드의 자료형을 지정한다
    target_rto_seconds: int | None  # target_rto_seconds 필드의 자료형을 지정한다
    target_rpo_seconds: int | None  # target_rpo_seconds 필드의 자료형을 지정한다
    backup_id: str | None  # 백업 ID 필드의 자료형을 지정한다
    backup_created_at: datetime | None  # 백업 생성 시각 필드의 자료형을 지정한다
    phase: Phase  # 단계 필드의 자료형을 지정한다
    dns_ready_at: datetime | None  # DNS 준비 여부 시각 필드의 자료형을 지정한다
    recovered_at: datetime | None  # recovered_at 필드의 자료형을 지정한다

    @computed_field  # 사고 기록에 computed_field 데코레이터를 적용한다
    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def recovery_seconds(self) -> int | None:  # 복구 초를 호출 시점의 속성값으로 계산한다
        return elapsed(self.outage_at or self.detected_at, self.recovered_at)  # elapsed 호출 결과를 반환한다

    @computed_field  # 사고 기록에 computed_field 데코레이터를 적용한다
    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def estimated_loss_seconds(self) -> int | None:  # estimated_loss_seconds을 호출 시점의 속성값으로 계산한다
        if self.backup_created_at is None:  # self.backup_created_at 값이 있는지 확인한다
            return None  # 사고 기록 결과가 없음을 반환한다
        return elapsed(self.backup_created_at, self.outage_at or self.detected_at)  # elapsed 호출 결과를 반환한다


class IncidentEvent(BaseModel):  # 사고 기록 요청이나 응답에서 IncidentEvent을 검증할 기준을 정한다
    id: int  # ID 필드의 자료형을 지정한다
    kind: Phase | Literal['outage']  # 유형 필드의 자료형을 지정한다
    occurred_at: datetime  # occurred_at 필드의 자료형을 지정한다
    source: str  # 원본 필드의 자료형을 지정한다
    subject: str  # subject 필드의 자료형을 지정한다
    evidence: str | None  # 판정 근거 필드의 자료형을 지정한다


class IncidentCce(BaseModel):  # 사고 기록 요청이나 응답에서 IncidentCce를 검증할 기준을 정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    checked_at: datetime  # 확인 시각 필드의 자료형을 지정한다
    passed: int  # passed 필드의 자료형을 지정한다
    failed: int  # 실패 필드의 자료형을 지정한다
    unknown: int  # 미확인 필드의 자료형을 지정한다


class IncidentDetail(BaseModel):  # 사고 기록 요청이나 응답에서 IncidentDetail을 검증할 기준을 정한다
    incident: Incident  # 사고 필드의 자료형을 지정한다
    events: list[IncidentEvent]  # 이벤트 목록 필드의 자료형을 지정한다
    cce: IncidentCce | None = None  # CCE 값이 아직 없음을 나타낸다
    cce_unavailable: bool = False  # cce_unavailable를 거짓으로 설정한다


class IncidentStore:  # 사고 기록 관련 데이터와 동작을 IncidentStore 클래스에 모은다
    def __init__(self, dsn: str):  # 사고 기록 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = dsn  # 사고 기록의 dsn을 정한다

    def connect(self):  # 사고 기록에서 저장소에 접속할 연결을 준비한다
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)  # connect 호출 결과를 반환한다

    def initialize(self, sql_directory: Path):  # sql_directory를 받아 사고 기록의 initialize 작업을 처리한다
        script = (sql_directory / '01_incident_schema.sql').read_text(encoding='utf-8')  # 사고 기록의 스크립트를 정한다
        with psycopg.connect(self.dsn, connect_timeout=4, autocommit=True) as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute(script)  # 사고 기록의 SQL과 인수를 DB에 전달한다

    def list_incidents(self, scope: Scope, *, vpc_id: str | None = None) -> list[Incident]:  # 사고 기록에서 사고 목록을 나열한다
        where, values = scoped_incidents(scope, vpc_id)  # where, 값 목록을 결과에서 나누어 받는다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            rows = connection.execute(  # 사고 기록의 SQL과 인수를 DB에 전달한다
                f'SELECT * FROM albatross_incident WHERE {where} ORDER BY detected_at DESC, id DESC', values,  # SELECT을 list_incidents 처리에 사용한다
            )  # list_incidents의 인수 구성을 마친다
            return [Incident.model_validate(row) for row in rows]  # 사고 기록 처리 결과를 호출부에 반환한다

    def detail(self, scope: Scope, incident_id: UUID, *, vpc_id: str | None = None) -> IncidentDetail | None:  # 사고 기록에서 지정한 항목의 상세 정보를 불러온다
        where, values = scoped_incidents(scope, vpc_id)  # where, 값 목록을 결과에서 나누어 받는다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')  # 사고 기록에서 변경할 열과 값을 지정한다
            row = connection.execute(  # 사고 기록의 SQL과 인수를 DB에 전달한다
                f'SELECT * FROM albatross_incident WHERE {where} AND id = %s', (*values, incident_id),  # SELECT을 detail 처리에 사용한다
            ).fetchone()  # fetchone를 detail 처리에 사용한다
            if row is None:  # 행 값이 있는지 확인한다
                return None  # 사고 기록 결과가 없음을 반환한다
            # 본문 1행 · 이벤트 목록, 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · 사고 기록에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · 사고 ID 조건에 맞는 행을 가려낸다
            events = connection.execute('''
                SELECT id, kind, occurred_at, source, subject, evidence FROM albatross_incident_event
                WHERE incident_id = %s ORDER BY occurred_at, id
            ''', (incident_id,))  # 사고 ID를 사고 기록 본문에 포함한다
            return IncidentDetail(  # IncidentDetail 호출 결과를 반환한다
                incident=Incident.model_validate(row), events=[IncidentEvent.model_validate(event) for event in events],  # 사고 값을 결정할 조건을 비교한다
            )  # detail의 인수 구성을 마친다

    def demo_cce(self, target_id: str) -> IncidentCce | None:  # 사고 기록의 demo_cce 결과를 IncidentCce | None 형식으로 반환한다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            row = connection.execute('SELECT * FROM albatross_demo.incident_cce WHERE node_id = %s', (target_id,)).fetchone()  # 사고 기록 조회 결과에 포함할 열을 선택한다
            return IncidentCce.model_validate(row) if row else None  # model_validate 호출 결과를 반환한다

    def awaiting_verification(self, region: str, project: str) -> list[Incident]:  # 사고 기록의 awaiting_verification 결과를 list[Incident] 형식으로 반환한다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 조회한 행, 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · 사고 기록에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · 실행 환경, 리전, 프로젝트 조건에 맞는 행을 가려낸다
            rows = connection.execute('''
                SELECT * FROM albatross_incident
                WHERE environment = 'prod' AND region = %s AND project = %s AND phase = 'dns_confirmed'
            ''', (region, project))  # 리전, 프로젝트를 사고 기록 본문에 포함한다
            return [Incident.model_validate(row) for row in rows]  # 사고 기록 처리 결과를 호출부에 반환한다

    def begin(  # 사고 기록에서 begin 작업을 처리한다
        self, region: str, project: str, vpc_id: str, primary_id: str, target_id: str, detected_at: datetime,  # self을 관련 항목에 포함한다
        *, new_incident: bool,  # 신규 사고를 begin 처리에 사용한다
    ) -> UUID | None:  # begin 호출부에서 받을 반환 형식을 지정한다
        identity = (region, project, vpc_id, primary_id, target_id)  # 사고 기록의 식별 정보를 정한다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · 사고 기록에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · 실행 환경, recovered_at 조건에 맞는 행을 가려낸다
            # 본문 4행 · 사고 기록 조건에 맞는 행을 가려낸다
            existing = connection.execute('''
                SELECT id FROM albatross_incident
                WHERE environment = 'prod' AND recovered_at IS NULL
                    AND (region, project, vpc_id, primary_id, target_id) = (%s, %s, %s, %s, %s)
            ''', identity).fetchone()  # 식별 정보를 사고 기록 본문에 포함한다
            if existing or not new_incident:  # existing 조건이 성립하지 않는 경우를 처리한다
                return existing['id'] if existing else None  # 사고 기록 처리 결과를 호출부에 반환한다
            incident_id = uuid4()  # uuid4 호출 결과를 사고 ID 값으로 사용한다
            # 본문 1행 · 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · albatross_incident 기록을 추가한다
            # 본문 3행 · ID, 실행 환경, 리전을 사고 기록 본문에 포함한다
            # 본문 4행 · target_rto_seconds, target_rpo_seconds, 단계를 사고 기록 본문에 포함한다
            # 본문 5행 · 감지를 사고 기록 본문에 포함한다
            # 본문 6행 · 사고 기록에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            # 본문 7행 · 실행 환경, recovered_at 조건에 맞는 행을 가려낸다
            # 본문 8행 · 사고 기록에서 변경한 행의 값을 호출부로 돌려준다
            inserted = connection.execute('''
                INSERT INTO albatross_incident (
                    id, environment, region, project, vpc_id, primary_id, target_id, detected_at,
                    target_rto_seconds, target_rpo_seconds, phase
                ) VALUES (%s, 'prod', %s, %s, %s, %s, %s, %s, %s, %s, 'detected')
                ON CONFLICT (region, project, vpc_id, primary_id, target_id)
                    WHERE environment = 'prod' AND recovered_at IS NULL DO NOTHING
                RETURNING id
            ''', (incident_id, *identity, detected_at, recovery_objective('MGMT_DR_RTO_SECONDS'),  # 사고 ID, 식별 정보, 감지 시각을 사고 기록 본문에 포함한다
                  recovery_objective('MGMT_DR_RPO_SECONDS'))).fetchone()  # 사고 기록에서 recovery_objective를 호출한다
            if inserted:  # inserted 조건에 따라 사고 기록 처리를 나눈다
                # 본문 1행 · 연결을 사고 기록 본문에 포함한다
                # 본문 2행 · albatross_incident_event 기록을 추가한다
                # 본문 3행 · 사고 기록에서 열 순서에 맞춰 저장할 값을 바인딩한다
                connection.execute('''
                    INSERT INTO albatross_incident_event (incident_id, kind, occurred_at, source, subject, evidence)
                    VALUES (%s, 'detected', %s, 'EC2', %s, '운영 DB 중지·종료 관측')
                ''', (incident_id, detected_at, primary_id))  # 사고 ID, 감지 시각, Primary ID를 사고 기록 본문에 포함한다
                return incident_id  # 사고 ID를 호출부에 반환한다
            # A concurrent recorder won the unique index. Read its committed incident in a new statement.
            # 본문 1행 · 행, 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · 사고 기록에 필요한 열과 조회 대상을 정한다
            # 본문 3행 · 실행 환경, recovered_at 조건에 맞는 행을 가려낸다
            # 본문 4행 · 사고 기록 조건에 맞는 행을 가려낸다
            row = connection.execute('''
                SELECT id FROM albatross_incident
                WHERE environment = 'prod' AND recovered_at IS NULL
                    AND (region, project, vpc_id, primary_id, target_id) = (%s, %s, %s, %s, %s)
            ''', identity).fetchone()  # 식별 정보를 사고 기록 본문에 포함한다
            return row['id'] if row else None  # 사고 기록 처리 결과를 호출부에 반환한다

    def record(  # 사고 기록에서 record 작업을 처리한다
        self, incident_id: UUID, kind: Phase, at: datetime, source: str, subject: str, evidence: str | None = None,  # self을 관련 항목에 포함한다
        *, backup: tuple[str, datetime | None] | None = None, probe_started_at: datetime | None = None,  # 백업을 record 처리에 사용한다
    ) -> None:  # record 호출부에서 받을 반환 형식을 지정한다
        with self.connect() as connection:  # 사고 기록 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 행, 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · 사고 기록 조회 결과에 포함할 열을 선택한다
            # 본문 3행 · albatross_incident 테이블에서 조회한다
            row = connection.execute('''
                SELECT phase, detected_at, dns_ready_at, backup_id, backup_created_at
                FROM albatross_incident WHERE id = %s AND environment = 'prod' FOR UPDATE
            ''', (incident_id,)).fetchone()  # 사고 ID를 사고 기록 본문에 포함한다
            if row is None or row['phase'] in (kind, 'app_verified') or at < row['detected_at']:  # 단계 값이 있는지 확인한다
                return  # 사고 기록 처리를 여기서 끝낸다
            dns_ready_at = None  # DNS 준비 여부 시각 값이 아직 없음을 나타낸다
            recovered_at = None  # recovered_at 값이 아직 없음을 나타낸다
            if kind == 'dns_confirmed':  # 유형 값이 비교 기준과 일치하는지 확인한다
                dns_ready_at = at  # 사고 기록의 DNS 준비 여부 시각을 정한다
            if kind == 'app_verified':  # 유형 값이 비교 기준과 일치하는지 확인한다
                dns_ready_at = row['dns_ready_at']  # 지정한 위치에서 DNS 준비 여부 시각을 읽는다
                if row['phase'] != 'dns_confirmed' or not dns_ready_at or not probe_started_at or not dns_ready_at <= probe_started_at <= at:  # 단계 값이 비교 기준과 일치하는지 확인한다
                    return  # 사고 기록 처리를 여기서 끝낸다
                recovered_at = at  # 사고 기록의 recovered_at을 정한다
            backup_id, backup_at = backup or (row['backup_id'], row['backup_created_at'])  # 백업 ID, 백업 시각을 결과에서 나누어 받는다
            # 본문 1행 · 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · albatross_incident_event 기록을 추가한다
            # 본문 3행 · 사고 기록에서 열 순서에 맞춰 저장할 값을 바인딩한다
            connection.execute('''
                INSERT INTO albatross_incident_event (incident_id, kind, occurred_at, source, subject, evidence)
                VALUES (%s, %s, %s, %s, %s, %s)
            ''', (incident_id, kind, at, source, subject, evidence))  # 사고 ID, 유형, 시각을 사고 기록 본문에 포함한다
            # 본문 1행 · 연결을 사고 기록 본문에 포함한다
            # 본문 2행 · albatross_incident 갱신할 행을 지정한다
            # 본문 3행 · DNS 준비 여부 시각, recovered_at, ID를 사고 기록 본문에 포함한다
            connection.execute('''
                UPDATE albatross_incident SET phase = %s, backup_id = %s, backup_created_at = %s,
                    dns_ready_at = %s, recovered_at = %s WHERE id = %s
            ''', (kind, backup_id, backup_at, dns_ready_at, recovered_at, incident_id))  # 유형, 백업 ID, 백업 시각을 사고 기록 본문에 포함한다
