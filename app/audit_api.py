from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from .audit_models import AuditDetail, AuditRun, AuditTarget, ScopeOption, StartScans
from .audit_runner import AuditSettings, AuditUnavailable, load_settings
from .audit_store import AuditStore, PendingRun, StaleRecheck, StaleRepair
from .database_settings import database_dsn


def uncached(response: Response):
    response.headers["Cache-Control"] = "no-store"


def json_request(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="JSON 요청이 필요합니다.")


router = APIRouter(prefix="/api/audit", dependencies=[Depends(uncached)])

SCOPES = [
    ScopeOption(id="auto", label="운영체제와 발견한 서비스"),
    ScopeOption(id="linux", label="Linux 운영체제"),
    ScopeOption(id="nginx", label="Nginx", service="Nginx"),
    ScopeOption(id="fastapi", label="FastAPI", service="FastAPI"),
    ScopeOption(id="postgresql", label="PostgreSQL", service="PostgreSQL"),
]


class Catalog(BaseModel):
    revision: str
    ready: bool
    targets: list[AuditTarget]
    scopes: list[ScopeOption]


def store() -> AuditStore:
    try:
        return AuditStore(database_dsn())
    except ValueError as exc:
        raise AuditUnavailable(str(exc)) from None


def describe_catalog(settings: AuditSettings) -> Catalog:
    return Catalog(
        revision=settings.revision, ready=settings.catalog_ready(),
        scopes=SCOPES,
        targets=[
            AuditTarget(id=node_id, name=node.name, allow_auditd_repair=node.allow_auditd_repair)
            for node_id, node in sorted(settings.nodes.items(), key=lambda pair: (pair[1].name, pair[0]))
        ],
    )


@router.get("/catalog")
def catalog() -> Catalog:
    return describe_catalog(load_settings())


@router.post("/catalog/sync", dependencies=[Depends(json_request)])
def sync_catalog() -> Catalog:
    settings = load_settings()
    settings.sync()
    return describe_catalog(settings)


@router.get("/runs")
def audit_runs() -> list[AuditRun]:
    return store().current_runs(load_settings().nodes)


@router.get("/runs/{run_id}")
def audit_detail(run_id: UUID) -> AuditDetail:
    record = store().detail(run_id, load_settings().nodes)
    if record is None:
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")
    return record


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def start_scans(body: StartScans) -> list[AuditRun]:
    settings = load_settings()
    if not settings.catalog_ready():
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")
    node_ids = set(body.node_ids)
    if node_ids - settings.nodes.keys():
        raise HTTPException(status_code=422, detail="점검 대상으로 등록된 노드만 선택할 수 있습니다.")
    try:
        return store().enqueue({node_id: settings.nodes[node_id] for node_id in node_ids}, settings.revision, audit_scope=body.audit_scope)
    except PendingRun:
        raise HTTPException(status_code=409, detail="선택한 노드에 대기 중이거나 실행 중인 점검이 있습니다.") from None


@router.post("/runs/{run_id}/repair", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def repair_and_recheck(run_id: UUID) -> AuditRun:
    audit_store = store()
    settings = load_settings()
    current = audit_store.detail(run_id, settings.nodes)
    if current is None:
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")

    node = settings.nodes[current.node_id]
    if not node.allow_auditd_repair:
        raise HTTPException(status_code=403, detail="이 노드는 감사 서비스 자동 조치 대상으로 등록되지 않았습니다.")
    if not settings.catalog_ready():
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")
    try:
        return audit_store.enqueue({current.node_id: node}, settings.revision, repair_of=run_id)[0]
    except PendingRun:
        raise HTTPException(status_code=409, detail="대상 노드에 실행 중인 작업이 있습니다.") from None
    except StaleRepair:
        raise HTTPException(status_code=409, detail="최신 점검의 감사 서비스 미충족 항목을 확인하세요.") from None


@router.post("/runs/{run_id}/recheck", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def recheck_report(run_id: UUID) -> AuditRun:
    audit_store = store()
    settings = load_settings()
    current = audit_store.detail(run_id, settings.nodes)
    if current is None:
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")
    if current.state != "succeeded":
        raise HTTPException(status_code=409, detail="결과가 저장된 보고서를 선택하세요.")

    node = settings.nodes[current.node_id]
    if not settings.catalog_ready():
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")
    try:
        return audit_store.enqueue(
            {current.node_id: node}, settings.revision, audit_scope=current.audit_scope, recheck_of=run_id,
        )[0]
    except PendingRun:
        raise HTTPException(status_code=409, detail="대상 노드에 실행 중인 작업이 있습니다.") from None
    except StaleRecheck:
        raise HTTPException(status_code=409, detail="노드 등록 또는 점검 커밋이 변경되었습니다. 새 점검을 실행하세요.") from None
