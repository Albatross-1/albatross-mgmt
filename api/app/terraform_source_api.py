"""Read and save Terraform source in the same checkout used for configuration plans."""

import os
import re
import secrets
import stat
from contextlib import ExitStack
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .core.http import no_cache
from .terraform_api import reserve, runner_and_store, same_origin
from .terraform_configurations import CONFIGURATION_ID, ROOT_FILES
from .terraform_execution import ExecutionError, TerraformExecutor

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform/source", dependencies=[Depends(no_cache)])
MAX_TREE_DEPTH = 12
MAX_TREE_ENTRIES = 8192
MAX_TREE_FILES = 256
MAX_TREE_BYTES = 2 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024
SOURCE_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class SourceSave(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    configuration_id: str = Field(pattern=CONFIGURATION_ID)
    path: str = Field(max_length=1024)
    content: str = Field(max_length=MAX_FILE_BYTES)
    create: bool


class SourceFile(BaseModel):
    path: str
    content: str
    editable: bool


class TerraformSource(BaseModel):
    status: Literal["ready", "empty", "unavailable"]
    configuration_id: str
    files: list[SourceFile] = Field(default_factory=list)
    writable: bool = False
    error: str | None = None


MESSAGES = {
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",
    "source_unavailable": "Terraform 구성 폴더와 파일을 확인하세요.",
    "source_invalid_path": "구성 폴더 안의 .tf 또는 .tf.json 경로를 입력하세요.",
    "source_read_only": "이 구성은 웹에서 저장할 수 없습니다.",
    "source_file_exists": "같은 경로에 파일이 있습니다.",
    "source_file_missing": "저장할 파일 또는 상위 폴더를 찾을 수 없습니다.",
    "source_too_large": "Terraform 파일 또는 구성 폴더의 크기 제한을 초과했습니다.",
}


def source_error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": MESSAGES[code]},
                         headers={"Cache-Control": "no-store"})


def source_path(path: str) -> list[str] | None:
    parts = path.split("/")
    if (len(parts) <= MAX_TREE_DEPTH + 1 and all(SOURCE_PART.fullmatch(part) for part in parts)
            and parts[-1].endswith(ROOT_FILES)
            and not any(".tfstate" in part or part == "terraform.tfstate.d" for part in parts)):
        return parts
    return None


def plain_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def raise_walk_error(error: OSError):
    raise error


def local_files(root: Path, *, writable: bool) -> list[SourceFile]:
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Invalid registered source path")
    entries_seen = 0
    total_bytes = 0
    files = []
    for directory, children, names, directory_fd in os.fwalk(root, onerror=raise_walk_error, follow_symlinks=False):
        relative = Path(directory).relative_to(root)
        entries_seen += len(children) + len(names)
        if entries_seen > MAX_TREE_ENTRIES:
            raise ValueError("Terraform source tree has too many entries")
        children[:] = [child for child in children
                       if len(relative.parts) < MAX_TREE_DEPTH and SOURCE_PART.fullmatch(child)
                       and ".tfstate" not in child]
        for name in names:
            path = (relative / name).as_posix()
            if not source_path(path) or not plain_file(os.stat(name, dir_fd=directory_fd, follow_symlinks=False)):
                continue
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
            with os.fdopen(fd, "rb") as source:
                if not plain_file(os.fstat(source.fileno())):
                    raise ValueError("An original source file is not a regular file")
                data = source.read(MAX_FILE_BYTES + 1)
            total_bytes += len(data)
            if len(files) >= MAX_TREE_FILES or len(data) > MAX_FILE_BYTES or total_bytes > MAX_TREE_BYTES:
                raise ValueError("Terraform source tree is too large")
            files.append(SourceFile(path=path, content=data.decode("utf-8"), editable=writable))
    return sorted(files, key=lambda item: item.path)


