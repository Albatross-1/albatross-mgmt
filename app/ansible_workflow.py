"""Durable stack-scoped workspace and worker protocol for service deployment."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

PLAYBOOKS = (
    "deploy.yml", "prepare-hosts.yml", "deploy-observability.yml", "deploy-scap.yml",
    "deploy-db.yml", "deploy-api.yml", "deploy-web.yml", "deploy-priority-proxy.yml", "backup-db.yml",
)
ROLE_NAMES = ("example_db", "example_api", "example_web", "priority_proxy")
SUPPORT_FILES = (
    "files/postgres_recovery.py", "files/extract_ubuntu_scap.py", "files/service_health.py",
    "tasks/db-aws-cli.yml", "templates/telegraf.conf.j2", "templates/telegraf.service.j2",
)
MAX_FILE_BYTES = 256 * 1024
MAX_DRAFT_BYTES = 1024 * 1024
DRAFT_TTL = timedelta(hours=4)
RUNNING = ("queued", "running")
SECRET = re.compile(r"-----BEGIN [^\n]{0,40}PRIVATE KEY-----|\$ANSIBLE_VAULT;|<\s*(?:key|tls-auth|tls-crypt)\s*>", re.I)
PUBLIC_PATH = re.compile(r"[a-zA-Z0-9_./-]{1,180}\Z")
PRIVATE_PART = re.compile(r"(?:^|[./_-])(?:secrets?|vault|private|credentials|inventory|known_hosts|id_rsa|id_ed25519)(?:[./_-]|$)", re.I)


class WorkflowError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def now():
    return datetime.now(UTC).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def source_kind(path):
    return "playbook" if path in PLAYBOOKS else "role" if path.startswith("roles/") else "dependency"


def editable(path):
    return source_kind(path) != "dependency" or path == "tasks/db-aws-cli.yml"


def public_source(root: Path):
    paths = [root / name for name in (*PLAYBOOKS, *SUPPORT_FILES)]
    for role in ROLE_NAMES:
        paths.extend(file for file in (root / "roles" / role).rglob("*")
                     if file.suffix in {".yaml", ".yml", ".j2"} and file.is_file())
    files = {}
    for file in sorted(paths):
        path = file.relative_to(root).as_posix()
        if not PUBLIC_PATH.fullmatch(path) or PRIVATE_PART.search(path):
            continue
        if file.resolve(strict=True) != file or file.stat().st_size > MAX_FILE_BYTES:
            raise WorkflowError("source_unavailable")
        content = file.read_text(encoding="utf-8")
        if SECRET.search(content):
            raise WorkflowError("source_unavailable")
        files[path] = content
    if any(name not in files for name in (*PLAYBOOKS, *SUPPORT_FILES)) or any(
        f"roles/{role}/tasks/main.yml" not in files for role in ROLE_NAMES
    ):
        raise WorkflowError("source_unavailable")
    return files


def apply_edits(files, changes):
    result = dict(files)
    seen = set()
    if sum(len(content.encode()) for _, content in changes) > MAX_DRAFT_BYTES:
        raise WorkflowError("draft_too_large")
    for path, content in changes:
        if path not in files or path in seen or not editable(path):
            raise WorkflowError("file_not_editable")
        if len(content.encode()) > MAX_FILE_BYTES:
            raise WorkflowError("draft_too_large")
        if SECRET.search(content):
            raise WorkflowError("secret_not_allowed")
        result[path] = content
        seen.add(path)
    return result


def current_files(head, baseline):
    if not head:
        return baseline()
    files = json.loads(head["files"])
    if missing := set(SUPPORT_FILES).difference(files):
        registered = baseline()
        files.update({name: registered[name] for name in sorted(missing) if name in registered})
    return files


class Workspace:
    def __init__(self, directory):
        self.path = Path(directory) / "workspace.sqlite3"
        with self.transaction() as connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS validations (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, base TEXT NOT NULL, files TEXT NOT NULL,
                status TEXT NOT NULL, expires TEXT NOT NULL, errors TEXT NOT NULL DEFAULT '[]'
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS versions (
                stack TEXT NOT NULL, revision TEXT NOT NULL, validation TEXT NOT NULL UNIQUE,
                files TEXT NOT NULL, approved_at TEXT NOT NULL, PRIMARY KEY(stack, revision)
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS heads (
                stack TEXT PRIMARY KEY, revision TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS deployments (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL,
                revision TEXT NOT NULL, retry_of TEXT, status TEXT NOT NULL,
                started TEXT NOT NULL, updated TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]',
                vpc TEXT, vpn TEXT, UNIQUE(stack, request)
            )""")

    @contextmanager
    def transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:
            connection.row_factory = sqlite3.Row
            if write:
                connection.execute("BEGIN IMMEDIATE")
            yield connection

    @staticmethod
    def head(connection, stack):
        return connection.execute("""SELECT versions.* FROM heads JOIN versions USING(stack, revision)
                                     WHERE heads.stack=?""", (stack,)).fetchone()

    def source(self, stack, baseline):
        with self.transaction() as connection:
            head = self.head(connection, stack)
        if head:
            return head["revision"], head["revision"], current_files(head, baseline)
        files = current_files(head, baseline)
        return digest(files), None, files

    def validate(self, stack, base, changes, baseline):
        with self.transaction(write=True) as connection:
            head = self.head(connection, stack)
            files = current_files(head, baseline)
            current = head["revision"] if head else digest(files)
            if base != current:
                raise WorkflowError("revision_conflict")
            expires = (datetime.now(UTC) + DRAFT_TTL).isoformat()
            connection.execute("""DELETE FROM validations WHERE expires<?
                                  AND id NOT IN (SELECT validation FROM versions)""", (now(),))
            ident = str(uuid4())
            connection.execute("""INSERT INTO validations (id, stack, base, files, status, expires)
                VALUES (?, ?, ?, ?, 'queued', ?)""", (ident, stack, base, encode(apply_edits(files, changes)), expires))
            row = connection.execute("SELECT * FROM validations WHERE id=?", (ident,)).fetchone()
        return self.validation_response(row)

    @staticmethod
    def validation_response(row):
        if row is None:
            raise WorkflowError("validation_not_found")
        return {
            "stack_id": row["stack"], "validation_id": row["id"], "base_revision": row["base"],
            "status": row["status"], "expires_at": row["expires"], "errors": json.loads(row["errors"]),
        }

    def validation(self, stack, validation):
        with self.transaction() as connection:
            row = connection.execute("SELECT * FROM validations WHERE id=? AND stack=?", (validation, stack)).fetchone()
        return self.validation_response(row)

    def approve(self, stack, validation, baseline):
        with self.transaction(write=True) as connection:
            previous = connection.execute(
                "SELECT * FROM versions WHERE stack=? AND validation=?", (stack, validation)).fetchone()
            if previous:
                return previous["revision"]
            row = connection.execute("SELECT * FROM validations WHERE id=? AND stack=?", (validation, stack)).fetchone()
            if row is None:
                raise WorkflowError("validation_not_found")
            if row["expires"] <= now():
                raise WorkflowError("validation_expired")
            if row["status"] != "succeeded":
                raise WorkflowError("validation_required")
            current = self.head(connection, stack)
            if row["base"] != (current["revision"] if current else digest(baseline())):
                raise WorkflowError("revision_conflict")
            revision = digest((row["base"], json.loads(row["files"])))
            connection.execute("INSERT INTO versions VALUES (?, ?, ?, ?, ?)",
                               (stack, revision, validation, row["files"], now()))
            connection.execute("""INSERT INTO heads VALUES(?, ?) ON CONFLICT(stack)
                                  DO UPDATE SET revision=excluded.revision""", (stack, revision))
        return revision

    @staticmethod
    def deployment_response(row):
        if row is None:
            raise WorkflowError("deployment_not_found")
        return {
            "stack_id": row["stack"], "run_id": row["id"], "approved_revision": row["revision"],
            "retry_of": row["retry_of"], "status": row["status"], "created_at": row["started"],
            "updated_at": row["updated"], "vpc_id": row["vpc"], "vpn_endpoint_id": row["vpn"],
            "events": json.loads(row["events"]),
        }

    def submit(self, stack, request, revision, retry_of):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND request=?", (stack, request)).fetchone()
            if row:
                if (revision, retry_of) != (row["revision"], row["retry_of"]):
                    raise WorkflowError("idempotency_conflict")
                return self.deployment_response(row)
            head = self.head(connection, stack)
            if not head or head["revision"] != revision:
                raise WorkflowError("approval_required")
            if retry_of:
                prior = connection.execute("SELECT * FROM deployments WHERE stack=? AND id=?", (stack, retry_of)).fetchone()
                if not prior or prior["status"] != "failed":
                    raise WorkflowError("invalid_retry")
            current = connection.execute(
                "SELECT id FROM deployments WHERE stack=? AND status IN (?, ?)", (stack, *RUNNING)).fetchone()
            if current:
                raise WorkflowError("deployment_busy")
            timestamp = now()
            ident = str(uuid4())
            connection.execute("""INSERT INTO deployments
                (id, stack, request, revision, retry_of, status, started, updated)
                VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)""",
                (ident, stack, request, revision, retry_of, timestamp, timestamp))
            row = connection.execute("SELECT * FROM deployments WHERE id=?", (ident,)).fetchone()
        return self.deployment_response(row)

    def deployments(self, stack, run_id=None):
        with self.transaction() as connection:
            if run_id:
                row = connection.execute("SELECT * FROM deployments WHERE stack=? AND id=?", (stack, run_id)).fetchone()
                return self.deployment_response(row)
            rows = connection.execute("SELECT * FROM deployments WHERE stack=? ORDER BY rowid DESC LIMIT 20",
                                      (stack,)).fetchall()
            return [self.deployment_response(row) for row in rows]

    def claim_validation(self):
        with self.transaction(write=True) as connection:
            row = connection.execute("""SELECT * FROM validations WHERE status='queued' AND expires>?
                                      ORDER BY rowid LIMIT 1""", (now(),)).fetchone()
            if row:
                connection.execute("UPDATE validations SET status='running' WHERE id=?", (row["id"],))
            return row

    def finish_validation(self, ident, errors):
        with self.transaction(write=True) as connection:
            connection.execute("UPDATE validations SET status=?, errors=? WHERE id=? AND status='running'",
                               ("failed" if errors else "succeeded", encode(errors), ident))

    def claim_deployment(self, stack):
        with self.transaction(write=True) as connection:
            row = connection.execute("""SELECT * FROM deployments WHERE status='queued' AND stack=?
                                      ORDER BY rowid LIMIT 1""", (stack,)).fetchone()
            if row is None:
                return None
            connection.execute("UPDATE deployments SET status='running', updated=? WHERE id=?", (now(), row["id"]))
            row = connection.execute("SELECT * FROM deployments WHERE id=?", (row["id"],)).fetchone()
            version = connection.execute("SELECT files FROM versions WHERE stack=? AND revision=?",
                                         (row["stack"], row["revision"])).fetchone()
            return self.deployment_response(row), json.loads(version["files"])

    def record(self, ident, step, status, code, *, vpc=None, vpn=None, finished=None):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE id=? AND status='running'", (ident,)).fetchone()
            if row is None:
                return
            events = json.loads(row["events"])
            observed = now()
            events.append({"seq": len(events) + 1, "step": step, "status": status, "code": code, "observed_at": observed})
            connection.execute(
                """UPDATE deployments SET events=?, updated=?, status=?, vpc=coalesce(?,vpc), vpn=coalesce(?,vpn)
                   WHERE id=?""", (encode(events), observed, finished or "running", vpc, vpn, ident))

    def interrupted(self):
        with self.transaction(write=True) as connection:
            connection.execute("UPDATE validations SET status='queued' WHERE status='running'")
            rows = connection.execute("SELECT id FROM deployments WHERE status='running'").fetchall()
        for row in rows:
            self.record(row["id"], "deployment", "failed", "worker_interrupted", finished="failed")
