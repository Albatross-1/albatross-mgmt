from __future__ import annotations

import argparse
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .database_settings import database_dsn
from .operations import UtcDatetime
from .stacks import StackId, selected_stack

RunStatus = Literal["queued", "running", "succeeded", "failed", "canceled"]
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$")]
EvidenceCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,79}$")]
ACTIVE = {"queued", "running"}


class TerraformEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seq: int = Field(gt=0)
    source: Identifier
    step: EvidenceCode
    status: RunStatus | Literal["skipped"]
    observed_at: UtcDatetime
    resource_address: str | None = Field(default=None, max_length=512)
    aws_id: Identifier | None = None
    evidence: EvidenceCode | None = None


class TerraformRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: UUID
    stack_id: StackId
    source: Identifier
    external_run_id: Identifier
    revision: Identifier
    result_revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    status: RunStatus
    started_at: UtcDatetime | None = None
    updated_at: UtcDatetime
    finished_at: UtcDatetime | None = None


class TerraformRunDetail(TerraformRun):
    events: list[TerraformEvent] = Field(max_length=10_000)

    @model_validator(mode="after")
    def validate_timeline(self):
        if self.result_revision is not None and (
            self.source != "dashboard" or self.status != "succeeded"
            or not any(event.seq == 1 and event.step == "apply" for event in self.events)
        ):
            raise ValueError("A result revision requires a successful dashboard apply")
        if any(time is not None and time > self.updated_at for time in (self.started_at, self.finished_at)):
            raise ValueError("Run timestamps must not be after updated_at")
        if self.started_at and self.finished_at and self.finished_at < self.started_at:
            raise ValueError("Run timestamps are out of order")
        if self.finished_at and self.status in ACTIVE:
            raise ValueError("An active run cannot have a finish timestamp")
        if len({event.seq for event in self.events}) != len(self.events):
            raise ValueError("Duplicate event sequence")
        if any(event.observed_at > self.updated_at for event in self.events):
            raise ValueError("Events must not be after updated_at")
        return self


class TerraformRuns(BaseModel):
    runs: list[TerraformRun]


