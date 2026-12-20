import json
import re  # CCE 결과 형식에 필요한 re 모듈을 불러온다
from datetime import datetime  # datetime에서 datetime를 가져온다
from hashlib import sha256  # hashlib에서 sha256를 가져온다
from ipaddress import IPv4Address  # ipaddress에서 IPv4Address을 가져온다
from shlex import join  # shlex에서 join을 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from pydantic import (BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, PrivateAttr, StringConstraints, ValidationError,  # pydantic에서 BaseModel 등 7개 이름을 가져온다
                      model_validator)  # model_validator을 CCE 결과 형식 처리에 사용한다

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]  # CCE 결과 형식의 노드 ID를 정한다
Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]  # CCE 결과 형식의 리비전을 정한다
Verdict = Literal["pass", "fail", "unknown"]  # 지정한 위치에서 Verdict을 읽는다
Assessment = Literal["automatic", "manual", "not_applicable", "error"]  # 지정한 위치에서 Assessment을 읽는다
AuditScope = Literal["auto", "linux", "nginx", "fastapi", "postgresql"]  # 지정한 위치에서 점검 범위를 읽는다
CceScope = Literal["linux", "nginx", "postgresql"]  # 지정한 위치에서 CCE 범위를 읽는다
ScanScope = Literal["auto", "linux", "nginx", "postgresql"]  # 지정한 위치에서 ScanScope를 읽는다
DbmsRole = Literal["writer", "streaming"]  # 지정한 위치에서 DBMS 역할을 읽는다

HIDDEN = "(값 숨김)"  # CCE 결과 형식의 HIDDEN을 정한다
# 노드의 ansible/audit/files/cce_checks.py가 먼저 가리고, 저장·조회할 때 여기서 한 번 더 가린다.
# 두 규칙은 api/tests/test_check_observations.py가 대조한다. 줄 전체가 아니라 값만 바꾼다.
SECRET_PATTERNS = (  # CCE 결과 형식의 SECRET_PATTERNS을 정한다
    (re.compile(r"-----BEGIN [A-Z0-9 ]*-----.*?(?:-----END [A-Z0-9 ]*-----|\Z)", re.S), HIDDEN),  # compile를 CCE 결과 형식 처리에 사용한다
    (re.compile(r"SCRAM-SHA-256\$[^\s,;'\"]+"), HIDDEN),  # compile를 CCE 결과 형식 처리에 사용한다
    (re.compile(r"\bmd5[0-9a-fA-F]{32}\b"), HIDDEN),  # compile를 CCE 결과 형식 처리에 사용한다
    (re.compile(r"\bpostgres(?:ql)?://\S+", re.I), HIDDEN),  # compile를 CCE 결과 형식 처리에 사용한다
    (re.compile(r"\b(\w*password|PGPASSWORD|sslkey)(\s*[=:]\s*)(?!\(값 숨김\))(?:'[^']*'|\"[^\"]*\"|[^\s,;]+)", re.I), r"\1\2" + HIDDEN),  # ‘값 숨김’ 문구를 CCE 결과 형식에 포함한다
)  # CCE 결과 형식의 인수 구성을 마친다


def redact(text: str) -> str:  # CCE 결과 형식의 redact 결과를 str 형식으로 반환한다
    for pattern, replacement in SECRET_PATTERNS:  # CCE 결과 형식에서 pattern, replacement을 하나씩 처리한다
        text = pattern.sub(replacement, text)  # sub 호출 결과를 문자열 값으로 사용한다
    return text  # 문자열을 호출부에 반환한다


def _redacted(limit: int):  # 한도를 받아 CCE 결과 형식의 _redacted 작업을 처리한다
    def clean(value):  # 값을 받아 CCE 결과 형식의 clean 작업을 처리한다
        return redact(value)[:limit] if isinstance(value, str) else value  # redact 호출 결과를 반환한다
    return BeforeValidator(clean)  # BeforeValidator 호출 결과를 반환한다


ObservationText = Annotated[str, _redacted(200), Field(max_length=200)]  # 관측 문자열 필드의 허용값과 기본 동작을 지정한다
VerdictReason = Annotated[str, _redacted(600), Field(max_length=600)]  # VerdictReason 필드의 허용값과 기본 동작을 지정한다

