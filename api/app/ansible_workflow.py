"""Versioned Ansible source and durable stack-scoped deployment history."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from time import monotonic, sleep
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
DB_ROLES = {"db", "db_standby"}
ROLE_ACTION.update({role: "start_patroni" for role in DB_ROLES})
EC2_START_ROLES = {*ROLE_ACTION, "db", "db_standby"}
INSTANCE_ID = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})")
SERVICE_LABEL = {"web": "nginx", "api": "fastapi", **dict.fromkeys(DB_ROLES, "postgresql")}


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
    if role in DB_ROLES:
        if service_state == "unhealthy":
            return "start_patroni", None
        return None, "already_healthy" if service_state == "healthy" else "monitoring_unavailable"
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


# DB 백업: 인프라 삭제(관리 API, boto3)와 서비스 중지(호스트 워커, AWS CLI)가 함께 쓴다.
# 기존 VM의 업데이트 도구는 정해진 파일만 복사하므로 새 모듈로 나누지 않고 표준 라이브러리만 사용한다.
STOP_BACKUP_STEP = "stop_backup"
BACKUP_ID = re.compile(r"[a-f0-9]{32}")
BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
KST = timezone(timedelta(hours=9))
DELIVERY_SECONDS = 60
PROBE_SECONDS = 60
POLL_SECONDS = 3
POLL_ERRORS = 5
DENIED = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "403", "Forbidden"}
MISSING_OBJECT = {"NoSuchKey", "NoSuchBucket", "404", "NotFound"}

# 서비스 중지 화면과 로그에 쓰는 짧은 이유. 삭제 화면의 문구는 terraform_destroy_backup.py에 있다.
BACKUP_REASONS = {
    "db_server_stopped": "실행 중이 아닌 DB EC2가 있습니다.",
    "db_ssm_offline": "DB EC2의 SSM 연결이 끊겼습니다.",
    "db_probe_failed": "DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.",
    "db_service_stopped": "중지된 PostgreSQL이 있습니다.",
    "backup_service_missing": "DB 서버에 백업 서비스가 없습니다.",
    "backup_primary_missing": "쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다.",
    "backup_bucket_missing": "이 스택의 백업 S3 버킷을 찾지 못했습니다.",
    "backup_permission_denied": "관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.",
    "backup_aws_unavailable": "AWS에 연결하지 못했습니다.",
    "backup_upload_failed": "백업을 S3에 올리지 못했습니다.",
    "backup_failed": "DB 서버의 백업 서비스가 실패했습니다.",
    "backup_timeout": "백업이 제한 시간 안에 끝나지 않았습니다.",
    "backup_unverified": "S3에서 완료된 백업을 확인하지 못했습니다.",
    "backup_error": "백업 확인 중 오류가 발생했습니다.",
    "stop_backup_missing": "이미 중지된 상태이고, 앞선 중지에서 확인한 백업이 없습니다.",
}

# 결과는 정해진 한 줄만 출력한다. 서비스 로그 원문은 관리 VM으로 가져오지 않는다.
PROBE = r"""cd /
data=/var/lib/albatross-patroni/data
unit=no; apps=unknown; state=stopped
[ "$(systemctl show -p LoadState albatross-db-backup.service 2>/dev/null)" = "LoadState=loaded" ] && unit=yes
answer=$(PGHOST=/var/run/postgresql PGUSER=postgres PGCONNECT_TIMEOUT=5 timeout 15 runuser -u postgres -- psql -XwqAt --set=ON_ERROR_STOP=1 --dbname=postgres --command "SELECT CASE WHEN pg_is_in_recovery() THEN 'standby' ELSE 'primary' END || ' ' || (SELECT count(*) FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres' AND datname NOT LIKE 'albatross_restore_%')" 2>/dev/null)
case "$answer" in
  "primary "*|"standby "*) state=${answer%% *}; apps=${answer##* } ;;
  *) if [ ! -e "$data/PG_VERSION" ] && ! pgrep -x 'postgres|postmaster|patroni' >/dev/null 2>&1 \
       && ! systemctl is-active --quiet patroni.service; then state=absent; fi ;;
