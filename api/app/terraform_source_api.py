"""Read and save Terraform source in the same checkout used for configuration plans."""  # Terraform 파일 편집의 용도와 사용 조건을 설명한다

import os  # Terraform 파일 편집에 필요한 os 모듈을 불러온다
import re  # Terraform 파일 편집에 필요한 re 모듈을 불러온다
import secrets  # Terraform 파일 편집에 필요한 secrets 모듈을 불러온다
import stat  # Terraform 파일 편집에 필요한 stat 모듈을 불러온다
from contextlib import ExitStack  # contextlib에서 ExitStack을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

from fastapi import APIRouter, Depends, HTTPException, Query  # fastapi에서 APIRouter 등 4개 이름을 가져온다
from pydantic import BaseModel, ConfigDict, Field  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .core.http import no_cache  # core.http에서 no_cache를 가져온다
from .terraform_api import reserve, runner_and_store, same_origin  # terraform_api에서 reserve 등 3개 이름을 가져온다
from .terraform_configurations import CONFIGURATION_ID, ROOT_FILES  # terraform_configurations에서 CONFIGURATION_ID, ROOT_FILES을 가져온다
from .terraform_execution import ExecutionError, TerraformExecutor  # terraform_execution에서 ExecutionError, TerraformExecutor을 가져온다

router = APIRouter(prefix="/api/stacks/{stack_id}/terraform/source", dependencies=[Depends(no_cache)])  # Terraform 파일 편집 요청을 묶을 라우터를 만든다
MAX_TREE_DEPTH = 12  # Terraform 파일 편집의 MAX_TREE_DEPTH을 정한다
MAX_TREE_ENTRIES = 8192  # Terraform 파일 편집의 MAX_TREE_ENTRIES을 정한다
MAX_TREE_FILES = 256  # Terraform 파일 편집의 MAX_TREE_FILES을 정한다
MAX_TREE_BYTES = 2 * 1024 * 1024  # Terraform 파일 편집의 MAX_TREE_BYTES을 정한다
MAX_FILE_BYTES = 256 * 1024  # Terraform 파일 편집의 MAX_FILE_BYTES을 정한다
SOURCE_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}")  # SOURCE_PART 검사에 쓸 정규식을 미리 컴파일한다
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW  # Terraform 파일 편집의 DIRECTORY_FLAGS을 정한다


