"""Discover Git branches and persist the CCE revision shared by the API and worker."""

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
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
    branches: tuple[str, ...] = ()


class RepositorySelection(BaseModel):
    branch: str
    revision: Revision


class BranchSource(BaseModel):
    revision: Revision
    base_revision: Revision
    selections: dict[RepositoryId, RepositorySelection]


def external_repositories_enabled() -> bool:
    return os.getenv("MGMT_AUDIT_EXTERNAL_REPOSITORIES") == "1"


def repository_branches(repository: CceRepository) -> BranchIndex:
    try:
        listing = subprocess.run(
            ["git", "ls-remote", "--heads", "--refs", "--", repository.remote],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=8, check=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        ).stdout.decode("utf-8")
        branches = set()
        for line in listing.splitlines():
            revision, _, ref = line.partition("\t")
            if re.fullmatch(r"[0-9a-f]{40}", revision) and ref.startswith(BRANCH_PREFIX):
                branches.add(ref[len(BRANCH_PREFIX):])
        return BranchIndex("ready", tuple(sorted(branches)))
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