esac
echo "albatross-db state=$state unit=$unit apps=$apps"
"""
PROBE_RESULT = re.compile(r"^albatross-db state=(absent|stopped|primary|standby) unit=(yes|no) apps=(\d+|unknown)$", re.M)

BACKUP = r"""cd /
since=$(date +%s)
systemctl start albatross-db-backup.service
code=$?
journalctl --sync >/dev/null 2>&1
log=$(journalctl -u albatross-db-backup.service --since "@$since" -o cat --no-pager 2>/dev/null)
identity=$(printf '%s\n' "$log" | sed -n 's/^{.*"backup_id": "\([0-9a-f]\{32\}\)".*}$/\1/p' | tail -n 1)
if [ "$code" -eq 0 ] && [ -n "$identity" ]; then echo "albatross-backup result=$identity"
elif [ "$code" -eq 0 ] && printf '%s\n' "$log" | grep -q '"standby_skipped"'; then echo "albatross-backup result=standby"
elif printf '%s\n' "$log" | grep -q "Command '\['aws'"; then echo "albatross-backup result=upload"
elif printf '%s\n' "$log" | grep -qE 'lost the Primary role|safe backup role'; then echo "albatross-backup result=role"
else echo "albatross-backup result=failed"; fi
"""
BACKUP_RESULT = re.compile(r"^albatross-backup result=([0-9a-f]{32}|standby|upload|role|failed)$", re.M)


class BackupError(Exception):
    """백업을 확인하지 못한 이유."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class BackupSkipped(Exception):
    """백업할 데이터가 없다고 확인된 경우."""


@dataclass(frozen=True)
class Backup:
    backup_id: str
    created_at: datetime | None


def aws_backup_error(code: str | None) -> str:
    """AWS 오류 코드를 백업 실패 코드로 바꾼다."""
    if code in DENIED:
        return "backup_permission_denied"
    if code in {"InvalidInstanceID.NotFound", "InvalidInstanceID.Malformed"}:
        return "db_server_stopped"
    return "db_ssm_offline" if code == "InvalidInstanceId" else "backup_aws_unavailable"


def registered_backup_bucket(state: dict, project: str, region: str) -> str | None:
    output = (state.get("outputs", {}).get("database_recovery") or {}).get("value")
    if not isinstance(output, dict) or (output.get("backup_project"), output.get("backup_region")) != (project, region):
        return None
    name = output.get("backup_bucket")
    return name if isinstance(name, str) and BUCKET_NAME.fullmatch(name) else None


def backups_disabled(state: dict) -> bool:
    # 백업을 끈 구성은 다른 출력은 있지만 복구 출력과 버킷이 없다.
    outputs = state.get("outputs") or {}
    return bool(outputs.get("instances")) and not (outputs.get("database_recovery") or {}).get("value")


def run_script(aws, nodes: list[str], script: str, pattern: re.Pattern, deadline: float, limit: float,
               failure: str, *, clock=monotonic, pause=sleep) -> dict[str, re.Match]:
    """같은 스크립트를 여러 노드에서 실행하고 약속한 결과 한 줄만 읽는다."""
    seconds = int(min(limit, deadline - clock()))
    if seconds < 1:
        raise BackupError("backup_timeout")
    command = aws.send(nodes, script, seconds)
    # SSM이 제한 시간 종료를 알리는 시간을 조금 더 둔다.
    end = clock() + seconds + DELIVERY_SECONDS
    results, waiting, errors = {}, set(nodes), 0
    while waiting:
        if clock() >= end:
            raise BackupError("backup_timeout")
        pause(POLL_SECONDS)
        for node in sorted(waiting):
            try:
                reply = aws.reply(command, node)
            except BackupError as exc:
                errors += 1
                if exc.code == "backup_permission_denied" or errors > POLL_ERRORS:
                    raise
                continue
            if reply is None or reply["Status"] in {"Pending", "InProgress", "Delayed", "Cancelling"}:
                continue
            if reply["Status"] == "TimedOut":
                undelivered = reply.get("StatusDetails") in {"DeliveryTimedOut", "Delivery Timed Out"}
                raise BackupError("db_ssm_offline" if undelivered else "backup_timeout")
            match = pattern.search(reply.get("StandardOutputContent", "")) if reply["Status"] == "Success" else None
            if match is None:
                undeliverable = reply.get("StatusDetails") in {"Undeliverable", "Terminated"}
                raise BackupError("db_ssm_offline" if undeliverable else failure)
            results[node] = match
            waiting.discard(node)
    return results


