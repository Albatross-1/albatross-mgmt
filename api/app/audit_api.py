from dataclasses import replace
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from .audit_models import AuditDetail, AuditRun, AuditTarget, CceCheck, FixCode, FixJob, NodeId, ScanScope, ScopeOption, StartScans, Web16Plan, is_dbms
from .audit_runner import FIX_SOURCES, AuditSettings, AuditUnavailable, load_settings, missing_baseline, unix_fix_description
from .audit_source import (
    BRANCH_PREFIX, PUBLIC_GIT_OPTIONS, REPOSITORIES, AuditSourceBusy, BranchIndex, BranchSource,
    RepositoryId, RepositorySelection, active_source, discover_branches, external_repositories_enabled, publish_source,
    source_lock,
)
from .audit_fixes import StaleFix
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


class RepositoryCatalog(BaseModel):
    id: RepositoryId
    name: str
    branches: list[str]
    branch_status: Literal["disabled", "ready", "unavailable"]
    source: RepositorySelection | None


class Catalog(BaseModel):
    revision: str
    repositories: list[RepositoryCatalog]
    ready: bool
    web16_ready: bool
    targets: list[AuditTarget]
    scopes: list[ScopeOption]
    checks: list[CceCheck]


class SyncCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository: RepositoryId | None = None
    branch: str | None = Field(default=None, min_length=1, max_length=1024)


def store() -> AuditStore:
    try:
        return AuditStore(database_dsn())
    except ValueError as exc:
        raise AuditUnavailable(str(exc)) from None


def catalog_checks(settings: AuditSettings) -> list[CceCheck] | None:
    try:
        checks = settings.scan_checks()
    except AuditUnavailable:
        # A cold base can be prepared by the first sync. An unreadable applied source is an API error.
        if settings.source is not None:
            raise
        return None
    if checks is None and settings.source is not None:
        raise AuditUnavailable("적용한 CCE 카탈로그를 읽을 수 없습니다.")
    return checks


def describe_catalog(settings: AuditSettings, indexes: dict[RepositoryId, BranchIndex]) -> Catalog:
    checks = catalog_checks(settings) or []
    selected = settings.source.selections if settings.source else {}
    if external_repositories_enabled():
        indexes = {repo_id: indexes.get(repo_id, BranchIndex()) for repo_id in REPOSITORIES}
    return Catalog(
        revision=settings.revision,
        repositories=[
            RepositoryCatalog(id=repo_id, name=REPOSITORIES[repo_id].name, branches=sorted(index.revisions),
                              branch_status=index.status, source=selected.get(repo_id))
            for repo_id, index in indexes.items()
        ],
        ready=bool(checks), web16_ready=web16_available(settings, checks),
        scopes=SCOPES, checks=checks,
        targets=[
            AuditTarget(id=node_id, name=node.name, allow_auditd_repair=node.allow_auditd_repair)
            for node_id, node in sorted(settings.nodes.items(), key=lambda pair: (pair[1].name, pair[0]))
        ],
    )


def web16_available(settings: AuditSettings, checks: list[CceCheck]) -> bool:
    return any(check.code == "WEB-16" for check in checks) and settings.web16_ready()


def scoped_settings(stack: StackSelection) -> AuditSettings:
    return load_settings(stack) if stack else load_settings()


Settings = Annotated[AuditSettings, Depends(scoped_settings)]


def queue_settings(settings: Settings):
    if not external_repositories_enabled():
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
    return describe_catalog(settings, getattr(request.app.state, "audit_branch_index", {}))


def fetch_selection(settings: AuditSettings, repo_id: RepositoryId, branch: str, tip: str,
                    *, timeout: int) -> RepositorySelection:
    approval = settings.fix_approval(repo_id)
    if approval and branch == approval.branch:
        pin = approval.revision
        try:
            settings.git("cat-file", "-e", f"{pin}^{{commit}}")
        except AuditUnavailable:
            settings.git(*PUBLIC_GIT_OPTIONS, "fetch", "--no-tags", "--no-recurse-submodules",
                         "--no-write-fetch-head", "--", REPOSITORIES[repo_id].remote, pin, timeout=timeout)
        return RepositorySelection(branch=branch, revision=pin)
    # The advertised object may already be present from an earlier sync, including a main with no checks.
    try:
        settings.git("cat-file", "-e", f"{tip}^{{commit}}")
    except AuditUnavailable:
        ref = f"{BRANCH_PREFIX}{branch}"
        incoming = f"refs/albatross/audit-repository-incoming/{repo_id}"
        settings.git("check-ref-format", ref)
        settings.git(
            *PUBLIC_GIT_OPTIONS, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
            "--", REPOSITORIES[repo_id].remote, f"+{ref}:{incoming}", timeout=timeout,
        )
        tip = settings.git("rev-parse", "--verify", f"{incoming}^{{commit}}").decode("ascii").strip()
    return RepositorySelection(branch=branch, revision=tip)


