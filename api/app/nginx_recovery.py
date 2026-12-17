"""Observe Nginx recovery through the existing Web health collector."""

import json
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from .failover_demo_state import connect
from .metrics import fresh_metric, local_labels, matches_labels, query_prometheus
from .prometheus_ssm import UnixQuery

STATES = ("inactive", "active", "activating", "deactivating", "reloading", "failed", "maintenance", "refreshing")
FIELDS = {"active_state", "restarts", "pid", "started", "started_at", "observed_at"}
HEALTH_WINDOW = timedelta(seconds=30)


class NginxSample(BaseModel):
    boot_id: UUID
    observed_at: datetime
    active_state: str
    restarts: int
    pid: int
    started: int
    started_at: datetime | None
    healthy_at: datetime | None = None
    last_restart_at: datetime | None = None


class Observation(BaseModel):
    node_id: str
    node_name: str
    sample: NginxSample


class RecoveryEvent(BaseModel):
    id: UUID
    node_id: str
    node_name: str
    observed_at: datetime
    restarted_at: datetime | None
    response_at: datetime | None
    restarts_before: int
    restarts_after: int
    started_before: int
    status: Literal["pending", "recovered", "failed"]


class RecoveryHistory(BaseModel):
    nodes: dict[str, NginxSample]
    events: list[RecoveryEvent]


def nginx_samples(
    endpoint: UnixQuery, node_label: str, project_label: str, project: str, az: str, node_ids: set[str],
) -> dict[str, NginxSample]:
    if not node_ids:
        return {}
    ids = json.dumps("|".join(re.escape(node_id) for node_id in sorted(node_ids)))
    selector = f'{{{node_label}=~{ids},{local_labels(project_label, project, az)}}}'
    labels = ",".join(dict.fromkeys((node_label, "instance", "az", "job", project_label)))
    runtime = fresh_metric("nginx_runtime" + selector)
    health_selector = 'service_health' + selector[:-1] + ',service="Nginx"}'
    healthy = f"({fresh_metric(health_selector)} == 1)"
    health_time = f'label_replace(timestamp({health_selector}) and {healthy}, "nginx_http_stamp", "1", "service", ".+")'
    query = f"(({runtime} or {health_time}) and on({labels}) ({fresh_metric('up' + selector)} == 1))"
    limit = 2 * len(node_ids) * (len(FIELDS) + 1)
    rows = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": limit + 1})
    if len(rows) > limit:
        raise ValueError("Too many Nginx runtime samples in this Availability Zone")
    nodes: dict[str, dict[str, list[tuple[dict, str]]]] = {}
    health: dict[str, list[tuple[dict, str]]] = {}
    for row in rows:
        metric = row["metric"]
        node, field = metric.get(node_label), metric.get("field")
        if node not in node_ids or not matches_labels(metric, project_label, project, az):
            continue
        if metric.get("nginx_http_stamp") == "1" and metric.get("service") == "Nginx":
            health.setdefault(node, []).append((metric, row["value"][1]))
        elif metric.get("__name__") == "nginx_runtime" and field in FIELDS:
            nodes.setdefault(node, {}).setdefault(field, []).append((metric, row["value"][1]))

    samples = {}
    now = datetime.now(UTC)
    for node, fields in nodes.items():
        if fields.keys() != FIELDS or any(len(entries) != 1 for entries in fields.values()):
            continue
        metrics = [{label: label_value for label, label_value in entries[0][0].items() if label != "field"} for entries in fields.values()]
        if any(metric != metrics[0] for metric in metrics[1:]):
            continue
        try:
            values = {field: float(entries[0][1]) for field, entries in fields.items()}
            if any(not value.is_integer() or not 0 <= value < 2**53 for value in values.values()):
                continue
            observed = datetime.fromtimestamp(values["observed_at"] / 1e6, UTC)
            started_at = datetime.fromtimestamp(values["started_at"] / 1e6, UTC) if values["started_at"] else None
            if not now - timedelta(seconds=45) <= observed <= now + timedelta(seconds=5):
                continue
            if started_at and started_at > observed:
                continue
            identity = (node_label, "instance", "az", "job", project_label)
            checks = [(source, raw) for source, raw in health.get(node, [])
                      if all(source.get(key, "") == metrics[0].get(key, "") for key in identity)]
            healthy_at = datetime.fromtimestamp(float(checks[0][1]), UTC) if len(checks) == 1 else None
            if healthy_at and not now - timedelta(seconds=45) <= healthy_at <= now + timedelta(seconds=5):
                healthy_at = None
            samples[node] = NginxSample(
                boot_id=UUID(metrics[0]["boot_id"]), observed_at=observed, started_at=started_at,
                active_state=STATES[int(values["active_state"])], restarts=int(values["restarts"]),
                pid=int(values["pid"]), started=int(values["started"]), healthy_at=healthy_at,
            )
        except (ValueError, TypeError, LookupError, OSError, OverflowError):
            continue
    return samples


