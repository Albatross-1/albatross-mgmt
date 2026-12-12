"""Versioned Ansible source and durable stack-scoped deployment history."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

PLAYBOOKS = (
    "deploy.yml", "prepare-hosts.yml", "deploy-scap.yml",
    "deploy-db.yml", "deploy-api.yml", "deploy-web.yml", "deploy-priority-proxy.yml", "backup-db.yml",
)
ROLE_NAMES = ("example_db", "example_api", "example_web", "priority_proxy")
SUPPORT_FILES = (
    "files/postgres_recovery.py", "files/extract_ubuntu_scap.py", "tasks/db-aws-cli.yml",
    "vars/Ubuntu.yml", "callback_plugins/albatross_progress.py", "verify-example-deployment.yml",
)
PATRONI_DEPLOYMENT_FILES = ("deploy-patroni-app-db.yml", "tasks/read-patroni-db-role.yml")
OPTIONAL_DEPLOYMENT_FILES = (
    "deploy-patroni-bootstrap.yml", "templates/etcd-bootstrap.yml.j2",
    "prepare-example-workloads.yml", "verify-deployment-inputs.yml",
    "templates/patroni-bootstrap.yml.j2", "templates/etcd-bootstrap.service.j2",
    "templates/patroni-bootstrap.service.j2",
    "tasks/prepare-debian-repositories.yml",
    "deploy-observability.yml", "files/service_health.py", "tasks/telegraf-nginx-log-access.yml",
    "templates/telegraf.conf.j2", "templates/telegraf.service.j2",
    "roles/example_web/files/nginx_runtime.py",
    "roles/example_web/files/albatross-nginx-runtime.conf",
)
RUNNING = ("queued", "running")
REVISION = re.compile(r"[0-9a-f]{64}")
PUBLIC_PATH = re.compile(r"[a-zA-Z0-9_./-]{1,180}")
PRIVATE_PART = re.compile(r"(?:^|[./_-])(?:secrets?|vault|private|credentials|inventory|known_hosts|id_rsa|id_ed25519)(?:[./_-]|$)", re.I)
SECRET = re.compile(r"-----BEGIN [^\n]{0,40}PRIVATE KEY-----|\$ANSIBLE_VAULT;|<\s*(?:key|tls-auth|tls-crypt)\s*>", re.I)
CHECKOUT_DIRECTORIES = {"roles", "tasks", "templates", "files", "vars", "callback_plugins"}
CHECKOUT_SUFFIXES = {".yml", ".yaml", ".j2", ".py", ".sh", ".json", ".conf", ".sql", ".service", ".timer"}


class WorkflowError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(files):
    return hashlib.sha256(encode(files).encode()).hexdigest()


def deployment_source(root: Path) -> dict[str, str]:
    root = root.resolve(strict=True)
    paths = {root / name for name in (*PLAYBOOKS, *SUPPORT_FILES)}
    patroni_paths = {root / name for name in PATRONI_DEPLOYMENT_FILES}
    if any(path.exists() or path.is_symlink() for path in patroni_paths):
        paths.update(patroni_paths)
    for name in OPTIONAL_DEPLOYMENT_FILES:
        path = root / name
        if path.exists() or path.is_symlink():
            paths.add(path)
    for role in ROLE_NAMES:
        prefix = root / "roles" / role
        paths.add(prefix / "tasks/main.yml")
        paths.update(file for file in prefix.rglob("*") if file.suffix in {".yaml", ".yml", ".j2"} and file.is_file())
    files = {}
    for file in sorted(paths):
        path = file.relative_to(root).as_posix()
        if (
            not PUBLIC_PATH.fullmatch(path) or PRIVATE_PART.search(path)
            or not file.is_file() or file.resolve() != file or file.stat().st_size > 256 * 1024
        ):
            raise WorkflowError("source_unavailable")
        content = file.read_text(encoding="utf-8")
        if SECRET.search(content):
            raise WorkflowError("source_unavailable")
        files[path] = content
    return files


def pinned_source(root: Path, revision: str) -> dict[str, str]:
    files = deployment_source(root)
    if digest(files) != revision:
        raise WorkflowError("source_changed")
    return files


def checkout_source(root: Path) -> dict[str, str]:
    """Take an operator workspace snapshot without inventory or credential files."""
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise WorkflowError("source_unavailable")
    paths = list(root.glob("*.yml")) + list(root.glob("*.yaml"))
    for folder in CHECKOUT_DIRECTORIES:
        paths.extend((root / folder).rglob("*"))
    files = {}
    size = 0
    for path in sorted(paths):
        name = path.relative_to(root).as_posix()
        if (path.suffix not in CHECKOUT_SUFFIXES or PRIVATE_PART.search(name)
                or any(part.startswith(".") for part in path.relative_to(root).parts)):
            continue
        if not PUBLIC_PATH.fullmatch(name) or path.resolve() != path or not path.is_file():
            raise WorkflowError("source_unavailable")
        with path.open("rb") as reader:
            data = reader.read(256 * 1024 + 1)
        size += len(data)
        if len(data) > 256 * 1024 or size > 4 * 1024 * 1024 or len(files) >= 512:
            raise WorkflowError("source_unavailable")
        content = data.decode("utf-8")
        if SECRET.search(content):
            raise WorkflowError("source_unavailable")
        files[name] = content
    if "deploy.yml" not in files:
        raise WorkflowError("source_unavailable")
    return files


class DeploymentStore:
    def __init__(self, directory):
        self.path = Path(directory) / "workspace.sqlite3"
        with self.transaction(write=True) as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS deployments (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL,
                revision TEXT NOT NULL, retry_of TEXT, status TEXT NOT NULL,
                started TEXT NOT NULL, updated TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]',
                vpc TEXT, vpn TEXT, source_kind TEXT NOT NULL DEFAULT 'approved', UNIQUE(stack, request)
            )""")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(deployments)")}
            if "source_kind" not in columns:
                connection.execute("ALTER TABLE deployments ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'approved'")
            if "action" not in columns:
                connection.execute("ALTER TABLE deployments ADD COLUMN action TEXT NOT NULL DEFAULT 'start'")
            if "state_digest" not in columns:
                connection.execute("ALTER TABLE deployments ADD COLUMN state_digest TEXT")
            if "source_files" not in columns:
                connection.execute("ALTER TABLE deployments ADD COLUMN source_files TEXT")
            connection.execute("""CREATE TABLE IF NOT EXISTS service_observations (
                stack TEXT PRIMARY KEY, state_digest TEXT NOT NULL, observed_at TEXT NOT NULL,
                vpc TEXT, state TEXT NOT NULL, code TEXT NOT NULL
            )""")

    @contextmanager
    def transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            connection.row_factory = sqlite3.Row
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection

    @staticmethod
    def response(row):
        if row is None:
            raise WorkflowError("deployment_not_found")
        return {
            "stack_id": row["stack"], "run_id": row["id"], "source_revision": row["revision"],
            "source_kind": row["source_kind"], "retry_of": row["retry_of"], "status": row["status"],
            "action": row["action"],
            "created_at": row["started"], "updated_at": row["updated"], "vpc_id": row["vpc"],
            "vpn_endpoint_id": row["vpn"], "events": json.loads(row["events"]),
        }

    def replay(self, stack, request, retry_of, action):
        with self.transaction() as connection:
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND request=?", (stack, request)).fetchone()
        if row:
            if (retry_of, action) != (row["retry_of"], row["action"]):
                raise WorkflowError("idempotency_conflict")
            return self.response(row)

    def active(self, stack):
        with self.transaction() as connection:
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND status IN (?, ?)",
                                     (stack, *RUNNING)).fetchone()
        return self.response(row) if row else None

    def has_successful_start(self, stack, excluding):
        # A completed start can have created database credentials. A stop cannot.
        with self.transaction() as connection:
            row = connection.execute(
                "SELECT 1 FROM deployments WHERE stack=? AND id<>? AND action='start' AND status='succeeded' LIMIT 1",
                (stack, excluding),
            ).fetchone()
        return row is not None

    def observation(self, stack):
        with self.transaction() as connection:
            row = connection.execute("SELECT * FROM service_observations WHERE stack=?", (stack,)).fetchone()
        return dict(row) if row else None

    def observe(self, stack, state_digest, vpc, state, code):
        with self.transaction(write=True) as connection:
            connection.execute("""INSERT INTO service_observations
                (stack, state_digest, observed_at, vpc, state, code) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(stack) DO UPDATE SET state_digest=excluded.state_digest,
                observed_at=excluded.observed_at, vpc=excluded.vpc, state=excluded.state, code=excluded.code""",
                               (stack, state_digest, now(), vpc, state, code))

    def submit(self, stack, request, revision, retry_of, action="start", state_digest=None, *, source_files=None):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND request=?", (stack, request)).fetchone()
            if row:
                if (retry_of, action) != (row["retry_of"], row["action"]):
                    raise WorkflowError("idempotency_conflict")
                return self.response(row)
            if retry_of:
                prior = connection.execute(
                    "SELECT status, action FROM deployments WHERE stack=? AND id=?", (stack, retry_of)).fetchone()
                if not prior or (prior["status"], prior["action"]) != ("failed", action):
                    raise WorkflowError("invalid_retry")
            current = connection.execute(
                "SELECT id FROM deployments WHERE stack=? AND status IN (?, ?)", (stack, *RUNNING)).fetchone()
            if current:
                raise WorkflowError("deployment_busy")
            timestamp = now()
            ident = str(uuid4())
            source_kind = "worktree" if source_files is not None else "release"
            connection.execute("""INSERT INTO deployments
                (id, stack, request, revision, retry_of, status, started, updated, source_kind, action, state_digest, source_files)
                VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)""",
                (ident, stack, request, revision, retry_of, timestamp, timestamp, source_kind, action,
                 state_digest, encode(source_files) if source_files is not None else None))
            connection.execute("DELETE FROM service_observations WHERE stack=?", (stack,))
            row = connection.execute("SELECT * FROM deployments WHERE id=?", (ident,)).fetchone()
        return self.response(row)

    def deployments(self, stack, run_id=None):
        with self.transaction() as connection:
            if run_id:
                row = connection.execute("SELECT * FROM deployments WHERE stack=? AND id=?", (stack, run_id)).fetchone()
                return self.response(row)
            rows = connection.execute("SELECT * FROM deployments WHERE stack=? ORDER BY rowid DESC LIMIT 20",
                                      (stack,)).fetchall()
            return [self.response(row) for row in rows]

    def latest_deployment(self, stack):
        # Count the same bounded history as deployments(), without reading older events
        # or the worktree snapshots. A single statement keeps both values consistent.
        with self.transaction() as connection:
            row = connection.execute("""
                WITH recent AS (
                    SELECT rowid AS seq FROM deployments WHERE stack=? ORDER BY rowid DESC LIMIT 20
                )
                SELECT stack, id, revision, source_kind, retry_of, status, action, started, updated,
                       vpc, vpn, events, (SELECT count(*) FROM recent) - 1 AS previous_count
                FROM deployments WHERE rowid=(SELECT max(seq) FROM recent)
            """, (stack,)).fetchone()
        return ([self.response(row)], row["previous_count"]) if row else ([], 0)

    def claim_deployment(self, stack):
        with self.transaction(write=True) as connection:
            row = connection.execute("""SELECT * FROM deployments WHERE status='queued' AND stack=?
                                      ORDER BY rowid LIMIT 1""", (stack,)).fetchone()
            if row is None:
                return None
            connection.execute("UPDATE deployments SET status='running', updated=? WHERE id=?", (now(), row["id"]))
            claimed = connection.execute("SELECT * FROM deployments WHERE id=?", (row["id"],)).fetchone()
            run = {**self.response(claimed), "state_digest": claimed["state_digest"]}
            if claimed["source_files"] is not None:
                run["source_files"] = json.loads(claimed["source_files"])
            return run

    def record(self, ident, step, status, code, *, vpc=None, vpn=None, finished=None):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE id=? AND status='running'", (ident,)).fetchone()
            if row is None:
                return
            events = json.loads(row["events"])
            observed = now()
            events.append({"seq": len(events) + 1, "step": step, "status": status, "code": code, "observed_at": observed})
            connection.execute(
                """UPDATE deployments SET events=?, updated=?, status=?, vpc=coalesce(?,vpc), vpn=coalesce(?,vpn),
                   source_files=CASE WHEN ? IS NULL THEN source_files END WHERE id=?""",
                (encode(events), observed, finished or "running", vpc, vpn, finished, ident))

    def interrupted(self):
        with self.transaction() as connection:
            rows = connection.execute("SELECT id FROM deployments WHERE status='running'").fetchall()
        for row in rows:
            self.record(row["id"], "deployment", "failed", "worker_interrupted", finished="failed")
