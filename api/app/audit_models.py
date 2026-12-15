import re
from datetime import datetime
from hashlib import sha256
from ipaddress import IPv4Address
from shlex import join
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, StringConstraints, ValidationError,
                      model_validator)

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Verdict = Literal["pass", "fail", "unknown"]
Assessment = Literal["automatic", "manual", "not_applicable", "error"]
AuditScope = Literal["auto", "linux", "nginx", "fastapi", "postgresql"]
CceScope = Literal["linux", "nginx", "postgresql"]
ScanScope = Literal["auto", "linux", "nginx", "postgresql"]
DbmsRole = Literal["writer", "streaming"]

HIDDEN = "(값 숨김)"
# 노드의 ansible/audit/files/cce_checks.py가 먼저 가리고, 저장·조회할 때 여기서 한 번 더 가린다.
# 두 규칙은 api/tests/test_check_observations.py가 대조한다. 줄 전체가 아니라 값만 바꾼다.
SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*-----.*?(?:-----END [A-Z0-9 ]*-----|\Z)", re.S), HIDDEN),
    (re.compile(r"SCRAM-SHA-256\$[^\s,;'\"]+"), HIDDEN),
    (re.compile(r"\bmd5[0-9a-fA-F]{32}\b"), HIDDEN),
    (re.compile(r"\bpostgres(?:ql)?://\S+", re.I), HIDDEN),
    (re.compile(r"\b(\w*password|PGPASSWORD|sslkey)(\s*[=:]\s*)(?!\(값 숨김\))(?:'[^']*'|\"[^\"]*\"|[^\s,;]+)", re.I), r"\1\2" + HIDDEN),
)


def redact(text: str) -> str:
    for pattern, replacement in SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _redacted(limit: int):
    def clean(value):
        return redact(value)[:limit] if isinstance(value, str) else value
    return BeforeValidator(clean)


ObservationText = Annotated[str, _redacted(200), Field(max_length=200)]
VerdictReason = Annotated[str, _redacted(600), Field(max_length=600)]

# 조각은 SQL 문장이라 SECRET_PATTERNS에 비밀번호 상수(PASSWORD '…')를 더해 검사한다.
# 노드의 cce_checks.SNIPPET_SECRET_PATTERNS와 같으며 api/tests/test_fix_snippet.py가 둘을 대조한다.
SNIPPET_SECRET_PATTERNS = (re.compile(r"\bPASSWORD\s+E?'", re.I), *(pattern for pattern, _ in SECRET_PATTERNS))


class ScapPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datastream: Annotated[str, StringConstraints(pattern=r"^/usr/share/xml/scap/ssg/content/ssg-[a-z0-9_-]+-ds\.xml$")]
    profile: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]+$")]


class AuditSsmRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    region: Annotated[str, StringConstraints(pattern=r"^[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+$", max_length=32)]
    vpc_id: Annotated[str, StringConstraints(pattern=r"^vpc-[a-f0-9]{8}(?:[a-f0-9]{9})?$")]
    node_id: Annotated[str, StringConstraints(pattern=r"^i-[a-f0-9]{8}(?:[a-f0-9]{9})?$")]
    host_key: Annotated[str, StringConstraints(pattern=r"^ssh-ed25519 [A-Za-z0-9+/]+={0,2}$", max_length=160)]

    @property
    def socket_name(self) -> str:
        return f"cce-{self.region}-{self.node_id}.sock"


class NodeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=256)
    address: IPv4Address
    ssh_user: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")]
    ssh_port: int = Field(ge=1, le=65535)
    allow_auditd_repair: bool = False
    scap: ScapPolicy | None = None
    ssm: AuditSsmRoute | None = None

    def fingerprint(self) -> str:
        return sha256(self.model_dump_json(exclude={"ssm"} if self.ssm is None else None).encode()).hexdigest()


class AuditTarget(BaseModel):
    id: NodeId
    name: str
    allow_auditd_repair: bool
    # SSM 경로로 등록한 노드의 EC2 인스턴스 ID. SSH로 등록한 노드는 None이다.
    instance_id: str | None = None


