"""Trusted Terraform roots placed in the operator's configuration directory."""  # Terraform 구성 목록의 용도와 사용 조건을 설명한다

import json  # Terraform 구성 목록에 필요한 json 모듈을 불러온다
import os  # Terraform 구성 목록에 필요한 os 모듈을 불러온다
import re  # Terraform 구성 목록에 필요한 re 모듈을 불러온다
import stat  # Terraform 구성 목록에 필요한 stat 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import hcl2  # Terraform 구성 목록에 필요한 hcl2 모듈을 불러온다
from lark.exceptions import LarkError  # lark.exceptions에서 LarkError을 가져온다
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field  # pydantic에서 AwareDatetime 등 4개 이름을 가져온다

from .terraform_source_policy import GENERATED_DIRS, validate_execution_source  # terraform_source_policy에서 GENERATED_DIRS, validate_execution_source를 가져온다
from .terraform_variables import PlannedResourceChange, StateFingerprint  # terraform_variables에서 PlannedResourceChange, StateFingerprint을 가져온다


PERSISTENT_DIRECTORY = "persistent"  # 스택 전용 보존 구성은 독립 실행 목록에서 제외한다.
DEFAULT = "default"  # Terraform 구성 목록의 기본을 정한다
WORKTREE = "worktree"  # Terraform 구성 목록의 WORKTREE를 정한다
APPROVAL = "approved_configuration_plan"  # Terraform 구성 목록의 APPROVAL을 정한다
CONFIGURATION_ID = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$"  # Terraform 구성 목록의 구성 ID를 정한다
ROOT_FILES = (".tf", ".tf.json")  # Terraform 구성 목록의 루트 파일 목록을 정한다
TEAM_DEFAULTS_FILE = "team.auto.tfvars"  # Terraform 구성 목록의 TEAM_DEFAULTS_FILE를 정한다
LEGACY_ACCOUNT_GUARD = b"  allowed_account_ids = var.aws_account_id == null ? null : [var.aws_account_id]"  # LEGACY_ACCOUNT_GUARD 값을 결정할 조건을 비교한다


