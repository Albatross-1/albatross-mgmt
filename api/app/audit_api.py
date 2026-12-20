from dataclasses import replace  # dataclasses에서 replace를 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status  # fastapi에서 APIRouter 등 6개 이름을 가져온다
from pydantic import BaseModel, ConfigDict, Field  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .audit_models import AuditDetail, AuditRun, AuditTarget, CceCheck, FixCode, FixJob, NodeId, NodeSettings, ScanScope, ScopeOption, StartScans, is_dbms  # audit_models에서 AuditDetail 등 12개 이름을 가져온다
from .audit_runner import AuditSettings, AuditUnavailable, FixIndexCache, load_settings, missing_baseline, unix_fix_description  # 점검 버전과 조치 조건을 확인한다
from .audit_source import (  # audit_source 모듈에서 CCE 점검 요청에 필요한 이름을 가져온다
    BRANCH_PREFIX, PUBLIC_GIT_OPTIONS, REPOSITORIES, AuditSourceBusy, BranchIndex, BranchSource,  # 브랜치 접두사를 관련 항목에 포함한다
    RepositoryId, RepositorySelection, active_source, discover_branches, external_repositories_enabled, publish_source,  # 저장소 ID를 관련 항목에 포함한다
    source_lock,  # 원본 잠금을 관련 항목에 포함한다
)  # CCE 점검 요청의 인수 구성을 마친다
from .audit_fixes import StaleFix  # audit_fixes에서 StaleFix을 가져온다
from .audit_store import AuditStore, PendingRun, StaleRecheck, StaleRepair  # audit_store에서 AuditStore 등 4개 이름을 가져온다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .stacks import StackSelection  # stacks에서 StackSelection을 가져온다


def uncached(response: Response):  # 응답을 받아 CCE 점검 요청의 uncached 작업을 처리한다
    response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def json_request(request: Request):  # 요청을 받아 CCE 점검 요청의 json_request 작업을 처리한다
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()  # content-type 항목을 읽어 내용 자료형 값으로 사용한다
    if content_type != "application/json":  # 내용 자료형 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(status_code=415, detail="JSON 요청이 필요합니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다


router = APIRouter(prefix="/api/audit", dependencies=[Depends(uncached)])  # CCE 점검 요청 요청을 묶을 라우터를 만든다

SCOPES = [  # CCE 점검 요청의 SCOPES을 정한다
    ScopeOption(id="auto", label="서버별 자동 선택"),  # CCE 점검 요청에서 ScopeOption을 호출한다
    ScopeOption(id="linux", label="Unix", service=None),  # CCE 점검 요청에서 ScopeOption을 호출한다
    ScopeOption(id="nginx", label="Web · Nginx", service="Nginx"),  # CCE 점검 요청에서 ScopeOption을 호출한다
    ScopeOption(id="postgresql", label="DB · PostgreSQL", service="PostgreSQL"),  # CCE 점검 요청에서 ScopeOption을 호출한다
]  # CCE 점검 요청의 값 구성을 마친다


class RepositoryCatalog(BaseModel):  # CCE 점검 요청 요청이나 응답에서 RepositoryCatalog을 검증할 기준을 정한다
    id: RepositoryId  # ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    branches: list[str]  # 브랜치 목록 필드의 자료형을 지정한다
    branch_status: Literal["disabled", "ready", "unavailable"]  # 브랜치 상태 필드의 자료형을 지정한다
    source: RepositorySelection | None  # 원본 필드의 자료형을 지정한다


class Catalog(BaseModel):  # CCE 점검 요청 요청이나 응답에서 Catalog을 검증할 기준을 정한다
    revision: str  # 리비전 필드의 자료형을 지정한다
    repositories: list[RepositoryCatalog]  # repositories 필드의 자료형을 지정한다
    ready: bool  # 준비 여부 필드의 자료형을 지정한다
    web16_ready: bool  # web16_ready 필드의 자료형을 지정한다
    targets: list[AuditTarget]  # 대상 목록 필드의 자료형을 지정한다
    scopes: list[ScopeOption]  # scopes 필드의 자료형을 지정한다
    checks: list[CceCheck]  # 검사 목록 필드의 자료형을 지정한다