class SourceSave(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 SourceSave를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    configuration_id: str = Field(pattern=CONFIGURATION_ID)  # Terraform 파일 편집에서 허용하는 입력 형식을 정규식으로 제한한다
    path: str = Field(max_length=1024)  # 경로 필드의 허용값과 기본 동작을 지정한다
    content: str = Field(max_length=MAX_FILE_BYTES)  # 내용 필드의 허용값과 기본 동작을 지정한다
    create: bool  # create 필드의 자료형을 지정한다


class SourceFile(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 SourceFile를 검증할 기준을 정한다
    path: str  # 경로 필드의 자료형을 지정한다
    content: str  # 내용 필드의 자료형을 지정한다
    editable: bool  # editable 필드의 자료형을 지정한다


class TerraformSource(BaseModel):  # Terraform 파일 편집 요청이나 응답에서 TerraformSource를 검증할 기준을 정한다
    status: Literal["ready", "empty", "unavailable"]  # 상태 필드의 자료형을 지정한다
    configuration_id: str  # 구성 ID 필드의 자료형을 지정한다
    files: list[SourceFile] = Field(default_factory=list)  # 파일 목록 필드의 허용값과 기본 동작을 지정한다
    writable: bool = False  # writable를 거짓으로 설정한다
    error: str | None = None  # 오류 값이 아직 없음을 나타낸다


MESSAGES = {  # Terraform 파일 편집의 MESSAGES을 정한다
    "configuration_not_found": "선택한 Terraform 구성 폴더를 찾을 수 없습니다.",  # configuration_not_found 값에 표시할 문구를 연결한다
    "source_unavailable": "Terraform 구성 폴더와 파일을 확인하세요.",  # source_unavailable 항목에 대응하는 값을 지정한다
    "source_invalid_path": "구성 폴더 안의 .tf 또는 .tf.json 경로를 입력하세요.",  # 원본 유효하지 않은 경로 값에 표시할 문구를 연결한다
    "source_read_only": "이 구성은 웹에서 저장할 수 없습니다.",  # source_read_only 값에 표시할 문구를 연결한다
    "source_file_exists": "같은 경로에 파일이 있습니다.",  # source_file_exists 값에 표시할 문구를 연결한다
    "source_file_missing": "저장할 파일 또는 상위 폴더를 찾을 수 없습니다.",  # 원본 파일 누락된 값에 표시할 문구를 연결한다
    "source_too_large": "Terraform 파일 또는 구성 폴더의 크기 제한을 초과했습니다.",  # source_too_large 항목에 대응하는 값을 지정한다
}  # Terraform 파일 편집의 처리 범위를 닫는다


def source_error(status: int, code: str) -> HTTPException:  # Terraform 파일 편집의 source_error 결과를 HTTPException 형식으로 반환한다
    return HTTPException(status, detail={"code": code, "message": MESSAGES[code]},  # HTTPException 호출 결과를 반환한다
                         headers={"Cache-Control": "no-store"})  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다


def source_path(path: str) -> list[str] | None:  # Terraform 파일 편집의 source_path 결과를 list[str] | None 형식으로 반환한다
    parts = path.split("/")  # split 호출 결과를 parts 값으로 사용한다
    if (len(parts) <= MAX_TREE_DEPTH + 1 and all(SOURCE_PART.fullmatch(part) for part in parts)  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
            and parts[-1].endswith(ROOT_FILES)  # parts 조건도 함께 만족해야 한다
            and not any(".tfstate" in part or part == "terraform.tfstate.d" for part in parts)):  # any 조건도 함께 만족해야 한다
        return parts  # parts을 호출부에 반환한다
    return None  # Terraform 파일 편집 결과가 없음을 반환한다


def plain_file(info: os.stat_result) -> bool:  # Terraform 파일 편집에서 plain_file 조건을 판정한다
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1  # S_ISREG 호출 결과를 반환한다


def raise_walk_error(error: OSError):  # 오류를 받아 Terraform 파일 편집의 raise_walk_error 작업을 처리한다
    raise error  # Terraform 파일 편집에서 error을 호출부에 전달한다


def local_files(root: Path, *, writable: bool) -> list[SourceFile]:  # Terraform 파일 편집의 local_files 결과를 list[SourceFile] 형식으로 반환한다
    if not root.is_absolute() or root.resolve(strict=True) != root or not root.is_dir():  # root.is_absolute 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid registered source path")  # Terraform 파일 편집에서 ValueError을 호출부에 전달한다
    entries_seen = 0  # Terraform 파일 편집의 entries_seen을 정한다
    total_bytes = 0  # Terraform 파일 편집의 total_bytes을 정한다
    files = []  # 파일 목록 항목을 모을 빈 공간을 준비한다
    for directory, children, names, directory_fd in os.fwalk(root, onerror=raise_walk_error, follow_symlinks=False):  # Terraform 파일 편집에서 directory, children, names, directory_fd를 하나씩 처리한다
        relative = Path(directory).relative_to(root)  # Path 호출 결과를 relative 값으로 사용한다
        entries_seen += len(children) + len(names)  # entries_seen을 local_files 처리에 사용한다
        if entries_seen > MAX_TREE_ENTRIES:  # entries_seen 조건에 따라 Terraform 파일 편집 처리를 나눈다
            raise ValueError("Terraform source tree has too many entries")  # Terraform 파일 편집에서 ValueError을 호출부에 전달한다
        children[:] = [child for child in children  # children에 키별 값을 기록한다
                       if len(relative.parts) < MAX_TREE_DEPTH and SOURCE_PART.fullmatch(child)  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
                       and ".tfstate" not in child]  # Terraform 파일 편집 조건도 함께 만족해야 한다
        for name in names:  # Terraform 파일 편집에서 이름을 하나씩 처리한다
            path = (relative / name).as_posix()  # Terraform 파일 편집의 경로를 정한다
            if not source_path(path) or not plain_file(os.stat(name, dir_fd=directory_fd, follow_symlinks=False)):  # 원본 경로 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)  # open 호출 결과를 fd 값으로 사용한다
            with os.fdopen(fd, "rb") as source:  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
                if not plain_file(os.fstat(source.fileno())):  # plain_file 조건이 성립하지 않는 경우를 처리한다
                    raise ValueError("An original source file is not a regular file")  # Terraform 파일 편집에서 ValueError을 호출부에 전달한다
                data = source.read(MAX_FILE_BYTES + 1)  # read 호출 결과를 데이터 값으로 사용한다
            total_bytes += len(data)  # total_bytes을 local_files 처리에 사용한다
            if len(files) >= MAX_TREE_FILES or len(data) > MAX_FILE_BYTES or total_bytes > MAX_TREE_BYTES:  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
                raise ValueError("Terraform source tree is too large")  # Terraform 파일 편집에서 ValueError을 호출부에 전달한다
            files.append(SourceFile(path=path, content=data.decode("utf-8"), editable=writable))  # 파일 목록에 항목을 추가한다
    return sorted(files, key=lambda item: item.path)  # sorted 호출 결과를 반환한다


def selected_root(runner: TerraformExecutor, name: str) -> tuple[Path, bool]:  # Terraform 파일 편집의 selected_root 결과를 tuple[Path, bool] 형식으로 반환한다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        root = runner.resolve_configuration(name)  # resolve_configuration 호출 결과를 루트 값으로 사용한다
    except ExecutionError as exc:  # Terraform 파일 편집에서 ExecutionError을 받아 처리한다
        code = "configuration_not_found" if exc.code == "configuration_not_found" else "source_unavailable"  # 코드 값을 결정할 조건을 비교한다
        raise source_error(404 if code == "configuration_not_found" else 503, code) from None  # Terraform 파일 편집 처리를 중단하고 configuration_not_found 오류를 알린다
    return (root or runner.root), root is not None  # Terraform 파일 편집 처리 결과를 호출부에 반환한다


def source_snapshot(root: Path, name: str, *, writable: bool) -> TerraformSource:  # Terraform 파일 편집의 source_snapshot 결과를 TerraformSource 형식으로 반환한다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        files = local_files(root, writable=writable)  # local_files 호출 결과를 파일 목록 값으로 사용한다
    except (OSError, RuntimeError, ValueError):  # Terraform 파일 편집에서 OSError, RuntimeError, ValueError을 받아 처리한다
        return TerraformSource(status="unavailable", configuration_id=name, error="source_unavailable")  # TerraformSource 호출 결과를 반환한다
    return TerraformSource(status="ready" if files else "empty", configuration_id=name, files=files, writable=writable)  # TerraformSource 호출 결과를 반환한다


def save_file(root: Path, parts: list[str], data: bytes, *, create: bool):  # Terraform 파일 편집에서 파일을 저장한다
    with ExitStack() as opened:  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
        # Walk from the mount root using directory descriptors so links in any directory cannot redirect a write.
        directory = os.open(root.anchor, DIRECTORY_FLAGS)  # open 호출 결과를 디렉터리 값으로 사용한다
        opened.callback(os.close, directory)  # Terraform 파일 편집에서 callback을 호출한다
        for segment in (*root.parts[1:], *parts[:-1]):  # Terraform 파일 편집에서 segment을 하나씩 처리한다
            directory = os.open(segment, DIRECTORY_FLAGS, dir_fd=directory)  # open 호출 결과를 디렉터리 값으로 사용한다
            opened.callback(os.close, directory)  # Terraform 파일 편집에서 callback을 호출한다
        name = parts[-1]  # 지정한 위치에서 이름을 읽는다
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

        mode = stat.S_IMODE(info.st_mode) & 0o777 if info else 0o644  # 조건에 맞춰 실행 모드를 선택한다
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=directory)  # open 호출 결과를 fd 값으로 사용한다
        try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
            with os.fdopen(fd, "wb") as pending:  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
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


@router.get("", response_model=TerraformSource)  # Terraform 파일 편집의 GET 요청을 아래 함수에 연결한다
def terraform_source(stack_id: str, configuration_id: str | None = Query(None, pattern=CONFIGURATION_ID)):  # 스택 ID, 구성 ID를 받아 Terraform 파일 편집의 terraform_source 작업을 처리한다
    runner, _ = runner_and_store(stack_id)  # 실행기, _를 결과에서 나누어 받는다
    name = configuration_id or runner.configurations()["active_configuration_id"]  # 이름 값을 결정할 조건을 비교한다
    root, writable = selected_root(runner, name)  # 루트, writable를 결과에서 나누어 받는다
    return source_snapshot(root, name, writable=writable)  # source_snapshot 호출 결과를 반환한다


@router.put("", response_model=TerraformSource, dependencies=[Depends(same_origin)])  # Terraform 파일 편집의 PUT 요청을 아래 함수에 연결한다
def save_source(stack_id: str, body: SourceSave):  # Terraform 파일 편집에서 원본을 저장한다
    parts = source_path(body.path)  # source_path 호출 결과를 parts 값으로 사용한다
    if parts is None:  # parts 값이 있는지 확인한다
        raise source_error(400, "source_invalid_path")  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
    try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
        data = body.content.encode("utf-8")  # encode 호출 결과를 데이터 값으로 사용한다
    except UnicodeError:  # Terraform 파일 편집에서 UnicodeError을 받아 처리한다
        raise source_error(400, "source_invalid_path") from None  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
    if len(data) > MAX_FILE_BYTES:  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
        raise source_error(400, "source_too_large")  # Terraform 파일 편집 처리를 중단하고 source_too_large 오류를 알린다

    runner, store = runner_and_store(stack_id)  # 실행기, 저장소를 결과에서 나누어 받는다
    with reserve(runner, store):  # Terraform 파일 편집 처리 후 자원을 정리할 수 있게 범위를 정한다
        root, writable = selected_root(runner, body.configuration_id)  # 루트, writable를 결과에서 나누어 받는다
        if not writable:  # writable 조건이 성립하지 않는 경우를 처리한다
            raise source_error(409, "source_read_only")  # Terraform 파일 편집 처리를 중단하고 source_read_only 오류를 알린다
        snapshot = source_snapshot(root, body.configuration_id, writable=True)  # source_snapshot 호출 결과를 스냅샷 값으로 사용한다
        if snapshot.status == "unavailable":  # snapshot.status 값이 비교 기준과 일치하는지 확인한다
            raise source_error(503, "source_unavailable")  # Terraform 파일 편집 처리를 중단하고 source_unavailable 오류를 알린다
        remaining = [item for item in snapshot.files if item.path != body.path]  # remaining 값을 결정할 조건을 비교한다
        if len(remaining) >= MAX_TREE_FILES or sum(  # Terraform 파일 편집에서 항목 수가 허용 범위에 있는지 확인한다
            len(item.content.encode("utf-8")) for item in remaining  # Terraform 파일 편집에서 len을 호출한다
        ) + len(data) > MAX_TREE_BYTES:  # len을 save_source 처리에 사용한다
            raise source_error(400, "source_too_large")  # Terraform 파일 편집 처리를 중단하고 source_too_large 오류를 알린다
        try:  # Terraform 파일 편집 작업 중 발생할 예외를 이 범위에서 처리한다
            save_file(root, parts, data, create=body.create)  # Terraform 파일 편집에서 save_file를 호출한다
        except FileExistsError:  # Terraform 파일 편집에서 FileExistsError을 받아 처리한다
            raise source_error(409, "source_file_exists") from None  # Terraform 파일 편집 처리를 중단하고 source_file_exists 오류를 알린다
        except FileNotFoundError:  # Terraform 파일 편집에서 FileNotFoundError을 받아 처리한다
            raise source_error(404, "source_file_missing") from None  # Terraform 파일 편집 처리를 중단하고 source_file_missing 오류를 알린다
        except NotADirectoryError:  # Terraform 파일 편집에서 NotADirectoryError을 받아 처리한다
            raise source_error(400, "source_invalid_path") from None  # Terraform 파일 편집 처리를 중단하고 source_invalid_path 오류를 알린다
        except OSError:  # Terraform 파일 편집에서 OSError을 받아 처리한다
            raise source_error(503, "source_unavailable") from None  # Terraform 파일 편집 처리를 중단하고 source_unavailable 오류를 알린다
        snapshot.status = "ready"  # Terraform 파일 편집의 snapshot.status을 정한다
        snapshot.files = sorted(  # sorted 호출 결과를 snapshot.files 값으로 사용한다
            [*remaining, SourceFile(path=body.path, content=body.content, editable=True)], key=lambda item: item.path,  # remaining을 save_source 처리에 사용한다
        )  # save_source의 인수 구성을 마친다
        return snapshot  # 스냅샷을 호출부에 반환한다