def check_database(probes: dict[str, re.Match]):
    observed = [match.groups() for match in probes.values()]
    installed = [row for row in observed if row[0] != "absent"]
    if not installed:
        raise BackupSkipped("database_not_installed")
    if any(state == "stopped" for state, _, _ in installed):
        raise BackupError("db_service_stopped")
    if any(unit == "no" for _, unit, _ in installed):
        if all(apps == "0" for _, _, apps in installed):
            raise BackupSkipped("application_database_absent")
        raise BackupError("backup_service_missing")
    if sum(state == "primary" for state, _, _ in installed) != 1:
        raise BackupError("backup_primary_missing")


def verified_backup(aws, bucket: str, project: str, identity: str, sources: set[str] | None) -> Backup:
    """완료 표시와 덤프가 모두 있고 크기가 맞는지 확인한다."""
    try:
        manifest, size = aws.stored_backup(bucket, identity)
        created = manifest.get("created_at")
        created = datetime.fromisoformat(created) if created is not None else None
        valid = (manifest["schema"] == 1 and (manifest["project"], manifest["backup_id"]) == (project, identity)
                 and (sources is None or manifest["source_instance_id"] in sources)
                 and all(isinstance(manifest[key], str) for key in ("source_instance_id", "database", "archive_sha256"))
                 and type(manifest["archive_bytes"]) is int and 0 < manifest["archive_bytes"] == size
                 and (created is None or created.tzinfo is not None))
    except (AttributeError, KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        raise BackupError("backup_unverified")
    return Backup(identity, created)


def create_backup(aws, project: str, nodes: list[str], bucket: str | None, disabled: bool, say, *, limit: float,
                  clock=monotonic, pause=sleep) -> Backup:
    """두 DB에서 백업 서비스를 실행하고 S3의 새 백업을 확인한다."""
    deadline = clock() + limit
    if {node for node, (state, _) in aws.instances(nodes).items() if state == "running"} != set(nodes):
        raise BackupError("db_server_stopped")
    if aws.online(nodes) != set(nodes):
        raise BackupError("db_ssm_offline")
    check_database(run_script(aws, nodes, PROBE, PROBE_RESULT, deadline, PROBE_SECONDS, "db_probe_failed",
                              clock=clock, pause=pause))
    if bucket is None:
        raise BackupError("backup_disabled" if disabled else "backup_bucket_missing")
    if not aws.bucket_exists(bucket):
        raise BackupError("backup_bucket_missing")
    say("DB 백업 실행 중")
    results = {node: match[1] for node, match in run_script(
        aws, nodes, BACKUP, BACKUP_RESULT, deadline, limit, "backup_failed", clock=clock, pause=pause).items()}
    created = [(node, identity) for node, identity in results.items() if BACKUP_ID.fullmatch(identity)]
    if not created:
        outcomes = set(results.values())
        raise BackupError("backup_upload_failed" if "upload" in outcomes else "backup_failed" if "failed" in outcomes
                          else "backup_primary_missing")
    node, identity = created[0]
    return verified_backup(aws, bucket, project, identity, {node})


def shown_backup(identity: str, created: datetime | None) -> str:
    time = created.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST") if created else "시각 미확인"
    return f"{identity} · {time}"


def last_stop_backup(runs: list[dict]) -> dict | None:
    """최신순 실행에서 이어진 중지의 마지막 백업 기록을 찾는다. 가동이 있었거나 마지막 시도가 실패했으면 없다."""
    for run in runs:
        if run["action"] != "stop":
            return None
        # 이미 중지된 상태를 확인했거나 백업 전에 끝난 실행은 앞선 중지의 결과를 바꾸지 않는다.
        if attempts := [event for event in run["events"] if event["step"] == STOP_BACKUP_STEP]:
            found = attempts[-1]
            return found if found["status"] == "succeeded" and BACKUP_ID.fullmatch(found.get("backup_id") or "") else None
    return None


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


TEAM_VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?")
TEAM_IMAGE_REF = r"ghcr\.io/albatross-1/albatross-mgmt-{repo}@sha256:[0-9a-f]{{64}}"
TEAM_IMAGES = {
    "web": "MGMT_FE_IMAGE", "api": "MGMT_API_IMAGE",
    "worker": "MGMT_WORKER_IMAGE", "ansible": "MGMT_ANSIBLE_IMAGE",
}


def public_release(version: str, manifest: dict) -> dict:
    """Expose only the verified team pins. Never export host paths or environment settings."""
    if (not TEAM_VERSION.fullmatch(version) or manifest["version"] != version
            or not re.fullmatch("[0-9a-f]{40}", manifest["source"])):
        raise ValueError("Invalid team release")
    images = {}
    for role, key in TEAM_IMAGES.items():
        image = manifest["images"][key]
        repo = "web" if role == "web" else "api"
        if not re.fullmatch(TEAM_IMAGE_REF.format(repo=repo), image):
            raise ValueError("Invalid team image")
        images[role] = image
    return {"version": version, "source": manifest["source"], "images": images}


class _DrillRecords:
    """복구 훈련의 접수부터 결과 기록까지 관리한다."""

    def drill_history(self, stack, vpc, instance=None):
        with self.transaction(write=True) as db:
            self._expire_recovery(db)
            rows = db.execute("""SELECT * FROM recovery_drills WHERE stack=? AND vpc=?
                AND (? IS NULL OR instance_id=?) ORDER BY rowid DESC LIMIT 24""",
                              (stack, vpc, instance, instance))
            items = [dict(row) for row in rows]
            count = db.execute("""SELECT count(*) FROM recovery_drills WHERE stack=? AND vpc=?
                AND (? IS NULL OR instance_id=?) AND kind!='fault' AND samples!='[]'""",
                               (stack, vpc, instance, instance)).fetchone()[0]
            return items, count

    def drill_replay(self, stack, request, vpc, instance, settings):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM recovery_drills WHERE stack=? AND request=?", (stack, request)).fetchone()
            if row and (row["vpc"], row["instance_id"], row["settings"]) != (vpc, instance, encode(settings)):
                raise WorkflowError("idempotency_conflict")
            return dict(row) if row else None

    def submit_drill(self, stack, request, vpc, instance, settings, account, role, digest, targets, name):
        with self.transaction(write=True) as db:
            self._expire_recovery(db)
            if self._recovery_busy(db, stack) or db.execute(
                "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued','running')", (stack,)
            ).fetchone() or db.execute("""SELECT 1 FROM recovery_drills WHERE stack=? AND vpc=?
                AND status='waiting'""", (stack, vpc)).fetchone():
                raise WorkflowError("drill_busy")
            if not db.execute("SELECT 1 FROM drill_workers WHERE stack=? AND observed_at>=?",
                              (stack, (datetime.now(UTC)-timedelta(seconds=45)).isoformat())).fetchone():
                raise WorkflowError("drill_worker_missing")
            policy = db.execute("""SELECT * FROM recovery_policies WHERE stack=? AND vpc=? AND instance_id=?""",
                                (stack, vpc, instance)).fetchone()
            if (not policy and role in DB_ROLES and settings["revision"] == 0 and settings["kind"] == "fault"):
                # Existing lab VPCs have no DB policy. First drill explicitly confirms manual mode.
                policy = {"revision": 0, "auto_restart": False, "maintenance": False}
            if (not policy or policy["revision"] != settings["revision"]
                    or (settings["kind"] != "fault" and not policy["maintenance"])):
                raise WorkflowError("auto_policy_changed")
            if settings["kind"] == "fault" and policy["auto_restart"] and not policy["maintenance"]:
                current = datetime.now(UTC)
                count, last = db.execute("""SELECT COUNT(*), MAX(created_at) FROM recovery_runs
                    WHERE account=? AND vpc=? AND instance_id=? AND trigger_kind='automatic'
                    AND action <> 'start_ec2' AND created_at>=?""",
                    (account, vpc, instance, (current - AUTO_RECOVERY_WINDOW).isoformat())).fetchone()
                if count >= AUTO_RECOVERY_LIMIT or (last and last > (current - AUTO_RECOVERY_COOLDOWN).isoformat()):
                    raise WorkflowError("auto_cooldown")
            at, rid = now(), str(uuid4())
            db.execute("""INSERT INTO recovery_drills(run_id,stack,request,vpc,instance_id,account,role,state_digest,
                targets,settings,name,kind,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,?)""",
                       (rid, stack, request, vpc, instance, account, role, digest, encode(targets), encode(settings),
                        name, settings["kind"], at, at))
            return dict(db.execute("SELECT * FROM recovery_drills WHERE run_id=?", (rid,)).fetchone())

    def waiting_drills(self):
        with self.transaction() as db:
            return [dict(row) for row in db.execute("SELECT * FROM recovery_drills WHERE status='waiting'")]

    def close_external_drill(self, rid):
        with self.transaction(write=True) as db:
            db.execute("""UPDATE recovery_drills SET status='external',updated_at=? WHERE run_id=?
                AND status='waiting' AND NOT EXISTS (SELECT 1 FROM recovery_runs WHERE
                run_id=recovery_drills.recovery_id AND status IN ('queued','auto_queued','running'))""", (now(), rid))

    def claim_drill(self, stack):
        with self.transaction(write=True) as db:
            self._expire_recovery(db)
            row = db.execute("SELECT * FROM recovery_drills WHERE stack=? AND status='queued'", (stack,)).fetchone()
            if row:
                db.execute("UPDATE recovery_drills SET status='running',code='preflight',updated_at=? WHERE run_id=?",
                           (now(), row["run_id"]))
                return dict(row)

    def cancel_drill(self, stack, vpc, rid):
        # Emergency stop must not wait for the Terraform reservation held by the worker.
        with self.transaction(write=True) as db:
            return db.execute("""UPDATE recovery_drills SET stop=1,
                code=CASE WHEN status='queued' THEN 'cancelled' ELSE code END,
                status=CASE WHEN status='queued' THEN 'stopped' ELSE status END, updated_at=?
                WHERE stack=? AND vpc=? AND run_id=? AND kind!='fault' AND status IN ('queued','running')""",
                              (now(), stack, vpc, rid)).rowcount

    def drill_cancelled(self, rid):
        with self.transaction() as db:
            return not db.execute("SELECT 1 FROM recovery_drills WHERE run_id=? AND status='running' AND stop=0",
                                  (rid,)).fetchone()

    def drill_result(self, rid, code, status="running", sample=None, incident=None):
        with self.transaction(write=True) as db:
            row = db.execute("SELECT samples FROM recovery_drills WHERE run_id=? AND status='running'", (rid,)).fetchone()
            if row:
                data = json.loads(row["samples"])
                if sample:
                    data.append(sample)
                db.execute("""UPDATE recovery_drills SET status=?,code=?,updated_at=?,samples=?,
                    incident_at=coalesce(incident_at,?) WHERE run_id=?""", (status, code, now(), encode(data), incident, rid))



class _RecoveryRecords:
    """복구 정책, 실행 잠금과 서버별 복구 이력을 관리한다."""

    @staticmethod
    def _expire_recovery(connection):
        cutoff = (datetime.now(UTC) - RECOVERY_QUEUE_AGE).isoformat()
        connection.execute("""UPDATE recovery_drills SET status='failed',code='queue_expired',updated_at=?
            WHERE status='queued' AND created_at<?""", (now(), cutoff))
        connection.execute("""UPDATE recovery_runs SET status='failed', code='queue_expired', updated_at=?
            WHERE status IN ('queued', 'auto_queued') AND created_at<?""", (now(), cutoff))

    @staticmethod
    def _recovery_busy(connection, stack):
        if connection.execute("SELECT 1 FROM recovery_drills WHERE stack=? AND status IN ('queued','running')",
                              (stack,)).fetchone():
            return True
        return connection.execute("""SELECT 1 FROM recovery_runs
            WHERE stack=? AND status IN ('queued', 'auto_queued', 'running') LIMIT 1""", (stack,)).fetchone() is not None

    def recovery_busy(self, stack, *, waiting_vpc=None):
        with self.transaction(write=True) as connection:
            self._expire_recovery(connection)
            if waiting_vpc and connection.execute("""SELECT 1 FROM recovery_drills
                    WHERE stack=? AND vpc=? AND status='waiting'""", (stack, waiting_vpc)).fetchone():
                return True
            return self._recovery_busy(connection, stack)

    def recovery_heartbeat(self, stacks, *, automatic=False, drills=False):
        timestamp = now()
        rows = [(stack, timestamp) for stack in stacks]
        with self.transaction(write=True) as connection:
            connection.execute("DELETE FROM drill_workers")
            if drills:
                connection.executemany("INSERT INTO drill_workers VALUES (?, ?)", rows)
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
            if connection.execute("""SELECT 1 FROM recovery_drills WHERE stack=? AND vpc=? AND instance_id=?
                    AND status IN ('queued','running')""", (stack, vpc, instance_id)).fetchone():
                raise WorkflowError("drill_busy")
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
            # App releases share the deployment queue but do not start or stop the stack.
            # Keep in-flight operations, other VPCs and unknown actions as barriers.
            latest = connection.execute("""SELECT action, status, vpc FROM deployments
                WHERE stack=? AND NOT (source_kind='app' AND action IN ('update_web','update_api')
                    AND vpc IS ? AND status IN ('succeeded','failed'))
                ORDER BY rowid DESC LIMIT 1""", (stack, vpc)).fetchone()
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
                AND action IN ('restart_nginx', 'restart_fastapi', 'start_patroni') AND code='service_recovered'
                GROUP BY trigger_kind""", (stack, vpc, instance_id)).fetchall()
        return {"automatic": 0, "manual": 0, **{row["trigger_kind"]: row["total"] for row in rows}}

    def server_counts(self, stack, vpc, instance_id):
        with self.transaction() as db:
            rows = db.execute("""SELECT trigger_kind, COUNT(*) AS total FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND status='succeeded' AND action='start_ec2'
                AND ((trigger_kind='automatic' AND code='ec2_recovered')
                     OR (trigger_kind='manual' AND code='ec2_started'))
                GROUP BY trigger_kind""", (stack, vpc, instance_id)).fetchall()
        return {"automatic": 0, "manual": 0, **{row["trigger_kind"]: row["total"] for row in rows}}

    def record_monitored_start(self, *, stack, vpc, account, instance, role, name, demo_id,
                               outage, requested, running, restored):
        # Import only an observed result. No queued command is ever exposed to a worker.
        evidence = encode(dict(origin="simulation", drill_id=demo_id, server_name=name,
                               incident_at=outage, ec2_state="stopped"))
        with self.transaction(write=True) as db:
            inserted = db.execute("""INSERT INTO recovery_runs(run_id,stack,request,account,vpc,instance_id,
                role,action,status,state_digest,targets,evidence,created_at,updated_at,code,trigger_kind)
                VALUES(?,?,?,?,?,?,?,'start_ec2','succeeded','','[]',?,?,?,'monitor_start','automatic')
                ON CONFLICT(stack,request) DO NOTHING""",
                (demo_id, stack, "monitor:" + demo_id, account, vpc, instance, role, evidence, requested, requested))
            if inserted.rowcount:
                for at, code in ((running, "ec2_running"), (restored, "ec2_recovered")):
                    db.execute("UPDATE recovery_runs SET updated_at=?,code=? WHERE run_id=?", (at, code, demo_id))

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

    def manual_demo_request(self, stack, vpc, instance, demo_id):
        # Only a request explicitly linked at submission can extend observation.
        with self.transaction() as db:
            rows = db.execute("""SELECT created_at, evidence FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND action='start_ec2'
                AND trigger_kind='manual' ORDER BY rowid DESC""", (stack, vpc, instance))
            for row in rows:
                evidence = json.loads(row["evidence"])
                if evidence.get("origin") == "simulation" and evidence.get("drill_id") == demo_id:
                    return datetime.fromisoformat(row["created_at"])
        return None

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
                    WHERE account=? AND vpc=? AND instance_id=? AND trigger_kind='automatic'
                    AND action <> 'start_ec2' AND created_at>=?""",
                                                 (account, vpc, instance_id, (current - AUTO_RECOVERY_WINDOW).isoformat())).fetchone()
                if count >= AUTO_RECOVERY_LIMIT or (last and last > (current - AUTO_RECOVERY_COOLDOWN).isoformat()):
                    raise WorkflowError("auto_cooldown")
            run_id, timestamp = str(uuid4()), now()
            if action != "start_ec2":
                drill = connection.execute("""SELECT * FROM recovery_drills WHERE stack=? AND vpc=?
                    AND instance_id=? AND account=? AND role=? AND incident_at IS NOT NULL
                    AND status='waiting' ORDER BY rowid DESC LIMIT 1""", (stack, vpc, instance_id, account, role)).fetchone()
                if drill:
                    evidence = dict(evidence, drill_id=drill["run_id"], incident_at=drill["incident_at"],
                                    origin="simulation" if drill["kind"] == "fault" else "maintenance")
                    if drill["kind"] == "fault":
                        # Preserve the stop evidence after the drill leaves the recent history window.
                        evidence["drill_requested_at"] = drill["created_at"]
                        evidence["service_stop_confirmed"] = any(
                            sample.get("at") == drill["incident_at"] and sample.get("service") is False
                            for sample in json.loads(drill["samples"]) if isinstance(sample, dict)
                        )
                    connection.execute("UPDATE recovery_drills SET recovery_id=? WHERE run_id=?",
                                       (run_id, drill["run_id"]))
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
            if status == "succeeded":
                connection.execute("""UPDATE recovery_drills SET status='recovered',updated_at=?
                    WHERE recovery_id=? AND status='waiting' AND EXISTS (
                    SELECT 1 FROM recovery_runs WHERE run_id=? AND status='succeeded')""", (now(), run_id, run_id))



