import json  # 스택 설정에 필요한 json 모듈을 불러온다
import os  # 스택 설정에 필요한 os 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from fastapi import Depends, HTTPException, Query  # fastapi에서 Depends 등 3개 이름을 가져온다
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, model_validator  # pydantic에서 BaseModel 등 6개 이름을 가져온다

from .stack_state import REFERENCE  # stack_state에서 REFERENCE를 가져온다

StackId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]  # 스택 설정의 스택 ID를 정한다
VpcId = Annotated[str, StringConstraints(pattern=r"^vpc-[0-9a-f]{8}(?:[0-9a-f]{9})?$")]  # 스택 설정의 VPC ID를 정한다
VpcMode = Literal["pending", "new", "existing", "terraform"]  # pending은 첫 계획을 승인하기 전의 스택이다


class DatabaseEndpoint(BaseModel):  # 스택 설정 요청이나 응답에서 DatabaseEndpoint을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    hostname: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}$")  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    port: int = Field(default=5432, ge=1, le=65535)  # 포트 필드의 허용값과 기본 동작을 지정한다


class AlbProbeSettings(BaseModel):  # 스택 설정 요청이나 응답에서 AlbProbeSettings을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    origin: str  # 출처 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    paths: list[str] = Field(min_length=1, max_length=4)  # 경로 목록 필드의 허용값과 기본 동작을 지정한다
    ca_file: Path | None = None  # ca_file 값이 아직 없음을 나타낸다
    _lab_certificate: str | None = PrivateAttr(default=None)  # PrivateAttr 호출 결과를 _lab_certificate 값으로 사용한다

    def arguments(self) -> tuple[str, str, str]:  # 스택 설정의 arguments 결과를 tuple[str, str, str] 형식으로 반환한다
        return self.origin, json.dumps(self.paths), self.name  # 스택 설정 처리 결과를 호출부에 반환한다


class StackConfig(BaseModel):  # 스택 설정 요청이나 응답에서 StackConfig을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", frozen=True)  # 모델에 정의하지 않은 필드를 거부한다
    stack_id: StackId  # 스택 ID 필드의 자료형을 지정한다
    display_name: str = Field(min_length=1)  # 표시 이름 필드의 허용값과 기본 동작을 지정한다
    os: str | None = None  # os 값이 아직 없음을 나타낸다
    project: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    region: str = Field(pattern=r"^[a-z][a-z0-9-]+$")  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    audit_nodes_file: Path | None = None  # 점검 노드 목록 파일 값이 아직 없음을 나타낸다
    recovery_status_file: Path | None = None  # 복구 상태 파일 값이 아직 없음을 나타낸다
    expected_topology_file: Path | None = None  # expected_topology_file 값이 아직 없음을 나타낸다
    database_backup_schedule_file: Path | None = None  # 데이터베이스 백업 일정 파일 값이 아직 없음을 나타낸다
    database_endpoint: DatabaseEndpoint | None = None  # 데이터베이스 엔드포인트 값이 아직 없음을 나타낸다
    alb_probe: AlbProbeSettings | None = None  # ALB 응답 검사 값이 아직 없음을 나타낸다
    network_interface_pattern: str = Field(default="eth.*|en.*", min_length=1, max_length=256)  # network_interface_pattern 필드의 허용값과 기본 동작을 지정한다
    vpc_mode: VpcMode | None = None  # VPC 실행 모드 값이 아직 없음을 나타낸다
    vpc_id: VpcId | None = None  # VPC ID 값이 아직 없음을 나타낸다
    configuration_id: str | None = None  # 구성 ID 값이 아직 없음을 나타낸다
    terraform_lineage: UUID | None = None  # terraform_lineage 값이 아직 없음을 나타낸다
    state_source: str | None = Field(default=None, pattern=REFERENCE)  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    vpc_owner: str | None = Field(default=None, pattern=r"^[0-9]{12}$")  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    vpc_project: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")  # 스택 설정에서 허용하는 입력 형식을 정규식으로 제한한다
    _legacy: bool = PrivateAttr(default=False)  # PrivateAttr 호출 결과를 _legacy 값으로 사용한다
    _includes_vmware: bool = PrivateAttr(default=False)  # PrivateAttr 호출 결과를 _includes_vmware 값으로 사용한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def legacy(self) -> bool:  # legacy를 호출 시점의 속성값으로 계산한다
        return self._legacy  # self._legacy를 호출부에 반환한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def includes_vmware(self) -> bool:  # includes_vmware를 호출 시점의 속성값으로 계산한다
        return self._includes_vmware  # self._includes_vmware를 호출부에 반환한다