def selected_root(runner: TerraformExecutor, name: str) -> tuple[Path, bool]:
    try:
        root = runner.resolve_configuration(name)
    except ExecutionError as exc:
        code = "configuration_not_found" if exc.code == "configuration_not_found" else "source_unavailable"
        raise source_error(404 if code == "configuration_not_found" else 503, code) from None
    return (root or runner.root), root is not None


def source_snapshot(root: Path, name: str, *, writable: bool) -> TerraformSource:
    try:
        files = local_files(root, writable=writable)
    except (OSError, RuntimeError, ValueError):
        return TerraformSource(status="unavailable", configuration_id=name, error="source_unavailable")
    return TerraformSource(status="ready" if files else "empty", configuration_id=name, files=files, writable=writable)


def save_file(root: Path, parts: list[str], data: bytes, *, create: bool):
    with ExitStack() as opened:
        # Walk from the mount root using directory descriptors so links in any directory cannot redirect a write.
        directory = os.open(root.anchor, DIRECTORY_FLAGS)
        opened.callback(os.close, directory)
        for segment in (*root.parts[1:], *parts[:-1]):
            directory = os.open(segment, DIRECTORY_FLAGS, dir_fd=directory)
            opened.callback(os.close, directory)
        name = parts[-1]
        temporary = ".albatross-source-" + secrets.token_hex(16)
        try:
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            info = None
        if info is not None:
            if not plain_file(info):
                raise source_error(400, "source_invalid_path")
            if create:
                raise source_error(409, "source_file_exists")
        elif not create:
            raise source_error(404, "source_file_missing")

        mode = stat.S_IMODE(info.st_mode) & 0o777 if info else 0o644
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=directory)
        try:
            with os.fdopen(fd, "wb") as pending:
                pending.write(data)
                pending.flush()
                os.fsync(pending.fileno())
            if create:
                os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            else:
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            _remove_pending(directory, temporary)


def _remove_pending(directory: int, temporary: str):
    try:
        os.unlink(temporary, dir_fd=directory)
    except FileNotFoundError:
        pass


@router.get("", response_model=TerraformSource)
def terraform_source(stack_id: str, configuration_id: str | None = Query(None, pattern=CONFIGURATION_ID)):
    runner, _ = runner_and_store(stack_id)
    name = configuration_id or runner.configurations()["active_configuration_id"]
    root, writable = selected_root(runner, name)
    return source_snapshot(root, name, writable=writable)


@router.put("", response_model=TerraformSource, dependencies=[Depends(same_origin)])
def save_source(stack_id: str, body: SourceSave):
    parts = source_path(body.path)
    if parts is None:
        raise source_error(400, "source_invalid_path")
    try:
        data = body.content.encode("utf-8")
    except UnicodeError:
        raise source_error(400, "source_invalid_path") from None
    if len(data) > MAX_FILE_BYTES:
        raise source_error(400, "source_too_large")

    runner, store = runner_and_store(stack_id)
    with reserve(runner, store):
        root, writable = selected_root(runner, body.configuration_id)
        if not writable:
            raise source_error(409, "source_read_only")
        snapshot = source_snapshot(root, body.configuration_id, writable=True)
        if snapshot.status == "unavailable":
            raise source_error(503, "source_unavailable")
        remaining = [item for item in snapshot.files if item.path != body.path]
        if len(remaining) >= MAX_TREE_FILES or sum(
            len(item.content.encode("utf-8")) for item in remaining
        ) + len(data) > MAX_TREE_BYTES:
            raise source_error(400, "source_too_large")
        try:
            save_file(root, parts, data, create=body.create)
        except FileExistsError:
            raise source_error(409, "source_file_exists") from None
        except FileNotFoundError:
            raise source_error(404, "source_file_missing") from None
        except NotADirectoryError:
            raise source_error(400, "source_invalid_path") from None
        except OSError:
            raise source_error(503, "source_unavailable") from None
        snapshot.status = "ready"
        snapshot.files = sorted(
            [*remaining, SourceFile(path=body.path, content=body.content, editable=True)], key=lambda item: item.path,
        )
        return snapshot