class TerraformRunStore:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)

    def initialize(self):
        with self.connect() as connection:
            connection.autocommit = True
            connection.execute(Path(__file__).with_name("terraform_runs_schema.sql").read_text(encoding="utf-8"))

    def list(self, stack_id: str, limit: int) -> list[TerraformRun]:
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT run.*, result.revision AS result_revision
                FROM albatross_terraform_run AS run
                LEFT JOIN albatross_terraform_run_result AS result USING (run_id)
                WHERE run.stack_id = %s
                ORDER BY (run.status IN ('queued', 'running')) DESC, run.updated_at DESC, run.run_id DESC LIMIT %s
            """, (stack_id, limit))
            return [TerraformRun.model_validate(row) for row in rows]

    def detail(self, stack_id: str, run_id: UUID) -> TerraformRunDetail | None:
        with self.connect() as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            run = connection.execute("""
                SELECT run.*, result.revision AS result_revision
                FROM albatross_terraform_run AS run
                LEFT JOIN albatross_terraform_run_result AS result USING (run_id)
                WHERE run.stack_id = %s AND run.run_id = %s
            """, (stack_id, run_id)).fetchone()
            if run is None:
                return None
            events = self.events(connection, run_id)
        return TerraformRunDetail.model_validate({**run, "events": list(events.values())})

    def retained_backup_buckets(self, stack_id: str, *, incomplete_only: bool = False) -> list[str]:
        with self.connect() as connection:
            rows = connection.execute("""
                WITH retained AS (
                    SELECT event.run_id, event.seq, event.observed_at, event.aws_id, run.status AS run_status
                    FROM albatross_terraform_run AS run
                    JOIN albatross_terraform_run_event AS event ON event.run_id = run.run_id
                    WHERE run.stack_id = %s AND run.source = 'dashboard'
                      AND event.source = 'dashboard' AND event.step = 'retain_backup'
                      AND event.status = 'succeeded' AND event.evidence = 'backup_bucket_retained'
                      AND event.aws_id IS NOT NULL
                )
                SELECT DISTINCT aws_id FROM retained
                WHERE run_id = (
                    SELECT run_id FROM retained ORDER BY observed_at DESC, run_id DESC, seq DESC LIMIT 1
                )
                AND (NOT %s OR run_status IN ('queued', 'running', 'failed'))
                LIMIT 2
            """, (stack_id, incomplete_only))
            return [row["aws_id"] for row in rows]

    @staticmethod
    def events(connection, run_id: UUID) -> dict[int, TerraformEvent]:
        rows = connection.execute("""
            SELECT seq, source, step, status, observed_at, resource_address, aws_id, evidence
            FROM albatross_terraform_run_event WHERE run_id = %s ORDER BY seq
        """, (run_id,))
        return {row["seq"]: TerraformEvent.model_validate(row) for row in rows}

    def record(self, run: TerraformRunDetail):
        values = run.model_dump(exclude={"events"})
        with self.connect() as connection:
            connection.execute("""
                INSERT INTO albatross_terraform_run (
                    run_id, stack_id, source, external_run_id, revision, status, started_at, updated_at, finished_at
                ) VALUES (
                    %(run_id)s, %(stack_id)s, %(source)s, %(external_run_id)s, %(revision)s, %(status)s,
                    %(started_at)s, %(updated_at)s, %(finished_at)s
                ) ON CONFLICT (run_id) DO NOTHING
            """, values)
            current = connection.execute("SELECT * FROM albatross_terraform_run WHERE run_id = %s FOR UPDATE",
                                         (run.run_id,)).fetchone()
            identity = ("stack_id", "source", "external_run_id", "revision")
            if any(current[key] != values[key] for key in identity):
                raise ValueError("Run identity changed")
            recorded = self.events(connection, run.run_id)
            if any(event.seq in recorded and event != recorded[event.seq] for event in run.events):
                raise ValueError("A recorded Terraform event cannot be replaced")
            if run.updated_at >= current["updated_at"]:
                if ((current["status"] not in ACTIVE and current["status"] != run.status)
                        or (current["status"] == "running" and run.status == "queued")):
                    raise ValueError("A run cannot return to an earlier state")
                if current["started_at"] and run.started_at and current["started_at"] != run.started_at:
                    raise ValueError("Run start timestamp changed")
                if current["finished_at"] and run.finished_at and current["finished_at"] != run.finished_at:
                    raise ValueError("Run finish timestamp changed")
                started_at = current["started_at"] or run.started_at
                finished_at = current["finished_at"] or run.finished_at
                if started_at and finished_at and finished_at < started_at:
                    raise ValueError("Run timestamps are out of order")
                connection.execute("""
                    UPDATE albatross_terraform_run SET status = %(status)s, updated_at = %(updated_at)s,
                        started_at = COALESCE(started_at, %(started_at)s),
                        finished_at = COALESCE(finished_at, %(finished_at)s)
                    WHERE run_id = %(run_id)s
                """, values)
                if run.result_revision is not None:
                    stored = connection.execute(
                        "SELECT revision FROM albatross_terraform_run_result WHERE run_id = %s", (run.run_id,),
                    ).fetchone()
                    if stored is None:
                        connection.execute(
                            "INSERT INTO albatross_terraform_run_result (run_id, revision) VALUES (%s, %s)",
                            (run.run_id, run.result_revision),
                        )
                    elif stored["revision"] != run.result_revision:
                        raise ValueError("A recorded Terraform result revision cannot be replaced")
            with connection.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO albatross_terraform_run_event
                        (run_id, seq, source, step, status, observed_at, resource_address, aws_id, evidence)
                    VALUES (%(run_id)s, %(seq)s, %(source)s, %(step)s, %(status)s, %(observed_at)s,
                            %(resource_address)s, %(aws_id)s, %(evidence)s)
                """, [{"run_id": run.run_id, **event.model_dump()} for event in run.events if event.seq not in recorded])


def main():
    parser = argparse.ArgumentParser(description="Set up or import Terraform observations into the management database")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Apply the Terraform history schema")
    record = commands.add_parser("record", help="Import a trusted, normalized Terraform run snapshot")
    record.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    try:
        store = TerraformRunStore(database_dsn())
        if args.command == "init":
            store.initialize()
        else:
            run = TerraformRunDetail.model_validate_json(args.snapshot.read_bytes(), strict=True)
            selected_stack(run.stack_id)
            store.record(run)
            print(run.run_id)
    except (HTTPException, OSError, ValueError, psycopg.Error) as exc:
        parser.exit(1, f"Could not process Terraform history ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
