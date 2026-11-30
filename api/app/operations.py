import logging
from datetime import UTC
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)

UtcDatetime = Annotated[AwareDatetime, AfterValidator(lambda value: value.astimezone(UTC))]
RunStatus = Literal["running", "succeeded", "failed"]
DeployStep = Literal["preflight", "prepare_hosts", "telegraf", "scap", "postgresql", "fastapi", "nginx", "initial_backup"]
RecoveryStep = Literal["prepare_hosts", "postgresql", "restore"]


class OperationEvent(BaseModel):
    seq: int = Field(ge=0)
    step: DeployStep | RecoveryStep
    status: RunStatus | Literal["skipped"]
    observed_at: UtcDatetime
    node_id: str | None
    evidence: str | None


class OperationRun(BaseModel):
    run_id: UUID
    kind: Literal["deploy", "recovery"]
    vpc_id: str = Field(min_length=1)
    inventory_set: str = Field(min_length=1)
    status: RunStatus
    updated_at: UtcDatetime
    incident_id: str | None
    events: list[OperationEvent]


class OperationRuns(BaseModel):
    runs: list[OperationRun]


def read_operation_runs(directory: Path, vpc_id: str) -> list[OperationRun]:
    try:
        paths = list(directory.iterdir())
    except FileNotFoundError:
        return []

    runs = []
    for path in paths:
        if path.suffix != ".json":
            continue
        try:
            run_id = UUID(path.stem)
        except ValueError:
            continue
        if path.stem != str(run_id) or path.is_symlink() or not path.is_file():
            continue
        try:
            run = OperationRun.model_validate_json(path.read_bytes(), strict=True)
        except FileNotFoundError:
            continue
        except ValidationError:
            logger.warning("Skipping invalid Ansible progress snapshot %s", run_id)
            continue
        if run.run_id == run_id and run.vpc_id == vpc_id:
            runs.append(run)

    return sorted(runs, key=lambda run: (run.updated_at, run.run_id), reverse=True)