# 조각은 SQL 문장이라 SECRET_PATTERNS에 비밀번호 상수(PASSWORD '…')를 더해 검사한다.
# 노드의 cce_checks.SNIPPET_SECRET_PATTERNS와 같으며 api/tests/test_fix_snippet.py가 둘을 대조한다.
SNIPPET_SECRET_PATTERNS = (re.compile(r"\bPASSWORD\s+E?'", re.I), *(pattern for pattern, _ in SECRET_PATTERNS))  # SNIPPET_SECRET_PATTERNS 검사에 쓸 정규식을 미리 컴파일한다


class AuditSsmRoute(BaseModel):  # CCE 결과 형식 요청이나 응답에서 AuditSsmRoute를 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    region: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+$", max_length=32)]  # CCE 결과 형식의 리전을 정한다
    vpc_id: Annotated[str, StringConstraints(pattern=r"^vpc-[a-f0-9]{8}(?:[a-f0-9]{9})?$")]  # CCE 결과 형식의 VPC ID를 정한다
    node_id: Annotated[str, StringConstraints(pattern=r"^i-[a-f0-9]{8}(?:[a-f0-9]{9})?$")]  # CCE 결과 형식의 노드 ID를 정한다
    host_key: Annotated[str, StringConstraints(pattern=r"^ssh-ed25519 [A-Za-z0-9+/]+={0,2}$", max_length=160)]  # CCE 결과 형식의 호스트 키를 정한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def socket_name(self) -> str:  # 소켓 이름을 호출 시점의 속성값으로 계산한다
        return f"cce-{self.region}-{self.node_id}.sock"  # CCE 결과 형식 처리 결과를 호출부에 반환한다


class NodeSettings(BaseModel):  # CCE 결과 형식 요청이나 응답에서 NodeSettings을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    name: str = Field(min_length=1, max_length=256)  # 이름 필드의 허용값과 기본 동작을 지정한다
    address: IPv4Address  # 주소 필드의 자료형을 지정한다
    ssh_user: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")]  # CCE 결과 형식의 SSH 사용자를 정한다
    ssh_port: int = Field(ge=1, le=65535)  # SSH 포트 필드의 허용값과 기본 동작을 지정한다
    allow_auditd_repair: bool = False  # allow_auditd_repair을 거짓으로 설정한다
    ssm: AuditSsmRoute | None = None  # SSM 값이 아직 없음을 나타낸다

    _legacy_profile: dict[str, str] | None = PrivateAttr(default=None)

    @model_validator(mode="wrap")
    @classmethod
    def read_previous_inventory(cls, value, handler):
        # 이전 인벤토리의 선택값은 기존 서버 지문을 대조할 때만 쓴다.
        if not isinstance(value, dict) or "scap" not in value:
            return handler(value)
        current = dict(value)
        previous = current.pop("scap")
        node = handler(current)
        if previous is not None:
            if (not isinstance(previous, dict) or previous.keys() != {"datastream", "profile"}
                    or not all(isinstance(item, str) for item in previous.values())):
                raise ValueError("기존 점검 대상 설정을 확인하세요.")
            node._legacy_profile = {key: previous[key] for key in ("datastream", "profile")}
        return node

    def fingerprint(self) -> str:
        # 등록 지문은 필드 순서와 null까지 포함하므로 이전 보고서와 같은 형식으로 계산한다.
        fields = self.model_dump(mode="json", exclude={"ssm"})
        fields["scap"] = self._legacy_profile
        if self.ssm is not None:
            fields["ssm"] = self.ssm.model_dump(mode="json")
        encoded = json.dumps(fields, ensure_ascii=False, separators=(",", ":"))
        return sha256(encoded.encode()).hexdigest()


class AuditTarget(BaseModel):  # CCE 결과 형식 요청이나 응답에서 AuditTarget을 검증할 기준을 정한다
    id: NodeId  # ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    allow_auditd_repair: bool  # allow_auditd_repair 필드의 자료형을 지정한다
    # SSM 경로로 등록한 노드의 EC2 인스턴스 ID. SSH로 등록한 노드는 None이다.
    instance_id: str | None = None  # 인스턴스 ID 값이 아직 없음을 나타낸다


