import logging
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from pydantic import BaseModel, computed_field

Phase = Literal['detected', 'restore_started', 'restore_verified', 'dns_started', 'dns_confirmed', 'app_verified', 'failed']
Scope = tuple[Literal['dev', 'prod'], str, str]
logger = logging.getLogger(__name__)


def scoped_incidents(scope: Scope, vpc_id: str | None) -> tuple[str, tuple[str, ...]]:
    environment, region, project = scope
    conditions, values = ["environment = %s"], [environment]
    if environment == "prod" or project:
        conditions.extend(("region = %s", "project = %s"))
        values.extend((region, project))
    if vpc_id is not None:
        conditions.append("vpc_id = %s")
        values.append(vpc_id)
    return " AND ".join(conditions), tuple(values)


def elapsed(start: datetime, end: datetime | None) -> int | None:
    if end is None or end < start:
        return None
    return math.ceil((end - start).total_seconds())


def recovery_objective(name: str) -> int | None:
    value = os.getenv(name, '').strip()
    if not value:
        return None
    try:
        seconds = int(value)
        if 0 <= seconds <= 2_147_483_647:
            return seconds
    except ValueError:
        pass
    logger.warning('%s must be a non-negative number of seconds', name)
    return None


class Incident(BaseModel):
    id: UUID
    environment: Literal['dev', 'prod']
    region: str
    project: str
    vpc_id: str
    primary_id: str
    target_id: str
    outage_at: datetime | None
    detected_at: datetime
    target_rto_seconds: int | None
    target_rpo_seconds: int | None
    backup_id: str | None
    backup_created_at: datetime | None
    phase: Phase
    dns_ready_at: datetime | None
    recovered_at: datetime | None

    @computed_field
    @property
    def recovery_seconds(self) -> int | None:
        return elapsed(self.outage_at or self.detected_at, self.recovered_at)

    @computed_field
    @property
    def estimated_loss_seconds(self) -> int | None:
        if self.backup_created_at is None:
            return None
        return elapsed(self.backup_created_at, self.outage_at or self.detected_at)


class IncidentEvent(BaseModel):
    id: int
    kind: Phase | Literal['outage']
    occurred_at: datetime
    source: str
    subject: str
    evidence: str | None


class IncidentCce(BaseModel):
    node_id: str
    checked_at: datetime
    passed: int
    failed: int
    unknown: int


class IncidentDetail(BaseModel):
    incident: Incident
    events: list[IncidentEvent]
    cce: IncidentCce | None = None
    cce_unavailable: bool = False