class StackRegistry(BaseModel):  # 스택 설정 요청이나 응답에서 StackRegistry를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    default_stack_id: StackId | None  # 기본 스택 ID 필드의 자료형을 지정한다
    stacks: list[StackConfig]  # 스택 목록 필드의 자료형을 지정한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def default(self) -> StackConfig | None:  # 기본을 호출 시점의 속성값으로 계산한다
        return next((stack for stack in self.stacks if stack.stack_id == self.default_stack_id), None)  # next 호출 결과를 반환한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def validate_scopes(self):  # 스택 설정 입력값이 모델의 조건에 맞는지 검증한다
        ids = {stack.stack_id for stack in self.stacks}  # ID 목록 값을 결정할 조건을 비교한다
        projects = {stack.project for stack in self.stacks}  # projects 값을 결정할 조건을 비교한다
        if (len(ids) != len(self.stacks) or len(projects) != len(self.stacks)  # 스택 설정에서 항목 수가 허용 범위에 있는지 확인한다
                or (self.default_stack_id not in ids and (self.default_stack_id is not None or bool(ids)))):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise ValueError("Stack IDs and project labels must be unique and the default must be registered")  # 스택 설정에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


class StackSummary(BaseModel):  # 스택 설정 요청이나 응답에서 StackSummary를 검증할 기준을 정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    display_name: str  # 표시 이름 필드의 자료형을 지정한다
    os: str | None  # os 필드의 자료형을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    vpc_status: Literal["not_checked", "observed", "not_created", "unavailable"] = "not_checked"  # 스택 설정의 VPC 상태를 정한다
    alb_probes_configured: bool | None = None  # ALB 응답 검사 목록 설정 여부 값이 아직 없음을 나타낸다
    vpc_mode: VpcMode | None = None  # VPC 실행 모드 값이 아직 없음을 나타낸다
    terraform_available: bool | None = None  # Terraform 가용 값이 아직 없음을 나타낸다
    configuration_id: str | None = None  # 구성 ID 값이 아직 없음을 나타낸다


class WebStackRegistry(BaseModel):  # 스택 설정 요청이나 응답에서 WebStackRegistry를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    stacks: list[StackConfig] = Field(default_factory=list)  # 스택 목록 필드의 허용값과 기본 동작을 지정한다
    display_names: dict[StackId, str] = Field(default_factory=dict)  # 표시 이름 목록 필드의 허용값과 기본 동작을 지정한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def validate_web_stacks(self):  # 스택 설정 입력값이 모델의 조건에 맞는지 검증한다
        claims = set()  # 신청 목록 항목을 모을 빈 공간을 준비한다
        for item in self.stacks:  # 스택 설정에서 항목을 하나씩 처리한다
            if (not item.vpc_mode or not item.terraform_lineage  # item.vpc_mode 조건이 성립하지 않는 경우를 처리한다
                    or (item.vpc_mode == "pending" and (item.configuration_id is not None or item.vpc_id is not None))  # 미구성 스택은 아직 폴더나 VPC에 연결되지 않았다
                    or (item.vpc_mode == "existing" and not item.vpc_id)  # 앞 조건이 거짓이면 이 조건도 검사한다
                    or (item.vpc_mode in ("new", "terraform") and (item.vpc_id or not item.configuration_id))  # 앞 조건이 거짓이면 이 조건도 검사한다
                    or (item.state_source and (item.vpc_mode != "existing" or not item.vpc_owner  # 앞 조건이 거짓이면 이 조건도 검사한다
                                               or item.configuration_id != "worktree"))):  # 앞 조건이 거짓이면 이 조건도 검사한다
                raise ValueError("Incomplete web stack registration")  # 스택 설정에서 ValueError을 호출부에 전달한다
            if item.vpc_id:  # 스택 설정의 VPC 식별자 조건을 검사한다
                claim = (item.region, item.vpc_id)  # 스택 설정의 claim을 정한다
                if claim in claims:  # claim 조건에 따라 스택 설정 처리를 나눈다
                    raise ValueError("Duplicate attached VPC")  # 스택 설정에서 ValueError을 호출부에 전달한다
                claims.add(claim)  # 신청 목록에 항목을 추가한다
        return self  # self을 호출부에 반환한다