class SyncCatalog(BaseModel):  # CCE 점검 요청 요청이나 응답에서 SyncCatalog을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    repository: RepositoryId | None = None  # 저장소 값이 아직 없음을 나타낸다
    branch: str | None = Field(default=None, min_length=1, max_length=1024)  # 브랜치 필드의 허용값과 기본 동작을 지정한다


def open_audit_store() -> AuditStore:  # 점검 이력을 저장할 DB 설정을 확인하고 저장소를 연다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return AuditStore(database_dsn())  # AuditStore 호출 결과를 반환한다
    except ValueError as exc:  # CCE 점검 요청에서 ValueError을 받아 처리한다
        raise AuditUnavailable(str(exc)) from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def catalog_checks(settings: AuditSettings) -> list[CceCheck] | None:  # CCE 점검 요청의 catalog_checks 결과를 list[CceCheck] | None 형식으로 반환한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        checks = settings.scan_checks()  # scan_checks 호출 결과를 검사 목록 값으로 사용한다
    except AuditUnavailable:  # CCE 점검 요청에서 AuditUnavailable를 받아 처리한다
        # A cold base can be prepared by the first sync. An unreadable applied source is an API error.
        if settings.source is not None:  # settings.source 값이 있는지 확인한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        return None  # CCE 점검 요청 결과가 없음을 반환한다
    if checks is None and settings.source is not None:  # 검사 목록 값이 있는지 확인한다
        raise AuditUnavailable("적용한 CCE 카탈로그를 읽을 수 없습니다.")  # CCE 점검 요청에서 AuditUnavailable를 호출부에 전달한다
    return checks  # 검사 목록을 호출부에 반환한다


def describe_catalog(settings: AuditSettings, indexes: dict[RepositoryId, BranchIndex]) -> Catalog:  # CCE 점검 요청에서 카탈로그를 조회한다
    checks = catalog_checks(settings) or []  # 검사 목록 값을 결정할 조건을 비교한다
    selected = settings.source.selections if settings.source else {}  # 조건에 맞춰 선택한을 선택한다
    if external_repositories_enabled():  # external_repositories_enabled 조건에 따라 CCE 점검 요청 처리를 나눈다
        indexes = {repo_id: indexes.get(repo_id, BranchIndex()) for repo_id in REPOSITORIES}  # indexes 값을 결정할 조건을 비교한다
    return Catalog(  # Catalog 호출 결과를 반환한다
        revision=settings.revision,  # CCE 점검 요청의 리비전을 정한다
        repositories=[  # CCE 점검 요청의 repositories을 정한다
            RepositoryCatalog(id=repo_id, name=REPOSITORIES[repo_id].name, branches=sorted(index.revisions),  # CCE 점검 요청에서 RepositoryCatalog을 호출한다
                              branch_status=index.status, source=selected.get(repo_id))  # CCE 점검 요청의 브랜치 상태를 정한다
            for repo_id, index in indexes.items()  # CCE 점검 요청에서 repo_id, index을 하나씩 처리한다
        ],  # describe_catalog의 값 구성을 마친다
        ready=bool(checks), web16_ready=False,  # CCE 점검 요청의 준비 여부를 정한다
        scopes=SCOPES, checks=checks,  # CCE 점검 요청의 scopes을 정한다
        targets=catalog_targets(settings.nodes),  # catalog_targets 호출 결과를 대상 목록 값으로 사용한다
    )  # describe_catalog의 인수 구성을 마친다


def catalog_targets(nodes: dict[str, NodeSettings]) -> list[AuditTarget]:  # CCE 점검 요청의 catalog_targets 결과를 list[AuditTarget] 형식으로 반환한다
    """화면에 보낼 점검 대상. 주소·SSH 정보는 빼고 이름과 EC2 ID(SSM 경로일 때)만 보낸다."""  # CCE 점검 요청 모듈의 책임을 문서화한다
    return [  # CCE 점검 요청 처리 결과를 호출부에 반환한다
        AuditTarget(id=node_id, name=node.name, allow_auditd_repair=node.allow_auditd_repair,  # CCE 점검 요청에서 AuditTarget을 호출한다
                    instance_id=node.ssm.node_id if node.ssm else None)  # 조건에 맞춰 인스턴스 ID를 선택한다
        for node_id, node in sorted(nodes.items(), key=lambda pair: (pair[1].name, pair[0]))  # CCE 점검 요청에서 node_id, node를 하나씩 처리한다
    ]  # catalog_targets의 값 구성을 마친다


