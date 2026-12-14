"""웹 인프라 삭제 직전에 Patroni DB를 S3에 백업하고, 확인된 백업이 있을 때만 삭제를 이어 간다."""

import logging
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from sqlite3 import Error as SQLiteError
from time import monotonic, sleep

import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .db_cutover import BackupManifest, read_s3_json
from .terraform_backup_retention import BackupRetention, registered_backup_bucket, retained_bucket_exists
from .terraform_execution import SOURCE, ExecutionError, TerraformExecutor
from .terraform_runs import TerraformRunDetail, TerraformRunStore

logger = logging.getLogger(__name__)
STEP = "backup_database"
SKIP_STEP = "skip_backup"
STARTED = "terraform_destroy_started"
VERIFIED = "backup_verified"
REUSED = "previous_backup_reused"
DB_ROLES = {"db", "db_standby"}
BACKUP_ID = re.compile(r"[a-f0-9]{32}")
KST = timezone(timedelta(hours=9))
DOCUMENT = "AWS-RunShellScript"
DELIVERY_SECONDS = 60
PROBE_SECONDS = 60
TOTAL_SECONDS = 15 * 60
POLL_SECONDS = 3
POLL_ERRORS = 5
AWS_OPTIONS = Config(connect_timeout=5, read_timeout=10, retries={"mode": "standard", "total_max_attempts": 3})
DENIED = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "403", "Forbidden"}

