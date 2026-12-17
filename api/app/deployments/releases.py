"""Each VM follows verified application builds for its running VPCs unless disabled."""

import asyncio
import logging
import os
import re
import sqlite3
import subprocess
import time
from uuid import uuid4

import psycopg
from fastapi import HTTPException

from ..ansible_workflow import DeploymentStore, WorkflowError, now
from ..failover_demo_state import demo_active
from ..service_lifecycle import current_observation, terraform_state
from ..stacks import selected_stack
from ..terraform_execution import ExecutionError, load_runner
from .context import DeploymentUnavailable, resolve_source

REPOS = {"web": "example-fe", "api": "example-be"}
COMMIT = re.compile("[a-f0-9]{40}")
LOG = logging.getLogger(__name__)


def published_revision(role):
    # One public Git advertisement per repo per VM. Avoid consuming GitHub API
    # quotas for every dashboard poll or every VPC behind a shared NAT.
    result = subprocess.run(
        ["git", "ls-remote", "--refs", "https://github.com/Albatross-1/" + REPOS[role] + ".git",
         "refs/heads/main", "refs/tags/albatross-build-*"],
        check=True, timeout=14, capture_output=True, text=True,
        env={"PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"},
    )
    refs = {ref: sha for sha, ref in (line.split() for line in result.stdout.splitlines())}
    main = refs.get("refs/heads/main", "")
    if not COMMIT.fullmatch(main):
        raise ValueError("unknown branch")
    # While CI is building, keep the last known working version.
    return main if refs.get("refs/tags/albatross-build-" + main) == main else None


def release_view(store, stack, vpc):
    with store.transaction() as db:
        rows = db.execute("""SELECT role,enabled,version,current,previous,latest,checked,reason
            FROM app_releases WHERE stack=? AND vpc=?""", (stack, vpc))
        apps = {row["role"]: {**dict(row), "enabled": bool(row["enabled"])} for row in rows}
        history = db.execute("""SELECT id, action, revision, status, started, updated
            FROM deployments WHERE stack=? AND vpc=? AND source_kind='app' ORDER BY rowid DESC LIMIT 10""",
                             (stack, vpc)).fetchall()
    return {"vpc_id": vpc, "apps": [apps.get(role, {"role": role, "enabled": True, "version": 0})
                                     for role in REPOS],
            "history": [{"id": row["id"], "role": row["action"].removeprefix("update_"),
                         "revision": row["revision"], "status": row["status"], "updated": row["updated"]}
                        for row in history]}


def require_idle(db, stack):
    DeploymentStore._expire_recovery(db)
    if DeploymentStore._recovery_busy(db, stack) or db.execute(
        "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued','running')", (stack,)
    ).fetchone():
        raise WorkflowError("deployment_busy")


def enqueue(db, stack, vpc, role, revision, state_digest):
    if role not in REPOS or not COMMIT.fullmatch(revision):
        raise WorkflowError("invalid_request")
    require_idle(db, stack)
    stamp = now()
    # Share the same claim, recovery, Terraform, update and interruption locks.
    db.execute("""INSERT INTO deployments
        (id, stack, request, revision, status, started, updated, source_kind, action, state_digest, vpc)
        VALUES (?,?,?,?,'queued',?,?,'app',?,?,?)""",
        (str(uuid4()), stack, str(uuid4()), revision, stamp, stamp, "update_" + role, state_digest, vpc))
    db.execute("""UPDATE app_releases SET attempted=?, reason=NULL
        WHERE stack=? AND vpc=? AND role=?""", (revision, stack, vpc, role))


def set_policy(store, stack, vpc, role, version, operation, state_digest=None):
    with store.transaction(write=True) as db:
        require_idle(db, stack)
        key = (stack, vpc, role)
        db.execute("INSERT OR IGNORE INTO app_releases(stack,vpc,role) VALUES(?,?,?)", key)
        prior = db.execute("SELECT * FROM app_releases WHERE stack=? AND vpc=? AND role=?", key).fetchone()
        if version != prior["version"]:
            raise WorkflowError("release_changed")
        db.execute("""UPDATE app_releases SET enabled=?,version=version+1,reason=NULL,attempted=NULL
            WHERE stack=? AND vpc=? AND role=?""", (int(operation == "enable"), *key))
        if operation == "rollback":
            if not prior["previous"] or not state_digest:
                raise WorkflowError("release_changed")
            # Pause follow mode so the next poll cannot undo the rollback.
            enqueue(db, *key, prior["previous"], state_digest)


def running_state(store, stack, vpc, runner):
    if not stack or resolve_source(stack).vpc_id != vpc:
        raise WorkflowError("release_changed")
    if demo_active(stack.stack_id):
        raise WorkflowError("failover_demo_busy")
    state = terraform_state(runner)
    observation = current_observation(store, stack.stack_id, state.digest, vpc)
    if not observation or observation["state"] != "running":
        raise WorkflowError("release_waiting")
    return state.digest


def record_release_check(store, row, reason, latest=None):
    with store.transaction(write=True) as db:
        db.execute("""UPDATE app_releases SET checked=?, latest=coalesce(?,latest), reason=?
            WHERE stack=? AND vpc=? AND role=? AND version=? AND enabled=1""",
            (now(), latest, reason, *row))


def schedule(store, row, latest):
    stack_id, vpc, role, version = row
    stack = selected_stack(stack_id)
    if not stack:
        return
    runner = load_runner(stack)
    with runner.reserve():
        state = running_state(store, stack, vpc, runner)
        with store.transaction(write=True) as db:
            policy = db.execute("""SELECT * FROM app_releases WHERE stack=? AND vpc=?
                AND role=? AND version=? AND enabled=1""", row).fetchone()
            if not policy or latest in (policy["current"], policy["attempted"]):
                return
            enqueue(db, stack_id, vpc, role, latest, state)


def reconcile(store, cache):
    with store.transaction() as db:
        rows = db.execute("""SELECT stack,vpc,role,version,current,attempted,reason
            FROM app_releases WHERE enabled=1 ORDER BY checked,stack,role""").fetchall()
    refreshed = set()
    for item in rows:
        row = tuple(item[:4])
        role = item["role"]
        if role not in REPOS:
            continue
        fresh = role not in cache or cache[role][0] <= time.monotonic()
        if fresh:
            refreshed.add(role)
            try:
                latest = published_revision(role)
                reason = None if latest else "release_building"
            except (OSError, ValueError, subprocess.SubprocessError):
                latest, reason = None, "release_unavailable"
            cache[role] = (time.monotonic() + 90, latest, reason)
        _, latest, reason = cache[role]
        if item["attempted"] and latest != item["current"] and latest in (None, item["attempted"]):
            # A failed rollout requires an explicit retry or a newer revision.
            continue
        if latest and latest != item["current"]:
            try:
                schedule(store, row, latest)
            except (DeploymentUnavailable, HTTPException, ExecutionError, WorkflowError,
                    sqlite3.Error, psycopg.Error, ValueError, OSError):
                reason = "release_waiting"
        if reason != item["reason"] or role in refreshed or (latest and latest != item["current"] and not reason):
            record_release_check(store, row, reason, latest)


async def observe_releases():
    cache = {}
    store = None
    while True:
        try:
            directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")
            if directory:
                if store is None:
                    store = await asyncio.to_thread(DeploymentStore, directory)
                await asyncio.to_thread(reconcile, store, cache)
        except Exception as error:
            LOG.warning("Application release check unavailable (%s)", type(error).__name__)
        await asyncio.sleep(15)