def detect_recovery(
    before: NginxSample, observation: Observation, previous_event: RecoveryEvent | None = None,
) -> RecoveryEvent | None:
    sample = observation.sample
    if sample.observed_at <= before.observed_at:
        return None
    same_boot = sample.boot_id == before.boot_id
    running = sample.active_state == "active" and sample.pid > 0
    increased = sample.restarts > before.restarts
    new_process = running and before.pid > 0 and sample.pid != before.pid and sample.started > before.started
    failed = sample.active_state == "failed" and before.active_state != "failed"
    evidence = same_boot and (increased or new_process or failed)
    pending = previous_event if previous_event and previous_event.status == "pending" else None
    if not evidence and not pending:
        return None

    event = pending or RecoveryEvent(
        id=uuid4(), node_id=observation.node_id, node_name=observation.node_name,
        observed_at=sample.observed_at, restarted_at=None, response_at=None,
        restarts_before=before.restarts, restarts_after=sample.restarts, started_before=before.started, status="pending",
    )
    if not same_boot:
        return event.model_copy(update={"status": "failed"})
    restarted_at = sample.started_at if running and sample.started > event.started_before else event.restarted_at
    elapsed = sample.observed_at - event.observed_at
    health_deadline = event.observed_at + HEALTH_WINDOW
    if (running and restarted_at and sample.healthy_at
            and max(restarted_at, sample.observed_at) <= sample.healthy_at <= health_deadline):
        status, response_at = "recovered", sample.healthy_at
    elif sample.active_state in {"inactive", "failed"} or elapsed >= HEALTH_WINDOW:
        status, response_at = "failed", None
    else:
        status, response_at = "pending", None
    return event.model_copy(update={
        "restarted_at": restarted_at, "response_at": response_at, "status": status,
        "restarts_after": max(event.restarts_after, sample.restarts),
    })


@lru_cache(maxsize=4)
def ensure_schema(dsn: str):
    with connect(dsn) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(42, 6)")
        connection.execute(Path(__file__).with_name("nginx_recovery_schema.sql").read_text(encoding="utf-8"))


class RecoveryStore:
    def __init__(self, dsn: str):
        self.dsn = dsn

    def record(self, stack_id: str, vpc_id: str, observations: list[Observation]):
        if not observations:
            return
        ensure_schema(self.dsn)
        with connect(self.dsn) as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))",
                               (f"nginx-recovery:{stack_id}:{vpc_id}",))
            for observation in observations:
                self.record_node(connection, stack_id, vpc_id, observation)

    def record_node(self, connection, stack_id: str, vpc_id: str, observation: Observation):
        scope = (stack_id, vpc_id, observation.node_id)
        sample = observation.sample
        previous = connection.execute(
            """SELECT sample, event_id FROM public.albatross_nginx_recovery_sample
               WHERE stack_id = %s AND vpc_id = %s AND node_id = %s""", scope,
        ).fetchone()
        event_id = None
        last_restart_at = sample.started_at if sample.restarts > 0 and sample.active_state == "active" else None
        if previous:
            before = NginxSample.model_validate(previous[0])
            if sample.observed_at <= before.observed_at:
                return
            event_id = previous[1]
            row = connection.execute(
                "SELECT record FROM public.albatross_nginx_recovery_event WHERE id = %s", (event_id,),
            ).fetchone() if event_id else None
            event = detect_recovery(before, observation, RecoveryEvent.model_validate(row[0]) if row else None)
            if event:
                event_id = event.id
                connection.execute(
                    """INSERT INTO public.albatross_nginx_recovery_event (id, stack_id, vpc_id, observed_at, record)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET record = EXCLUDED.record""",
                    (event_id, stack_id, vpc_id, event.observed_at, Jsonb(event.model_dump(mode="json"))),
                )
            last_restart_at = (event.restarted_at if event else None) or before.last_restart_at or last_restart_at
        sample = sample.model_copy(update={"last_restart_at": last_restart_at})
        connection.execute(
            """INSERT INTO public.albatross_nginx_recovery_sample (stack_id, vpc_id, node_id, sample, event_id)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (stack_id, vpc_id, node_id)
               DO UPDATE SET sample = EXCLUDED.sample, event_id = EXCLUDED.event_id""",
            (*scope, Jsonb(sample.model_dump(mode="json")), event_id),
        )

    def history(self, stack_id: str, vpc_id: str) -> RecoveryHistory:
        with connect(self.dsn) as connection:
            if not connection.execute("SELECT to_regclass('public.albatross_nginx_recovery_sample')").fetchone()[0]:
                return RecoveryHistory(nodes={}, events=[])
            nodes = connection.execute(
                """SELECT node_id, sample FROM public.albatross_nginx_recovery_sample
                   WHERE stack_id = %s AND vpc_id = %s""", (stack_id, vpc_id),
            ).fetchall()
            events = connection.execute(
                """SELECT record FROM public.albatross_nginx_recovery_event
                   WHERE stack_id = %s AND vpc_id = %s ORDER BY observed_at DESC, id LIMIT 50""",
                (stack_id, vpc_id),
            ).fetchall()
        return RecoveryHistory(nodes=dict(nodes), events=[entry[0] for entry in events])
