"""Discover Git branches and persist the CCE revision shared by the API and worker."""  # 점검 스크립트의 용도와 사용 조건을 설명한다

import json  # 점검 스크립트에 필요한 json 모듈을 불러온다
import os  # 점검 스크립트에 필요한 os 모듈을 불러온다
import re  # 점검 스크립트에 필요한 re 모듈을 불러온다
import subprocess  # 점검 스크립트에 필요한 subprocess 모듈을 불러온다
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from contextlib import contextmanager  # contextlib에서 contextmanager을 가져온다
from dataclasses import dataclass, field  # dataclasses에서 dataclass, field를 가져온다
from functools import lru_cache  # functools에서 lru_cache를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from tempfile import NamedTemporaryFile, gettempdir  # tempfile에서 NamedTemporaryFile, gettempdir을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

from .audit_models import CceScope, Revision  # audit_models에서 CceScope, Revision을 가져온다


class AuditUnavailable(Exception):  # 점검 스크립트 관련 데이터와 동작을 AuditUnavailable 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


class AuditSourceBusy(AuditUnavailable):  # 점검 스크립트 관련 데이터와 동작을 AuditSourceBusy 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


RepositoryId = Literal["unix", "web", "dbms"]  # 지정한 위치에서 저장소 ID를 읽는다
BRANCH_PREFIX = "refs/heads/"  # 점검 스크립트의 브랜치 접두사를 정한다
ACTIVE_SOURCE = ".albatross-audit-repositories.json"  # 점검 스크립트의 활성 원본을 정한다
RELEASE_BUNDLE = Path("/opt/albatross/image-deploy/cce-audit.bundle")  # Path 호출 결과를 릴리스 묶음 값으로 사용한다
RELEASE_BUNDLE_REF = "refs/heads/albatross-cce-release"  # 점검 스크립트의 릴리스 묶음 참조를 정한다
PUBLIC_GIT_OPTIONS = ("-c", "credential.helper=", "-c", "http.extraHeader=")  # 점검 스크립트의 공개 Git 옵션을 정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class CceRepository:  # 점검 스크립트 관련 데이터와 동작을 CceRepository 클래스에 모은다
    name: str  # 이름 필드의 자료형을 지정한다
    scope: CceScope  # 범위 필드의 자료형을 지정한다
    directory: str  # 디렉터리 필드의 자료형을 지정한다
    prefix: str  # 접두사 필드의 자료형을 지정한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def remote(self) -> str:  # remote를 호출 시점의 속성값으로 계산한다
        return f"https://github.com/Albatross-1/{self.name}.git"  # 점검 스크립트 처리 결과를 호출부에 반환한다


REPOSITORIES: dict[RepositoryId, CceRepository] = {  # 점검 스크립트의 REPOSITORIES을 정한다
    "unix": CceRepository("CCE-UNIX", "linux", "unix", "U"),  # Unix 항목에 대응하는 값을 지정한다
    "web": CceRepository("CCE-WEB", "nginx", "web", "WEB"),  # Web 항목에 대응하는 값을 지정한다
    "dbms": CceRepository("CCE-DBMS", "postgresql", "db", "D"),  # DBMS 항목에 대응하는 값을 지정한다
}  # 점검 스크립트의 처리 범위를 닫는다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class BranchIndex:  # 점검 스크립트 관련 데이터와 동작을 BranchIndex 클래스에 모은다
    status: Literal["disabled", "ready", "unavailable"] = "disabled"  # 점검 스크립트의 상태를 정한다
    revisions: dict[str, str] = field(default_factory=dict)  # field 호출 결과를 revisions 값으로 사용한다


class RepositorySelection(BaseModel):  # 점검 스크립트 요청이나 응답에서 RepositorySelection을 검증할 기준을 정한다
    branch: str  # 브랜치 필드의 자료형을 지정한다
    revision: Revision  # 리비전 필드의 자료형을 지정한다


class BranchSource(BaseModel):  # 점검 스크립트 요청이나 응답에서 BranchSource를 검증할 기준을 정한다
    revision: Revision  # 리비전 필드의 자료형을 지정한다
    base_revision: Revision  # base_revision 필드의 자료형을 지정한다
    selections: dict[RepositoryId, RepositorySelection]  # selections 필드의 자료형을 지정한다


