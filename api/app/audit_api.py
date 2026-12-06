from dataclasses import replace
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from .audit_models import AuditDetail, AuditRun, AuditTarget, CceCheck, ScopeOption, StartScans, Web16Plan
from .audit_runner import AuditSettings, AuditUnavailable, load_settings
from .audit_source import (
    BRANCH_PREFIX, AuditSourceBusy, BranchIndex, BranchSource, active_source, configured_remote, discover_branches,
    publish_source, source_lock,
)
from .audit_store import AuditStore, PendingRun, StaleRecheck, StaleRepair, StaleWeb16Plan
from .database_settings import database_dsn
from .stacks import StackSelection


def uncached(response: Response):
    response.headers["Cache-Control"] = "no-store"


def json_request(request: Request):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="JSON 요청이 필요합니다.")


router = APIRouter(prefix="/api/audit", dependencies=[Depends(uncached)])

SCOPES = [
    ScopeOption(id="auto", label="서버별 자동 선택"),
    ScopeOption(id="linux", label="Unix", service=None),
    ScopeOption(id="nginx", label="Web · Nginx", service="Nginx"),
    ScopeOption(id="postgresql", label="DB · PostgreSQL", service="PostgreSQL"),
]


class Catalog(BaseModel):
    revision: str
    branch: str | None
    branches: list[str]
    branch_status: Literal["disabled", "ready", "unavailable"]
    ready: bool
    web16_ready: bool
    targets: list[AuditTarget]
    scopes: list[ScopeOption]
    checks: list[CceCheck]


class SyncCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str | None = Field(default=None, min_length=1, max_length=1024)


def store() -> AuditStore:
    try:
        return AuditStore(database_dsn())
    except ValueError as exc:
        raise AuditUnavailable(str(exc)) from None


def describe_catalog(settings: AuditSettings, branch_index: BranchIndex) -> Catalog:
    try:
        checks = settings.scan_checks() or []
    except AuditUnavailable:
        checks = []
    return Catalog(
        revision=settings.revision, branch=settings.source.branch if settings.source else None,
        branches=list(branch_index.branches), branch_status=branch_index.status,
        ready=bool(checks), web16_ready=bool(checks) and settings.web16_ready(),
        scopes=SCOPES, checks=checks,
        targets=[
            AuditTarget(id=node_id, name=node.name, allow_auditd_repair=node.allow_auditd_repair)
            for node_id, node in sorted(settings.nodes.items(), key=lambda pair: (pair[1].name, pair[0]))
        ],
    )


def scoped_settings(stack: StackSelection) -> AuditSettings:
    return load_settings(stack) if stack else load_settings()


Settings = Annotated[AuditSettings, Depends(scoped_settings)]


def queue_settings(settings: Settings):
    if configured_remote() is None:
        yield settings
        return
    try:
        with source_lock(settings.repo, exclusive=False):
            selected = active_source(settings.repo, settings.base_revision)
            if (selected.revision if selected else settings.base_revision) != settings.revision:
                raise HTTPException(status_code=409, detail="CCE 점검 버전이 바뀌었습니다. 다시 확인하세요.")
            yield settings
    except AuditSourceBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


QueueSettings = Annotated[AuditSettings, Depends(queue_settings)]


@router.get("/catalog")
def catalog(request: Request, settings: Settings) -> Catalog:
    return describe_catalog(settings, getattr(request.app.state, "audit_branch_index", BranchIndex()))


@router.post("/catalog/sync", dependencies=[Depends(json_request)])
def sync_catalog(request: Request, settings: Settings, body: SyncCatalog | None = None) -> Catalog:
    branch_index = discover_branches()
    if branch_index.status == "unavailable":
        previous = getattr(request.app.state, "audit_branch_index", BranchIndex())
        branch_index = BranchIndex("unavailable", previous.branches)
    request.app.state.audit_branch_index = branch_index
    branch = body.branch if body else None
    if branch is None:
        settings.sync()
        return describe_catalog(settings, branch_index)
    if branch_index.status == "unavailable":
        raise HTTPException(status_code=503, detail="Git 저장소의 브랜치를 불러오지 못했습니다.")
    if branch not in branch_index.branches:
        raise HTTPException(status_code=422, detail="Git 저장소에서 조회한 브랜치를 선택하세요.")
    remote = configured_remote()
    if remote is None:
        raise HTTPException(status_code=503, detail="CCE Git 저장소 설정을 확인하세요.")
    try:
        with source_lock(settings.repo, exclusive=True):
            ref = f"{BRANCH_PREFIX}{branch}"
            incoming = "refs/albatross/audit-incoming"
            settings.git("check-ref-format", ref)
            settings.git(
                "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
                "--", remote, f"+{ref}:{incoming}", timeout=45,
            )
            revision = settings.git("rev-parse", "--verify", f"{incoming}^{{commit}}").decode("ascii").strip()
            source = BranchSource(remote=remote, branch=branch, revision=revision, base_revision=settings.base_revision)
            candidate = replace(settings, revision=revision, source=source)
            result = describe_catalog(candidate, branch_index)
            if not result.ready:
                raise HTTPException(status_code=422, detail="선택한 브랜치에 CCE 점검 파일과 목록이 갖춰져 있지 않습니다.")
            current = active_source(settings.repo, settings.base_revision)
            current_revision = current.revision if current else settings.base_revision
            if current_revision != revision and store().has_pending_jobs():
                raise HTTPException(status_code=409, detail="대기 중이거나 실행 중인 CCE 작업이 끝난 뒤 동기화하세요.")
            settings.git("update-ref", f"refs/albatross/audit-revisions/{revision}", revision)
            publish_source(settings.repo, source)
            return result
    except AuditSourceBusy as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/runs")
