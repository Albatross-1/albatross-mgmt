"""Read and save Terraform source in the same checkout used for configuration plans."""  # Terraform 파일 편집의 용도와 사용 조건을 설명한다

import os  # Terraform 파일 편집에 필요한 os 모듈을 불러온다
import secrets  # Terraform 파일 편집에 필요한 secrets 모듈을 불러온다
import stat  # Terraform 파일 편집에 필요한 stat 모듈을 불러온다
from contextlib import ExitStack  # contextlib에서 ExitStack을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from fastapi import APIRouter, Depends, HTTPException, Query  # fastapi에서 APIRouter 등 4개 이름을 가져온다
from pydantic import BaseModel, ConfigDict, Field  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .core.http import no_cache  # core.http에서 no_cache를 가져온다
from .terraform_api import reserve, runner_and_store, same_origin  # terraform_api에서 reserve 등 3개 이름을 가져온다
from .terraform_source_policy import generated_directory
from .terraform.editor_policy import MAX_PATH, protected_content, source_path
from .terraform_configurations import (
    CONFIGURATION_ID, DEFAULT, PERSISTENT_DIRECTORY, WORKTREE, ConfigurationChoice, catalog_source,
)  # 실행기와 같은 구성 ID 형식을 쓴다
from .terraform_execution import ExecutionError, TerraformExecutor  # terraform_execution에서 ExecutionError, TerraformExecutor을 가져온다

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform/source", dependencies=[Depends(no_cache)])  # Terraform 파일 편집 요청을 묶을 라우터를 만든다
MAX_TREE_ENTRIES = 8192  # Terraform 파일 편집의 MAX_TREE_ENTRIES을 정한다
MAX_TREE_FILES = 256  # Terraform 파일 편집의 MAX_TREE_FILES을 정한다
MAX_TREE_BYTES = 2 * 1024 * 1024  # Terraform 파일 편집의 MAX_TREE_BYTES을 정한다
MAX_FILE_BYTES = 256 * 1024  # Terraform 파일 편집의 MAX_FILE_BYTES을 정한다
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW  # Terraform 파일 편집의 DIRECTORY_FLAGS을 정한다


class SourceRootCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    configuration_id: str = Field(pattern=CONFIGURATION_ID)


