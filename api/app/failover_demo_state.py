"""Persist demonstration runs and immutable observations in the management database."""

import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, PrivateAttr

from .database_settings import database_dsn

CONFIG = Path("/etc/albatross/failover-demo.json")
DemoKind = Literal["service", "ec2"]
DemoWorkload = Literal["web", "api", "db"]
WORKLOADS: tuple[DemoWorkload, ...] = ("web", "api", "db")
DemoPhase = Literal["requested", "running", "restoring", "completed", "unverified", "failed"]
ACTIVE = frozenset(("requested", "running", "restoring"))


class DemoNode(BaseModel):
    id: str
    name: str
    zone: str


class DemoResponse(BaseModel):
    node: DemoNode
    http_status: int
    requested_at: datetime


class DemoWrite(BaseModel):
    node: DemoNode
    via: DemoNode
    observed_at: datetime


class DemoRun(BaseModel):
    run_id: UUID
    stack_id: str
    vpc_id: str
    edge_arn: str
    group_arn: str
    target: DemoNode
    kind: DemoKind
    manual_start: bool = False
    replica_target: bool = False
    workload: DemoWorkload = "web"
    standby: DemoNode | None = None
    fis_template_id: str | None = None
    automatic: bool = False
    autonomous: bool = False
    monitors: dict[str, str] = Field(default_factory=dict)
    monitor_start_at: datetime | None = None
    monitor_zone: str | None = None
    systemd_restart_at: datetime | None = None
    db_primary_returned_at: datetime | None = None
    phase: DemoPhase = "requested"
    started_at: datetime
    provider_id: str | None = None
    accepted_at: datetime | None = None
    outage_at: datetime | None = None
    ec2_running_at: datetime | None = None
    other_response: DemoResponse | None = None
    recovered_response: DemoResponse | None = None
    db_promoted_at: datetime | None = None
    db_write: DemoWrite | None = None
    db_replica_rejoined_at: datetime | None = None
    restore_requested_at: datetime | None = None
    finished_at: datetime | None = None
    message: str | None = None
    _stored_record: dict | None = PrivateAttr(default=None)

    @classmethod
    def from_record(cls, record: dict) -> "DemoRun":
        run = cls.model_validate(record)
        run._stored_record = record
        return run


DemoEventKind = Literal["monitor_start", "systemd_restart", "db_primary_returned",
                        "requested", "accepted", "service_down", "ec2_down", "ec2_running", "other_response",
                        "restore_requested", "service_up", "web_rejoined", "api_rejoined", "db_promoted",
                        "db_writer_verified", "db_replica_rejoined", "completed", "unverified", "failed"]


class DemoEvent(BaseModel):
    run_id: UUID
    vpc_id: str | None = None
    kind: DemoEventKind
    action: DemoKind
    manual_start: bool = False
    replica_target: bool = False
    workload: DemoWorkload = "web"
    observed_at: datetime
    monitor_zone: str | None = None
    target: DemoNode
    response: DemoResponse | None = None
    standby: DemoNode | None = None
    db_write: DemoWrite | None = None
    message: str | None = None


def observations(run: DemoRun):
    candidates = [
        ("requested", run.started_at, None), ("accepted", run.accepted_at, None),
        ("ec2_down" if run.kind == "ec2" else "service_down", run.outage_at, None),
        ("other_response", run.other_response.requested_at if run.other_response else None, run.other_response),
        ("monitor_start", run.monitor_start_at, None),
        ("systemd_restart", run.systemd_restart_at, None),
        ("db_primary_returned", run.db_primary_returned_at, None),
        ("restore_requested", run.restore_requested_at, None), ("ec2_running", run.ec2_running_at, None),
        (("api_rejoined" if run.workload == "api" else "web_rejoined") if run.kind == "ec2" else "service_up",
         run.recovered_response.requested_at if run.recovered_response else None, run.recovered_response),
        ("db_promoted", run.db_promoted_at, None),
        ("db_writer_verified", run.db_write.observed_at if run.db_write else None, None),
        ("db_replica_rejoined", run.db_replica_rejoined_at, None),
        (run.phase, run.finished_at, None),
    ]
    for kind, observed_at, response in candidates:
        if observed_at is not None:
            yield DemoEvent(run_id=run.run_id, vpc_id=run.vpc_id, action=run.kind, workload=run.workload, kind=kind,
                            manual_start=run.manual_start, replica_target=run.replica_target,
                            observed_at=observed_at, target=run.target, response=response,
                            monitor_zone=run.monitor_zone if kind == "monitor_start" else None,
                            standby=run.standby if kind == "db_promoted" else None,
                            db_write=run.db_write if kind == "db_writer_verified" else None,
                            message=run.message if kind in {"failed", "unverified"} else None)


def connect(dsn: str):
    return psycopg.connect(dsn, connect_timeout=3, options="-c statement_timeout=5000")


@lru_cache(maxsize=4)
def ensure_schema(dsn: str):
    with connect(dsn) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(42, 5)")
        connection.execute(Path(__file__).with_name("failover_demo_schema.sql").read_text(encoding="utf-8"))