class IncidentStore:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def connect(self):
        return psycopg.connect(self.dsn, connect_timeout=4, row_factory=dict_row)

    def initialize(self, sql_directory: Path):
        script = (sql_directory / '01_incident_schema.sql').read_text(encoding='utf-8')
        with psycopg.connect(self.dsn, connect_timeout=4, autocommit=True) as connection:
            connection.execute(script)

    def list_incidents(self, scope: Scope, *, vpc_id: str | None = None) -> list[Incident]:
        where, values = scoped_incidents(scope, vpc_id)
        with self.connect() as connection:
            rows = connection.execute(
                f'SELECT * FROM albatross_incident WHERE {where} ORDER BY detected_at DESC, id DESC', values,
            )
            return [Incident.model_validate(row) for row in rows]

    def detail(self, scope: Scope, incident_id: UUID, *, vpc_id: str | None = None) -> IncidentDetail | None:
        where, values = scoped_incidents(scope, vpc_id)
        with self.connect() as connection:
            connection.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            row = connection.execute(
                f'SELECT * FROM albatross_incident WHERE {where} AND id = %s', (*values, incident_id),
            ).fetchone()
            if row is None:
                return None
            events = connection.execute('''
                SELECT id, kind, occurred_at, source, subject, evidence FROM albatross_incident_event
                WHERE incident_id = %s ORDER BY occurred_at, id
            ''', (incident_id,))
            return IncidentDetail(
                incident=Incident.model_validate(row), events=[IncidentEvent.model_validate(event) for event in events],
            )

    def demo_cce(self, target_id: str) -> IncidentCce | None:
        with self.connect() as connection:
            row = connection.execute('SELECT * FROM albatross_demo.incident_cce WHERE node_id = %s', (target_id,)).fetchone()
            return IncidentCce.model_validate(row) if row else None

    def awaiting_verification(self, region: str, project: str) -> list[Incident]:
        with self.connect() as connection:
            rows = connection.execute('''
                SELECT * FROM albatross_incident
                WHERE environment = 'prod' AND region = %s AND project = %s AND phase = 'dns_confirmed'
            ''', (region, project))
            return [Incident.model_validate(row) for row in rows]

    def begin(
        self, region: str, project: str, vpc_id: str, primary_id: str, target_id: str, detected_at: datetime,
        *, new_incident: bool,
    ) -> UUID | None:
        identity = (region, project, vpc_id, primary_id, target_id)
        with self.connect() as connection:
            existing = connection.execute('''
                SELECT id FROM albatross_incident
                WHERE environment = 'prod' AND recovered_at IS NULL
                    AND (region, project, vpc_id, primary_id, target_id) = (%s, %s, %s, %s, %s)
            ''', identity).fetchone()
            if existing or not new_incident:
                return existing['id'] if existing else None
            incident_id = uuid4()
            inserted = connection.execute('''
                INSERT INTO albatross_incident (
                    id, environment, region, project, vpc_id, primary_id, target_id, detected_at,
                    target_rto_seconds, target_rpo_seconds, phase
                ) VALUES (%s, 'prod', %s, %s, %s, %s, %s, %s, %s, %s, 'detected')
                ON CONFLICT (region, project, vpc_id, primary_id, target_id)
                    WHERE environment = 'prod' AND recovered_at IS NULL DO NOTHING
                RETURNING id
            ''', (incident_id, *identity, detected_at, recovery_objective('MGMT_DR_RTO_SECONDS'),
                  recovery_objective('MGMT_DR_RPO_SECONDS'))).fetchone()
            if inserted:
                connection.execute('''
                    INSERT INTO albatross_incident_event (incident_id, kind, occurred_at, source, subject, evidence)
                    VALUES (%s, 'detected', %s, 'EC2', %s, '운영 DB 중지·종료 관측')
                ''', (incident_id, detected_at, primary_id))
                return incident_id
            # A concurrent recorder won the unique index. Read its committed incident in a new statement.
            row = connection.execute('''
                SELECT id FROM albatross_incident
                WHERE environment = 'prod' AND recovered_at IS NULL
                    AND (region, project, vpc_id, primary_id, target_id) = (%s, %s, %s, %s, %s)
            ''', identity).fetchone()
            return row['id'] if row else None

    def record(
        self, incident_id: UUID, kind: Phase, at: datetime, source: str, subject: str, evidence: str | None = None,
        *, backup: tuple[str, datetime | None] | None = None, probe_started_at: datetime | None = None,
    ) -> None:
        with self.connect() as connection:
            row = connection.execute('''
                SELECT phase, detected_at, dns_ready_at, backup_id, backup_created_at
                FROM albatross_incident WHERE id = %s AND environment = 'prod' FOR UPDATE
            ''', (incident_id,)).fetchone()
            if row is None or row['phase'] in (kind, 'app_verified') or at < row['detected_at']:
                return
            dns_ready_at = None
            recovered_at = None
            if kind == 'dns_confirmed':
                dns_ready_at = at
            if kind == 'app_verified':
                dns_ready_at = row['dns_ready_at']
                if row['phase'] != 'dns_confirmed' or not dns_ready_at or not probe_started_at or not dns_ready_at <= probe_started_at <= at:
                    return
                recovered_at = at
            backup_id, backup_at = backup or (row['backup_id'], row['backup_created_at'])
            connection.execute('''
                INSERT INTO albatross_incident_event (incident_id, kind, occurred_at, source, subject, evidence)
                VALUES (%s, %s, %s, %s, %s, %s)
            ''', (incident_id, kind, at, source, subject, evidence))
            connection.execute('''
                UPDATE albatross_incident SET phase = %s, backup_id = %s, backup_created_at = %s,
                    dns_ready_at = %s, recovered_at = %s WHERE id = %s
            ''', (kind, backup_id, backup_at, dns_ready_at, recovered_at, incident_id))