def with_selections(settings: AuditSettings, selections: dict[RepositoryId, RepositorySelection]) -> AuditSettings:
    revision = settings.assemble_checks(selections)
    source = BranchSource(revision=revision, base_revision=settings.base_revision, selections=selections)
    return replace(settings, revision=revision, source=source)


def apply_repository_sync(settings: AuditSettings, indexes: dict[RepositoryId, BranchIndex],
                          branches: dict[RepositoryId, str], *, automatic: bool) -> AuditSettings:
    current = active_source(settings.repo, settings.base_revision)
    current_revision = current.revision if current else settings.base_revision
    original = current.selections if current else {}
    selections = original
    candidate = replace(settings, revision=current_revision, source=current)
    for repo_id, branch in branches.items():
        repository, index = REPOSITORIES[repo_id], indexes[repo_id]
        if index.status == "unavailable":
            if automatic:
                continue
            raise HTTPException(status_code=503, detail=f"{repository.name}의 브랜치를 불러오지 못했습니다.")
        if not (tip := index.revisions.get(branch)):
            if automatic:
                continue
            raise HTTPException(status_code=422, detail="Git 저장소에서 조회한 브랜치를 선택하세요.")
        if selections.get(repo_id) == RepositorySelection(branch=branch, revision=tip):
            continue
        try:
            selection = fetch_selection(settings, repo_id, branch, tip, timeout=20 if automatic else 45)
            updated = selections | {repo_id: selection}
            prepared = with_selections(settings, updated)
            if prepared.scan_checks() is None:
                raise AuditUnavailable("CCE 점검을 실행할 관리 앱 파일을 확인하세요.")
        except AuditUnavailable:
            if not automatic:
                raise
            indexes[repo_id] = replace(index, status="unavailable")
            continue
        selections, candidate = updated, prepared

    if selections == original:
        return candidate
    if candidate.revision != current_revision and store().has_pending_jobs():
        raise HTTPException(status_code=409, detail="대기 중이거나 실행 중인 CCE 작업이 끝난 뒤 동기화하세요.")
    for repo_id, selection in selections.items():
        if selection != original.get(repo_id):
            settings.git("update-ref", f"refs/albatross/audit-repository/{repo_id}/{selection.revision}",
                         selection.revision)
    settings.git("update-ref", f"refs/albatross/audit-revisions/{candidate.revision}", candidate.revision)
    assert candidate.source is not None
    publish_source(settings.repo, candidate.source)
    return candidate


@router.post("/catalog/sync", dependencies=[Depends(json_request)])
def sync_catalog(request: Request, settings: Settings, body: SyncCatalog | None = None) -> Catalog:
    automatic = not body or body.branch is None
    if not external_repositories_enabled():
        if not automatic:
            raise HTTPException(status_code=422, detail="CCE 점검 저장소를 선택하세요.")
        settings.sync()
        return describe_catalog(settings, {})
    try:
        with source_lock(settings.repo, exclusive=True):
            if automatic:
                try:
                    settings.git("cat-file", "-e", f"{settings.base_revision}^{{commit}}")
                except AuditUnavailable:
                    replace(settings, revision=settings.base_revision, source=None).sync()
            previous = getattr(request.app.state, "audit_branch_index", {})
            indexes = {
                repo_id: replace(index, revisions=previous[repo_id].revisions)
                if index.status == "unavailable" and repo_id in previous else index
                for repo_id, index in discover_branches().items()
            }
            request.app.state.audit_branch_index = indexes
            if automatic:
                branches = dict.fromkeys(indexes, "main")
                base = replace(settings, revision=settings.base_revision, source=None)
                for repo_id in FIX_SOURCES:
                    approval = base.fix_approval(repo_id)
                    if approval and repo_id in indexes:
                        branches[repo_id] = approval.branch
            elif body.repository is not None and body.repository in indexes:
                branches = {body.repository: body.branch}
            else:
                raise HTTPException(status_code=422, detail="CCE 점검 저장소를 선택하세요.")
            candidate = apply_repository_sync(settings, indexes, branches, automatic=automatic)
        return describe_catalog(candidate, indexes)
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


