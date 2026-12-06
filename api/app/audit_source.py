"""Discover Git branches and persist the CCE revision shared by the API and worker."""

import json
import os
import re
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel

from .audit_models import Revision


class AuditUnavailable(Exception):
    pass


class AuditSourceBusy(AuditUnavailable):
    pass


BRANCH_REMOTE_ENV = "MGMT_AUDIT_BRANCH_REMOTE"
BRANCH_PREFIX = "refs/heads/"
ACTIVE_SOURCE = ".albatross-audit-source.json"


@dataclass(frozen=True)
class BranchIndex:
    status: Literal["disabled", "ready", "unavailable"] = "disabled"
    branches: tuple[str, ...] = ()


class BranchSource(BaseModel):
    remote: str
    branch: str
    revision: Revision
    base_revision: Revision


def configured_remote() -> str | None:
    remote = os.getenv(BRANCH_REMOTE_ENV, "").strip()
    if not remote:
        return None
    try:
        url = urlsplit(remote)
    except ValueError:
        raise AuditUnavailable("CCE Git 저장소 주소를 확인하세요.") from None
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or not url.path.strip("/") or url.query or url.fragment or any(char.isspace() for char in remote)):
        raise AuditUnavailable("CCE Git 저장소 주소를 확인하세요.")
    return remote


def discover_branches() -> BranchIndex:
    try:
        remote = configured_remote()
        if remote is None:
            return BranchIndex()
        listing = subprocess.run(
            ["git", "ls-remote", "--heads", "--refs", "--", remote],
            capture_output=True, stdin=subprocess.DEVNULL, timeout=8, check=True,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        ).stdout.decode("utf-8")
        branches = set()
        for line in listing.splitlines():
            revision, _, ref = line.partition("\t")
            if re.fullmatch(r"[0-9a-f]{40}", revision) and ref.startswith(BRANCH_PREFIX):
                branches.add(ref[len(BRANCH_PREFIX):])
        return BranchIndex("ready", tuple(sorted(branches)))
    except (AuditUnavailable, OSError, ValueError, subprocess.SubprocessError):
        return BranchIndex("unavailable")


def active_source(repo: Path, base_revision: str) -> BranchSource | None:
    remote = configured_remote()
    if remote is None:
        return None
    try:
        selected = BranchSource.model_validate_json((repo / ACTIVE_SOURCE).read_bytes())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise AuditUnavailable("CCE에 적용한 Git 브랜치 설정을 읽지 못했습니다.") from None
    return selected if (selected.remote, selected.base_revision) == (remote, base_revision) else None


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