def audit_git(repo: Path, *args, timeout: int = 10, data: bytes | None = None, env: dict | None = None) -> bytes:  # 점검 스크립트의 audit_git 결과를 bytes 형식으로 반환한다
    try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
        return subprocess.run(  # run 호출 결과를 반환한다
            ["git", "-c", f"safe.directory={repo}", "-C", str(repo), *args],  # Git을 audit_git 처리에 사용한다
            capture_output=True, stdin=subprocess.DEVNULL if data is None else None, input=data, timeout=timeout,  # capture_output 값을 결정할 조건을 비교한다
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}, check=True,  # 환경변수를 GIT_TERMINAL_PROMPT에서 읽는다
        ).stdout  # stdout을 audit_git 처리에 사용한다
    except (OSError, subprocess.SubprocessError):  # 점검 스크립트에서 OSError, SubprocessError을 받아 처리한다
        raise AuditUnavailable("설정한 Git 저장소 또는 고정 커밋을 확인하세요.") from None  # 점검 스크립트의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@lru_cache(maxsize=1)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def bundled_revision(bundle: Path) -> str:  # 점검 스크립트의 bundled_revision 결과를 str 형식으로 반환한다
    listing = audit_git(bundle.parent, "bundle", "list-heads", str(bundle), RELEASE_BUNDLE_REF)  # audit_git 호출 결과를 listing 값으로 사용한다
    revision, _, ref = listing.strip().partition(b" ")  # 리비전, _, 참조를 결과에서 나누어 받는다
    if not re.fullmatch(rb"[0-9a-f]{40}", revision) or ref != RELEASE_BUNDLE_REF.encode("ascii"):  # ascii 값이 비교 기준과 일치하는지 확인한다
        raise AuditUnavailable("릴리스에 포함된 CCE 점검 소스를 확인하세요.")  # 점검 스크립트에서 AuditUnavailable를 호출부에 전달한다
    return revision.decode("ascii")  # decode 호출 결과를 반환한다


def audit_base_revision() -> str | None:  # 점검 스크립트의 audit_base_revision 결과를 str | None 형식으로 반환한다
    explicit = os.getenv("MGMT_AUDIT_REVISION", "").strip()  # explicit을 MGMT_AUDIT_REVISION에서 읽는다
    return explicit or (bundled_revision(RELEASE_BUNDLE) if RELEASE_BUNDLE.is_file() else None)  # 점검 스크립트 처리 결과를 호출부에 반환한다


def seed_bundled_source():  # 점검 스크립트에서 seed_bundled_source 작업을 처리한다
    repo_setting = os.getenv("MGMT_AUDIT_REPO", "").strip()  # repo_setting을 MGMT_AUDIT_REPO에서 읽는다
    if not repo_setting or os.getenv("MGMT_AUDIT_REVISION", "").strip() or not RELEASE_BUNDLE.is_file():  # repo_setting 조건이 성립하지 않는 경우를 처리한다
        return  # 점검 스크립트 처리를 여기서 끝낸다
    repo = Path(repo_setting).resolve()  # Path 호출 결과를 저장소 값으로 사용한다
    revision = bundled_revision(RELEASE_BUNDLE)  # bundled_revision 호출 결과를 리비전 값으로 사용한다
    with source_lock(repo, exclusive=True):  # 같은 점검 스크립트 작업이 겹치지 않도록 잠금을 유지한다
        if not (repo / ".git").exists() and not ((repo / "HEAD").is_file() and (repo / "objects").is_dir()):  # 저장소 조건이 성립하지 않는 경우를 처리한다
            audit_git(repo, "init", "--quiet")  # 점검 스크립트에서 audit_git을 호출한다
        pinned = f"refs/albatross/audit-releases/{revision}"  # pinned를 현재 값에 맞춰 구성한다
        try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
            audit_git(repo, "cat-file", "-e", f"{pinned}^{{commit}}")  # 점검 스크립트에서 audit_git을 호출한다
        except AuditUnavailable:  # 점검 스크립트에서 AuditUnavailable를 받아 처리한다
            audit_git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--",  # 점검 스크립트에서 audit_git을 호출한다
                      str(RELEASE_BUNDLE), f"{RELEASE_BUNDLE_REF}:{pinned}", timeout=25)  # 점검 스크립트에서 str을 호출한다


def external_repositories_enabled() -> bool:  # 점검 스크립트에서 external_repositories_enabled 조건을 판정한다
    return os.getenv("MGMT_AUDIT_EXTERNAL_REPOSITORIES") == "1"  # getenv 호출 결과를 반환한다


def repository_branches(repository: CceRepository) -> BranchIndex:  # 점검 스크립트의 repository_branches 결과를 BranchIndex 형식으로 반환한다
    try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
        listing = subprocess.run(  # run 호출 결과를 listing 값으로 사용한다
            ["git", *PUBLIC_GIT_OPTIONS, "ls-remote", "--heads", "--refs", "--", repository.remote],  # Git을 repository_branches 처리에 사용한다
            capture_output=True, stdin=subprocess.DEVNULL, timeout=8, check=True,  # 점검 스크립트의 capture_output을 정한다
            cwd=gettempdir(), env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},  # cwd를 GIT_TERMINAL_PROMPT에서 읽는다
        ).stdout.decode("utf-8")  # stdout을 repository_branches 처리에 사용한다
        revisions = {}  # revisions 항목을 모을 빈 공간을 준비한다
        for line in listing.splitlines():  # 점검 스크립트에서 한 줄을 하나씩 처리한다
            revision, _, ref = line.partition("\t")  # 리비전, _, 참조를 결과에서 나누어 받는다
            if re.fullmatch(r"[0-9a-f]{40}", revision) and ref.startswith(BRANCH_PREFIX):  # re.fullmatch 조건에 따라 점검 스크립트 처리를 나눈다
                revisions[ref[len(BRANCH_PREFIX):]] = revision  # revisions에 키별 값을 기록한다
        return BranchIndex("ready", revisions)  # BranchIndex 호출 결과를 반환한다
    except (OSError, ValueError, subprocess.SubprocessError):  # 점검 스크립트에서 OSError, ValueError, SubprocessError을 받아 처리한다
        return BranchIndex("unavailable")  # BranchIndex 호출 결과를 반환한다


