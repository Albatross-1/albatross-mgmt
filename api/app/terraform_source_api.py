import json
import os
import re
import socket
import stat
import subprocess
import sys
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from .stacks import selected_stack
from .terraform_api import no_cache, same_origin
from .terraform_configurations import CONFIGURATION_ID
from .terraform_execution import ExecutionError, TerraformExecutor, json_digest, load_runner, write_runtime_json
from .terraform_source_protocol import (
    MAX_FILES, MAX_FILE_BYTES, MAX_MESSAGE_BYTES, MAX_RESPONSE_BYTES, PREVIEW_OVERRIDE,
    SOCKET_TIMEOUT, TF_NAME, validate_source_files,
)

if sys.platform == "linux":
    import fcntl


router = APIRouter(prefix="/api/stacks/{stack_id}/terraform/source", dependencies=[Depends(no_cache)])
APPROVED_REMOTE = "https://github.com/Albatross-1/albatross-mgmt.git"
PLAN_TTL = timedelta(minutes=15)
SOCKET_ENV = "MGMT_TERRAFORM_SOURCE_SOCKET"
GIT_TOKEN_ENV = "MGMT_TERRAFORM_SOURCE_GIT_TOKEN_FILE"
MAX_TREE_DEPTH = 12
MAX_TREE_ENTRIES = 8192
MAX_TREE_FILES = 256
MAX_TREE_BYTES = 2 * 1024 * 1024
SOURCE_DIRECTORY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")
ASKPASS_BODY = '''
import os
import sys

prompt = sys.argv[1]
if prompt == "Username for 'https://github.com': ":
    print("x-access-token")
elif prompt == "Password for 'https://x-access-token@github.com': ":
    with open(os.environ["MGMT_TERRAFORM_SOURCE_GIT_TOKEN_FILE"], "rb") as token_file:
        token = token_file.read(4097).strip()
    if not 0 < len(token) <= 4096 or not all(33 <= char <= 126 for char in token):
        sys.exit(1)
    print(token.decode("ascii"))
else:
    sys.exit(1)
'''


class SourceDraftFile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str
    content: str


class SourceFile(SourceDraftFile):
    editable: bool = True


class TerraformSource(BaseModel):
    status: Literal["ready", "empty", "unavailable"]
    configuration_id: str | None = None
    revision: str | None = None
    files: list[SourceFile] = Field(default_factory=list)
    preview_enabled: bool = False
    error: str | None = None


class SourcePlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    configuration_id: str | None = Field(default=None, pattern=CONFIGURATION_ID)
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    files: list[SourceDraftFile] = Field(default_factory=list, max_length=MAX_FILES)

    @model_validator(mode="after")
    def validate_draft_files(self):
        if self.files:
            validate_source_files([item.model_dump() for item in self.files])
        return self


class SourceDiagnostic(BaseModel):
    severity: Literal["error", "warning"]
    summary: str = Field(max_length=4096)
    detail: str = Field(max_length=65536)
    file: str | None = Field(default=None, max_length=256)
    line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)


class WorkerResult(BaseModel):
    status: Literal["ready", "failed"]
    stdout: str = Field(default="", max_length=MAX_MESSAGE_BYTES // 4)
    stderr: str = Field(default="", max_length=MAX_MESSAGE_BYTES // 4)
    diagnostics: list[SourceDiagnostic] = Field(default_factory=list, max_length=100)
    error: str | None = None


class SourcePlan(BaseModel):
    plan_id: UUID
    configuration_id: str | None = None
    status: Literal["planning", "ready", "failed"]
    stdout: str = ""
    stderr: str = ""
    diagnostics: list[SourceDiagnostic] = Field(default_factory=list)
    error: str | None = None
    expires_at: AwareDatetime
    mode: Literal["isolated_preview"] = "isolated_preview"


def source_error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code}, headers={"Cache-Control": "no-store"})


