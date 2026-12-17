"""Durable independent incident log and replay cursor per account / stack / VPC."""
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..database_settings import database_dsn
from ..failover_demo_state import connect, ensure_schema as ensure_demo_schema
from ..inventory import Instance
from ..stacks import StackConfig
from .incident_rules import Context, Reading, Sample, advance


@lru_cache(maxsize=4)
def ensure_schema(dsn):
    ensure_demo_schema(dsn)
    with connect(dsn) as db:
        db.execute("SELECT pg_advisory_xact_lock(42, 17)")
        db.execute(Path(__file__).with_name("incident_schema.sql").read_text(encoding="utf-8"))


def service_demos(db, stack, at):
    # Service stops are executed by the host worker, outside the EC2 demo store.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_drills'").fetchone():
        return []
    rows = db.execute("""
        SELECT instance_id, incident_at, updated_at, status FROM recovery_drills
        WHERE stack=? AND vpc=? AND account=? AND kind='fault' AND incident_at IS NOT NULL
          AND (status='waiting' OR (status IN ('recovered','external') AND updated_at>=?))
    """, (stack.stack_id, stack.vpc_id, stack.vpc_owner, (at - timedelta(minutes=3)).isoformat()))
    return [(target, "service", datetime.fromisoformat(incident).timestamp(),
             at.timestamp() if status == "waiting" else datetime.fromisoformat(updated).timestamp() + 15)
            for target, incident, updated, status in rows]


def deployment_context(stack, at):
    stack_id, vpc_id = stack.stack_id, stack.vpc_id
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR", "")
    path = Path(directory) / "workspace.sqlite3"
    if not directory or not path.is_file():
        return False, [], set(), []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        rows = db.execute("""
            SELECT action, started, updated, status FROM deployments
            WHERE stack=? AND (vpc=? OR (vpc IS NULL AND status='running'))
            ORDER BY rowid DESC LIMIT 20
        """, (stack_id, vpc_id)).fetchall()
        last = db.execute("""
            SELECT action FROM deployments WHERE stack=? AND vpc=? AND action IN ('start','stop')
            AND status='succeeded' ORDER BY rowid DESC LIMIT 1
        """, (stack_id, vpc_id)).fetchone()
        maintenance = {row[0] for row in db.execute("""
            SELECT instance_id FROM recovery_policies WHERE stack=? AND vpc=? AND maintenance=1
        """, (stack_id, vpc_id))} if db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_policies'").fetchone() else set()
        drills = service_demos(db, stack, at)
    windows = []
    for action, started, updated, status in rows:
        if status == "queued":
            continue
        end = datetime.fromisoformat(updated).timestamp() + 30
        if status == "running" or (action == "stop" and status == "succeeded" and not windows):
            end = at.timestamp()
        windows.append((action, datetime.fromisoformat(started).timestamp(), end))
    return last == ("start",), windows, maintenance, drills


def context_for(db, stack, at):
    cutoff = at - timedelta(minutes=3)
    demos = []
    rows = db.execute("""
        SELECT record->'target'->>'id', record->>'kind', started_at,
            (record->>'finished_at')::timestamptz, active
        FROM public.albatross_failover_demo_run WHERE stack_id=%s AND vpc_id=%s
        AND (active OR (record->>'finished_at')::timestamptz >= %s)
        AND (record->>'accepted_at' IS NOT NULL OR record->>'outage_at' IS NOT NULL OR active)
    """, (stack.stack_id, stack.vpc_id, cutoff))
    for target, kind, started, finished, active in rows:
        demos.append((target, kind, started.timestamp(),
                      at.timestamp() if active else finished.timestamp() + 15))
    destroying = False
    if db.execute("SELECT to_regclass('public.albatross_terraform_run_event')").fetchone()[0]:
        destroying = bool(db.execute("""
            SELECT 1 FROM public.albatross_terraform_run r
            JOIN public.albatross_terraform_run_event e USING (run_id)
            WHERE r.stack_id=%s AND r.source='dashboard' AND e.step='destroy'
              AND e.status IN ('running','succeeded') AND e.observed_at<=%s
              AND (r.status='running' OR r.finished_at >= %s)
              AND NOT EXISTS (SELECT 1 FROM public.albatross_terraform_run newer
                  WHERE newer.stack_id=r.stack_id AND newer.started_at>r.started_at)
            LIMIT 1
        """, (stack.stack_id, at, at - timedelta(seconds=45))).fetchone())
    deployed, jobs, maintenance, drills = deployment_context(stack, at)
    demos.extend(drills)
    return Context(destroying=destroying, deployed=deployed, jobs=jobs, maintenance=maintenance, demos=demos)