def discover_branches() -> dict[RepositoryId, BranchIndex]:  # 점검 스크립트의 discover_branches 결과를 dict[RepositoryId, BranchIndex] 형식으로 반환한다
    if not external_repositories_enabled():  # external_repositories_enabled 조건이 성립하지 않는 경우를 처리한다
        return {}  # 점검 스크립트 처리 결과를 호출부에 반환한다
    with ThreadPoolExecutor(max_workers=len(REPOSITORIES)) as executor:  # 점검 스크립트 처리 후 자원을 정리할 수 있게 범위를 정한다
        return dict(zip(REPOSITORIES, executor.map(repository_branches, REPOSITORIES.values()), strict=True))  # dict 호출 결과를 반환한다


def active_source(repo: Path, base_revision: str) -> BranchSource | None:  # 점검 스크립트의 active_source 결과를 BranchSource | None 형식으로 반환한다
    if not external_repositories_enabled():  # external_repositories_enabled 조건이 성립하지 않는 경우를 처리한다
        return None  # 점검 스크립트 결과가 없음을 반환한다
    try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
        selected = BranchSource.model_validate_json((repo / ACTIVE_SOURCE).read_bytes())  # model_validate_json 호출 결과를 선택한 값으로 사용한다
    except FileNotFoundError:  # 점검 스크립트에서 FileNotFoundError을 받아 처리한다
        return None  # 점검 스크립트 결과가 없음을 반환한다
    except (OSError, ValueError):  # 점검 스크립트에서 OSError, ValueError을 받아 처리한다
        raise AuditUnavailable("CCE에 적용한 Git 브랜치 설정을 읽지 못했습니다.") from None  # 점검 스크립트의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    return selected if selected.base_revision == base_revision else None  # 점검 스크립트의 조건 충족 여부를 반환한다


def publish_source(repo: Path, source: BranchSource):  # 점검 스크립트에서 원본을 게시한다
    try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
        with NamedTemporaryFile(dir=repo, prefix=".albatross-audit-source-", delete=False) as pending:  # 점검 스크립트 처리 후 자원을 정리할 수 있게 범위를 정한다
            temporary = Path(pending.name)  # Path 호출 결과를 temporary 값으로 사용한다
            try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
                pending.write(source.model_dump_json().encode("utf-8"))  # 대기 중인을 기록한다
                pending.flush()  # 점검 스크립트에서 flush을 호출한다
                os.fsync(pending.fileno())  # 점검 스크립트에서 fsync를 호출한다
                pending.close()  # 대기 중인을 닫는다
                temporary.replace(repo / ACTIVE_SOURCE)  # 점검 스크립트에서 replace를 호출한다
            finally:  # 점검 스크립트 성공 여부와 관계없이 마무리한다
                temporary.unlink(missing_ok=True)  # 처리에 사용한 temporary 파일을 삭제한다
    except OSError:  # 점검 스크립트에서 OSError을 받아 처리한다
        raise AuditUnavailable("CCE에 적용할 Git 브랜치 설정을 저장하지 못했습니다.") from None  # 점검 스크립트의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


@contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
def source_lock(repo: Path, *, exclusive: bool):  # 저장소, exclusive를 받아 점검 스크립트의 source_lock 작업을 처리한다
    import fcntl  # 점검 스크립트에 필요한 fcntl 모듈을 불러온다

    try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
        handle = (repo / ".albatross-audit-source.lock").open("ab")  # 점검 스크립트의 handle를 정한다
    except OSError:  # 점검 스크립트에서 OSError을 받아 처리한다
        raise AuditUnavailable("CCE Git 저장소의 쓰기 권한을 확인하세요.") from None  # 점검 스크립트의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    with handle:  # 점검 스크립트 처리 후 자원을 정리할 수 있게 범위를 정한다
        operation = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH  # 조건에 맞춰 operation을 선택한다
        try:  # 점검 스크립트 작업 중 발생할 예외를 이 범위에서 처리한다
            fcntl.flock(handle, operation | fcntl.LOCK_NB)  # 점검 스크립트에서 flock을 호출한다
        except BlockingIOError:  # 점검 스크립트에서 BlockingIOError을 받아 처리한다
            raise AuditSourceBusy("다른 CCE 작업이 Git 버전을 사용 중입니다. 잠시 후 다시 시도하세요.") from None  # 점검 스크립트의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        yield  # 점검 스크립트 결과를 하나씩 넘기고 다음 호출을 기다린다