class DeploymentStore(_DrillRecords, _RecoveryRecords):
    """호스트 워커와 API가 같은 SQLite 트랜잭션 경계를 사용한다."""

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
            connection.execute("""CREATE TABLE IF NOT EXISTS console_releases (
                sequence INTEGER PRIMARY KEY, confirmed_at TEXT NOT NULL, release TEXT NOT NULL
            )""")
            connection.execute("""CREATE TABLE IF NOT EXISTS app_releases (
                stack TEXT NOT NULL, vpc TEXT NOT NULL, role TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0,
                current TEXT, previous TEXT, latest TEXT, attempted TEXT, checked TEXT,
                reason TEXT, PRIMARY KEY(stack,vpc,role)
            )""")
            connection.execute("""CREATE INDEX IF NOT EXISTS delivery_history
                ON deployments(stack, vpc, source_kind, started DESC)""")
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

            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_drills (
                run_id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL, vpc TEXT NOT NULL,
                instance_id TEXT NOT NULL, account TEXT NOT NULL, role TEXT NOT NULL, state_digest TEXT NOT NULL,
                targets TEXT NOT NULL, settings TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                samples TEXT NOT NULL DEFAULT '[]', stop INTEGER NOT NULL DEFAULT 0,
                incident_at TEXT, recovery_id TEXT, code TEXT NOT NULL DEFAULT 'queued', UNIQUE(stack, request)
            )""")
            connection.execute("""CREATE INDEX IF NOT EXISTS drills_scope
                ON recovery_drills(stack,vpc,instance_id,status)""")
            connection.execute("""CREATE TABLE IF NOT EXISTS drill_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL)""")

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

    def record_console_release(self, version, manifest):
        data = encode(public_release(version, manifest))
        with self.transaction(write=True) as db:
            last = db.execute("SELECT release FROM console_releases ORDER BY sequence DESC LIMIT 1").fetchone()
            if last and last["release"] == data:
                return
            db.execute("INSERT INTO console_releases(confirmed_at,release) VALUES (?,?)", (now(), data))
            db.execute("DELETE FROM console_releases WHERE sequence <= (SELECT max(sequence)-20 FROM console_releases)")

    def observe(self, stack, state_digest, vpc, state, code):
        with self.transaction(write=True) as connection:
            connection.execute("""INSERT INTO service_observations
                (stack, state_digest, observed_at, vpc, state, code) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(stack) DO UPDATE SET state_digest=excluded.state_digest,
                observed_at=excluded.observed_at, vpc=excluded.vpc, state=excluded.state, code=excluded.code""",
                               (stack, state_digest, now(), vpc, state, code))
            # 정상 가동을 확인한 VPC에서만 기본 정책을 만든다. 수동 해제와 롤백은 유지한다.
            if vpc and state == "running" and code == "services_observed":
                connection.executemany("""INSERT INTO app_releases (stack,vpc,role,enabled)
                    VALUES (?,?,?,1) ON CONFLICT(stack,vpc,role) DO NOTHING""",
                    [(stack, vpc, "web"), (stack, vpc, "api")])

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
            rows = connection.execute("SELECT * FROM deployments WHERE stack=? AND source_kind!='app' ORDER BY rowid DESC LIMIT 20",
                                      (stack,)).fetchall()
            return [self.response(row) for row in rows]

    def latest_deployment(self, stack):
        # Count the same bounded history as deployments(), without reading older events
        # or the worktree snapshots. A single statement keeps both values consistent.
        with self.transaction() as connection:
            row = connection.execute("""
                WITH recent AS (
                    SELECT rowid AS seq FROM deployments WHERE stack=? AND source_kind!='app' ORDER BY rowid DESC LIMIT 20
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

    def record(self, ident, step, status, code, *, vpc=None, vpn=None, finished=None, recovery_nodes=(), backup=None):
        with self.transaction(write=True) as connection:
            row = connection.execute("SELECT * FROM deployments WHERE id=? AND status='running'", (ident,)).fetchone()
            if row is None:
                return
            if finished and row["source_kind"] == "app":
                scope = (row["stack"], row["vpc"], row["action"].removeprefix("update_"))
                if finished == "succeeded":
                    connection.execute("""UPDATE app_releases SET previous=current, current=?, reason=NULL,
                        version=version+1 WHERE stack=? AND vpc=? AND role=?""", (row["revision"], *scope))
                else:
                    connection.execute("""UPDATE app_releases SET reason=?, version=version+1
                        WHERE stack=? AND vpc=? AND role=?""", (code, *scope))
            if finished == "succeeded" and row["action"] == "start" and row["vpc"]:
                # A later deployment must respect each operator's opt-out and maintenance flag.
                connection.executemany("""INSERT OR IGNORE INTO recovery_policies
                    (stack, vpc, instance_id, auto_restart, maintenance, revision) VALUES (?, ?, ?, 1, 0, 1)""",
                    [(row["stack"], row["vpc"], node) for node in recovery_nodes])
            events = json.loads(row["events"])
            observed = now()
            events.append({"seq": len(events) + 1, "step": step, "status": status, "code": code, "observed_at": observed,
                           **(backup or {})})
            connection.execute(
                """UPDATE deployments SET events=?, updated=?, status=?, vpc=coalesce(?,vpc), vpn=coalesce(?,vpn),
                   source_files=CASE WHEN ? IS NULL THEN source_files END WHERE id=?""",
                (encode(events), observed, finished or "running", vpc, vpn, finished, ident))

    def interrupted(self):
        with self.transaction(write=True) as connection:
            connection.execute("""UPDATE recovery_drills SET status='verification_required',
                code='worker_interrupted',updated_at=? WHERE status='running'""", (now(),))
            rows = connection.execute("SELECT id FROM deployments WHERE status='running'").fetchall()
            connection.execute("""UPDATE recovery_runs SET status='verification_required',
                code='worker_interrupted', updated_at=? WHERE status='running'""", (now(),))
        for row in rows:
            self.record(row["id"], "deployment", "failed", "worker_interrupted", finished="failed")