def save_observations(connection, run: DemoRun):
    with connection.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO public.albatross_failover_demo_event (run_id, kind, observed_at, evidence)
               VALUES (%s, %s, %s, %s) ON CONFLICT (run_id, kind) DO NOTHING""",
            [(run.run_id, event.kind, event.observed_at, Jsonb(event.model_dump(mode="json"))) for event in observations(run)],
        )


class DemoStore:
    def __init__(self):
        self.dsn = database_dsn()
        ensure_schema(self.dsn)

    def read(self, stack_id: str, run_id: UUID | None = None) -> DemoRun | None:
        with connect(self.dsn) as connection:
            row = (connection.execute(
                "SELECT record FROM public.albatross_failover_demo_run WHERE stack_id = %s AND run_id = %s",
                (stack_id, run_id),
            ) if run_id else connection.execute(
                """SELECT record FROM public.albatross_failover_demo_run
                   WHERE stack_id = %s ORDER BY started_at DESC, run_id DESC LIMIT 1""", (stack_id,),
            )).fetchone()
        return DemoRun.from_record(row[0]) if row else None

    def latest(self, stack_id: str, vpc_id: str, node_id: str | None = None) -> dict[DemoWorkload, DemoRun]:
        with connect(self.dsn) as connection:
            rows = connection.execute(
                """SELECT DISTINCT ON (COALESCE(record->>'workload', 'web')) record
                   FROM public.albatross_failover_demo_run WHERE stack_id = %s AND vpc_id = %s
                   AND (%s::text IS NULL OR record->'target'->>'id' = %s)
                   ORDER BY COALESCE(record->>'workload', 'web'), started_at DESC, run_id DESC""",
                (stack_id, vpc_id, node_id, node_id),
            ).fetchall()
        runs = [DemoRun.from_record(record) for (record,) in rows]
        return {run.workload: run for run in runs}

    def active_for(self, stack_id: str, vpc_id: str) -> DemoRun | None:
        with connect(self.dsn) as connection:
            row = connection.execute(
                """SELECT record FROM public.albatross_failover_demo_run
                   WHERE active AND (stack_id = %s OR vpc_id = %s) ORDER BY started_at DESC LIMIT 1""",
                (stack_id, vpc_id),
            ).fetchone()
        return DemoRun.from_record(row[0]) if row else None

    def active(self) -> list[DemoRun]:
        with connect(self.dsn) as connection:
            return [DemoRun.from_record(record) for (record,) in connection.execute(
                "SELECT record FROM public.albatross_failover_demo_run WHERE active"
            )]

    def add(self, run: DemoRun):
        record = run.model_dump(mode="json")
        with connect(self.dsn) as connection:
            connection.execute(
                """INSERT INTO public.albatross_failover_demo_run (run_id, stack_id, vpc_id, started_at, active, record)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (run.run_id, run.stack_id, run.vpc_id, run.started_at, run.phase in ACTIVE, Jsonb(record)),
            )
            save_observations(connection, run)
        run._stored_record = record

    def update(self, before: DemoRun, after: DemoRun) -> DemoRun:
        if after == before:
            return before
        record = after.model_dump(mode="json")
        with connect(self.dsn) as connection:
            changed = connection.execute(
                """UPDATE public.albatross_failover_demo_run SET record = %s, active = %s
                   WHERE run_id = %s AND record = %s""",
                (Jsonb(record), after.phase in ACTIVE, before.run_id,
                 Jsonb(before._stored_record if before._stored_record is not None else before.model_dump(mode="json"))),
            ).rowcount
            if changed:
                save_observations(connection, after)
        if not changed:
            return self.read(before.stack_id, before.run_id) or before
        after._stored_record = record
        return after


def demo_active(stack_id: str) -> bool:
    # State-derived targets have no manual configuration. They share the same DB lock.
    if not (os.getenv("MGMT_DB_DSN") or os.getenv("MGMT_DB_HOST") or CONFIG.is_file()):
        return False
    with connect(database_dsn()) as connection:
        return bool(connection.execute("SELECT to_regclass('public.albatross_failover_demo_run')").fetchone()[0]
                    and connection.execute(
            "SELECT 1 FROM public.albatross_failover_demo_run WHERE stack_id = %s AND active LIMIT 1", (stack_id,)
        ).fetchone())


def recent_events(stack_id: str, vpc_id: str | None) -> list[DemoEvent]:
    with connect(database_dsn()) as connection:
        if not connection.execute("SELECT to_regclass('public.albatross_failover_demo_event')").fetchone()[0]:
            return []
        rows = connection.execute(
            """SELECT run.vpc_id, event.evidence FROM public.albatross_failover_demo_event AS event
               JOIN public.albatross_failover_demo_run AS run USING (run_id)
               WHERE run.stack_id = %s AND (%s::text IS NULL OR run.vpc_id = %s)
               ORDER BY event.observed_at DESC, event.run_id, event.kind LIMIT 50""",
            (stack_id, vpc_id, vpc_id),
        ).fetchall()
    return [DemoEvent.model_validate({**evidence, "vpc_id": run_vpc}) for run_vpc, evidence in rows]
