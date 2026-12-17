"""스택과 VPC가 일치하는 사고를 조회하고 최근 CCE 판정을 덧붙인다."""

import logging
import psycopg
from collections import Counter
from uuid import UUID
from fastapi import Response, APIRouter
from ..audit_runner import AuditUnavailable, load_settings
from ..audit_store import AuditStore
from ..core.http import error, mode
from ..database_settings import database_dsn
from ..incidents import Incident, IncidentCce, IncidentDetail, IncidentStore, Scope
from ..stacks import StackConfig, StackSelection
from ..core.scope import aws_scope


logger = logging.getLogger(__name__)
router = APIRouter()


def incident_scope(stack: StackConfig | None = None) -> Scope:
    if mode() == "dev":
        return ("dev", stack.region, stack.project) if stack else ("dev", "", "")
    return ("prod", *aws_scope(stack))


def incident_store() -> IncidentStore:
    try:
        return IncidentStore(database_dsn())
    except ValueError as exc:
        raise error(503, "INCIDENT_DB_UNAVAILABLE", str(exc)) from None


@router.get("/api/incidents", response_model=list[Incident])
def incidents(response: Response, stack: StackSelection, vpc_id: str | None = None) -> list[Incident]:
    scope = incident_scope(stack)
    response.headers["Cache-Control"] = "no-store"
    return incident_store().list_incidents(scope, vpc_id=vpc_id)


@router.get("/api/incidents/{incident_id}", response_model=IncidentDetail)
def incident_detail(incident_id: UUID, response: Response, stack: StackSelection, vpc_id: str | None = None) -> IncidentDetail:
    scope = incident_scope(stack)
    store = incident_store()
    result = store.detail(scope, incident_id, vpc_id=vpc_id)
    if result is None:
        raise error(404, "INCIDENT_NOT_FOUND", "이 환경에서 사고 기록을 찾지 못했습니다.")
    response.headers["Cache-Control"] = "no-store"
    node_id = result.incident.target_id
    if scope[0] == "dev":
        result.cce = store.demo_cce(node_id)
        return result
    try:
        node = (load_settings(stack) if stack else load_settings()).nodes.get(node_id)
        audit = AuditStore(store.dsn).current_detail(node_id, node) if node else None
    except (AuditUnavailable, psycopg.Error) as exc:
        logger.warning("Incident CCE query failed with %s", type(exc).__name__)
        result.cce_unavailable = True
        return result
    if audit and audit.report and audit.finished_at:
        counts = Counter(finding.status for finding in audit.report.findings if finding.assessment != 'not_applicable')
        result.cce = IncidentCce(node_id=node_id, checked_at=audit.finished_at, passed=counts['pass'],
                                 failed=counts['fail'], unknown=counts['unknown'])
    return result