MESSAGES = {
    "db_server_stopped": "DB 백업을 하지 못해 삭제를 중단했습니다. DB EC2가 실행 중이 아닙니다. EC2를 시작하고 서비스를 확인한 뒤 다시 삭제하세요.",
    "db_ssm_offline": "DB 백업을 하지 못해 삭제를 중단했습니다. DB EC2의 SSM 연결이 끊겼습니다. SSM Agent와 네트워크를 확인한 뒤 다시 삭제하세요.",
    "db_probe_failed": "DB 백업을 하지 못해 삭제를 중단했습니다. DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.",
    "db_service_stopped": "DB 백업을 하지 못해 삭제를 중단했습니다. PostgreSQL이 중지되어 있습니다. 서비스 가동 후 다시 삭제하세요.",
    "backup_service_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. DB 서버에 백업 서비스가 없습니다. 서비스 가동을 다시 실행한 뒤 삭제하세요.",
    "backup_primary_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. 쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다. Patroni 상태를 확인한 뒤 다시 삭제하세요.",
    "backup_disabled": "이 스택은 S3 백업이 꺼져 있어 삭제 전 백업을 할 수 없습니다.",
    "backup_bucket_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. 이 스택의 백업 S3 버킷을 찾지 못했습니다.",
    "backup_permission_denied": "DB 백업을 하지 못해 삭제를 중단했습니다. 관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.",
    "backup_aws_unavailable": "DB 백업을 하지 못해 삭제를 중단했습니다. AWS에 연결하지 못했습니다. AWS 로그인과 네트워크를 확인하세요.",
    "backup_upload_failed": "DB 백업을 S3에 올리지 못해 삭제를 중단했습니다. DB 서버의 S3 쓰기 권한과 연결을 확인하세요.",
    "backup_failed": "DB 백업 서비스가 실패해 삭제를 중단했습니다. DB 서버에서 albatross-db-backup.service 로그를 확인하세요.",
    "backup_timeout": "DB 백업이 제한 시간 안에 끝나지 않아 삭제를 중단했습니다. 잠시 뒤 다시 삭제하면 실행 중인 백업에 이어서 확인합니다.",
    "backup_unverified": "DB 백업 서비스는 끝났지만 S3에서 완료된 백업을 확인하지 못해 삭제를 중단했습니다.",
    "backup_error": "DB 백업 확인 중 오류가 발생해 삭제를 중단했습니다. 관리 API 로그를 확인하세요.",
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


class BackupSkipped(Exception):
    """백업할 데이터가 없다고 확인된 경우."""


@dataclass(frozen=True)
class Backup:
    backup_id: str
    created_at: datetime | None


def database_nodes(state: dict) -> dict[str, str]:
    """state가 관리하는 운영 DB EC2의 ID와 역할을 반환한다."""
    nodes = {}
    for resource in state.get("resources") or []:
        if resource["mode"] != "managed" or resource["type"] != "aws_instance":
            continue
        for instance in resource["instances"]:
            attributes = instance.get("attributes") or {}
            role = (attributes.get("tags") or attributes.get("tags_all") or {}).get("Role")
            if not instance.get("deposed") and role in DB_ROLES and attributes.get("id"):
                nodes[attributes["id"]] = role
    return nodes


def patroni_state(state: dict) -> bool:
    if "db_standby" in database_nodes(state).values():
        return True
    # 일부만 삭제된 state에서 Standby EC2가 먼저 사라졌어도 출력에는 남을 수 있다.
    outputs = ((state.get("outputs") or {}).get("instances") or {}).get("value")
    return isinstance(outputs, dict) and any(
        isinstance(node, dict) and node.get("role") == "db_standby" for node in outputs.values())


def backup_failure(run: TerraformRunDetail | None) -> str | None:
    """삭제가 DB 백업 단계에서 멈춘 실행이면 실패 코드를 반환한다."""
    if run is None or run.source != SOURCE or run.status != "failed" or run.events[0].step != "destroy":
        return None
    failed = next((event for event in reversed(run.events) if event.step == STEP), None)
    return failed.evidence if failed and failed.status == "failed" else None


def unfinished_destroys(store: TerraformRunStore, stack_id: str, current=None):
    """마지막 적용이나 삭제 완료 이후에 실패한 삭제를 최신순으로 반환한다."""
    for summary in store.list(stack_id, 100):
        if summary.run_id == current:
            continue
        run = store.detail(stack_id, summary.run_id) if summary.source == SOURCE and summary.status == "failed" else None
        if run is None or run.events[0].step != "destroy":
            return
        yield run


def needs_backup(state: dict, store: TerraformRunStore, stack_id: str, current=None) -> bool:
    if patroni_state(state):
        return True
    # 출력까지 정리된 뒤 DB 한 대만 남으면 단일 DB처럼 보인다. 앞선 삭제 기록으로 구분한다.
    return bool(database_nodes(state)) and any(
        event.step in {STEP, SKIP_STEP}
        for run in unfinished_destroys(store, stack_id, current) for event in run.events)


def service_started_since(services, stack_id: str, moment: datetime) -> bool:
    records = [(row["action"], row["updated_at"]) for row in services.deployments(stack_id)]
    records += [("recovery", row["updated_at"]) for row in services.recent_recovery(stack_id)]
    return any(action != "stop" and datetime.fromisoformat(updated) >= moment for action, updated in records)


def check_skip(runner: TerraformExecutor, store: TerraformRunStore, failed_run_id) -> str:
    """예외 삭제를 허용할 실패 코드를 반환한다. 실행 잠금을 잡은 상태에서 호출한다."""
    from .service_lifecycle import service_store

    stack_id = runner.target.stack_id
    latest = store.list(stack_id, 1)
    run = store.detail(stack_id, failed_run_id) if latest and latest[0].run_id == failed_run_id else None
    code = backup_failure(run)
    if code is None:
        raise ExecutionError("backup_skip_unavailable")
    services = service_store(stack_id, web_managed=runner.target.web_managed)
    try:
        if services is not None and service_started_since(services, stack_id, run.updated_at):
            raise ExecutionError("backup_skip_unavailable")
    except (OSError, SQLiteError):
        raise ExecutionError("service_state_unavailable") from None
    return code


def aws_failure(exc: Exception) -> str:
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code")
        if code in DENIED:
            return "backup_permission_denied"
        if code in {"InvalidInstanceID.NotFound", "InvalidInstanceID.Malformed"}:
            return "db_server_stopped"
        if code == "InvalidInstanceId":
            return "db_ssm_offline"
    logger.warning("DB backup AWS request failed (%s)", type(exc).__name__)
    return "backup_aws_unavailable"


def check_servers(session, region: str, nodes: list[str]):
    ec2 = session.client("ec2", region_name=region, config=AWS_OPTIONS)
    running = {node["InstanceId"] for reservation in ec2.describe_instances(InstanceIds=nodes)["Reservations"]
               for node in reservation["Instances"] if node["State"]["Name"] == "running"}
    if running != set(nodes):
        raise ExecutionError("db_server_stopped")


def check_agents(ssm, nodes: list[str]):
    listed = ssm.describe_instance_information(Filters=[{"Key": "InstanceIds", "Values": nodes}])
    online = {node["InstanceId"] for node in listed["InstanceInformationList"] if node.get("PingStatus") == "Online"}
    if online != set(nodes):
        raise ExecutionError("db_ssm_offline")


def run_script(ssm, nodes: list[str], script: str, pattern: re.Pattern, deadline: float, limit: float,
               failure: str) -> dict[str, re.Match]:
    """같은 스크립트를 여러 노드에서 실행하고 약속한 결과 한 줄만 읽는다."""
    seconds = int(min(limit, deadline - monotonic()))
    if seconds < 1:
        raise ExecutionError("backup_timeout")
    command = ssm.send_command(
        InstanceIds=nodes, DocumentName=DOCUMENT, TimeoutSeconds=DELIVERY_SECONDS, Comment="Albatross pre-destroy backup",
        Parameters={"commands": [script], "executionTimeout": [str(seconds)]},
    )["Command"]["CommandId"]
    # SSM이 제한 시간 종료를 알리는 시간을 조금 더 둔다.
    end = monotonic() + seconds + DELIVERY_SECONDS
    results, waiting, errors = {}, set(nodes), 0
    while waiting:
        if monotonic() >= end:
            raise ExecutionError("backup_timeout")
        sleep(POLL_SECONDS)
        for node in sorted(waiting):
            try:
                reply = ssm.get_command_invocation(CommandId=command, InstanceId=node)
            except (BotoCoreError, ClientError) as exc:
                code = exc.response.get("Error", {}).get("Code") if isinstance(exc, ClientError) else None
                if code == "InvocationDoesNotExist":
                    continue
                errors += 1
                if code in DENIED or errors > POLL_ERRORS:
                    raise
                continue
            if reply["Status"] in {"Pending", "InProgress", "Delayed", "Cancelling"}:
                continue
            if reply["Status"] == "TimedOut":
                undelivered = reply.get("StatusDetails") in {"DeliveryTimedOut", "Delivery Timed Out"}
                raise ExecutionError("db_ssm_offline" if undelivered else "backup_timeout")
            match = pattern.search(reply.get("StandardOutputContent", "")) if reply["Status"] == "Success" else None
            if match is None:
                undeliverable = reply.get("StatusDetails") in {"Undeliverable", "Terminated"}
                raise ExecutionError("db_ssm_offline" if undeliverable else failure)
            results[node] = match
            waiting.discard(node)
    return results


def check_database(probes: dict[str, re.Match]):
    observed = [match.groups() for match in probes.values()]
    installed = [row for row in observed if row[0] != "absent"]
    if not installed:
        raise BackupSkipped("database_not_installed")
    if any(state == "stopped" for state, _, _ in installed):
        raise ExecutionError("db_service_stopped")
    if any(unit == "no" for _, unit, _ in installed):
        if all(apps == "0" for _, _, apps in installed):
            raise BackupSkipped("application_database_absent")
        raise ExecutionError("backup_service_missing")
    if sum(state == "primary" for state, _, _ in installed) != 1:
        raise ExecutionError("backup_primary_missing")


def verified_backup(session, region: str, bucket: str, project: str, identity: str, sources: set[str] | None) -> Backup:
    """완료 표시와 덤프가 모두 있고 크기가 맞는지 확인한다."""
    try:
        with closing(session.client("s3", region_name=region, config=AWS_OPTIONS)) as s3:
            manifest = BackupManifest.model_validate(read_s3_json(s3, bucket, f"backups/{identity}/manifest.json"))
            size = s3.head_object(Bucket=bucket, Key=f"backups/{identity}/data.dump")["ContentLength"]
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"NoSuchKey", "NoSuchBucket", "404", "NotFound"}:
            raise ExecutionError("backup_unverified") from None
        raise
    except ValueError:
        raise ExecutionError("backup_unverified") from None
    if ((manifest.project, manifest.backup_id) != (project, identity)
            or (sources is not None and manifest.source_instance_id not in sources)
            or not manifest.archive_bytes or manifest.archive_bytes != size):
        raise ExecutionError("backup_unverified")
    return Backup(identity, manifest.created_at)