class SourceSave(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 SourceSave를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    configuration_id: str = Field(pattern=CONFIGURATION_ID)  # Terraform 파일 편집에서 허용하는 입력 형식을 정규식으로 제한한다
    kind: Literal["file", "directory"] = "file"  # 기존 웹의 파일 저장 요청도 그대로 받는다.
    path: str = Field(max_length=MAX_PATH)  # 경로 필드의 허용값과 기본 동작을 지정한다
    content: str = Field(max_length=MAX_FILE_BYTES)  # 내용 필드의 허용값과 기본 동작을 지정한다
    create: bool  # create 필드의 자료형을 지정한다


class SourceFile(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 SourceFile를 검증할 기준을 정한다
    path: str  # 경로 필드의 자료형을 지정한다
    content: str  # 내용 필드의 자료형을 지정한다
    editable: bool  # editable 필드의 자료형을 지정한다


class TerraformSource(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 TerraformSource를 검증할 기준을 정한다
    status: Literal["ready", "empty", "unavailable"]  # 상태 필드의 자료형을 지정한다
    configuration_id: str  # 구성 ID 필드의 자료형을 지정한다
    directories: list[str] = Field(default_factory=list)  # 파일이 없는 폴더도 목록에 남긴다.
    files: list[SourceFile] = Field(default_factory=list)  # 파일 목록 필드의 허용값과 기본 동작을 지정한다
    writable: bool = False  # writable를 거짓으로 설정한다
    error: str | None = None  # 오류 값이 아직 없음을 나타낸다


MESSAGES = {
    "source_root_invalid": "예약된 이름이나 민감한 이름은 쓸 수 없습니다. 다른 폴더 이름을 입력하세요.",
    "source_root_locked": "이미 구성이 연결된 스택입니다. 새 스택에서 폴더를 만드세요.",  # Terraform 파일 편집의 MESSAGES을 정한다
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",  # configuration_not_found 값에 표시할 문구를 연결한다
    "source_unavailable": "Terraform 구성 폴더와 파일을 확인하세요.",  # source_unavailable 항목에 대응하는 값을 지정한다
    "source_invalid_path": "폴더 이름이나 파일 형식을 확인하세요. 숨김 경로와 민감한 파일은 저장할 수 없습니다.",  # 원본 유효하지 않은 경로 값에 표시할 문구를 연결한다
    "source_protected": "인증 정보나 상태 데이터가 포함된 파일은 웹에서 저장할 수 없습니다.",
    "source_read_only": "이 구성은 웹에서 저장할 수 없습니다.",  # source_read_only 값에 표시할 문구를 연결한다
    "source_file_exists": "같은 이름의 폴더나 파일이 있습니다.",  # source_file_exists 값에 표시할 문구를 연결한다
    "source_file_missing": "저장할 파일 또는 상위 폴더를 찾을 수 없습니다.",  # 원본 파일 누락된 값에 표시할 문구를 연결한다
    "source_too_large": "Terraform 파일 또는 구성 폴더의 크기 제한을 초과했습니다.",  # source_too_large 항목에 대응하는 값을 지정한다
}  # Terraform 파일 편집의 처리 범위를 닫는다


def source_error(status: int, code: str) -> HTTPException:  # Terraform 파일 편집의 source_error 결과를 HTTPException 형식으로 반환한다
    return HTTPException(status, detail={"code": code, "message": MESSAGES[code]},  # HTTPException 호출 결과를 반환한다
                         headers={"Cache-Control": "no-store"})  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def plain_file(info: os.stat_result) -> bool:  # Terraform 파일 편집에서 plain_file 조건을 판정한다
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1  # S_ISREG 호출 결과를 반환한다


def raise_walk_error(error: OSError):  # 오류를 받아 Terraform 파일 편집의 raise_walk_error 작업을 처리한다
    raise error  # Terraform 파일 편집에서 error을 호출부에 전달한다


def read_text(directory_fd: int, name: str) -> str | None:
    # 링크·바이너리·민감한 내용은 응답에 넣지 않고 같은 폴더의 다른 원본은 계속 읽는다.
    info = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
    if not plain_file(info) or info.st_size > MAX_FILE_BYTES:
        return None
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as source:
        if not plain_file(os.fstat(source.fileno())):
            return None
        data = source.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        return None
    try:
        content = data.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if protected_content(content) else content


def local_tree(root: Path, *, writable: bool) -> tuple[list[str], list[SourceFile], int]:
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("Invalid registered source path")
    entries_seen = total_bytes = 0
    directories, files = [], []
    for directory, children, names, directory_fd in os.fwalk(root, onerror=raise_walk_error, follow_symlinks=False):
        relative = Path(directory).relative_to(root)
        entries_seen += len(children) + len(names)
        if entries_seen > MAX_TREE_ENTRIES:
            raise ValueError("Terraform source tree has too many entries")
        # 실제로 방문한 폴더만 노출한다. 디렉터리 심볼릭 링크는 fwalk가 따라가지 않는다.
        if relative.parts:
            directories.append(relative.as_posix())
        children[:] = [name for name in children
                       if source_path((relative / name).as_posix(), directory=True)
                       and not generated_directory(Path(directory) / name)]
        for name in names:
            path = (relative / name).as_posix()
            if not source_path(path):
                continue
            content = read_text(directory_fd, name)
            if content is None:
                continue
            total_bytes += len(content.encode("utf-8"))
            if len(files) >= MAX_TREE_FILES or total_bytes > MAX_TREE_BYTES:
                raise ValueError("Terraform source tree is too large")
            files.append(SourceFile(path=path, content=content, editable=writable))
    return sorted(directories), sorted(files, key=lambda item: item.path), entries_seen


def selected_root(runner: TerraformExecutor, name: str) -> tuple[Path, bool]:  # Terraform 파일 편집의 selected_root 결과를 tuple[Path, bool] 형식으로 반환한다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        if runner.target.pending:
            # 첫 Plan과 같은 후보만 연다. 선택한 폴더를 스택에 등록하지 않는다.
            runner = runner.for_first_folder(name)
        root = runner.resolve_configuration(name)  # resolve_configuration 호출 결과를 루트 값으로 사용한다
    except ExecutionError as exc:  # Terraform 파일 편집에서 ExecutionError을 받아 처리한다
        code = "configuration_not_found" if exc.code == "configuration_not_found" else "source_unavailable"  # 코드 값을 결정할 조건을 비교한다
        raise source_error(404 if code == "configuration_not_found" else 503, code) from None  # Terraform 파일 편집 처리를 중단하고 configuration_not_found 오류를 알린다
    return (root or runner.root), root is not None  # Terraform 파일 편집 처리 결과를 호출부에 반환한다


def source_snapshot(root: Path, name: str, *, writable: bool) -> tuple[TerraformSource, int]:
    try:
        directories, files, entries = local_tree(root, writable=writable)
    except (OSError, RuntimeError, ValueError):
        return TerraformSource(status="unavailable", configuration_id=name, error="source_unavailable"), 0
    return TerraformSource(status="ready" if files or directories else "empty", configuration_id=name,
                           directories=directories, files=files, writable=writable), entries


def inherit_owner(fd: int, parent: os.stat_result):
    # root로 동작하는 API도 새 원본은 체크아웃 소유자가 계속 수정할 수 있게 한다.
    if os.geteuid() == 0 and (parent.st_uid, parent.st_gid) != (os.geteuid(), os.getegid()):
        os.fchown(fd, parent.st_uid, parent.st_gid)


def open_directory(opened: ExitStack, path: Path) -> int:
    # 상위 경로가 심볼릭 링크로 바뀌어도 마운트 밖에 쓰지 않는다.
    directory = os.open(path.anchor, DIRECTORY_FLAGS)
    opened.callback(os.close, directory)
    for segment in path.parts[1:]:
        directory = os.open(segment, DIRECTORY_FLAGS, dir_fd=directory)
        opened.callback(os.close, directory)
    return directory


def create_source_root(catalog: Path, name: str):
    with ExitStack() as opened:
        parent = open_directory(opened, catalog)
        # 다른 스택과 원본 경로를 공유하므로, 이름 선점은 원자적인 mkdir에 맡긴다.
        os.mkdir(name, mode=0o755, dir_fd=parent)
        try:
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
            opened.callback(os.close, child)
            owner = os.fstat(parent)
            inherit_owner(child, owner)
            # 소유권 설정까지 마친 빈 파일만 main.tf로 공개한다.
            temporary = ".albatross-source-" + secrets.token_hex(16)
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o644, dir_fd=child)
            opened.callback(os.close, fd)
            try:
                inherit_owner(fd, owner)
                os.link(temporary, "main.tf", src_dir_fd=child, dst_dir_fd=child, follow_symlinks=False)
            finally:
                _remove_pending(child, temporary)
        except OSError:
            # 다른 요청이 넣은 파일은 건드리지 않고 방금 만든 빈 디렉터리만 정리한다.
            try:
                os.rmdir(name, dir_fd=parent)
            except OSError:
                pass
            raise


def save_entry(root: Path, parts: list[str], data: bytes, *, create: bool, folder: bool,
               directories: list[str]):
    with ExitStack() as opened:
        directory = open_directory(opened, root.joinpath(*parts[:-1]))
        # 경로 자체의 누락·링크 오류는 기존대로 반환하고, 목록에 없는 설치 폴더도 보호한다.
        if len(parts) > 1 and "/".join(parts[:-1]) not in directories:
            raise source_error(400, "source_invalid_path")
        name = parts[-1]
        if folder:
            os.mkdir(name, mode=0o755, dir_fd=directory)
            child = os.open(name, DIRECTORY_FLAGS, dir_fd=directory)
            opened.callback(os.close, child)
            inherit_owner(child, os.fstat(directory))
            return
        temporary = ".albatross-source-" + secrets.token_hex(16)  # Terraform 파일 편집의 temporary를 정한다
        try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)  # stat 호출 결과를 정보 값으로 사용한다
        except FileNotFoundError:  # Terraform 파일 편집에서 FileNotFoundError을 받아 처리한다
            info = None  # 정보 값이 아직 없음을 나타낸다
        if info is not None:  # 정보 값이 있는지 확인한다
            if not plain_file(info):  # plain_file 조건이 성립하지 않는 경우를 처리한다
                raise source_error(400, "source_invalid_path")  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
            if create:  # create 조건에 따라 Terraform 파일 편집 처리를 나눈다
                raise source_error(409, "source_file_exists")  # Terraform 파일 편집 처리를 중단하고 source_file_exists 오류를 알린다
        elif not create:  # create 조건이 성립하지 않는 경우를 처리한다
            raise source_error(404, "source_file_missing")  # Terraform 파일 편집 처리를 중단하고 source_file_missing 오류를 알린다

        if info is not None and read_text(directory, name) is None:
            raise source_error(400, "source_protected")
        mode = stat.S_IMODE(info.st_mode) & 0o777 if info else 0o644  # 조건에 맞춰 실행 모드를 선택한다
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=directory)  # open 호출 결과를 fd 값으로 사용한다
        try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
            with os.fdopen(fd, "wb") as pending:  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
                inherit_owner(pending.fileno(), info or os.fstat(directory))
                if info:
                    os.fchmod(pending.fileno(), mode)  # 수정한 스크립트의 실행 권한을 보존한다.
                pending.write(data)  # 대기 중인을 기록한다
                pending.flush()  # Terraform 파일 편집에서 flush을 호출한다
                os.fsync(pending.fileno())  # Terraform 파일 편집에서 fsync를 호출한다
            if create:  # create 조건에 따라 Terraform 파일 편집 처리를 나눈다
                os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)  # Terraform 파일 편집에서 link을 호출한다
            else:  # Terraform 파일 편집에서 앞 조건에 해당하지 않는 경우를 처리한다
                os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)  # Terraform 파일 편집에서 replace를 호출한다
        finally:  # Terraform 파일 편집 성공 여부와 관계없이 마무리한다
            _remove_pending(directory, temporary)  # Terraform 파일 편집에서 _remove_pending을 호출한다