def source_runner(stack_id: str) -> TerraformExecutor:
    stack = selected_stack(stack_id)
    if os.getenv("MGMT_ENV") != "prod" or not stack:
        raise source_error(404, "source_unavailable")
    try:
        return load_runner(stack)
    except (ExecutionError, OSError, ValueError, TypeError) as exc:
        raise source_error(503, exc.code if isinstance(exc, ExecutionError) else "source_unavailable") from None


def source_path(path: str) -> bool:
    *directories, name = path.split("/")
    if len(directories) > MAX_TREE_DEPTH or not all(SOURCE_DIRECTORY.fullmatch(part) for part in directories):
        return False
    if not name.startswith(".") and name.endswith((".tf", ".tf.json")):
        if not TF_NAME.fullmatch(name) or (not directories and name == PREVIEW_OVERRIDE):
            raise ValueError("Invalid Terraform source name")
        return True
    return False


class SourceTree:
    def __init__(self):
        self.files: list[SourceFile] = []
        self.total_bytes = 0

    def append(self, path: str, data: bytes):
        if (len(self.files) >= MAX_TREE_FILES or len(data) > MAX_FILE_BYTES
                or self.total_bytes + len(data) > MAX_TREE_BYTES):
            raise ValueError("Terraform source tree is too large")
        self.files.append(SourceFile(path=path, content=data.decode("utf-8"), editable="/" not in path))
        self.total_bytes += len(data)


def raise_walk_error(error: OSError):
    raise error


def local_files(root: Path) -> list[SourceFile]:
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Invalid registered source path")
    tree = SourceTree()
    entries_seen = 0
    for directory, children, names, directory_fd in os.fwalk(root, onerror=raise_walk_error, follow_symlinks=False):
        relative = Path(directory).relative_to(root)
        entries_seen += len(children) + len(names)
        if entries_seen > MAX_TREE_ENTRIES:
            raise ValueError("Terraform source tree has too many entries")
        if len(relative.parts) < MAX_TREE_DEPTH:
            children[:] = [child for child in children if SOURCE_DIRECTORY.fullmatch(child)]
        else:
            children.clear()
        for name in names:
            path = (relative / name).as_posix()
            if not source_path(path):
                continue
            if relative.parts and not stat.S_ISREG(os.stat(name, dir_fd=directory_fd, follow_symlinks=False).st_mode):
                continue
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                    raise ValueError("An original source file is not a regular file")
                tree.append(path, source.read(MAX_FILE_BYTES + 1))
    return tree.files