class StackList(BaseModel):  # 스택 설정 요청이나 응답에서 StackList을 검증할 기준을 정한다
    stacks: list[StackSummary]  # 스택 목록 필드의 자료형을 지정한다
    default_stack_id: str | None  # 기본 스택 ID 필드의 자료형을 지정한다
    hidden_stacks: list[StackSummary] = Field(default_factory=list, exclude_if=lambda stacks: not stacks)  # hidden_stacks 필드의 허용값과 기본 동작을 지정한다


class ExpectedResource(BaseModel):  # 스택 설정 요청이나 응답에서 ExpectedResource를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    key: str = Field(min_length=1)  # 키 필드의 허용값과 기본 동작을 지정한다
    kind: str = Field(min_length=1)  # 유형 필드의 허용값과 기본 동작을 지정한다
    enabled: bool  # 사용 여부 필드의 자료형을 지정한다
    aws_id: str | None = None  # AWS ID 값이 아직 없음을 나타낸다
    availability_zone: str | None = None  # 가용 영역 값이 아직 없음을 나타낸다
    cidrs: list[str] = Field(default_factory=list)  # cidrs 필드의 허용값과 기본 동작을 지정한다
    role: str | None = None  # 역할 값이 아직 없음을 나타낸다


class ExpectedLink(BaseModel):  # 스택 설정 요청이나 응답에서 ExpectedLink을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    from_key: str  # from_key 필드의 자료형을 지정한다
    to_key: str  # to_key 필드의 자료형을 지정한다
    kind: str  # 유형 필드의 자료형을 지정한다


class NginxAccess(BaseModel):  # 스택 설정 요청이나 응답에서 NginxAccess을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    url: str  # URL 필드의 자료형을 지정한다
    edge_arn: str | None = None  # 외부 진입점 ARN 값이 아직 없음을 나타낸다
    group_arn: str | None = None  # 그룹 ARN 값이 아직 없음을 나타낸다
    vpc_id: VpcId | None = None  # VPC ID 값이 아직 없음을 나타낸다


class ExpectedTopology(BaseModel):  # 스택 설정 요청이나 응답에서 ExpectedTopology를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    source: Literal["terraform-expected", "terraform-state"] = "terraform-expected"  # 스택 설정의 원본을 정한다
    stack_id: StackId  # 스택 ID 필드의 자료형을 지정한다
    revision: str = Field(min_length=1)  # 리비전 필드의 허용값과 기본 동작을 지정한다
    resources: list[ExpectedResource]  # 리소스 목록 필드의 자료형을 지정한다
    links: list[ExpectedLink]  # 연결 목록 필드의 자료형을 지정한다
    nginx_access: dict[str, NginxAccess] = Field(default_factory=dict)  # Nginx 접속 필드의 허용값과 기본 동작을 지정한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def validate_links(self):  # 스택 설정 입력값이 모델의 조건에 맞는지 검증한다
        keys = {resource.key for resource in self.resources}  # keys 값을 결정할 조건을 비교한다
        if len(keys) != len(self.resources) or any(link.from_key not in keys or link.to_key not in keys for link in self.links):  # 스택 설정에서 항목 수가 허용 범위에 있는지 확인한다
            raise ValueError("Expected topology contains duplicate keys or unregistered link endpoints")  # 스택 설정에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