def _remove_pending(directory: int, temporary: str):  # Terraform 파일 편집에서 대기 중인을 제거한다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        os.unlink(temporary, dir_fd=directory)  # 처리에 사용한 os 파일을 삭제한다
    except FileNotFoundError:  # Terraform 파일 편집에서 FileNotFoundError을 받아 처리한다
        pass  # 이 분기에서는 추가 처리 없이 진행한다


@router.post("", status_code=201, response_model=ConfigurationChoice, dependencies=[Depends(same_origin)])
def create_configuration_folder(stack_id: str, body: SourceRootCreate):
    name = body.configuration_id
    if name.lower() in {DEFAULT, WORKTREE, PERSISTENT_DIRECTORY} or not source_path(name, directory=True):
        raise source_error(400, "source_root_invalid")
    runner, store = runner_and_store(stack_id, allow_pending=True)
    if not runner.target.pending:
        raise source_error(409, "source_root_locked")
    with reserve(runner, store):
        try:
            catalog = catalog_source()
            if catalog is None:
                raise source_error(503, "source_unavailable")
            create_source_root(catalog, name)
        except FileExistsError:
            raise source_error(409, "source_file_exists") from None
        except (OSError, RuntimeError):
            raise source_error(503, "source_unavailable") from None
    # 첫 Plan을 승인하기 전에는 스택과 원본을 연결하지 않는다.
    return ConfigurationChoice(id=name, label=name)


