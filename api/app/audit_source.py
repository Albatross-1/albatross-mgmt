"""Discover Git branches and persist the CCE revision shared by the API and worker."""

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile, gettempdir
from typing import Literal

from pydantic import BaseModel

from .audit_models import CceScope, Revision


class AuditUnavailable(Exception):
    pass


class AuditSourceBusy(AuditUnavailable):
    pass


class AuditScriptsUnavailable(AuditUnavailable):
    pass


RepositoryId = Literal["unix", "web", "dbms"]
BRANCH_PREFIX = "refs/heads/"
ACTIVE_SOURCE = ".albatross-audit-repositories.json"
RELEASE_BUNDLE = Path("/opt/albatross/image-deploy/cce-audit.bundle")
RELEASE_BUNDLE_REF = "refs/heads/albatross-cce-release"
PUBLIC_GIT_OPTIONS = ("-c", "credential.helper=", "-c", "http.extraHeader=")


@dataclass(frozen=True)
class CceRepository:
    name: str
    scope: CceScope
    directory: str
    prefix: str

    @property
    def remote(self) -> str:
        return f"https://github.com/Albatross-1/{self.name}.git"


REPOSITORIES: dict[RepositoryId, CceRepository] = {
    "unix": CceRepository("CCE-UNIX", "linux", "unix", "U"),
    "web": CceRepository("CCE-WEB", "nginx", "web", "WEB"),
    "dbms": CceRepository("CCE-DBMS", "postgresql", "db", "D"),
}


@dataclass(frozen=True)
class BranchIndex:
    status: Literal["disabled", "ready", "unavailable"] = "disabled"
    revisions: dict[str, str] = field(default_factory=dict)


class RepositorySelection(BaseModel):
    branch: str
    revision: Revision


class BranchSource(BaseModel):
    revision: Revision
    base_revision: Revision
    selections: dict[RepositoryId, RepositorySelection]


def audit_git(repo: Path, *args, timeout: int = 10, data: bytes | None = None, env: dict | None = None) -> bytes:
    try:
        return subprocess.run(
            ["git", "-c", f"safe.directory={repo}", "-C", str(repo), *args],
            capture_output=True, stdin=subprocess.DEVNULL if data is None else None, input=data, timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise AuditUnavailable("설정한 Git 저장소 또는 고정 커밋을 확인하세요.") from None


@lru_cache(maxsize=1)
def bundled_revision(bundle: Path) -> str:
    listing = audit_git(bundle.parent, "bundle", "list-heads", str(bundle), RELEASE_BUNDLE_REF)
    revision, _, ref = listing.strip().partition(b" ")
    if not re.fullmatch(rb"[0-9a-f]{40}", revision) or ref != RELEASE_BUNDLE_REF.encode("ascii"):
        raise AuditUnavailable("릴리스에 포함된 CCE 점검 소스를 확인하세요.")
    return revision.decode("ascii")


def audit_base_revision() -> str | None:
    explicit = os.getenv("MGMT_AUDIT_REVISION", "").strip()
    return explicit or (bundled_revision(RELEASE_BUNDLE) if RELEASE_BUNDLE.is_file() else None)


def seed_bundled_source():
    repo_setting = os.getenv("MGMT_AUDIT_REPO", "").strip()
    if not repo_setting or os.getenv("MGMT_AUDIT_REVISION", "").strip() or not RELEASE_BUNDLE.is_file():
        return
    repo = Path(repo_setting).resolve()
    revision = bundled_revision(RELEASE_BUNDLE)
    with source_lock(repo, exclusive=True):
        if not (repo / ".git").exists() and not ((repo / "HEAD").is_file() and (repo / "objects").is_dir()):
            audit_git(repo, "init", "--quiet")
        pinned = f"refs/albatross/audit-releases/{revision}"
        try:
            audit_git(repo, "cat-file", "-e", f"{pinned}^{{commit}}")
        except AuditUnavailable:
            audit_git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "--",
                      str(RELEASE_BUNDLE), f"{RELEASE_BUNDLE_REF}:{pinned}", timeout=25)


def external_repositories_enabled() -> bool:
    return os.getenv("MGMT_AUDIT_EXTERNAL_REPOSITORIES") == "1"


def repository_branches(repository: CceRepository) -> BranchIndex:
    try:
        listing = subprocess.run(
            ["git", *PUBLIC_GIT_OPTIONS, "ls-remote", "--heads", "--refs", "--", repository.remote],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=8, check=True,
            cwd=gettempdir(), env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        ).stdout.decode("utf-8")
        revisions = {}
        for line in listing.splitlines():
            revision, _, ref = line.partition("\t")
            if re.fullmatch(r"[0-9a-f]{40}", revision) and ref.startswith(BRANCH_PREFIX):
                revisions[ref[len(BRANCH_PREFIX):]] = revision
        return BranchIndex("ready", revisions)
    except (OSError, ValueError, subprocess.SubprocessError):
        return BranchIndex("unavailable")


def discover_branches() -> dict[RepositoryId, BranchIndex]:
    if not external_repositories_enabled():
        return {}
    with ThreadPoolExecutor(max_workers=len(REPOSITORIES)) as executor:
        return dict(zip(REPOSITORIES, executor.map(repository_branches, REPOSITORIES.values()), strict=True))


def active_source(repo: Path, base_revision: str) -> BranchSource | None:
    if not external_repositories_enabled():
        return None
    try:
        selected = BranchSource.model_validate_json((repo / ACTIVE_SOURCE).read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise AuditUnavailable("CCE에 적용한 Git 브랜치 설정을 읽지 못했습니다.") from None
    return selected if selected.base_revision == base_revision else None


def publish_source(repo: Path, source: BranchSource):
    try:
        with NamedTemporaryFile(dir=repo, prefix=".albatross-audit-source-", delete=False) as pending:
            temporary = Path(pending.name)
            try:
                pending.write(source.model_dump_json().encode("utf-8"))
                pending.flush()
                os.fsync(pending.fileno())
                pending.close()
                temporary.replace(repo / ACTIVE_SOURCE)
            finally:
                temporary.unlink(missing_ok=True)
    except OSError:
        raise AuditUnavailable("CCE에 적용할 Git 브랜치 설정을 저장하지 못했습니다.") from None


@contextmanager
def source_lock(repo: Path, *, exclusive: bool):
    import fcntl

    try:
        handle = (repo / ".albatross-audit-source.lock").open("ab")
    except OSError:
        raise AuditUnavailable("CCE Git 저장소의 쓰기 권한을 확인하세요.") from None
    with handle:
        operation = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        try:
            fcntl.flock(handle, operation | fcntl.LOCK_NB)
        except BlockingIOError:
            raise AuditSourceBusy("다른 CCE 작업이 Git 버전을 사용 중입니다. 잠시 후 다시 시도하세요.") from None
        yield