class StackConfigError(ValueError):  # 스택 설정 관련 데이터와 동작을 StackConfigError 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


def web_registry_path() -> Path | None:  # 스택 설정의 web_registry_path 결과를 Path | None 형식으로 반환한다
    value = os.getenv("MGMT_WEB_STACKS_FILE", "").strip()  # 값을 MGMT_WEB_STACKS_FILE에서 읽는다
    return Path(value) if value else None  # Path 호출 결과를 반환한다


def load_web_stack_registry() -> WebStackRegistry:  # 스택 설정에서 Web 스택 등록 정보를 불러온다
    path = web_registry_path()  # web_registry_path 호출 결과를 경로 값으로 사용한다
    if path is None:  # 경로 값이 있는지 확인한다
        return WebStackRegistry()  # WebStackRegistry 호출 결과를 반환한다
    try:  # 스택 설정 작업 중 발생할 예외를 이 범위에서 처리한다
        return WebStackRegistry.model_validate_json(path.read_bytes())  # model_validate_json 호출 결과를 반환한다
    except FileNotFoundError:  # 스택 설정에서 FileNotFoundError을 받아 처리한다
        return WebStackRegistry()  # WebStackRegistry 호출 결과를 반환한다
    except (OSError, ValueError):  # 스택 설정에서 OSError, ValueError을 받아 처리한다
        raise StackConfigError("웹에서 등록한 스택 설정 파일을 확인하세요.") from None  # 스택 설정의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def load_stack_registry() -> StackRegistry | None:  # 스택 설정에서 스택 등록 정보를 불러온다
    location = os.getenv("MGMT_STACKS_FILE", "").strip()  # location을 MGMT_STACKS_FILE에서 읽는다
    web = load_web_stack_registry()  # load_web_stack_registry 호출 결과를 Web 값으로 사용한다
    if not location and not web.stacks and not web.display_names:  # location 조건이 성립하지 않는 경우를 처리한다
        return None  # 스택 설정 결과가 없음을 반환한다
    try:  # 스택 설정 작업 중 발생할 예외를 이 범위에서 처리한다
        seed = StackRegistry.model_validate_json(Path(location).read_bytes()) if location else StackRegistry(  # 조건에 맞춰 seed를 선택한다
            default_stack_id=None, stacks=[],  # 스택 설정의 기본 스택 ID를 정한다
        )  # load_stack_registry의 인수 구성을 마친다
        stacks = []  # 스택 목록 항목을 모을 빈 공간을 준비한다
        for stack in seed.stacks:  # 스택 설정에서 스택을 하나씩 처리한다
            paths = {field: Path(location).parent / value  # 스택 설정의 경로 목록을 정한다
                     for field in ("audit_nodes_file", "recovery_status_file", "expected_topology_file",  # 스택 설정에서 field를 하나씩 처리한다
                                   "database_backup_schedule_file")  # 데이터베이스 백업 일정 파일을 load_stack_registry 처리에 사용한다
                     if (value := getattr(stack, field)) is not None}  # 값 값이 있는지 확인한다
            if stack.stack_id in web.display_names:  # 스택 설정의 스택 식별자 조건을 검사한다
                paths["display_name"] = web.display_names[stack.stack_id]  # 경로 목록에 키별 값을 기록한다
            resolved = stack.model_copy(update=paths)  # model_copy 호출 결과를 resolved 값으로 사용한다
            resolved._includes_vmware = resolved.stack_id == seed.default_stack_id  # resolved._includes_vmware 값을 결정할 조건을 비교한다
            stacks.append(resolved)  # 스택 목록에 항목을 추가한다
        stacks.extend(web.stacks)  # 스택 목록에 항목을 추가한다
        default = seed.default_stack_id or (stacks[0].stack_id if stacks else None)  # 기본을 load_stack_registry 처리에 사용한다
        registry = StackRegistry(default_stack_id=default, stacks=stacks)  # StackRegistry 호출 결과를 등록 정보 값으로 사용한다
        recovery_dirs = [stack.recovery_status_file.parent.resolve() for stack in stacks if stack.recovery_status_file]  # recovery_dirs 값을 결정할 조건을 비교한다
        if len(set(recovery_dirs)) != len(recovery_dirs):  # 스택 설정에서 항목 수가 허용 범위에 있는지 확인한다
            raise ValueError("Recovery watchers need separate state directories")  # 스택 설정에서 ValueError을 호출부에 전달한다
        return registry  # 등록 정보를 호출부에 반환한다
    except (OSError, ValueError):  # 스택 설정에서 OSError, ValueError을 받아 처리한다
        raise StackConfigError("등록된 스택 설정 파일을 확인하세요.") from None  # 스택 설정의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def legacy_stack() -> StackConfig | None:  # 스택 설정의 legacy_stack 결과를 StackConfig | None 형식으로 반환한다
    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION")  # 리전을 AWS_REGION에서 읽는다
    project = os.getenv("MGMT_AWS_PROJECT")  # 프로젝트를 MGMT_AWS_PROJECT에서 읽는다
    if not region or not project or not project.strip():  # 리전 조건이 성립하지 않는 경우를 처리한다
        return None  # 스택 설정 결과가 없음을 반환한다
    # Existing standalone deployments may use tags outside the registered stack ID format.
    stack = StackConfig.model_construct(stack_id=project, display_name=project, os=os.getenv("MGMT_AWS_OS"),  # 스택을 실행 환경에서 읽는다
                                        project=project, region=region)  # 스택 설정의 프로젝트를 정한다
    stack._legacy = True  # stack._legacy를 참으로 설정한다
    stack._includes_vmware = True  # stack._includes_vmware를 참으로 설정한다
    return stack  # 스택을 호출부에 반환한다


