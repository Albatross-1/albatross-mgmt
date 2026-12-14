"""Versioned Ansible source and durable stack-scoped deployment history."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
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
RECOVERY_QUEUE_AGE = timedelta(minutes=2)
AUTO_RECOVERY_COOLDOWN = timedelta(minutes=5)
AUTO_RECOVERY_WINDOW = timedelta(hours=1)
AUTO_RECOVERY_LIMIT = 3
REVISION = re.compile(r"[0-9a-f]{64}")
PUBLIC_PATH = re.compile(r"[a-zA-Z0-9_./-]{1,180}")
PRIVATE_PART = re.compile(r"(?:^|[./_-])(?:secrets?|vault|private|credentials|inventory|known_hosts|id_rsa|id_ed25519)(?:[./_-]|$)", re.I)
SECRET = re.compile(r"-----BEGIN [^\n]{0,40}PRIVATE KEY-----|\$ANSIBLE_VAULT;|<\s*(?:key|tls-auth|tls-crypt)\s*>", re.I)
CHECKOUT_DIRECTORIES = {"roles", "tasks", "templates", "files", "vars", "callback_plugins"}
CHECKOUT_SUFFIXES = {".yml", ".yaml", ".j2", ".py", ".sh", ".json", ".conf", ".sql", ".service", ".timer"}


# The installed worker and API share this module, including on VMs whose
# update command copies only the original host runtime files.
ROLE_ACTION = {"web": "restart_nginx", "api": "restart_fastapi"}
EC2_START_ROLES = {*ROLE_ACTION, "db", "db_standby"}
INSTANCE_ID = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})")
SERVICE_LABEL = {"web": "nginx", "api": "fastapi"}


def scoped_instance(result, instance_id, account, vpc, project, *, private_ip=None):
    matches = [
        instance
        for reservation in result.get("Reservations", [])
        if reservation.get("OwnerId") == account
        for instance in reservation.get("Instances", [])
        if instance.get("InstanceId") == instance_id and instance.get("VpcId") == vpc
        and (private_ip is None or instance.get("PrivateIpAddress") == private_ip)
    ]
    if len(matches) != 1:
        return None
    instance = matches[0]
    tags = {tag["Key"]: tag["Value"] for tag in instance.get("Tags", [])}
    role = tags.get("Role")
    if tags.get("Project") != project or role not in EC2_START_ROLES:
        return None
    return instance["State"]["Name"], role, tags


def manual_start_allowed(tags):
    return (tags.get("AutoRecover", "").lower() == "false"
            and tags.get("AlbatrossManualRecovery", "").lower() == "true")


def action_allowed(role, action):
    if action == "start_ec2":
        return role in EC2_START_ROLES
    return role in ROLE_ACTION and ROLE_ACTION[role] == action


def operation_for(state, role, tags, *, service_state="unknown", target_states=()):
    if role not in EC2_START_ROLES:
        return None, "target_unregistered"
    if state == "stopped":
        return ("start_ec2", None) if manual_start_allowed(tags) else (None, "manual_start_disabled")
    if state != "running":
        return None, "ec2_state_changing"
    if role not in ROLE_ACTION:
        return None, "ec2_already_running"
    if not target_states:
        return None, "target_health_unavailable"
    if service_state == "unhealthy" or "unhealthy" in target_states:
        return ROLE_ACTION[role], None
    if service_state == "healthy" or all(value == "healthy" for value in target_states):
        return None, "already_healthy"
    return None, "monitoring_unavailable"


def ec2_checks_ok(result, instance_id):
    return any(
        entry.get("InstanceId") == instance_id
        and entry.get("InstanceState", {}).get("Name") == "running"
        and entry.get("SystemStatus", {}).get("Status") == "ok"
        and entry.get("InstanceStatus", {}).get("Status") == "ok"
        for entry in result.get("InstanceStatuses", [])
    )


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
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_runs (
                run_id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL,
                account TEXT NOT NULL, vpc TEXT NOT NULL, instance_id TEXT NOT NULL,
                role TEXT NOT NULL, action TEXT NOT NULL, status TEXT NOT NULL,
                state_digest TEXT NOT NULL, targets TEXT NOT NULL, evidence TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, code TEXT NOT NULL,
                UNIQUE(stack, request)
            )""")
            connection.execute("""CREATE INDEX IF NOT EXISTS recovery_runs_stack
                ON recovery_runs(stack, created_at DESC)""")
            recovery_columns = {row["name"] for row in connection.execute("PRAGMA table_info(recovery_runs)")}
            if "trigger_kind" not in recovery_columns:
                connection.execute("ALTER TABLE recovery_runs ADD COLUMN trigger_kind TEXT NOT NULL DEFAULT 'manual'")
            if "policy_revision" not in recovery_columns:
                connection.execute("ALTER TABLE recovery_runs ADD COLUMN policy_revision INTEGER")
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_events (
                run_id TEXT NOT NULL, at TEXT NOT NULL, code TEXT NOT NULL
            )""")
            connection.execute("""CREATE INDEX IF NOT EXISTS recovery_event_run ON recovery_events(run_id)""")
            connection.execute("""CREATE TRIGGER IF NOT EXISTS recovery_event_insert AFTER INSERT ON recovery_runs
                BEGIN INSERT INTO recovery_events VALUES (NEW.run_id, NEW.created_at, NEW.code); END""")
            connection.execute("""CREATE TRIGGER IF NOT EXISTS recovery_event_change AFTER UPDATE OF code ON recovery_runs
                WHEN NEW.code <> OLD.code
                BEGIN INSERT INTO recovery_events VALUES (NEW.run_id, NEW.updated_at, NEW.code); END""")
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS auto_recovery_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_policies (
                stack TEXT NOT NULL, vpc TEXT NOT NULL, instance_id TEXT NOT NULL,
                auto_restart INTEGER NOT NULL, maintenance INTEGER NOT NULL, revision INTEGER NOT NULL,
                PRIMARY KEY (stack, vpc, instance_id)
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

    @staticmethod
    def _expire_recovery(connection):
        cutoff = (datetime.now(UTC) - RECOVERY_QUEUE_AGE).isoformat()
        connection.execute("""UPDATE recovery_runs SET status='failed', code='queue_expired', updated_at=?
            WHERE status IN ('queued', 'auto_queued') AND created_at<?""", (now(), cutoff))

    @staticmethod
    def _recovery_busy(connection, stack):
        return connection.execute("""SELECT 1 FROM recovery_runs
            WHERE stack=? AND status IN ('queued', 'auto_queued', 'running') LIMIT 1""", (stack,)).fetchone() is not None

    def recovery_busy(self, stack):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            return self._recovery_busy(connection, stack)

    def recovery_heartbeat(self, stacks, *, automatic=False):
        timestamp = now()
        rows = [(stack, timestamp) for stack in stacks]
        with self.transaction(write=True) as connection:
            connection.execute("DELETE FROM recovery_workers")
            connection.executemany("INSERT INTO recovery_workers VALUES (?, ?)", rows)
            connection.execute("DELETE FROM auto_recovery_workers")
            if automatic:
                connection.executemany("INSERT INTO auto_recovery_workers VALUES (?, ?)", rows)

    def recovery_available(self, stack, *, automatic=False):
        table = ("recovery_workers JOIN auto_recovery_workers USING (stack, observed_at)"
                 if automatic else "recovery_workers")
        with self.transaction() as connection:
            worker = connection.execute(f"SELECT observed_at FROM {table} WHERE stack=?", (stack,)).fetchone()
        return bool(worker and timedelta(0) <= datetime.now(UTC) - datetime.fromisoformat(worker[0])
                    <= timedelta(seconds=30))

    def recovery_policy(self, stack, vpc, instance_id):
        with self.transaction() as connection:
            row = connection.execute("""SELECT auto_restart, maintenance, revision FROM recovery_policies
                WHERE stack=? AND vpc=? AND instance_id=?""", (stack, vpc, instance_id)).fetchone()
            return dict(row) if row else dict(auto_restart=False, maintenance=False, revision=0)

    def set_recovery_policy(self, stack, vpc, instance_id, *, auto_restart, maintenance):
        with self.transaction(write=True) as connection:
            changed = connection.execute("""INSERT INTO recovery_policies VALUES (?, ?, ?, ?, ?, 1)
                ON CONFLICT (stack, vpc, instance_id) DO UPDATE SET
                    auto_restart=excluded.auto_restart, maintenance=excluded.maintenance, revision=recovery_policies.revision+1
                WHERE recovery_policies.auto_restart<>excluded.auto_restart
                    OR recovery_policies.maintenance<>excluded.maintenance""",
                                         (stack, vpc, instance_id, auto_restart, maintenance)).rowcount
            if changed:
                connection.execute("""UPDATE recovery_runs SET status='failed', code=?, updated_at=?
                    WHERE stack=? AND vpc=? AND instance_id=? AND status='auto_queued'""",
                                   ("maintenance_active" if maintenance else "auto_policy_changed", now(), stack, vpc, instance_id))

    def automatic_recovery_targets(self):
        with self.transaction() as connection:
            return connection.execute("""SELECT stack, vpc, instance_id, revision FROM recovery_policies
                WHERE auto_restart=1 AND maintenance=0 ORDER BY stack, vpc, instance_id""").fetchall()

    def recovery_intent(self, stack, vpc):
        with self.transaction() as connection:
            latest = connection.execute("""SELECT action, status, vpc FROM deployments
                WHERE stack=? ORDER BY rowid DESC LIMIT 1""", (stack,)).fetchone()
        if latest and latest["action"] == "stop":
            return "stopped"
        if latest and (latest["action"], latest["status"], latest["vpc"]) == ("start", "succeeded", vpc):
            return "running"
        return "unknown"

    def recovery_run(self, stack, run_id):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            row = connection.execute("SELECT * FROM recovery_runs WHERE stack=? AND run_id=?",
                                     (stack, run_id)).fetchone()
        return dict(row) if row else None

    def restart_counts(self, stack, vpc, instance_id):
        # Count only confirmed service changes, including runs outside the recent list.
        with self.transaction() as connection:
            rows = connection.execute("""SELECT trigger_kind, COUNT(*) AS total FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND status='succeeded'
                AND action IN ('restart_nginx', 'restart_fastapi') AND code='service_recovered'
                GROUP BY trigger_kind""", (stack, vpc, instance_id)).fetchall()
        return {"automatic": 0, "manual": 0, **{row["trigger_kind"]: row["total"] for row in rows}}

    def recovery_summary(self, stack, vpc):
        """Aggregate the entire VPC history, independently of the recent list limit."""
        with self.transaction() as connection:
            row = connection.execute("""
                SELECT COUNT(*) AS total,
                    COUNT(CASE WHEN status='succeeded' THEN 1 END) AS succeeded,
                    COUNT(CASE WHEN status='failed' THEN 1 END) AS failed,
                    COUNT(CASE WHEN status='verification_required' THEN 1 END) AS unverified,
                    AVG(CASE WHEN status='succeeded' AND updated_at >= created_at THEN
                        CAST(strftime('%s', substr(updated_at,1,19)) AS INTEGER)
                        - CAST(strftime('%s', substr(created_at,1,19)) AS INTEGER) END) AS mean_seconds
                FROM recovery_runs WHERE stack=? AND vpc=?""", (stack, vpc)).fetchone()
        return dict(row)

    def recovery_events(self, run_id):
        with self.transaction() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT at, code FROM recovery_events WHERE run_id=? ORDER BY rowid", (run_id,))]

    def recent_recovery(self, stack, instance_id=None, *, vpc=None):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            rows = connection.execute("""SELECT * FROM recovery_runs
                WHERE stack=? AND (? IS NULL OR instance_id=?) AND (? IS NULL OR vpc=?)
                ORDER BY rowid DESC LIMIT 12""", (stack, instance_id, instance_id, vpc, vpc)).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _recovery_replay(connection, stack, request, instance_id, action):
        row = connection.execute("SELECT * FROM recovery_runs WHERE stack=? AND request=?",
                                 (stack, request)).fetchone()
        if row and (row["instance_id"], row["action"]) != (instance_id, action):
            raise WorkflowError("idempotency_conflict")
        return dict(row) if row else None

    def recovery_replay(self, stack, request, instance_id, action):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            return self._recovery_replay(connection, stack, request, instance_id, action)

    def submit_recovery(self, stack, request, instance_id, action, *, account, vpc, role, state_digest, targets, evidence,
                        policy_revision=None):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            if prior := self._recovery_replay(connection, stack, request, instance_id, action):
                return prior
            if self._recovery_busy(connection, stack) or connection.execute(
                "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued', 'running')", (stack,),
            ).fetchone():
                raise WorkflowError("deployment_busy")
            if connection.execute("""SELECT 1 FROM recovery_runs WHERE account=? AND vpc=? AND instance_id=?
                AND status IN ('queued', 'auto_queued', 'running')""", (account, vpc, instance_id)).fetchone():
                raise WorkflowError("deployment_busy")
            trigger, status = "manual", "queued"
            if policy_revision is not None:
                # Older workers only claim 'queued' jobs during a rolling update or rollback.
                trigger, status = "automatic", "auto_queued"
                if not connection.execute("""SELECT 1 FROM recovery_policies WHERE stack=? AND vpc=? AND instance_id=?
                    AND auto_restart=1 AND maintenance=0 AND revision=?""",
                                          (stack, vpc, instance_id, policy_revision)).fetchone():
                    raise WorkflowError("auto_policy_changed")
                current = datetime.now(UTC)
                count, last = connection.execute("""SELECT COUNT(*), MAX(created_at) FROM recovery_runs
                    WHERE account=? AND vpc=? AND instance_id=? AND trigger_kind='automatic' AND created_at>=?""",
                                                 (account, vpc, instance_id, (current - AUTO_RECOVERY_WINDOW).isoformat())).fetchone()
                if count >= AUTO_RECOVERY_LIMIT or (last and last > (current - AUTO_RECOVERY_COOLDOWN).isoformat()):
                    raise WorkflowError("auto_cooldown")
            run_id, timestamp = str(uuid4()), now()
            connection.execute("""INSERT INTO recovery_runs (run_id, stack, request, account, vpc, instance_id,
                role, action, status, state_digest, targets, evidence, created_at, updated_at, code, trigger_kind, policy_revision)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)""",
                               (run_id, stack, request, account, vpc, instance_id, role, action, status, state_digest,
                                encode(targets), encode(evidence), timestamp, timestamp, trigger, policy_revision))
            return dict(connection.execute("SELECT * FROM recovery_runs WHERE run_id=?", (run_id,)).fetchone())

    def claim_recovery(self, stack):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            row = connection.execute("""SELECT * FROM recovery_runs WHERE stack=? AND status IN ('queued', 'auto_queued')
                AND NOT EXISTS (SELECT 1 FROM recovery_runs WHERE stack=? AND status='running')
                ORDER BY rowid LIMIT 1""", (stack, stack)).fetchone()
            if row is None:
                return None
            connection.execute("""UPDATE recovery_runs SET status='running', code='preflight', updated_at=?
                WHERE run_id=?""", (now(), row["run_id"]))
            return dict(row)

    def record_recovery(self, run_id, code, status="running"):
        with self.transaction(write=True) as connection:
            connection.execute("""UPDATE recovery_runs SET code=?, status=?, updated_at=?
                WHERE run_id=? AND status='running'""", (code, status, now(), run_id))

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
            self._expire_recovery(connection)
            if current or self._recovery_busy(connection, stack):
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

    def record(self, ident, step, status, code, *, vpc=None, vpn=None, finished=None, recovery_nodes=()):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE id=? AND status='running'", (ident,)).fetchone()
            if row is None:
                return
            if finished == "succeeded" and row["action"] == "start" and row["vpc"]:
                # A later deployment must respect each operator's opt-out and maintenance flag.
                connection.executemany("""INSERT OR IGNORE INTO recovery_policies
                    (stack, vpc, instance_id, auto_restart, maintenance, revision) VALUES (?, ?, ?, 1, 0, 1)""",
                    [(row["stack"], row["vpc"], node) for node in recovery_nodes])
            events = json.loads(row["events"])
            observed = now()
            events.append({"seq": len(events) + 1, "step": step, "status": status, "code": code, "observed_at": observed})
            connection.execute(
                """UPDATE deployments SET events=?, updated=?, status=?, vpc=coalesce(?,vpc), vpn=coalesce(?,vpn),
                   source_files=CASE WHEN ? IS NULL THEN source_files END WHERE id=?""",
                (encode(events), observed, finished or "running", vpc, vpn, finished, ident))

    def interrupted(self):
        with self.transaction(write=True) as connection:
            rows = connection.execute("SELECT id FROM deployments WHERE status='running'").fetchall()
            connection.execute("""UPDATE recovery_runs SET status='verification_required',
                code='worker_interrupted', updated_at=? WHERE status='running'""", (now(),))
        for row in rows:
            self.record(row["id"], "deployment", "failed", "worker_interrupted", finished="failed")