def backup_bucket(state: dict, retention: BackupRetention, retained: str | None, project: str, region: str) -> str | None:
    if bucket := registered_backup_bucket(state, project, region) or retained:
        return bucket
    return next(iter(retention.buckets)) if len(retention.buckets) == 1 else None


def previous_backup(runner: TerraformExecutor, store: TerraformRunStore, session, bucket: str | None,
                    current) -> Backup | None:
    """직전 삭제가 만든 백업을 찾는다. 그 뒤 적용이나 서비스 가동이 있었으면 쓰지 않는다."""
    from .service_lifecycle import service_store

    target = runner.target
    services = service_store(target.stack_id, web_managed=target.web_managed)
    if services is None:
        return None
    runs = list(unfinished_destroys(store, target.stack_id, current))
    # 버킷은 첫 삭제에서만 state에서 분리되므로 이어진 실행 전체에서 이름을 모은다.
    buckets = {event.aws_id for run in runs for event in run.events if event.step == "retain_backup" and event.aws_id}
    if bucket:
        buckets.add(bucket)
    for run in runs:
        saved = next((event for event in run.events if event.step == STEP and event.status == "succeeded"
                      and event.evidence == VERIFIED and BACKUP_ID.fullmatch(event.aws_id or "")), None)
        if saved is None or not any(event.evidence == STARTED for event in run.events):
            continue
        if service_started_since(services, target.stack_id, saved.observed_at):
            return None
        for name in sorted(buckets):
            try:
                return verified_backup(session, target.region, name, target.project, saved.aws_id, None)
            except ExecutionError:
                continue
        return None
    return None