@router.get("", response_model=TerraformSource)  # Terraform 파일 편집의 GET 요청을 아래 함수에 연결한다
def terraform_source(stack_id: str, configuration_id: str | None = Query(None, pattern=CONFIGURATION_ID)):  # 스택 ID, 구성 ID를 받아 Terraform 파일 편집의 terraform_source 작업을 처리한다
    runner, _ = runner_and_store(stack_id, allow_pending=True)  # 실행기, _를 결과에서 나누어 받는다
    name = configuration_id or runner.configurations()["active_configuration_id"]  # 이름 값을 결정할 조건을 비교한다
    if not name:
        raise source_error(404, "configuration_not_found")
    root, writable = selected_root(runner, name)  # 루트, writable를 결과에서 나누어 받는다
    return source_snapshot(root, name, writable=writable)[0]  # source_snapshot 호출 결과를 반환한다


@router.put("", response_model=TerraformSource, dependencies=[Depends(same_origin)])  # Terraform 파일 편집의 PUT 요청을 아래 함수에 연결한다
def save_source(stack_id: str, body: SourceSave):  # Terraform 파일 편집에서 원본을 저장한다
    folder = body.kind == "directory"
    if folder and (not body.create or body.content):
        raise source_error(400, "source_invalid_path")
    parts = source_path(body.path, directory=folder)  # source_path 호출 결과를 parts 값으로 사용한다
    if parts is None:  # parts 값이 있는지 확인한다
        raise source_error(400, "source_invalid_path")  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        data = body.content.encode("utf-8")  # encode 호출 결과를 데이터 값으로 사용한다
    except UnicodeError:  # Terraform 파일 편집에서 UnicodeError을 받아 처리한다
        raise source_error(400, "source_invalid_path") from None  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
    if len(data) > MAX_FILE_BYTES:  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
        raise source_error(400, "source_too_large")  # Terraform 파일 편집 처리를 중단하고 source_too_large 오류를 알린다

    if protected_content(body.content):
        raise source_error(400, "source_protected")
    runner, store = runner_and_store(stack_id, allow_pending=True)  # 실행기, 저장소를 결과에서 나누어 받는다
    with reserve(runner, store):  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
        root, writable = selected_root(runner, body.configuration_id)  # 루트, writable를 결과에서 나누어 받는다
        if not writable:  # writable 조건이 성립하지 않는 경우를 처리한다
            raise source_error(409, "source_read_only")  # Terraform 파일 편집 처리를 중단하고 source_read_only 오류를 알린다
        snapshot, entries = source_snapshot(root, body.configuration_id, writable=True)  # source_snapshot 호출 결과를 스냅샷 값으로 사용한다
        if snapshot.status == "unavailable":  # snapshot.status 값이 비교 기준과 일치하는지 확인한다
            raise source_error(503, "source_unavailable")  # Terraform 파일 편집 처리를 중단하고 source_unavailable 오류를 알린다
        if body.create and entries >= MAX_TREE_ENTRIES:
            raise source_error(400, "source_too_large")
        remaining = [item for item in snapshot.files if item.path != body.path]
        if not body.create and len(remaining) == len(snapshot.files):
            raise source_error(404, "source_file_missing")
        if not folder and (len(remaining) >= MAX_TREE_FILES or sum(
            len(item.content.encode("utf-8")) for item in remaining
        ) + len(data) > MAX_TREE_BYTES):
            raise source_error(400, "source_too_large")
        try:
            save_entry(root, parts, data, create=body.create, folder=folder, directories=snapshot.directories)
        except FileExistsError:  # Terraform 파일 편집에서 FileExistsError을 받아 처리한다
            raise source_error(409, "source_file_exists") from None  # Terraform 파일 편집 처리를 중단하고 source_file_exists 오류를 알린다
        except FileNotFoundError:  # Terraform 파일 편집에서 FileNotFoundError을 받아 처리한다
            raise source_error(404, "source_file_missing") from None  # Terraform 파일 편집 처리를 중단하고 source_file_missing 오류를 알린다
        except NotADirectoryError:  # Terraform 파일 편집에서 NotADirectoryError을 받아 처리한다
            raise source_error(400, "source_invalid_path") from None  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
        except OSError:  # Terraform 파일 편집에서 OSError을 받아 처리한다
            raise source_error(503, "source_unavailable") from None  # Terraform 파일 편집 처리를 중단하고 source_unavailable 오류를 알린다
        snapshot.status = "ready"  # Terraform 파일 편집의 snapshot.status을 정한다
        if folder:
            snapshot.directories = sorted([*snapshot.directories, body.path])
            return snapshot
        snapshot.files = sorted(  # sorted 호출 결과를 snapshot.files 값으로 사용한다
            [*remaining, SourceFile(path=body.path, content=body.content, editable=True)], key=lambda item: item.path,  # remaining을 save_source 처리에 사용한다
        )  # save_source의 인수 구성을 마친다
        return snapshot  # 스냅샷을 호출부에 반환한다