def selected_stack(stack_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None) -> StackConfig | None:  # 요청한 스택 ID가 관리 목록에 있는지 검사한다
    registry = load_stack_registry()  # load_stack_registry 호출 결과를 등록 정보 값으로 사용한다
    if registry is None:  # 등록 정보 값이 있는지 확인한다
        if stack_id is None:  # 스택 ID 값이 있는지 확인한다
            return None  # 스택 설정 결과가 없음을 반환한다
        legacy = legacy_stack()  # legacy_stack 호출 결과를 legacy 값으로 사용한다
        if legacy and legacy.stack_id == stack_id:  # 스택 설정의 스택 식별자 조건을 검사한다
            return legacy  # legacy를 호출부에 반환한다
    else:  # 스택 설정에서 앞 조건에 해당하지 않는 경우를 처리한다
        requested = registry.default_stack_id if stack_id is None else stack_id  # 요청 값을 결정할 조건을 비교한다
        if requested is None:  # 요청 값이 있는지 확인한다
            return None  # 스택 설정 결과가 없음을 반환한다
        for stack in registry.stacks:  # 스택 설정에서 스택을 하나씩 처리한다
            if stack.stack_id == requested:  # 스택 설정의 스택 식별자 조건을 검사한다
                return stack  # 스택을 호출부에 반환한다
    raise HTTPException(status_code=404, detail={"code": "STACK_NOT_FOUND", "message": "등록된 스택을 찾지 못했습니다."})  # 스택 설정 처리를 중단하고 code 오류를 알린다


StackSelection = Annotated[StackConfig | None, Depends(selected_stack)]  # 지정한 위치에서 스택 선택 정보를 읽는다