def scoped_settings(stack: StackSelection) -> AuditSettings:  # CCE 점검 요청의 scoped_settings 결과를 AuditSettings 형식으로 반환한다
    return load_settings(stack) if stack else load_settings()  # load_settings 호출 결과를 반환한다


Settings = Annotated[AuditSettings, Depends(scoped_settings)]  # 지정한 위치에서 설정을 읽는다


def queue_settings(settings: Settings):  # CCE 점검 요청에서 설정을 대기열에 넣는다
    if not external_repositories_enabled():  # external_repositories_enabled 조건이 성립하지 않는 경우를 처리한다
        yield settings  # CCE 점검 요청 결과를 하나씩 넘기고 다음 호출을 기다린다
        return  # CCE 점검 요청 처리를 여기서 끝낸다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        with source_lock(settings.repo, exclusive=False):  # 같은 CCE 점검 요청 작업이 겹치지 않도록 잠금을 유지한다
            selected = active_source(settings.repo, settings.base_revision)  # active_source 호출 결과를 선택한 값으로 사용한다
            if (selected.revision if selected else settings.base_revision) != settings.revision:  # selected.revision 값이 비교 기준과 일치하는지 확인한다
                raise HTTPException(status_code=409, detail="CCE 점검 버전이 바뀌었습니다. 다시 확인하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
            yield settings  # CCE 점검 요청 결과를 하나씩 넘기고 다음 호출을 기다린다
    except AuditSourceBusy as exc:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail=str(exc)) from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


QueueSettings = Annotated[AuditSettings, Depends(queue_settings)]  # 지정한 위치에서 대기열 설정을 읽는다


@router.get("/catalog")  # CCE 점검 요청의 GET 요청을 아래 함수에 연결한다
def catalog(request: Request, settings: Settings) -> Catalog:  # CCE 점검 요청에서 catalog 경로의 GET 요청을 처리한다
    return describe_catalog(settings, getattr(request.app.state, "audit_branch_index", {}))  # describe_catalog 호출 결과를 반환한다


def fetch_selection(settings: AuditSettings, repo_id: RepositoryId, branch: str, tip: str,  # CCE 점검 요청에서 선택 정보를 조회한다
                    *, timeout: int) -> RepositorySelection:  # 제한 시간을 fetch_selection 처리에 사용한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        settings.git("cat-file", "-e", f"{tip}^{{commit}}")  # CCE 점검 요청에서 git을 호출한다
    except AuditUnavailable:  # CCE 점검 요청에서 AuditUnavailable를 받아 처리한다
        ref = f"{BRANCH_PREFIX}{branch}"  # 참조를 현재 값에 맞춰 구성한다
        incoming = f"refs/albatross/audit-repository-incoming/{repo_id}"  # incoming을 현재 값에 맞춰 구성한다
        settings.git("check-ref-format", ref)  # CCE 점검 요청에서 git을 호출한다
        settings.git(  # CCE 점검 요청에서 git을 호출한다
            *PUBLIC_GIT_OPTIONS, "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",  # 공개 Git 옵션을 fetch_selection 처리에 사용한다
            "--", REPOSITORIES[repo_id].remote, f"+{ref}:{incoming}", timeout=timeout,  # REPOSITORIES을 fetch_selection 처리에 사용한다
        )  # fetch_selection의 인수 구성을 마친다
        tip = settings.git("rev-parse", "--verify", f"{incoming}^{{commit}}").decode("ascii").strip()  # git 호출 결과를 tip 값으로 사용한다
    return RepositorySelection(branch=branch, revision=tip)  # RepositorySelection 호출 결과를 반환한다