def create_backup(session, region: str, project: str, nodes: list[str], bucket: str | None, disabled: bool,
                  say) -> Backup:
    deadline = monotonic() + TOTAL_SECONDS
    check_servers(session, region, nodes)
    ssm = session.client("ssm", region_name=region, config=AWS_OPTIONS)
    check_agents(ssm, nodes)
    check_database(run_script(ssm, nodes, PROBE, PROBE_RESULT, deadline, PROBE_SECONDS, "db_probe_failed"))
    if bucket is None:
        raise ExecutionError("backup_disabled" if disabled else "backup_bucket_missing")
    try:
        if not retained_bucket_exists(session, bucket, region):
            raise ExecutionError("backup_bucket_missing")
    except ValueError:
        raise ExecutionError("backup_bucket_missing") from None
    say("DB 백업 실행 중")
    results = {node: match[1] for node, match in run_script(
        ssm, nodes, BACKUP, BACKUP_RESULT, deadline, TOTAL_SECONDS, "backup_failed").items()}
    created = [(node, identity) for node, identity in results.items() if BACKUP_ID.fullmatch(identity)]
    if not created:
        outcomes = set(results.values())
        raise ExecutionError("backup_upload_failed" if "upload" in outcomes else "backup_failed" if "failed" in outcomes
                             else "backup_primary_missing")
    node, identity = created[0]
    return verified_backup(session, region, bucket, project, identity, {node})


def shown(backup: Backup) -> str:
    time = backup.created_at.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST") if backup.created_at else "시각 미확인"
    return f"{backup.backup_id} · {time}"


def prepare_destroy(runner: TerraformExecutor, store: TerraformRunStore, run: TerraformRunDetail, state: dict,
                    retention: BackupRetention, retained: str | None, console) -> tuple[TerraformRunDetail, bool]:
    """백업을 확인한 실행 기록과 백업 단계의 적용 여부를 반환한다. 실패하면 삭제 전에 예외를 낸다."""
    def say(text: str):
        if console:
            console.append("log", stream="stdout", text=text)

    target = runner.target
    nodes = sorted(database_nodes(state))
    if not nodes and not patroni_state(state):
        say("삭제할 DB 서버 없음 · DB 백업 생략")
        return run, False
    bucket = backup_bucket(state, retention, retained, target.project, target.region)
    try:
        if nodes and not needs_backup(state, store, target.stack_id, run.run_id):
            return run, False
        if bucket is None and len(names := store.retained_backup_buckets(target.stack_id, incomplete_only=True)) == 1:
            # 일부만 삭제돼 출력이 사라졌어도 앞선 실행이 보존한 버킷을 쓴다.
            bucket, = names
    except psycopg.Error:
        raise ExecutionError("runner_error") from None

    if any(event.step == SKIP_STEP for event in run.events):
        say("운영자 승인으로 DB 백업 없이 삭제")
        return run, True
    run = runner.update(store, run, STEP, "running")
    if not nodes:
        say("DB 백업 건너뜀: 삭제할 DB 서버 없음")
        return runner.update(store, run, STEP, "running", "database_server_absent", event_status="skipped"), True

    say("삭제 전 DB 상태 확인 중")
    session = runner.aws_session()
    # 백업을 끈 구성은 다른 출력은 있지만 복구 출력과 버킷이 없다.
    outputs = state.get("outputs") or {}
    disabled = bool(outputs.get("instances")) and not (outputs.get("database_recovery") or {}).get("value")
    evidence = VERIFIED
    try:
        backup = create_backup(session, target.region, target.project, nodes, bucket, disabled, say)
    except BackupSkipped as reason:
        say("DB 백업 건너뜀: " + ("PostgreSQL 설치 전" if str(reason) == "database_not_installed" else "앱 DB 없음"))
        return runner.update(store, run, STEP, "running", str(reason), event_status="skipped"), True
    except (ExecutionError, BotoCoreError, ClientError, OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, ExecutionError):
            code = exc.code
        elif isinstance(exc, (BotoCoreError, ClientError)):
            code = aws_failure(exc)
        else:
            logger.warning("DB backup check failed (%s)", type(exc).__name__)
            code = "backup_error"
        try:
            backup = previous_backup(runner, store, session, bucket, run.run_id)
        except (ExecutionError, BotoCoreError, ClientError, psycopg.Error, SQLiteError, OSError, ValueError, KeyError) as error:
            logger.warning("Previous DB backup could not be checked (%s)", type(error).__name__)
            backup = None
        if backup is None:
            runner.update(store, run, STEP, "running", code, event_status="failed")
            raise ExecutionError(code) from None
        say("새 DB 백업 실패. 직전 삭제에서 확인한 백업으로 진행")
        evidence = REUSED
    say(f"DB 백업 확인 · {shown(backup)}")
    return runner.update(store, run, STEP, "running", evidence, backup.backup_id, event_status="succeeded"), True