class ScopeOption(BaseModel):
    id: ScanScope
    label: str
    service: str | None = None


class CceCheck(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    scope: CceScope
    title: str = Field(min_length=1, max_length=256)
    script: str | None = None


FixCode = Annotated[str, StringConstraints(pattern=r"^((?:[UD]|WEB)-[0-9]{2}|linux\.auditd\.service)$")]
ConsentFlag = Literal["--accept-access-impact", "--accept-shadow-group-impact"]
BackupId = Annotated[str, StringConstraints(pattern=r"^[0-9]{8}T[0-9]{6}Z\.[A-Za-z0-9]{8}$")]


def is_dbms(code: str) -> bool:
    return code.startswith("D-")


class FixInput(BaseModel):
    name: str
    format: str
    description: str
    example: JsonValue
    required: bool


class FixPlatformCommands(BaseModel):
    platform: str
    command_template: list[str]
    rollback_command: list[str]


class FixCommand(BaseModel):
    kind: Literal["apply", "rollback", "reference", "describe"]
    text: str
    platform: str | None = None


class FixDescription(BaseModel):
    mode: Literal["auto", "manual"]
    description: str
    impact: str
    requires_consent: bool
    consent_flag: ConsentFlag | None
    command_template: list[str]
    rollback_command: list[str]
    inputs: list[FixInput]
    commands: list[FixCommand] = Field(default_factory=list)
    web_commands: list[str] = Field(default_factory=list, exclude=True)
    platform_commands: list[FixPlatformCommands] = Field(default_factory=list)

    @model_validator(mode="after")
    def collect_commands(self):
        # Older reports only have platform_commands or web_commands.
        if not self.commands:
            self.commands = [FixCommand(kind="reference", text=line) for line in self.web_commands]
            for variant in self.platform_commands:
                self.commands.extend([
                    FixCommand(kind="apply", text=join(variant.command_template), platform=variant.platform),
                    FixCommand(kind="rollback", text=join(variant.rollback_command), platform=variant.platform),
                ])
        if not any(item.platform is None and item.kind in ("apply", "describe") for item in self.commands):
            self.commands[:0] = [
                FixCommand(kind="describe" if "--describe" in self.command_template else "apply",
                           text=join(self.command_template)),
                FixCommand(kind="rollback", text=join(self.rollback_command)),
            ]
        return self


class ChangeEvidence(BaseModel):
    status: Verdict
    evidence: str = Field(max_length=1024)


class FixResult(BaseModel):
    code: FixCode
    contract_version: Literal[2]
    operation: Literal["dry-run", "apply", "rollback"]
    outcome: str
    changed: bool
    backup_id: BackupId | None
    rollback: str
    plan: list[str]
    message: str
    before: ChangeEvidence | None
    after: ChangeEvidence | None
    reason_code: str | None = None
    # CCE-DBMS만 내보낸다. 동의가 필요한지는 미리보기 계획에 따라 달라질 수 있다(D-26).
    consent_required: bool = False
    consent_flag: ConsentFlag | None = None

    @property
    def partial(self) -> bool:
        """수동 조치가 남았지만 적용한 변경과 백업을 유지하는 CCE-DBMS 결과."""
        return (is_dbms(self.code) and self.outcome == "incomplete" and self.reason_code == "manual_action_required"
                and self.changed and self.backup_id is not None and self.rollback == "not_requested")

    @property
    def standby_skipped(self) -> bool:
        return is_dbms(self.code) and self.outcome == "no_change" and self.reason_code == "standby_skipped"


class FixJob(BaseModel):
    id: UUID
    source_id: UUID
    node_id: NodeId
    code: FixCode
    operation: Literal["preview", "apply", "rollback"]
    state: Literal["queued", "running", "ready", "failed", "succeeded"]
    preview: FixResult | None
    result: FixResult | None
    backup_id: BackupId | None
    error: str | None


class FindingGuide(BaseModel):
    edition: int | None = Field(default=None, ge=2000, le=2100)
    page: int | None = Field(default=None, ge=1, le=2000)
    severity: Literal["상", "중", "하"] | None = None
    category: str = Field(min_length=1, max_length=120)
    check: str = Field(min_length=1, max_length=600)
    remediation: str = Field(min_length=1, max_length=800)
    method: Literal["automatic", "manual"]
    script: bool = False
    remediable: bool = False
    fix_revision: Revision | None = None
    fix: FixDescription | None = None


class CheckObservation(BaseModel):
    """판정에 쓴 현재 상태 한 행. CCE-DBMS 결과의 observations 항목이다."""
    target: ObservationText
    current: ObservationText
    expected: ObservationText | None = None
    ok: bool | None = None
    decisive: bool = False
    note: ObservationText | None = None


SnippetLine = Annotated[str, StringConstraints(max_length=200, pattern=r"^[^\r\n]*$")]


class FixSnippet(BaseModel):
    """CCE-DBMS 결과의 fix_snippet. 기준을 어긴 설정만 고치는 줄이며 주석(-- # //)에 현재값과 주의 문구가 있다."""
    model_config = ConfigDict(extra="ignore")

    language: Literal["sql", "ini", "json", "shell"]
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    lines: list[SnippetLine] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def no_secret(self):
        if not self.title.strip():
            raise ValueError("fix_snippet title is blank")
        text = "\n".join([self.title, *self.lines])
        if any(pattern.search(text) for pattern in SNIPPET_SECRET_PATTERNS):
            raise ValueError("fix_snippet contains a secret")
        return self


def _snippet_or_none(value):
    """형식이 틀리거나 비밀값이 보이면 조각 전체를 null로 둔다. 점검 결과는 거부하지 않는다."""
    if value is None:
        return None
    try:
        return FixSnippet.model_validate(value)
    except ValidationError:
        return None


class Finding(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=256)
    status: Verdict
    assessment: Assessment | None = None
    evidence: str = Field(max_length=1024)
    fix_candidates: list[str] = Field(default_factory=list, max_length=100)
    remedy: Literal["enable_auditd"] | None = None
    cce: Annotated[str, StringConstraints(pattern=r"^CCE-[0-9]+-[0-9]$")] | None = None
    guide: FindingGuide | None = None
    checked_at: datetime | None = None
    verdict_reason: VerdictReason | None = None
    observations: list[CheckObservation] = Field(default_factory=list, max_length=30)
    fix_snippet: Annotated[FixSnippet | None, BeforeValidator(_snippet_or_none)] = None


class Platform(BaseModel):
    id: str
    version: str
    label: str


class Service(BaseModel):
    name: str
    unit: str


class Observation(BaseModel):
    audit_scope: AuditScope = "auto"
    platform: Platform
    services: list[Service] = Field(max_length=100)
    findings: list[Finding] = Field(min_length=1, max_length=150)
    address: IPv4Address | None = None
    # DBMS 점검 시점의 역할. pg_is_in_recovery() 결과이며 조회하지 못했거나 DBMS를 점검하지 않았으면 None이다.
    dbms_role: DbmsRole | None = None


class CurrentObservation(Observation):
    # Each of the four independent scopes can contribute up to one scan's results.
    findings: list[Finding] = Field(min_length=1, max_length=600)


class AuditProgress(BaseModel):
    stage: Literal["discovering", "staging", "checking", "collecting"]
    scopes: list[CceScope] = Field(max_length=3)
    codes: list[str] = Field(max_length=150)
    platform: str | None = Field(default=None, max_length=256)


class AuditRun(BaseModel):
    id: UUID
    node_id: NodeId
    node_name: str
    revision: Revision
    audit_scope: AuditScope = "auto"
    kind: Literal["scan", "repair"]
    state: Literal["queued", "running", "succeeded", "failed"]
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    web16_plan_id: UUID | None = None
    progress: AuditProgress | None = None


class AuditDetail(AuditRun):
    report: CurrentObservation | None


class StartScans(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_ids: list[NodeId] = Field(min_length=1, max_length=10)
    audit_scope: ScanScope = "auto"