def audit_runs(settings: Settings) -> list[AuditRun]:
    return store().current_runs(settings.nodes)


@router.get("/runs/{run_id}")
def audit_detail(run_id: UUID, settings: Settings) -> AuditDetail:
    record = store().detail(run_id, settings.nodes)
    if record is None:
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")
    return record


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def start_scans(body: StartScans, settings: QueueSettings) -> list[AuditRun]:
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
def repair_and_recheck(run_id: UUID, settings: QueueSettings) -> AuditRun:
    audit_store = store()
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
def recheck_report(run_id: UUID, settings: QueueSettings) -> AuditRun:
    audit_store = store()
    current = audit_store.detail(run_id, settings.nodes)
    if current is None:
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")
    if current.state != "succeeded":
        raise HTTPException(status_code=409, detail="결과가 저장된 보고서를 선택하세요.")
    if current.audit_scope == "fastapi":
        raise HTTPException(status_code=409, detail="Unix·Web·DB 범위로 새 점검을 실행하세요.")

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


def web16_source(run_id: UUID, settings: AuditSettings) -> tuple[AuditStore, AuditDetail]:
    audit_store = store()
    source = audit_store.detail(run_id, settings.nodes)
    if source is None or source.state != "succeeded":
        raise HTTPException(status_code=404, detail="등록된 서버의 최신 점검 결과를 찾지 못했습니다.")
    return audit_store, source


@router.get("/runs/{run_id}/web16-plan")
def read_web16_plan(run_id: UUID, settings: Settings) -> Web16Plan | None:
    audit_store, source = web16_source(run_id, settings)
    return audit_store.web16_plan(run_id) if source.revision == settings.revision else None


@router.post("/runs/{run_id}/web16-plan", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def start_web16_plan(run_id: UUID, settings: QueueSettings) -> Web16Plan:
    audit_store, source = web16_source(run_id, settings)
    if not settings.catalog_ready() or not settings.web16_ready():
        raise HTTPException(status_code=409, detail="WEB-16 계획과 조치 스크립트가 포함된 커밋을 동기화하세요.")
    try:
        return audit_store.queue_web16_plan(source, settings.nodes[source.node_id], settings.revision)
    except PendingRun:
        raise HTTPException(status_code=409, detail="대상 노드의 실행 중인 작업이 끝나면 계획을 요청하세요.") from None
    except StaleWeb16Plan:
        raise HTTPException(status_code=409, detail="현재 커밋으로 점검한 최신 WEB-16 취약 결과가 필요합니다.") from None


@router.post("/runs/{run_id}/web16-plan/{plan_id}/apply", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def apply_web16_plan(run_id: UUID, plan_id: UUID, settings: QueueSettings) -> AuditRun:
    audit_store, source = web16_source(run_id, settings)
    if not settings.catalog_ready() or not settings.web16_ready():
        raise HTTPException(status_code=409, detail="WEB-16 계획과 조치 스크립트가 포함된 커밋을 동기화하세요.")
    try:
        return audit_store.enqueue({source.node_id: settings.nodes[source.node_id]}, settings.revision, web16_plan_id=plan_id)[0]
    except PendingRun:
        raise HTTPException(status_code=409, detail="대상 노드의 실행 중인 작업이 끝나면 다시 시도하세요.") from None
    except StaleWeb16Plan:
        raise HTTPException(status_code=409, detail="이 결과에서 적용할 수 있는 WEB-16 계획을 다시 확인하세요.") from None
