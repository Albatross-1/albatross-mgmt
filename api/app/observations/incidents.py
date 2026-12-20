"""스택과 VPC가 일치하는 사고를 조회하고 최근 CCE 판정을 덧붙인다."""  # 사고 기록 모듈의 책임을 문서화한다

import logging  # 사고 기록에 필요한 logging 모듈을 불러온다
import psycopg  # 사고 기록에 필요한 psycopg 모듈을 불러온다
from collections import Counter  # collections에서 Counter을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다
from fastapi import Response, APIRouter  # fastapi에서 Response, APIRouter을 가져온다
from ..audit_models import is_kisa_control
from ..audit_runner import AuditUnavailable, load_settings  # audit_runner에서 AuditUnavailable, load_settings을 가져온다
from ..audit_store import AuditStore  # audit_store에서 AuditStore를 가져온다
from ..core.http import error, mode  # core.http에서 error, mode를 가져온다
from ..database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from ..incidents import Incident, IncidentCce, IncidentDetail, IncidentStore, Scope  # incidents에서 Incident 등 5개 이름을 가져온다
from ..stacks import StackConfig, StackSelection  # stacks에서 StackConfig, StackSelection을 가져온다
from ..core.scope import aws_scope  # core.scope에서 aws_scope를 가져온다


logger = logging.getLogger(__name__)  # 모듈 이름으로 사고 기록 로그를 구분한다
router = APIRouter()  # 사고 기록 요청을 묶을 라우터를 만든다


def incident_scope(stack: StackConfig | None = None) -> Scope:  # 사고 기록의 incident_scope 결과를 Scope 형식으로 반환한다
    if mode() == "dev":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        return ("dev", stack.region, stack.project) if stack else ("dev", "", "")  # 사고 기록 처리 결과를 호출부에 반환한다
    return ("prod", *aws_scope(stack))  # 사고 기록 처리 결과를 호출부에 반환한다


def incident_store() -> IncidentStore:  # 사고 기록의 incident_store 결과를 IncidentStore 형식으로 반환한다
    try:  # 사고 기록 작업 중 발생할 예외를 이 범위에서 처리한다
        return IncidentStore(database_dsn())  # IncidentStore 호출 결과를 반환한다
    except ValueError as exc:  # 사고 기록에서 ValueError을 받아 처리한다
        raise error(503, "INCIDENT_DB_UNAVAILABLE", str(exc)) from None  # 사고 기록 처리를 중단하고 INCIDENT_DB_UNAVAILABLE 오류를 알린다


@router.get("/api/incidents", response_model=list[Incident])  # 사고 기록의 GET 요청을 아래 함수에 연결한다
def incidents(response: Response, stack: StackSelection, vpc_id: str | None = None) -> list[Incident]:  # 사고 기록에서 incidents 경로의 GET 요청을 처리한다
    scope = incident_scope(stack)  # incident_scope 호출 결과를 범위 값으로 사용한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    return incident_store().list_incidents(scope, vpc_id=vpc_id)  # incident_store 호출 결과를 반환한다


@router.get("/api/incidents/{incident_id}", response_model=IncidentDetail)  # 사고 기록의 GET 요청을 아래 함수에 연결한다
def incident_detail(incident_id: UUID, response: Response, stack: StackSelection, vpc_id: str | None = None) -> IncidentDetail:  # 사고 기록에서 incident_id 경로의 GET 요청을 처리한다
    scope = incident_scope(stack)  # incident_scope 호출 결과를 범위 값으로 사용한다
    store = incident_store()  # incident_store 호출 결과를 저장소 값으로 사용한다
    result = store.detail(scope, incident_id, vpc_id=vpc_id)  # detail 호출 결과를 결과 값으로 사용한다
    if result is None:  # 결과 값이 있는지 확인한다
        raise error(404, "INCIDENT_NOT_FOUND", "이 환경에서 사고 기록을 찾지 못했습니다.")  # 사고 기록 처리를 중단하고 INCIDENT_NOT_FOUND 오류를 알린다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
    node_id = result.incident.target_id  # 사고 기록의 노드 ID를 정한다
    if scope[0] == "dev":  # dev 값이 비교 기준과 일치하는지 확인한다
        result.cce = store.demo_cce(node_id)  # demo_cce 호출 결과를 result.cce 값으로 사용한다
        return result  # 결과를 호출부에 반환한다
    try:  # 사고 기록 작업 중 발생할 예외를 이 범위에서 처리한다
        node = (load_settings(stack) if stack else load_settings()).nodes.get(node_id)  # 조건에 맞춰 노드를 선택한다
        audit = AuditStore(store.dsn).current_detail(node_id, node) if node else None  # 조건에 맞춰 점검을 선택한다
    except (AuditUnavailable, psycopg.Error) as exc:  # 사고 기록에서 AuditUnavailable, Error을 받아 처리한다
        logger.warning("Incident CCE query failed with %s", type(exc).__name__)  # 사고 기록 처리 중 확인한 내용을 로그에 남긴다
        result.cce_unavailable = True  # result.cce_unavailable를 참으로 설정한다
        return result  # 결과를 호출부에 반환한다
    if audit and audit.report and audit.finished_at:  # 점검 조건에 따라 사고 기록 처리를 나눈다
        counts = Counter(
            finding.status for finding in audit.report.findings
            if is_kisa_control(finding.code) and finding.assessment != "not_applicable"
        )  # 집계 값을 결정할 조건을 비교한다
        if not counts:  # 집계할 KISA 항목이 없을 때 0건을 점검 완료로 표시하지 않는다.
            return result
        result.cce = IncidentCce(node_id=node_id, checked_at=audit.finished_at, passed=counts['pass'],  # IncidentCce 호출 결과를 result.cce 값으로 사용한다
                                 failed=counts['fail'], unknown=counts['unknown'])  # 사고 기록의 실패를 정한다
    return result  # 결과를 호출부에 반환한다