class ScopeOption(BaseModel):  # CCE 결과 형식 요청이나 응답에서 ScopeOption을 검증할 기준을 정한다
    id: ScanScope  # ID 필드의 자료형을 지정한다
    label: str  # 라벨 필드의 자료형을 지정한다
    service: str | None = None  # 서비스 값이 아직 없음을 나타낸다


class CceCheck(BaseModel):  # CCE 결과 형식 요청이나 응답에서 CceCheck을 검증할 기준을 정한다
    code: str = Field(min_length=1, max_length=200)  # 코드 필드의 허용값과 기본 동작을 지정한다
    scope: CceScope  # 범위 필드의 자료형을 지정한다
    title: str = Field(min_length=1, max_length=256)  # 제목 필드의 허용값과 기본 동작을 지정한다
    script: str | None = None  # 스크립트 값이 아직 없음을 나타낸다


FixCode = Annotated[str, StringConstraints(pattern=r"^((?:[UD]|WEB)-[0-9]{2}|linux\.auditd\.service)$")]  # CCE 결과 형식의 조치 코드를 정한다
ConsentFlag = Literal["--accept-access-impact", "--accept-shadow-group-impact"]  # 지정한 위치에서 ConsentFlag을 읽는다
BackupId = Annotated[str, StringConstraints(pattern=r"^[0-9]{8}T[0-9]{6}Z\.[A-Za-z0-9]{8}$")]  # CCE 결과 형식의 백업 ID를 정한다


def is_dbms(code: str) -> bool:  # CCE 결과 형식에서 dbms 조건을 확인한다
    return code.startswith("D-")  # startswith 호출 결과를 반환한다