def incident_scope_key(stack):
    return stack.stack_id, stack.region, stack.vpc_owner, stack.vpc_id


class IncidentLog:
    def __init__(self, dsn=None):
        self.dsn = dsn or database_dsn()
        ensure_schema(self.dsn)

    def previous_nodes(self, stack):
        with connect(self.dsn) as db:
            row = db.execute("""SELECT snapshot FROM public.albatross_watch_state
                WHERE (stack_id, region, account, vpc_id)=(%s,%s,%s,%s)""", incident_scope_key(stack)).fetchone()
            return {key: Instance.model_validate(value["node"]) for key, value in row[0].items()
                    if not value.get("terminal")} if row else {}

    def save(self, stack: StackConfig, samples: list[Sample], at: datetime):
        key = incident_scope_key(stack)
        with connect(self.dsn) as db:
            db.execute("""INSERT INTO public.albatross_watch_state VALUES (%s,%s,%s,%s,'epoch','{}')
                          ON CONFLICT DO NOTHING""", key)
            last, snapshot = db.execute("""SELECT sampled_at, snapshot FROM public.albatross_watch_state
                WHERE (stack_id, region, account, vpc_id)=(%s,%s,%s,%s) FOR UPDATE""", key).fetchone()
            if at <= last:
                return
            context = context_for(db, stack, at)
            for sample in samples:
                node = sample.node
                terminal = node.state in {"shutting-down", "terminated"}
                # AWS also returns old terminations on the first poll of an existing VPC.
                if terminal and node.id not in snapshot and node.state == "terminated":
                    continue
                previous = snapshot.setdefault(node.id, {})
                if previous.get("terminal"):
                    continue
                if node.state == "missing":
                    previous["misses"] = previous.get("misses", 0) + 1
                    if previous["misses"] >= 2:
                        sample.readings["ec2"] = [Reading(at.timestamp(), "missing", "EC2")]
                else:
                    previous["misses"] = 0
                    previous["node"] = node.model_dump(mode="json")
                if not previous.get("node"):
                    snapshot.pop(node.id, None)
                    continue
                for record in advance(previous, sample, context, at.timestamp()):
                    db.execute("""INSERT INTO public.albatross_observed_incident
                        (stack_id,region,account,vpc_id,id,instance_id,name,role,az,signal,category,
                         detected_at,updated_at,recovered_at,phase,pressure,events)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (id) DO UPDATE SET updated_at=excluded.updated_at,
                            recovered_at=excluded.recovered_at, phase=excluded.phase, events=excluded.events""",
                        (*key, record["id"], node.id, record["name"], record["role"], record["az"],
                         record["signal"], record["category"], record["detected_at"], record["updated_at"],
                         record["recovered_at"], record["phase"], Jsonb(record["pressure"]), Jsonb(record["events"])))
                if terminal:
                    snapshot[node.id] = {"terminal": True}
            # Keep a tombstone while AWS still reports shutting-down. The final
            # terminated row can reappear for a while, even with a new VM boot.
            shutting_down = {sample.node.id for sample in samples if sample.node.state == "shutting-down"}
            for ident in list(snapshot):
                if snapshot[ident].get("terminal") and ident not in shutting_down:
                    del snapshot[ident]
            db.execute("""UPDATE public.albatross_watch_state SET sampled_at=%s, snapshot=%s
                WHERE (stack_id,region,account,vpc_id)=(%s,%s,%s,%s)""", (at, Jsonb(snapshot), *key))

    def history(self, stack, vpc_id=None):
        where = "stack_id=%s AND region=%s"
        args = [stack.stack_id, stack.region]
        if stack.vpc_owner:
            where += " AND account=%s"
            args.append(stack.vpc_owner)
        if vpc_id:
            where += " AND vpc_id=%s"
            args.append(vpc_id)
        with connect(self.dsn) as db, db.cursor(row_factory=dict_row) as cur:
            cur.execute(f"""SELECT id, stack_id, region, vpc_id, instance_id, name, role, az, signal,
                category, detected_at, updated_at, recovered_at, phase, pressure, events
                FROM public.albatross_observed_incident WHERE {where}
                ORDER BY updated_at DESC, id DESC LIMIT 201""", args)
            records = cur.fetchall()
            cur.execute(f"""SELECT max(sampled_at) AS last_poll
                        FROM public.albatross_watch_state WHERE {where}""", args)
            return {"stack_id": stack.stack_id, "vpc_id": vpc_id, "records": records[:200],
                    "limited": len(records) > 200, "last_poll": cur.fetchone()["last_poll"]}