class ConfigurationChoice(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 ConfigurationChoice를 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    label: str  # 라벨 필드의 자료형을 지정한다


class ConfigurationPlanRequest(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 ConfigurationPlanRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    configuration_id: str = Field(pattern=CONFIGURATION_ID)  # Terraform 구성 목록에서 허용하는 입력 형식을 정규식으로 제한한다


BlockedAction = Literal["delete", "replace", "move", "import", "unsupported"]  # 지정한 위치에서 BlockedAction을 읽는다


class BlockedResourceChange(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 BlockedResourceChange를 검증할 기준을 정한다
    address: str = Field(min_length=1, max_length=512)  # 주소 필드의 허용값과 기본 동작을 지정한다
    action: BlockedAction  # 작업 필드의 자료형을 지정한다


class ConfigurationPlan(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 ConfigurationPlan을 검증할 기준을 정한다
    plan_id: UUID  # 계획 ID 필드의 자료형을 지정한다
    configuration_id: str = Field(pattern=CONFIGURATION_ID)  # Terraform 구성 목록에서 허용하는 입력 형식을 정규식으로 제한한다
    status: Literal["planning", "ready", "no_changes", "failed"]  # 상태 필드의 자료형을 지정한다
    changes: list[PlannedResourceChange] = Field(default_factory=list)  # 변경 목록 필드의 허용값과 기본 동작을 지정한다
    blocked_changes: list[BlockedResourceChange] = Field(default_factory=list)  # blocked_changes 필드의 허용값과 기본 동작을 지정한다
    output_change_count: int = Field(default=0, ge=0)  # 출력 변경 개수 필드의 허용값과 기본 동작을 지정한다
    persistent_bucket: str | None = None
    persistent_import: bool = False
    telegram_sync: bool = False  # telegram_sync를 거짓으로 설정한다
    expires_at: AwareDatetime | None = None  # 만료 시각 값이 아직 없음을 나타낸다
    error: str | None = None  # 오류 값이 아직 없음을 나타낸다


class AppliedConfiguration(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 AppliedConfiguration을 검증할 기준을 정한다
    plan_id: UUID  # 계획 ID 필드의 자료형을 지정한다
    configuration_id: str = Field(pattern=CONFIGURATION_ID)  # Terraform 구성 목록에서 허용하는 입력 형식을 정규식으로 제한한다
    retained_backup_bucket: str | None = None  # retained_backup_bucket 값이 아직 없음을 나타낸다


class SavedConfigurationPlan(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 SavedConfigurationPlan을 검증할 기준을 정한다
    persistent_account: str | None = None
    persistent_kind: Literal["create", "import"] | None = None
    persistent_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    initial_mode: Literal["new", "terraform"] | None = None  # 첫 승인 때 Plan을 만든 실행 유형을 다시 대조한다
    preview: ConfigurationPlan  # 미리보기 필드의 자료형을 지정한다
    state: StateFingerprint  # 상태 필드의 자료형을 지정한다
    isolated: bool = False  # isolated를 거짓으로 설정한다
    telegram_generation: UUID | None = None  # telegram_generation 값이 아직 없음을 나타낸다
    retained_backup_bucket: str | None = None  # retained_backup_bucket 값이 아직 없음을 나타낸다


class ConfigurationApplyAttempt(BaseModel):  # Terraform 구성 목록 요청이나 응답에서 ConfigurationApplyAttempt을 검증할 기준을 정한다
    configuration: AppliedConfiguration  # 구성 필드의 자료형을 지정한다
    before: StateFingerprint  # 변경 전 필드의 자료형을 지정한다


def catalog_source() -> Path | None:  # Terraform 구성 목록의 catalog_source 결과를 Path | None 형식으로 반환한다
    path = os.getenv("MGMT_TERRAFORM_CONFIGURATIONS_DIR")  # 경로를 MGMT_TERRAFORM_CONFIGURATIONS_DIR에서 읽는다
    if not path:  # 경로 조건이 성립하지 않는 경우를 처리한다
        return None  # Terraform 구성 목록 결과가 없음을 반환한다
    root = Path(path)  # Path 호출 결과를 루트 값으로 사용한다
    if root.is_absolute() and root.is_dir() and root.resolve() == root:  # root.is_absolute 값이 비교 기준과 일치하는지 확인한다
        return root  # 루트를 호출부에 반환한다
    return None  # Terraform 구성 목록 결과가 없음을 반환한다


def has_root_files(root: Path) -> bool:  # Terraform 구성 목록에서 root_files 조건을 확인한다
    return any(file.name.endswith(ROOT_FILES) and file.is_file() and not file.is_symlink()  # any 호출 결과를 반환한다
               for file in root.iterdir())  # Terraform 구성 목록에서 파일을 하나씩 처리한다


def catalogue() -> dict[str, Path]:  # Terraform 구성 목록의 catalogue 결과를 dict[str, Path] 형식으로 반환한다
    root = catalog_source()  # catalog_source 호출 결과를 루트 값으로 사용한다
    if root is None:  # 루트 값이 있는지 확인한다
        return {}  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
    return {path.name: path for path in sorted(root.iterdir())  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
            if path.name not in {DEFAULT, WORKTREE, PERSISTENT_DIRECTORY} and re.fullmatch(CONFIGURATION_ID, path.name)  # path.name 조건이 성립하지 않는 경우를 처리한다
            and not path.is_symlink() and path.is_dir() and has_root_files(path)}  # 심볼릭 링크를 통한 경로 변경을 검사한다


def configuration_modes(root: Path) -> list[str]:  # Terraform 구성 목록의 configuration_modes 결과를 list[str] 형식으로 반환한다
    descriptor = root / "albatross-stack.json"  # Terraform 구성 목록의 descriptor을 정한다
    if descriptor.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
        return []  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
    try:  # Terraform 구성 목록 작업 중 발생할 예외를 이 범위에서 처리한다
        modes = json.loads(descriptor.read_bytes())["vpc_modes"]  # JSON을 해석해 modes을 얻는다
    except FileNotFoundError:  # Terraform 구성 목록에서 FileNotFoundError을 받아 처리한다
        # A plain root module does not promise a VPC, service roles or Albatross inputs.
        return ["terraform"]  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
    except (OSError, ValueError, TypeError, KeyError):  # Terraform 구성 목록에서 OSError, ValueError, TypeError을 받아 처리한다
        return []  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
    if not isinstance(modes, list) or any(mode not in ("new", "existing") for mode in modes):  # Terraform 구성 목록에서 예상한 자료형과 다른지 확인한다
        return []  # Terraform 구성 목록 처리 결과를 호출부에 반환한다
    return [mode for mode in ("new", "existing") if mode in modes]  # Terraform 구성 목록 처리 결과를 호출부에 반환한다


def initial_folders() -> dict[str, Literal["new", "terraform"]]:  # 신규 스택에서 선택할 수 있는 폴더만 분류한다
    folders: dict[str, Literal["new", "terraform"]] = {}  # 이름 대신 서버가 읽은 구성 설명으로 유형을 정한다
    for name, root in catalogue().items():  # 허용한 루트 바로 아래의 검증된 폴더만 본다
        modes = configuration_modes(root)  # 기존 VPC 전용이거나 설명이 손상된 폴더는 건너뛴다
        if "new" in modes:  # 새 VPC 생성용 Albatross 구성이다
            folders[name] = "new"  # 스택의 프로젝트와 리전을 주입한다
        elif "terraform" in modes:  # 별도 설명이 없는 일반 Terraform 폴더다
            folders[name] = "terraform"  # 스택별 격리와 일반 Terraform 정책을 적용한다
    return folders  # 목록 조회와 첫 Plan 및 승인에서 같은 기준을 쓴다


def parse_configuration(content: bytes, *, json_format: bool):  # Terraform 구성 목록에서 구성을 해석한다
    return json.loads(content) if json_format else hcl2.loads(content.decode().replace("\r\n", "\n"))  # loads 호출 결과를 반환한다


def without_legacy_account_guard(content: bytes) -> bytes:  # Terraform 구성 목록의 without_legacy_account_guard 결과를 bytes 형식으로 반환한다
    return b"".join(line for line in content.splitlines(keepends=True) if line.rstrip(b"\r\n") != LEGACY_ACCOUNT_GUARD)  # Terraform 구성 목록의 조건 충족 여부를 반환한다


class ExternalBackend(ValueError):  # Terraform 구성 목록 관련 데이터와 동작을 ExternalBackend 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def validate_backend(name: str, content: bytes):  # Terraform 구성 목록에서 validate_backend를 호출할 때 필요한 입력과 처리 순서를 정의한다
    if not name.endswith(ROOT_FILES):  # name.endswith 조건이 성립하지 않는 경우를 처리한다
        return  # Terraform 구성 목록 처리를 여기서 끝낸다
    try:  # Terraform 구성 목록 작업 중 발생할 예외를 이 범위에서 처리한다
        parsed = parse_configuration(content, json_format=name.endswith(".json"))  # parse_configuration 호출 결과를 parsed 값으로 사용한다
        blocks = parsed.get("terraform", [])  # Terraform 항목을 읽어 blocks 값으로 사용한다
        for block in blocks if isinstance(blocks, list) else [blocks]:  # Terraform 구성 목록에서 block을 하나씩 처리한다
            if "backend" in block or "cloud" in block:  # Terraform 구성 목록 조건에 따라 Terraform 구성 목록 처리를 나눈다
                raise ExternalBackend("The stack uses its registered local state")  # Terraform 구성 목록에서 ExternalBackend를 호출부에 전달한다
    except (LarkError, UnicodeError, RecursionError, AttributeError, TypeError) as exc:  # Terraform 구성 목록에서 LarkError, UnicodeError, RecursionError을 받아 처리한다
        raise ValueError("Invalid Terraform source") from exc  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다


def validate_sandbox_root(root: Path, *, protect_vpc: bool = False, terraform_only: bool = False):  # Terraform 구성 목록에서 validate_sandbox_root을 호출할 때 필요한 입력과 처리 순서를 정의한다
    for directory, folders, names in os.walk(root, followlinks=False):  # Terraform 구성 목록에서 directory, folders, names을 하나씩 처리한다
        current = Path(directory)  # Path 호출 결과를 현재 값으로 사용한다
        folders[:] = [folder for folder in folders if folder not in GENERATED_DIRS]  # Terraform 구성 목록 값의 목록 포함 여부를 검사한다
        for name in names:  # Terraform 구성 목록에서 이름을 하나씩 처리한다
            if name.endswith(ROOT_FILES):  # name.endswith 조건에 따라 Terraform 구성 목록 처리를 나눈다
                content = (current / name).read_bytes()  # Terraform 구성 목록의 내용을 정한다
                if not terraform_only and current == root and name == "variables.tf":  # terraform_only 값이 비교 기준과 일치하는지 확인한다
                    content = without_legacy_account_guard(content)  # without_legacy_account_guard 호출 결과를 내용 값으로 사용한다
                parsed = parse_configuration(content, json_format=name.endswith(".json"))  # parse_configuration 호출 결과를 parsed 값으로 사용한다
                validate_execution_source(parsed, current, root, protect_vpc=protect_vpc, terraform_only=terraform_only)  # Terraform 구성 목록에서 validate_execution_source를 호출한다


def snapshot_source(source: Path, destination: Path, *, worktree: bool = False):  # 원본, destination을 받아 Terraform 구성 목록의 snapshot_source 작업을 처리한다
    """Copy the source without state, installed dependencies, or external links."""  # Terraform 구성 목록의 용도와 사용 조건을 설명한다
    if source.resolve(strict=True) != source or not has_root_files(source):  # source.resolve 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Invalid Terraform root")  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다
    copied = 0  # Terraform 구성 목록의 copied를 정한다
    total = 0  # Terraform 구성 목록의 합계를 정한다

    def failed(error: OSError):  # 오류를 받아 Terraform 구성 목록의 failed 작업을 처리한다
        raise error  # Terraform 구성 목록에서 error을 호출부에 전달한다

    for directory, folders, files in os.walk(source, followlinks=False, onerror=failed):  # Terraform 구성 목록에서 directory, folders, files을 하나씩 처리한다
        excluded = set(GENERATED_DIRS)  # Terraform 구성 목록의 excluded를 정한다
        if worktree:  # worktree 조건에 따라 Terraform 구성 목록 처리를 나눈다
            excluded.add(".pki")  # excluded에 항목을 추가한다
        folders[:] = sorted(name for name in folders if name not in excluded)  # Terraform 구성 목록 값의 목록 포함 여부를 검사한다
        for name in folders:  # Terraform 구성 목록에서 이름을 하나씩 처리한다
            if (Path(directory) / name).is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                raise ValueError("Symbolic link in Terraform root")  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다
        for name in sorted(files):  # Terraform 구성 목록에서 이름을 하나씩 처리한다
            if name.startswith(".albatross-source-") or name == ".git" or ".tfstate" in name or name.endswith((".tfplan", ".tfplan.json")):  # name.startswith 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            path = Path(directory) / name  # Path 호출 결과를 경로 값으로 사용한다
            relative = path.relative_to(source).as_posix()  # relative_to 호출 결과를 relative 값으로 사용한다
            if worktree and relative != TEAM_DEFAULTS_FILE and name.endswith((".tfvars", ".tfvars.json")):  # worktree 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            # O_NOFOLLOW checks the file we actually open, including an atomic rename by the host operator.
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))  # open 호출 결과를 descriptor 값으로 사용한다
            with os.fdopen(descriptor, "rb") as reader:  # Terraform 구성 목록 처리 후 자원을 정리할 수 있게 범위를 정한다
                info = os.fstat(reader.fileno())  # fstat 호출 결과를 정보 값으로 사용한다
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                    raise ValueError("Non-regular Terraform source file")  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다
                remaining = 32 * 1024 * 1024 - total  # Terraform 구성 목록의 remaining을 정한다
                if copied >= 1024 or info.st_size > remaining:  # copied 조건에 따라 Terraform 구성 목록 처리를 나눈다
                    raise ValueError("Terraform configuration is too large")  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다
                content = reader.read(remaining + 1)  # read 호출 결과를 내용 값으로 사용한다
                total += len(content)  # 합계를 snapshot_source 처리에 사용한다
                if len(content) > remaining:  # Terraform 구성 목록에서 항목 수가 허용 범위에 있는지 확인한다
                    raise ValueError("Terraform configuration is too large")  # Terraform 구성 목록에서 ValueError을 호출부에 전달한다
            validate_backend(relative, content)  # Terraform 구성 목록에서 validate_backend를 호출한다
            target = destination / relative  # Terraform 구성 목록의 대상을 정한다
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)  # Terraform 구성 목록에서 mkdir을 호출한다
            target.write_bytes(content)  # Terraform 구성 목록에서 write_bytes을 호출한다
            # local-exec에서 ./setup.sh처럼 직접 호출하는 파일의 실행 권한을 유지한다.
            target.chmod(0o700 if info.st_mode & stat.S_IXUSR else 0o600)
            copied += 1  # copied를 snapshot_source 처리에 사용한다
