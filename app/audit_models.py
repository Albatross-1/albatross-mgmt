from datetime import datetime
from hashlib import sha256
from ipaddress import IPv4Address
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
Revision = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{40}$")]
Verdict = Literal["pass", "fail", "unknown"]
AuditScope = Literal["auto", "linux", "nginx", "fastapi", "postgresql"]


class ScapPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    datastream: Annotated[str, StringConstraints(pattern=r"^/usr/share/xml/scap/ssg/content/ssg-[a-z0-9_-]+-ds\.xml$")]
    profile: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]+$")]


class NodeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=256)
    address: IPv4Address
    ssh_user: Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")]
    ssh_port: int = Field(ge=1, le=65535)
    allow_auditd_repair: bool = False
    scap: ScapPolicy | None = None

    def fingerprint(self) -> str:
        return sha256(self.model_dump_json().encode()).hexdigest()


class AuditTarget(BaseModel):
    id: NodeId
    name: str
    allow_auditd_repair: bool


class ScopeOption(BaseModel):
    id: AuditScope
    label: str
    service: str | None = None


class FindingGuide(BaseModel):
    edition: int | None = Field(default=None, ge=2000, le=2100)
    page: int | None = Field(default=None, ge=1, le=2000)
    severity: Literal["상", "중", "하"] | None = None
    category: str = Field(min_length=1, max_length=120)
    check: str = Field(min_length=1, max_length=600)
    remediation: str = Field(min_length=1, max_length=800)
    method: Literal["automatic", "manual"]
    script: bool = False


class Finding(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    scope: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=256)
    status: Verdict
    evidence: str = Field(max_length=1024)
    remedy: Literal["enable_auditd"] | None = None
    cce: Annotated[str, StringConstraints(pattern=r"^CCE-[0-9]+-[0-9]$")] | None = None
    guide: FindingGuide | None = None
    checked_at: datetime | None = None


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


class CurrentObservation(Observation):
    # Each of the four independent scopes can contribute up to one scan's results.
    findings: list[Finding] = Field(min_length=1, max_length=600)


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


class AuditDetail(AuditRun):
    report: CurrentObservation | None


class StartScans(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_ids: list[NodeId] = Field(min_length=1, max_length=10)
    audit_scope: AuditScope = "auto"