def git_operation(directory: Path, *arguments: str) -> bytes:
    environment = {"PATH": os.defpath, "HOME": str(directory), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
                   "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "https", "GIT_LFS_SKIP_SMUDGE": "1"}
    token_file = os.getenv(GIT_TOKEN_ENV)
    if token_file:
        token_path = Path(token_file)
        if not token_path.is_absolute() or not token_path.is_file():
            raise ValueError("Invalid Git token file")
        helper = directory / "askpass"
        if not helper.exists():
            helper.write_text(f"#!{sys.executable}\n{ASKPASS_BODY}", encoding="utf-8")
            helper.chmod(0o700)
        environment.update(GIT_ASKPASS=str(helper), **{GIT_TOKEN_ENV: token_file})
    return subprocess.run(("git", "-C", str(directory), "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=",
                           "-c", "credential.useHttpPath=false", "-c", "http.followRedirects=false", *arguments),
                          env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          timeout=10, check=True).stdout


def remote_files(ref: str, stack_id: str) -> tuple[list[SourceFile], str | None]:
    prefix = f"terraform/{stack_id}/"
    with TemporaryDirectory(prefix="terraform-source-git-") as scratch:
        directory = Path(scratch)
        try:
            git_operation(directory, "check-ref-format", ref)
            raw = git_operation(directory, "ls-remote", "--refs", APPROVED_REMOTE)
            refs = dict(line.split("\t", 1)[::-1] for line in raw.decode("utf-8").splitlines())
            if not refs:
                return [], "source_remote_empty"
            if ref not in refs:
                return [], "source_ref_missing"
            git_operation(directory, "init", "--quiet")
            git_operation(directory, "fetch", "--quiet", "--depth=1", "--no-tags", APPROVED_REMOTE, ref)
            if git_operation(directory, "rev-parse", "FETCH_HEAD").decode("ascii").strip() != refs[ref]:
                return [], "source_ref_changed"
            tree = SourceTree()
            entries = git_operation(directory, "ls-tree", "-r", "-l", "-z", "--full-tree", "FETCH_HEAD", "--", prefix).split(b"\0")
            if len(entries) > MAX_TREE_ENTRIES + 1:
                raise ValueError("Terraform remote source tree has too many entries")
            for entry in entries:
                if not entry:
                    continue
                header, encoded_name = entry.split(b"\t", 1)
                path = encoded_name.decode("utf-8", errors="surrogateescape")
                if not path.startswith(prefix):
                    continue
                name = path.removeprefix(prefix)
                if not source_path(name):
                    continue
                mode, kind, object_id, size = header.decode("ascii").split()
                if mode not in {"100644", "100755"} or kind != "blob":
                    if "/" in name:
                        continue
                    raise ValueError("Invalid remote source")
                if int(size) > MAX_FILE_BYTES:
                    raise ValueError("Remote source file too large")
                tree.append(name, git_operation(directory, "cat-file", "blob", object_id))
            return tree.files, None if tree.files else "source_remote_empty"
        except (OSError, subprocess.SubprocessError, ValueError):
            return [], "source_remote_unavailable"


def read_source(runner: TerraformExecutor, configuration_id: str | None = None) -> TerraformSource:
    preview_enabled = bool(os.getenv(SOCKET_ENV))
    try:
        root = runner.resolve_configuration(configuration_id) if configuration_id is not None else None
    except ExecutionError as exc:
        raise source_error(404 if exc.code == "configuration_not_found" else 503, exc.code) from None
    try:
        files = local_files(root if root is not None else runner.root)
        if not files:
            if configuration_id is not None:
                return TerraformSource(status="empty", configuration_id=configuration_id)
            ref = runner.target.source_git_ref
            if not ref:
                return TerraformSource(status="empty", error="source_remote_unconfigured")
            files, error = remote_files(ref, runner.target.stack_id)
            if not files:
                status = "unavailable" if error in {"source_remote_unavailable", "source_ref_changed"} else "empty"
                return TerraformSource(status=status, error=error)
        files.sort(key=lambda item: item.path)
        payload = [item.model_dump(exclude={"editable"}) for item in files if item.editable]
        if not payload:
            return TerraformSource(status="ready", files=files, configuration_id=configuration_id)
        validate_source_files(payload)
        revision = {
            "stack": runner.target.stack_id, "lineage": str(runner.target.lineage), "files": payload,
        }
        if configuration_id is not None:
            revision["configuration_id"] = configuration_id
        return TerraformSource(status="ready", configuration_id=configuration_id, preview_enabled=preview_enabled,
                               files=files, revision=json_digest(revision))
    except (OSError, RuntimeError, ValueError):
        return TerraformSource(status="unavailable", configuration_id=configuration_id, error="source_unavailable")


def preview_lock(path: Path):
    if sys.platform != "linux":
        raise OSError("Preview locking requires Linux")
    lock = path.open("a+b")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise source_error(409, "source_plan_busy") from None
    except OSError:
        lock.close()
        raise
    return lock


def preview_result(socket_path: str, stack_id: str, files: list[dict]) -> WorkerResult:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(SOCKET_TIMEOUT)
        connection.connect(socket_path)
        request = json.dumps({"stack_id": stack_id, "files": files}, ensure_ascii=False).encode("utf-8")
        if len(request) >= MAX_MESSAGE_BYTES:
            raise ValueError("Preview request is too large")
        connection.sendall(request + b"\n")
        connection.shutdown(socket.SHUT_WR)
        with connection.makefile("rb") as stream:
            response = stream.readline(MAX_RESPONSE_BYTES + 1)
        if not response.endswith(b"\n") or len(response) > MAX_RESPONSE_BYTES:
            raise ValueError("Invalid preview response")
        return WorkerResult.model_validate_json(response)


def execute_preview(lock, destination: Path, started: SourcePlan, socket_path: str, stack_id: str, files: list[dict]):
    with lock:
        try:
            updated = preview_result(socket_path, stack_id, files)
        except (OSError, ValueError):
            updated = WorkerResult(status="failed", error="source_worker_unavailable")
        result = SourcePlan(plan_id=started.plan_id, configuration_id=started.configuration_id,
                            expires_at=started.expires_at, **updated.model_dump())
        write_runtime_json(destination, result.model_dump(mode="json"))


@router.get("", response_model=TerraformSource)
def get_source(stack_id: str, configuration_id: str | None = Query(None, pattern=CONFIGURATION_ID)):
    return read_source(source_runner(stack_id), configuration_id)


@router.post("/plans", response_model=SourcePlan, status_code=202, dependencies=[Depends(same_origin)])
def start_source_plan(stack_id: str, body: SourcePlanRequest, background: BackgroundTasks):
    runner = source_runner(stack_id)
    socket_path = os.getenv(SOCKET_ENV)
    if not socket_path:
        raise source_error(503, "source_worker_unconfigured")
    locks = ExitStack()
    try:
        locks.enter_context(preview_lock(runner.runtime / "source-preview.lock"))
        original = read_source(runner, body.configuration_id)
        if original.status != "ready":
            raise source_error(404 if original.status == "empty" else 503, original.error or "source_unavailable")
        if original.revision != body.revision:
            raise source_error(409, "source_revision_conflict")
        files = {item.path: SourceDraftFile(path=item.path, content=item.content) for item in original.files if item.editable}
        for item in body.files:
            if item.path not in files:
                raise source_error(422, "source_file_not_registered")
            files[item.path] = item
        draft = [item.model_dump() for item in files.values()]
        try:
            validate_source_files(draft)
        except ValueError:
            raise source_error(422, "source_draft_too_large") from None
        locks.enter_context(preview_lock(runner.runtime.parent / "source-worker.lock"))
        started = SourcePlan(plan_id=uuid4(), configuration_id=body.configuration_id,
                             status="planning", expires_at=datetime.now(UTC) + PLAN_TTL)
        destination = runner.runtime / "source-preview.json"
        write_runtime_json(destination, started.model_dump(mode="json"))
        background.add_task(execute_preview, locks, destination, started, socket_path, runner.target.stack_id, draft)
        return started
    except OSError:
        locks.close()
        raise source_error(503, "source_preview_unavailable") from None
    except BaseException:
        locks.close()
        raise


def read_preview(destination: Path, plan_id: UUID, configuration_id: str | None) -> SourcePlan:
    try:
        plan = SourcePlan.model_validate_json(destination.read_bytes())
    except FileNotFoundError:
        raise source_error(404, "source_plan_not_found") from None
    if plan.plan_id != plan_id or plan.configuration_id != configuration_id:
        raise source_error(404, "source_plan_not_found")
    if plan.expires_at <= datetime.now(UTC):
        raise source_error(410, "source_plan_expired")
    return plan


@router.get("/plans/{plan_id}", response_model=SourcePlan)
def source_plan(stack_id: str, plan_id: UUID, configuration_id: str | None = Query(None, pattern=CONFIGURATION_ID)):
    runner = source_runner(stack_id)
    destination = runner.runtime / "source-preview.json"
    try:
        result = read_preview(destination, plan_id, configuration_id)
        if result.status != "planning":
            return result
        try:
            lock = preview_lock(runner.runtime / "source-preview.lock")
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            return result
        with lock:
            result = read_preview(destination, plan_id, configuration_id)
            if result.status == "planning":
                result.status, result.error = "failed", "source_plan_interrupted"
                write_runtime_json(destination, result.model_dump(mode="json"))
            return result
    except (OSError, ValueError):
        raise source_error(503, "source_preview_unavailable") from None