class FixInput(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixInput을 검증할 기준을 정한다
    name: str  # 이름 필드의 자료형을 지정한다
    format: str  # format 필드의 자료형을 지정한다
    description: str  # 설명 필드의 자료형을 지정한다
    example: JsonValue  # example 필드의 자료형을 지정한다
    required: bool  # required 필드의 자료형을 지정한다


class FixPlatformCommands(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixPlatformCommands을 검증할 기준을 정한다
    platform: str  # platform 필드의 자료형을 지정한다
    command_template: list[str]  # 명령 템플릿 필드의 자료형을 지정한다
    rollback_command: list[str]  # rollback_command 필드의 자료형을 지정한다


class FixCommand(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixCommand를 검증할 기준을 정한다
    kind: Literal["apply", "rollback", "reference", "describe"]  # 유형 필드의 자료형을 지정한다
    text: str  # 문자열 필드의 자료형을 지정한다
    platform: str | None = None  # platform 값이 아직 없음을 나타낸다


class FixDescription(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixDescription을 검증할 기준을 정한다
    mode: Literal["auto", "manual"]  # 실행 모드 필드의 자료형을 지정한다
    description: str  # 설명 필드의 자료형을 지정한다
    impact: str  # impact 필드의 자료형을 지정한다
    requires_consent: bool  # requires_consent 필드의 자료형을 지정한다
    consent_flag: ConsentFlag | None  # consent_flag 필드의 자료형을 지정한다
    command_template: list[str]  # 명령 템플릿 필드의 자료형을 지정한다
    rollback_command: list[str]  # rollback_command 필드의 자료형을 지정한다
    inputs: list[FixInput]  # 입력값 필드의 자료형을 지정한다
    commands: list[FixCommand] = Field(default_factory=list)  # 명령 목록 필드의 허용값과 기본 동작을 지정한다
    web_commands: list[str] = Field(default_factory=list, exclude=True)  # Web 명령 목록 필드의 허용값과 기본 동작을 지정한다
    platform_commands: list[FixPlatformCommands] = Field(default_factory=list)  # platform_commands 필드의 허용값과 기본 동작을 지정한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def collect_commands(self):  # CCE 결과 형식 입력값이 모델의 조건에 맞는지 검증한다
        # Older reports only have platform_commands or web_commands.
        if not self.commands:  # self.commands 조건이 성립하지 않는 경우를 처리한다
            self.commands = [FixCommand(kind="reference", text=line) for line in self.web_commands]  # 명령 목록 값을 결정할 조건을 비교한다
            for variant in self.platform_commands:  # CCE 결과 형식에서 variant을 하나씩 처리한다
                self.commands.extend([  # self.commands에 항목을 추가한다
                    FixCommand(kind="apply", text=join(variant.command_template), platform=variant.platform),  # CCE 결과 형식에서 FixCommand를 호출한다
                    FixCommand(kind="rollback", text=join(variant.rollback_command), platform=variant.platform),  # CCE 결과 형식에서 FixCommand를 호출한다
                ])  # collect_commands의 값 구성을 마친다
        if not any(item.platform is None and item.kind in ("apply", "describe") for item in self.commands):  # CCE 결과 형식에서 조건을 만족하는 항목이 없는지 확인한다
            self.commands[:0] = [  # self.commands에 키별 값을 기록한다
                FixCommand(kind="describe" if "--describe" in self.command_template else "apply",  # CCE 결과 형식에서 FixCommand를 호출한다
                           text=join(self.command_template)),  # join 호출 결과를 문자열 값으로 사용한다
                FixCommand(kind="rollback", text=join(self.rollback_command)),  # CCE 결과 형식에서 FixCommand를 호출한다
            ]  # collect_commands의 값 구성을 마친다
        return self  # self을 호출부에 반환한다


class ChangeEvidence(BaseModel):  # CCE 결과 형식 요청이나 응답에서 ChangeEvidence를 검증할 기준을 정한다
    status: Verdict  # 상태 필드의 자료형을 지정한다
    evidence: str = Field(max_length=1024)  # 판정 근거 필드의 허용값과 기본 동작을 지정한다


class FixResult(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixResult을 검증할 기준을 정한다
    code: FixCode  # 코드 필드의 자료형을 지정한다
    contract_version: Literal[2]  # contract_version 필드의 자료형을 지정한다
    operation: Literal["dry-run", "apply", "rollback"]  # operation 필드의 자료형을 지정한다
    outcome: str  # outcome 필드의 자료형을 지정한다
    changed: bool  # 변경된 필드의 자료형을 지정한다
    backup_id: BackupId | None  # 백업 ID 필드의 자료형을 지정한다
    rollback: str  # rollback 필드의 자료형을 지정한다
    plan: list[str]  # 계획 필드의 자료형을 지정한다
    message: str  # 메시지 필드의 자료형을 지정한다
    before: ChangeEvidence | None  # 변경 전 필드의 자료형을 지정한다
    after: ChangeEvidence | None  # 변경 후 필드의 자료형을 지정한다
    reason_code: str | None = None  # 사유 코드 값이 아직 없음을 나타낸다
    # CCE-DBMS만 내보낸다. 동의가 필요한지는 미리보기 계획에 따라 달라질 수 있다(D-26).
    consent_required: bool = False  # consent_required를 거짓으로 설정한다
    consent_flag: ConsentFlag | None = None  # consent_flag 값이 아직 없음을 나타낸다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def partial(self) -> bool:  # partial을 호출 시점의 속성값으로 계산한다
        """수동 조치가 남았지만 적용한 변경과 백업을 유지하는 CCE-DBMS 결과."""  # CCE 결과 형식 모듈의 책임을 문서화한다
        return (is_dbms(self.code) and self.outcome == "incomplete" and self.reason_code == "manual_action_required"  # CCE 결과 형식의 조건 충족 여부를 반환한다
                and self.changed and self.backup_id is not None and self.rollback == "not_requested")  # self.changed 값이 있는지 확인한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def standby_skipped(self) -> bool:  # standby_skipped를 호출 시점의 속성값으로 계산한다
        return is_dbms(self.code) and self.outcome == "no_change" and self.reason_code == "standby_skipped"  # is_dbms 호출 결과를 반환한다


class FixJob(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixJob를 검증할 기준을 정한다
    revision: Revision
    id: UUID  # ID 필드의 자료형을 지정한다
    source_id: UUID  # 원본 ID 필드의 자료형을 지정한다
    node_id: NodeId  # 노드 ID 필드의 자료형을 지정한다
    code: FixCode  # 코드 필드의 자료형을 지정한다
    operation: Literal["preview", "apply", "rollback"]  # operation 필드의 자료형을 지정한다
    state: Literal["queued", "running", "ready", "failed", "succeeded"]  # 상태 필드의 자료형을 지정한다
    queue_position: int | None = Field(default=None, ge=1)
    stage: Literal["preview", "verifying", "applying", "rollback"] | None = None
    recheck_id: UUID | None = None
    recheck_state: Literal["queued", "running", "succeeded", "failed"] | None = None
    preview: FixResult | None  # 미리보기 필드의 자료형을 지정한다
    result: FixResult | None  # 결과 필드의 자료형을 지정한다
    backup_id: BackupId | None  # 백업 ID 필드의 자료형을 지정한다
    error: str | None  # 오류 필드의 자료형을 지정한다


class FindingGuide(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FindingGuide를 검증할 기준을 정한다
    edition: int | None = Field(default=None, ge=2000, le=2100)  # edition 필드의 허용값과 기본 동작을 지정한다
    page: int | None = Field(default=None, ge=1, le=2000)  # 페이지 필드의 허용값과 기본 동작을 지정한다
    severity: Literal["상", "중", "하"] | None = None  # severity 값이 아직 없음을 나타낸다
    category: str = Field(min_length=1, max_length=120)  # category 필드의 허용값과 기본 동작을 지정한다
    check: str = Field(min_length=1, max_length=600)  # 검사 필드의 허용값과 기본 동작을 지정한다
    remediation: str = Field(min_length=1, max_length=800)  # remediation 필드의 허용값과 기본 동작을 지정한다
    method: Literal["automatic", "manual"]  # method 필드의 자료형을 지정한다
    script: bool = False  # 스크립트를 거짓으로 설정한다
    remediable: bool = False  # remediable를 거짓으로 설정한다
    fix_revision: Revision | None = None  # 조치 리비전 값이 아직 없음을 나타낸다
    fix: FixDescription | None = None  # 조치 값이 아직 없음을 나타낸다


class CheckObservation(BaseModel):  # CCE 결과 형식 요청이나 응답에서 CheckObservation을 검증할 기준을 정한다
    """판정에 쓴 현재 상태 한 행. CCE-DBMS 결과의 observations 항목이다."""  # CCE 결과 형식 모듈의 책임을 문서화한다
    target: ObservationText  # 대상 필드의 자료형을 지정한다
    current: ObservationText  # 현재 필드의 자료형을 지정한다
    expected: ObservationText | None = None  # 예상 값이 아직 없음을 나타낸다
    ok: bool | None = None  # ok 값이 아직 없음을 나타낸다
    decisive: bool = False  # decisive를 거짓으로 설정한다
    note: ObservationText | None = None  # note 값이 아직 없음을 나타낸다


SnippetLine = Annotated[str, StringConstraints(max_length=200, pattern=r"^[^\r\n]*$")]  # CCE 결과 형식의 SnippetLine를 정한다


class FixSnippet(BaseModel):  # CCE 결과 형식 요청이나 응답에서 FixSnippet을 검증할 기준을 정한다
    """CCE-DBMS 결과의 fix_snippet. 기준을 어긴 설정만 고치는 줄이며 주석(-- # //)에 현재값과 주의 문구가 있다."""  # CCE 결과 형식 모듈의 책임을 문서화한다
    model_config = ConfigDict(extra="ignore")  # CCE 결과 형식 모델의 입력 처리 방식을 정한다

    language: Literal["sql", "ini", "json", "shell"]  # language 필드의 자료형을 지정한다
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]  # CCE 결과 형식의 제목을 정한다
    lines: list[SnippetLine] = Field(min_length=1, max_length=20)  # 줄 목록 필드의 허용값과 기본 동작을 지정한다

    @model_validator(mode="after")  # 모델 검증 과정에서 아래 검사를 수행한다
    def no_secret(self):  # CCE 결과 형식 입력값이 모델의 조건에 맞는지 검증한다
        if not self.title.strip():  # self.title.strip 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("fix_snippet title is blank")  # CCE 결과 형식에서 ValueError을 호출부에 전달한다
        text = "\n".join([self.title, *self.lines])  # CCE 결과 형식의 문자열을 정한다
        if any(pattern.search(text) for pattern in SNIPPET_SECRET_PATTERNS):  # CCE 결과 형식에서 항목 중 하나라도 조건을 만족하는지 확인한다
            raise ValueError("fix_snippet contains a secret")  # CCE 결과 형식에서 ValueError을 호출부에 전달한다
        return self  # self을 호출부에 반환한다


def _snippet_or_none(value):  # 값을 받아 CCE 결과 형식의 _snippet_or_none 작업을 처리한다
    """형식이 틀리거나 비밀값이 보이면 조각 전체를 null로 둔다. 점검 결과는 거부하지 않는다."""  # CCE 결과 형식 모듈의 책임을 문서화한다
    if value is None:  # 값 값이 있는지 확인한다
        return None  # CCE 결과 형식 결과가 없음을 반환한다
    try:  # CCE 결과 형식 작업 중 발생할 예외를 이 범위에서 처리한다
        return FixSnippet.model_validate(value)  # model_validate 호출 결과를 반환한다
    except ValidationError:  # CCE 결과 형식에서 ValidationError을 받아 처리한다
        return None  # CCE 결과 형식 결과가 없음을 반환한다


class Finding(BaseModel):  # CCE 결과 형식 요청이나 응답에서 Finding을 검증할 기준을 정한다
    code: str = Field(min_length=1, max_length=200)  # 코드 필드의 허용값과 기본 동작을 지정한다
    scope: str = Field(min_length=1, max_length=256)  # 범위 필드의 허용값과 기본 동작을 지정한다
    title: str = Field(min_length=1, max_length=256)  # 제목 필드의 허용값과 기본 동작을 지정한다
    status: Verdict  # 상태 필드의 자료형을 지정한다
    assessment: Assessment | None = None  # assessment 값이 아직 없음을 나타낸다
    evidence: str = Field(max_length=1024)  # 판정 근거 필드의 허용값과 기본 동작을 지정한다
    fix_candidates: list[str] = Field(default_factory=list, max_length=100)  # fix_candidates 필드의 허용값과 기본 동작을 지정한다
    remedy: Literal["enable_auditd"] | None = None  # remedy 값이 아직 없음을 나타낸다
    guide: FindingGuide | None = None  # guide 값이 아직 없음을 나타낸다
    checked_at: datetime | None = None  # 확인 시각 값이 아직 없음을 나타낸다
    verdict_reason: VerdictReason | None = None  # verdict_reason 값이 아직 없음을 나타낸다
    observations: list[CheckObservation] = Field(default_factory=list, max_length=30)  # 관측 목록 필드의 허용값과 기본 동작을 지정한다
    fix_snippet: Annotated[FixSnippet | None, BeforeValidator(_snippet_or_none)] = None  # fix_snippet 값이 아직 없음을 나타낸다


def is_kisa_control(code: str) -> bool:
    """팀이 관리하는 Unix, Web, DBMS 점검 코드만 보고서에 집계한다."""
    return re.fullmatch(r"(?:U|WEB|D)-[0-9]{2}", code) is not None


class Platform(BaseModel):  # CCE 결과 형식 요청이나 응답에서 Platform을 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    version: str  # 버전 필드의 자료형을 지정한다
    label: str  # 라벨 필드의 자료형을 지정한다


class Service(BaseModel):  # CCE 결과 형식 요청이나 응답에서 Service를 검증할 기준을 정한다
    name: str  # 이름 필드의 자료형을 지정한다
    unit: str  # unit 필드의 자료형을 지정한다


class Observation(BaseModel):  # CCE 결과 형식 요청이나 응답에서 Observation을 검증할 기준을 정한다
    source_revisions: dict[Literal["unix", "web", "dbms"], Revision] = Field(default_factory=dict)
    audit_scope: AuditScope = "auto"  # CCE 결과 형식의 점검 범위를 정한다
    platform: Platform  # platform 필드의 자료형을 지정한다
    services: list[Service] = Field(max_length=100)  # 서비스 목록 필드의 허용값과 기본 동작을 지정한다
    findings: list[Finding] = Field(min_length=1, max_length=150)  # 항목별 판정 필드의 허용값과 기본 동작을 지정한다
    address: IPv4Address | None = None  # 주소 값이 아직 없음을 나타낸다
    # DBMS 점검 시점의 역할. pg_is_in_recovery() 결과이며 조회하지 못했거나 DBMS를 점검하지 않았으면 None이다.
    dbms_role: DbmsRole | None = None  # DBMS 역할 값이 아직 없음을 나타낸다

    @model_validator(mode="after")
    def discard_retired_checks(self):
        # 이전 보고서와 구 워커의 결과를 읽을 때 폐기한 외부 규칙을 재집계하지 않는다.
        self.findings = [item for item in self.findings
                         if item.code != "linux.scap" and not item.code.startswith("xccdf_")]
        return self


class CurrentObservation(Observation):  # CCE 결과 형식 관련 데이터와 동작을 CurrentObservation 클래스에 모은다
    # Each of the four independent scopes can contribute up to one scan's results.
    findings: list[Finding] = Field(min_length=1, max_length=600)  # 항목별 판정 필드의 허용값과 기본 동작을 지정한다


class AuditProgress(BaseModel):  # CCE 결과 형식 요청이나 응답에서 AuditProgress을 검증할 기준을 정한다
    stage: Literal["discovering", "staging", "checking", "collecting"]  # stage 필드의 자료형을 지정한다
    scopes: list[CceScope] = Field(max_length=3)  # scopes 필드의 허용값과 기본 동작을 지정한다
    codes: list[str] = Field(max_length=150)  # codes 필드의 허용값과 기본 동작을 지정한다
    platform: str | None = Field(default=None, max_length=256)  # platform 필드의 허용값과 기본 동작을 지정한다


class AuditRun(BaseModel):  # CCE 결과 형식 요청이나 응답에서 AuditRun을 검증할 기준을 정한다
    id: UUID  # ID 필드의 자료형을 지정한다
    node_id: NodeId  # 노드 ID 필드의 자료형을 지정한다
    node_name: str  # 노드 이름 필드의 자료형을 지정한다
    revision: Revision  # 리비전 필드의 자료형을 지정한다
    audit_scope: AuditScope = "auto"  # CCE 결과 형식의 점검 범위를 정한다
    kind: Literal["scan", "repair"]  # 유형 필드의 자료형을 지정한다
    state: Literal["queued", "running", "succeeded", "failed"]  # 상태 필드의 자료형을 지정한다
    requested_at: datetime  # 요청 시각 필드의 자료형을 지정한다
    started_at: datetime | None  # 시작 시각 필드의 자료형을 지정한다
    finished_at: datetime | None  # 종료 시각 필드의 자료형을 지정한다
    error: str | None  # 오류 필드의 자료형을 지정한다
    web16_plan_id: UUID | None = None  # web16_plan_id 값이 아직 없음을 나타낸다
    recheck_code: FixCode | None = None
    queue_position: int | None = Field(default=None, ge=1)
    progress: AuditProgress | None = None  # 진행률 값이 아직 없음을 나타낸다


class AuditDetail(AuditRun):  # CCE 결과 형식 관련 데이터와 동작을 AuditDetail 클래스에 모은다
    snapshot_available: bool | None = None
    report: CurrentObservation | None  # 보고서 필드의 자료형을 지정한다


class StartScans(BaseModel):  # CCE 결과 형식 요청이나 응답에서 StartScans을 검증할 기준을 정한다
    revision: Revision | None = None
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    node_ids: list[NodeId] = Field(min_length=1, max_length=10)  # 노드 ID 목록 필드의 허용값과 기본 동작을 지정한다
    audit_scope: ScanScope = "auto"  # CCE 결과 형식의 점검 범위를 정한다