def require_scan_scope(settings: AuditSettings, scope: ScanScope) -> None:
    checks = catalog_checks(settings)
    if checks is None:
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")
    if not any(scope == "auto" or check.scope == scope for check in checks):
        raise HTTPException(status_code=409, detail="이 범위에 실행할 점검 항목이 없습니다.")


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])
def start_scans(body: StartScans, settings: QueueSettings) -> list[AuditRun]:
    require_scan_scope(settings, body.audit_scope)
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
    require_scan_scope(settings, current.audit_scope)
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
    if not web16_available(settings, catalog_checks(settings) or []):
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
    if not web16_available(settings, catalog_checks(settings) or []):
        raise HTTPException(status_code=409, detail="WEB-16 계획과 조치 스크립트가 포함된 커밋을 동기화하세요.")
    try:
        return audit_store.enqueue({source.node_id: settings.nodes[source.node_id]}, settings.revision, web16_plan_id=plan_id)[0]
    except PendingRun:
        raise HTTPException(status_code=409, detail="대상 노드의 실행 중인 작업이 끝나면 다시 시도하세요.") from None
    except StaleWeb16Plan:
        raise HTTPException(status_code=409, detail="이 결과에서 적용할 수 있는 WEB-16 계획을 다시 확인하세요.") from None


class StartFixPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: UUID


class ConfirmFix(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: UUID
    source_id: UUID | None = None
    consent: bool = Field(default=False, strict=True)


def fix_target(settings: AuditSettings, node_id: NodeId):
    if (node := settings.nodes.get(node_id)) is None:
        raise HTTPException(404, "등록된 점검 대상을 찾지 못했습니다.")
    return node


@router.get("/fixes/{node_id}/{code}")
def read_fix(node_id: NodeId, code: FixCode, settings: Settings) -> FixJob | None:
    node = fix_target(settings, node_id)
    return store().fixes.get(node_id, node.fingerprint(), settings.revision, code)


def queue_unix_fix(settings, node_id, code, operation, **options):
    node = fix_target(settings, node_id)
    _, description = unix_fix_description(settings, code)
    if description.mode != "auto":
        raise HTTPException(409, "이 항목은 안내 패널에서 확인한 뒤 운영자가 직접 조치해야 합니다.")
    if code == "linux.auditd.service" and not node.allow_auditd_repair:
        raise HTTPException(409, "이 노드에는 감사 서비스 조치가 승인되어 있지 않습니다.")
    if operation == "apply" and description.requires_consent and not options.get("consent"):
        raise HTTPException(422, "조치 영향에 대한 명시적 동의가 필요합니다.")
    if is_dbms(code) and operation != "rollback":
        if reason := missing_baseline(code):
            raise HTTPException(422, reason)
        if operation == "apply" and not options.get("consent"):
            job = store().fixes.get(node_id, node.fingerprint(), settings.revision, code)
            if job and job.preview and job.preview.consent_required:
                raise HTTPException(422, "조치 영향에 대한 명시적 동의가 필요합니다.")
    try:
        return store().fixes.queue(node_id, node, settings.revision, code, operation, **options)
    except StaleFix as exc:
        raise HTTPException(409, str(exc)) from None


@router.post("/fixes/{node_id}/{code}/preview", status_code=202, dependencies=[Depends(json_request)])
def preview_fix(node_id: NodeId, code: FixCode, body: StartFixPreview, settings: QueueSettings) -> FixJob:
    return queue_unix_fix(settings, node_id, code, "preview", source_id=body.source_id)


@router.post("/fixes/{node_id}/{code}/apply", status_code=202, dependencies=[Depends(json_request)])
def apply_fix(node_id: NodeId, code: FixCode, body: ConfirmFix, settings: QueueSettings) -> FixJob:
    return queue_unix_fix(settings, node_id, code, "apply", **body.model_dump())


@router.post("/fixes/{node_id}/{code}/rollback", status_code=202, dependencies=[Depends(json_request)])
def rollback_fix(node_id: NodeId, code: FixCode, body: ConfirmFix, settings: QueueSettings) -> FixJob:
    return queue_unix_fix(settings, node_id, code, "rollback", job_id=body.job_id)