def with_selections(settings: AuditSettings, selections: dict[RepositoryId, RepositorySelection],  # 설정, selections을 받아 CCE 점검 요청의 with_selections 작업을 처리한다
                    fix_indexes: FixIndexCache) -> AuditSettings:  # fix_indexes 필드의 자료형을 지정한다
    revision = settings.assemble_checks(selections, fix_indexes=fix_indexes)  # assemble_checks 호출 결과를 리비전 값으로 사용한다
    source = BranchSource(revision=revision, base_revision=settings.base_revision, selections=selections)  # BranchSource 호출 결과를 원본 값으로 사용한다
    return replace(settings, revision=revision, source=source)  # replace 호출 결과를 반환한다


def apply_repository_sync(settings: AuditSettings, indexes: dict[RepositoryId, BranchIndex],  # CCE 점검 요청에서 repository_sync를 적용한다
                          branches: dict[RepositoryId, str], *, automatic: bool) -> AuditSettings:  # 브랜치 목록 필드의 자료형을 지정한다
    current = active_source(settings.repo, settings.base_revision)  # active_source 호출 결과를 현재 값으로 사용한다
    current_revision = current.revision if current else settings.base_revision  # 조건에 맞춰 현재 리비전을 선택한다
    original = current.selections if current else {}  # 조건에 맞춰 original을 선택한다
    selections = original  # CCE 점검 요청의 selections을 정한다
    candidate = replace(settings, revision=current_revision, source=current)  # replace 호출 결과를 후보 값으로 사용한다
    # Each candidate includes earlier repositories. Reuse their approved indexes only within this sync.
    fix_indexes: FixIndexCache = {}  # fix_indexes 항목을 모을 빈 공간을 준비한다
    for repo_id, branch in branches.items():  # CCE 점검 요청에서 repo_id, branch을 하나씩 처리한다
        repository, index = REPOSITORIES[repo_id], indexes[repo_id]  # 저장소, 순번을 결과에서 나누어 받는다
        if index.status == "unavailable":  # index.status 값이 비교 기준과 일치하는지 확인한다
            if automatic:  # 자동 조건에 따라 CCE 점검 요청 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            raise HTTPException(status_code=503, detail=f"{repository.name}의 브랜치를 불러오지 못했습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
        if not (tip := index.revisions.get(branch)):  # tip 조건이 성립하지 않는 경우를 처리한다
            if automatic:
                indexes[repo_id] = replace(index, status="unavailable")
                continue
            raise HTTPException(status_code=422, detail="Git 저장소에서 조회한 브랜치를 선택하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
        if selections.get(repo_id) == RepositorySelection(branch=branch, revision=tip):  # selections.get 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
            selection = fetch_selection(settings, repo_id, branch, tip, timeout=20 if automatic else 45)  # 조건에 맞춰 선택 정보를 선택한다
            if selection == selections.get(repo_id):  # 선택 정보 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            updated = selections | {repo_id: selection}  # CCE 점검 요청의 수정을 정한다
            prepared = with_selections(settings, updated, fix_indexes)  # with_selections 호출 결과를 prepared 값으로 사용한다
            if prepared.scan_checks() is None:  # prepared.scan_checks 값이 있는지 확인한다
                raise AuditUnavailable("CCE 점검을 실행할 관리 앱 파일을 확인하세요.")  # CCE 점검 요청에서 AuditUnavailable를 호출부에 전달한다
        except AuditUnavailable:  # CCE 점검 요청에서 AuditUnavailable를 받아 처리한다
            if not automatic:  # 자동 조건이 성립하지 않는 경우를 처리한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
            indexes[repo_id] = replace(index, status="unavailable")  # indexes에 키별 값을 기록한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        selections, candidate = updated, prepared  # selections, 후보를 결과에서 나누어 받는다

    if selections == original:
        if not selections or candidate.repository_revisions():
            return candidate
        candidate = with_selections(candidate, selections, fix_indexes)
    # 대기 중인 작업과 기존 보고서도 이전 버전을 읽을 수 있도록 커밋별 참조를 보관한다.
    for repo_id, selection in selections.items():  # CCE 점검 요청에서 repo_id, selection을 하나씩 처리한다
        if selection != original.get(repo_id):  # 선택 정보 값이 비교 기준과 일치하는지 확인한다
            settings.git("update-ref", f"refs/albatross/audit-repository/{repo_id}/{selection.revision}",  # CCE 점검 요청에서 git을 호출한다
                         selection.revision)  # CCE 점검 요청 조회 결과에 포함할 열을 선택한다
    settings.git("update-ref", f"refs/albatross/audit-revisions/{candidate.revision}", candidate.revision)  # CCE 점검 요청에서 git을 호출한다
    assert candidate.source is not None  # assert을 apply_repository_sync 처리에 사용한다
    publish_source(settings.repo, candidate.source)  # CCE 점검 요청에서 publish_source를 호출한다
    return candidate  # 후보를 호출부에 반환한다


@router.post("/catalog/sync", dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def sync_catalog(request: Request, settings: Settings, body: SyncCatalog | None = None) -> Catalog:  # CCE 점검 요청에서 sync 경로의 POST 요청을 처리한다
    automatic = not body or body.branch is None  # 자동 값을 결정할 조건을 비교한다
    if not external_repositories_enabled():  # external_repositories_enabled 조건이 성립하지 않는 경우를 처리한다
        if not automatic:  # 자동 조건이 성립하지 않는 경우를 처리한다
            raise HTTPException(status_code=422, detail="CCE 점검 저장소를 선택하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
        settings.sync()  # CCE 점검 요청에서 sync를 호출한다
        return describe_catalog(settings, {})  # describe_catalog 호출 결과를 반환한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        with source_lock(settings.repo, exclusive=True):  # 같은 CCE 점검 요청 작업이 겹치지 않도록 잠금을 유지한다
            if automatic:  # 자동 조건에 따라 CCE 점검 요청 처리를 나눈다
                try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
                    settings.git("cat-file", "-e", f"{settings.base_revision}^{{commit}}")  # CCE 점검 요청에서 git을 호출한다
                except AuditUnavailable:  # CCE 점검 요청에서 AuditUnavailable를 받아 처리한다
                    replace(settings, revision=settings.base_revision, source=None).sync()  # CCE 점검 요청에서 replace를 호출한다
            previous = getattr(request.app.state, "audit_branch_index", {})  # getattr 호출 결과를 이전 값으로 사용한다
            indexes = {  # CCE 점검 요청의 indexes을 정한다
                repo_id: replace(index, revisions=previous[repo_id].revisions)  # CCE 점검 요청의 저장소 ID를 정한다
                if index.status == "unavailable" and repo_id in previous else index  # index.status 값이 비교 기준과 일치하는지 확인한다
                for repo_id, index in discover_branches().items()  # CCE 점검 요청에서 repo_id, index을 하나씩 처리한다
            }  # sync_catalog의 처리 범위를 닫는다
            request.app.state.audit_branch_index = indexes  # CCE 점검 요청의 request.app.state.audit_branch_index을 정한다
            if automatic:  # 자동 조건에 따라 CCE 점검 요청 처리를 나눈다
                branches = dict.fromkeys(indexes, "main")  # fromkeys 호출 결과를 브랜치 목록 값으로 사용한다
            elif body.repository is not None and body.repository in indexes:  # body.repository 값이 있는지 확인한다
                branches = {body.repository: body.branch}  # CCE 점검 요청의 브랜치 목록을 정한다
            else:  # CCE 점검 요청에서 앞 조건에 해당하지 않는 경우를 처리한다
                raise HTTPException(status_code=422, detail="CCE 점검 저장소를 선택하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
            candidate = apply_repository_sync(settings, indexes, branches, automatic=automatic)  # apply_repository_sync 호출 결과를 후보 값으로 사용한다
        return describe_catalog(candidate, indexes)  # describe_catalog 호출 결과를 반환한다
    except AuditSourceBusy as exc:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail=str(exc)) from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@router.get("/runs")  # CCE 점검 요청의 GET 요청을 아래 함수에 연결한다
def audit_runs(settings: Settings) -> list[AuditRun]:  # CCE 점검 요청에서 runs 경로의 GET 요청을 처리한다
    return open_audit_store().current_runs(settings.nodes)  # open_audit_store 호출 결과를 반환한다


@router.get("/runs/{run_id}")  # CCE 점검 요청의 GET 요청을 아래 함수에 연결한다
def audit_detail(run_id: UUID, settings: Settings) -> AuditDetail:  # CCE 점검 요청에서 run_id 경로의 GET 요청을 처리한다
    record = open_audit_store().detail(run_id, settings.nodes)  # open_audit_store 호출 결과를 기록 값으로 사용한다
    if record is None:  # 기록 값이 있는지 확인한다
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if record.state == "succeeded":
        try:
            settings.for_revision(record.revision)
        except AuditUnavailable:
            record.snapshot_available = False
        else:
            record.snapshot_available = True
    return record


def pinned_settings(settings: AuditSettings, revision: str) -> AuditSettings:
    """클라이언트가 보낸 SHA 대신 저장된 보고서나 조치 작업의 실행 버전을 사용한다."""
    try:
        return settings.for_revision(revision)
    except AuditUnavailable:
        raise HTTPException(409, "점검 당시 버전이 없습니다. 새 점검을 실행하세요.") from None


def require_scan_scope(settings: AuditSettings, scope: ScanScope) -> None:  # 설정, 범위를 받아 CCE 점검 요청의 require_scan_scope 작업을 처리한다
    checks = catalog_checks(settings)  # catalog_checks 호출 결과를 검사 목록 값으로 사용한다
    if checks is None:  # 검사 목록 값이 있는지 확인한다
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if not any(scope == "auto" or check.scope == scope for check in checks):  # CCE 점검 요청에서 조건을 만족하는 항목이 없는지 확인한다
        raise HTTPException(status_code=409, detail="이 범위에 실행할 점검 항목이 없습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def start_scans(body: StartScans, settings: QueueSettings) -> list[AuditRun]:  # CCE 점검 요청에서 runs 경로의 POST 요청을 처리한다
    # 화면에 표시된 버전이 선택 도중 바뀌면 다른 코드로 접수하지 않는다.
    if body.revision is not None and body.revision != settings.revision:
        raise HTTPException(409, "점검 스크립트가 변경됐습니다. 다시 조회한 뒤 점검을 시작하세요.")
    require_scan_scope(settings, body.audit_scope)  # CCE 점검 요청에서 require_scan_scope를 호출한다
    node_ids = set(body.node_ids)  # CCE 점검 요청의 노드 ID 목록을 정한다
    if node_ids - settings.nodes.keys():  # 노드 ID 목록 조건에 따라 CCE 점검 요청 처리를 나눈다
        raise HTTPException(status_code=422, detail="점검 대상으로 등록된 노드만 선택할 수 있습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return open_audit_store().enqueue({node_id: settings.nodes[node_id] for node_id in node_ids}, settings.revision, audit_scope=body.audit_scope)  # open_audit_store 호출 결과를 반환한다
    except PendingRun:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail="선택한 노드에 대기 중이거나 실행 중인 점검이 있습니다.") from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@router.post("/runs/{run_id}/repair", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def repair_and_recheck(run_id: UUID, settings: Settings) -> AuditRun:  # CCE 점검 요청에서 repair 경로의 POST 요청을 처리한다
    audit_store = open_audit_store()  # open_audit_store 호출 결과를 점검 저장소 값으로 사용한다
    current = audit_store.detail(run_id, settings.nodes)  # detail 호출 결과를 현재 값으로 사용한다
    if current is None:  # 현재 값이 있는지 확인한다
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다

    settings = pinned_settings(settings, current.revision)
    node = settings.nodes[current.node_id]  # 지정한 위치에서 노드를 읽는다
    if not node.allow_auditd_repair:  # node.allow_auditd_repair 조건이 성립하지 않는 경우를 처리한다
        raise HTTPException(status_code=403, detail="이 노드는 감사 서비스 자동 조치 대상으로 등록되지 않았습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if not settings.catalog_ready():  # settings.catalog_ready 조건이 성립하지 않는 경우를 처리한다
        raise HTTPException(status_code=409, detail="설정한 Git 커밋을 먼저 동기화하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return audit_store.enqueue({current.node_id: node}, settings.revision, repair_of=run_id)[0]  # enqueue 호출 결과를 반환한다
    except PendingRun:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail="대상 노드에 실행 중인 작업이 있습니다.") from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except StaleRepair:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail="최신 점검의 감사 서비스 미충족 항목을 확인하세요.") from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@router.post("/runs/{run_id}/recheck", status_code=status.HTTP_202_ACCEPTED, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def recheck_report(run_id: UUID, settings: Settings) -> AuditRun:  # CCE 점검 요청에서 recheck 경로의 POST 요청을 처리한다
    audit_store = open_audit_store()  # open_audit_store 호출 결과를 점검 저장소 값으로 사용한다
    current = audit_store.detail(run_id, settings.nodes)  # detail 호출 결과를 현재 값으로 사용한다
    if current is None:  # 현재 값이 있는지 확인한다
        raise HTTPException(status_code=404, detail="현재 등록된 서버의 점검 결과를 찾지 못했습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if current.state != "succeeded":  # current.state 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(status_code=409, detail="결과가 저장된 보고서를 선택하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if current.audit_scope == "fastapi":  # current.audit_scope 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(status_code=409, detail="Unix·Web·DB 범위로 새 점검을 실행하세요.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다

    settings = pinned_settings(settings, current.revision)
    node = settings.nodes[current.node_id]  # 지정한 위치에서 노드를 읽는다
    require_scan_scope(settings, current.audit_scope)  # CCE 점검 요청에서 require_scan_scope를 호출한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return audit_store.enqueue(  # enqueue 호출 결과를 반환한다
            {current.node_id: node}, settings.revision, audit_scope=current.audit_scope, recheck_of=run_id,  # 현재를 recheck_report 처리에 사용한다
        )[0]  # recheck_report 처리에 필요한 값을 이어서 지정한다
    except PendingRun:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail="대상 노드에 실행 중인 작업이 있습니다.") from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    except StaleRecheck:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(status_code=409, detail="노드 등록 또는 점검 커밋이 변경되었습니다. 새 점검을 실행하세요.") from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


class StartFixPreview(BaseModel):  # CCE 점검 요청 요청이나 응답에서 StartFixPreview를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    source_id: UUID  # 원본 ID 필드의 자료형을 지정한다


class ConfirmFix(BaseModel):  # CCE 점검 요청 요청이나 응답에서 ConfirmFix을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    job_id: UUID  # 작업 ID 필드의 자료형을 지정한다
    source_id: UUID | None = None  # 원본 ID 값이 아직 없음을 나타낸다
    consent: bool = Field(default=False, strict=True)  # consent 필드의 허용값과 기본 동작을 지정한다


def fix_target(settings: AuditSettings, node_id: NodeId):  # 설정, 노드 ID를 받아 CCE 점검 요청의 fix_target 작업을 처리한다
    if (node := settings.nodes.get(node_id)) is None:  # 노드 값이 있는지 확인한다
        raise HTTPException(404, "등록된 점검 대상을 찾지 못했습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    return node  # 노드를 호출부에 반환한다


@router.get("/fixes/{node_id}/{code}")  # CCE 점검 요청의 GET 요청을 아래 함수에 연결한다
def read_fix(node_id: NodeId, code: FixCode, settings: Settings) -> FixJob | None:  # CCE 점검 요청에서 code 경로의 GET 요청을 처리한다
    node = fix_target(settings, node_id)  # fix_target 호출 결과를 노드 값으로 사용한다
    store = open_audit_store()
    job = store.fixes.get(node_id, node.fingerprint(), code)
    if job is None or job.backup_id or job.state in ("queued", "running"):
        return job
    current = store.current_detail(node_id, node)
    return job if current and current.revision == job.revision else None


def queue_unix_fix(settings, node_id, code, operation, **options):
    node = fix_target(settings, node_id)
    store = open_audit_store()
    if operation == "rollback":
        # 보고서가 교체된 뒤에도 백업을 만든 버전의 조치 스크립트만 사용한다.
        job = store.fixes.get(node_id, node.fingerprint(), code)
        if not job or not job.backup_id or job.id != options.get("job_id"):
            raise HTTPException(409, "이 조치의 백업을 찾을 수 없습니다.")
        revision = job.revision
    else:
        current = store.current_detail(node_id, node)
        if current is None or current.id != options.get("source_id"):
            raise HTTPException(409, "현재 서버의 최신 점검 결과를 확인하세요.")
        revision = current.revision
    settings = pinned_settings(settings, revision)
    _, description = unix_fix_description(settings, code)  # _, 설명을 결과에서 나누어 받는다
    if description.mode != "auto":  # description.mode 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(409, "이 항목은 안내 패널에서 확인한 뒤 운영자가 직접 조치해야 합니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if code == "linux.auditd.service" and not node.allow_auditd_repair:  # 코드 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(409, "이 노드에는 감사 서비스 조치가 승인되어 있지 않습니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if operation == "apply" and description.requires_consent and not options.get("consent"):  # apply 값이 비교 기준과 일치하는지 확인한다
        raise HTTPException(422, "조치 영향에 대한 명시적 동의가 필요합니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    if is_dbms(code) and operation != "rollback":  # is_dbms 값이 비교 기준과 일치하는지 확인한다
        if reason := missing_baseline(code):  # 사유 조건에 따라 CCE 점검 요청 처리를 나눈다
            raise HTTPException(422, reason)  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
        if operation == "apply" and not options.get("consent"):  # apply 값이 비교 기준과 일치하는지 확인한다
            job = store.fixes.get(node_id, node.fingerprint(), code)  # DBMS 미리보기에서 요구한 동의를 다시 확인한다
            if job and job.revision == revision and job.preview and job.preview.consent_required:  # 작업 조건에 따라 CCE 점검 요청 처리를 나눈다
                raise HTTPException(422, "조치 영향에 대한 명시적 동의가 필요합니다.")  # CCE 점검 요청에서 HTTPException을 호출부에 전달한다
    try:  # CCE 점검 요청 작업 중 발생할 예외를 이 범위에서 처리한다
        return store.fixes.queue(node_id, node, settings.revision, code, operation, **options)  # 저장 직전에도 보고서와 조치 버전이 일치하는지 검증한다
    except StaleFix as exc:  # CCE 점검 요청에서 처리 중 발생한 오류를 받아 처리한다
        raise HTTPException(409, str(exc)) from None  # CCE 점검 요청의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@router.post("/fixes/{node_id}/{code}/preview", status_code=202, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def preview_fix(node_id: NodeId, code: FixCode, body: StartFixPreview, settings: Settings) -> FixJob:  # CCE 점검 요청에서 preview 경로의 POST 요청을 처리한다
    return queue_unix_fix(settings, node_id, code, "preview", source_id=body.source_id)  # queue_unix_fix 호출 결과를 반환한다


@router.post("/fixes/{node_id}/{code}/apply", status_code=202, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def apply_fix(node_id: NodeId, code: FixCode, body: ConfirmFix, settings: Settings) -> FixJob:  # CCE 점검 요청에서 apply 경로의 POST 요청을 처리한다
    return queue_unix_fix(settings, node_id, code, "apply", **body.model_dump())  # queue_unix_fix 호출 결과를 반환한다


@router.post("/fixes/{node_id}/{code}/rollback", status_code=202, dependencies=[Depends(json_request)])  # CCE 점검 요청의 POST 요청을 아래 함수에 연결한다
def rollback_fix(node_id: NodeId, code: FixCode, body: ConfirmFix, settings: Settings) -> FixJob:  # CCE 점검 요청에서 rollback 경로의 POST 요청을 처리한다
    return queue_unix_fix(settings, node_id, code, "rollback", job_id=body.job_id)  # queue_unix_fix 호출 결과를 반환한다
