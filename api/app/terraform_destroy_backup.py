"""웹 인프라 삭제 직전에 Patroni DB를 S3에 백업하고, 확인된 백업이 있을 때만 삭제를 이어 간다."""

import logging
from contextlib import closing
from datetime import datetime
from sqlite3 import Error as SQLiteError
from time import monotonic, sleep

import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .ansible_workflow import (  # noqa: F401 - BACKUP과 BACKUP_RESULT는 이 모듈의 공개 이름으로 유지한다.
    BACKUP, BACKUP_ID, BACKUP_RESULT, DELIVERY_SECONDS, MISSING_OBJECT, PROBE, PROBE_RESULT, PROBE_SECONDS,
    Backup, BackupError, BackupSkipped, aws_backup_error, backups_disabled, create_backup, last_stop_backup,
    run_script, shown_backup, verified_backup,
)
from .db_cutover import read_s3_json
from .terraform_backup_retention import BackupRetention, registered_backup_bucket, retained_bucket_exists
from .terraform_execution import SOURCE, ExecutionError, TerraformExecutor
from .terraform_runs import TerraformRunDetail, TerraformRunStore

logger = logging.getLogger(__name__)
STEP = "backup_database"
SKIP_STEP = "skip_backup"
STARTED = "terraform_destroy_started"
VERIFIED = "backup_verified"
REUSED = "previous_backup_reused"
STOP_REUSED = "stop_backup_reused"
DB_ROLES = {"db", "db_standby"}
DOCUMENT = "AWS-RunShellScript"
TOTAL_SECONDS = 15 * 60
AWS_OPTIONS = Config(connect_timeout=5, read_timeout=10, retries={"mode": "standard", "total_max_attempts": 3})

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

# 결과는 정해진 한 줄만 읽는다. 스크립트와 확인 절차는 서비스 중지와 함께 쓰는 ansible_workflow.py에 있다.


class StopBackupUnavailable(Exception):
    """중지 시점 백업으로 삭제를 이어 갈 수 없는 이유."""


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


def aws_failure(exc: Exception) -> BackupError:
    code = exc.response.get("Error", {}).get("Code") if isinstance(exc, ClientError) else None
    failure = aws_backup_error(code)
    if failure == "backup_aws_unavailable":
        logger.warning("DB backup AWS request failed (%s)", type(exc).__name__)
    return BackupError(failure)


class BackupAws:
    """공통 백업 절차가 쓰는 AWS 요청을 관리 API의 boto3 세션으로 보낸다."""

    def __init__(self, session, region: str):
        self.session, self.region = session, region

    def client(self, name: str):
        return self.session.client(name, region_name=self.region, config=AWS_OPTIONS)

    def instances(self, nodes: list[str]) -> dict[str, tuple[str, datetime | None]]:
        try:
            found = self.client("ec2").describe_instances(InstanceIds=nodes)
        except (BotoCoreError, ClientError) as exc:
            raise aws_failure(exc) from None
        return {node["InstanceId"]: (node["State"]["Name"], node.get("LaunchTime"))
                for reservation in found["Reservations"] for node in reservation["Instances"]}

    def online(self, nodes: list[str]) -> set[str]:
        try:
            listed = self.client("ssm").describe_instance_information(
                Filters=[{"Key": "InstanceIds", "Values": nodes}])
        except (BotoCoreError, ClientError) as exc:
            raise aws_failure(exc) from None
        return {node["InstanceId"] for node in listed["InstanceInformationList"] if node.get("PingStatus") == "Online"}

    def send(self, nodes: list[str], script: str, seconds: int) -> str:
        try:
            return self.client("ssm").send_command(
                InstanceIds=nodes, DocumentName=DOCUMENT, TimeoutSeconds=DELIVERY_SECONDS,
                Comment="Albatross pre-destroy backup",
                Parameters={"commands": [script], "executionTimeout": [str(seconds)]},
            )["Command"]["CommandId"]
        except (BotoCoreError, ClientError) as exc:
            raise aws_failure(exc) from None

    def reply(self, command: str, node: str) -> dict | None:
        try:
            return self.client("ssm").get_command_invocation(CommandId=command, InstanceId=node)
        except (BotoCoreError, ClientError) as exc:
            if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "InvocationDoesNotExist":
                return None
            raise aws_failure(exc) from None

    def bucket_exists(self, bucket: str) -> bool:
        try:
            return retained_bucket_exists(self.session, bucket, self.region)
        except (BotoCoreError, ClientError) as exc:
            raise aws_failure(exc) from None
        except ValueError:
            return False

    def stored_backup(self, bucket: str, identity: str) -> tuple[dict, int]:
        try:
            with closing(self.client("s3")) as s3:
                manifest = read_s3_json(s3, bucket, f"backups/{identity}/manifest.json")
                return manifest, s3.head_object(Bucket=bucket, Key=f"backups/{identity}/data.dump")["ContentLength"]
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in MISSING_OBJECT:
                raise BackupError("backup_unverified") from None
            raise aws_failure(exc) from None
        except BotoCoreError as exc:
            raise aws_failure(exc) from None


def backup_bucket(state: dict, retention: BackupRetention, retained: str | None, project: str, region: str) -> str | None:
    if bucket := registered_backup_bucket(state, project, region) or retained:
        return bucket
    return next(iter(retention.buckets)) if len(retention.buckets) == 1 else None


def candidate_buckets(store: TerraformRunStore, stack_id: str, bucket: str | None, current) -> list[str]:
    # 버킷은 첫 삭제에서만 state에서 분리되므로 이어진 실행 전체에서 이름을 모은다.
    return sorted({event.aws_id for run in unfinished_destroys(store, stack_id, current) for event in run.events
                   if event.step == "retain_backup" and event.aws_id} | ({bucket} if bucket else set()))


def stored_in(aws: BackupAws, buckets: list[str], project: str, identity: str) -> Backup | None:
    for name in buckets:
        try:
            return verified_backup(aws, name, project, identity, None)
        except BackupError:
            continue
    return None


def previous_backup(runner: TerraformExecutor, store: TerraformRunStore, aws: BackupAws, bucket: str | None,
                    current) -> Backup | None:
    """직전 삭제가 확인한 백업을 찾는다. 그 뒤 적용이나 서비스 가동이 있었으면 쓰지 않는다."""
    from .service_lifecycle import service_store

    target = runner.target
    services = service_store(target.stack_id, web_managed=target.web_managed)
    if services is None:
        return None
    for run in unfinished_destroys(store, target.stack_id, current):
        saved = next((event for event in run.events if event.step == STEP and event.status == "succeeded"
                      and event.evidence in {VERIFIED, STOP_REUSED} and BACKUP_ID.fullmatch(event.aws_id or "")), None)
        if saved is None or not any(event.evidence == STARTED for event in run.events):
            continue
        if service_started_since(services, target.stack_id, saved.observed_at):
            return None
        return stored_in(aws, candidate_buckets(store, target.stack_id, bucket, current), target.project, saved.aws_id)
    return None


def infrastructure_changed_since(store: TerraformRunStore, stack_id: str, moment: datetime, current) -> bool:
    """백업 뒤에 실패한 삭제 말고 다른 Terraform 실행이 있었는지 확인한다."""
    unfinished = {run.run_id for run in unfinished_destroys(store, stack_id, current)}
    return any(run.run_id != current and run.run_id not in unfinished and run.updated_at >= moment
               for run in store.list(stack_id, 100))


def databases_off_since(aws: BackupAws, nodes: list[str], moment: datetime) -> bool:
    """모든 DB가 꺼져 있고, 백업 뒤에 EC2를 다시 켠 적이 없는지 확인한다."""
    states = aws.instances(nodes)
    if states.keys() != set(nodes) or any(
        state not in {"running", "stopped", "shutting-down", "terminated"} or launched is None or launched >= moment
        for state, launched in states.values()
    ):
        return False
    running = [node for node in nodes if states[node][0] == "running"]
    if not running:
        return True
    if aws.online(running) != set(running):
        return False
    probes = run_script(aws, running, PROBE, PROBE_RESULT, monotonic() + PROBE_SECONDS, PROBE_SECONDS,
                        "db_probe_failed", clock=monotonic, pause=sleep)
    return all(match[1] in {"stopped", "absent"} for match in probes.values())


def stop_backup(runner: TerraformExecutor, store: TerraformRunStore, aws: BackupAws, nodes: list[str],
                bucket: str | None, current) -> Backup:
    """마지막 서비스 중지가 만든 백업을 찾는다. 쓸 수 없으면 이유를 예외로 알린다."""
    from .service_lifecycle import service_store

    target = runner.target
    services = service_store(target.stack_id, web_managed=target.web_managed)
    saved = last_stop_backup(services.deployments(target.stack_id)) if services is not None else None
    if saved is None:
        raise StopBackupUnavailable("마지막 서비스 작업이 백업에 성공한 중지가 아님")
    moment = datetime.fromisoformat(saved.get("verified_at") or saved["observed_at"])
    if service_started_since(services, target.stack_id, moment):
        raise StopBackupUnavailable("백업 뒤에 서비스 가동이나 서버 복구 작업이 있음")
    if infrastructure_changed_since(store, target.stack_id, moment, current):
        raise StopBackupUnavailable("백업 뒤에 인프라 작업이 있음")
    if not databases_off_since(aws, nodes, moment):
        raise StopBackupUnavailable("모든 DB가 중지 뒤로 계속 꺼져 있었는지 확인하지 못함")
    backup = stored_in(aws, candidate_buckets(store, target.stack_id, bucket, current), target.project,
                       saved["backup_id"])
    if backup is None:
        raise StopBackupUnavailable("S3에서 백업을 확인하지 못함")
    return backup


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
    aws = BackupAws(runner.aws_session(), target.region)
    evidence = VERIFIED
    try:
        backup = create_backup(aws, target.project, nodes, bucket, backups_disabled(state), say, limit=TOTAL_SECONDS,
                               clock=monotonic, pause=sleep)
    except BackupSkipped as reason:
        say("DB 백업 건너뜀: " + ("PostgreSQL 설치 전" if str(reason) == "database_not_installed" else "앱 DB 없음"))
        return runner.update(store, run, STEP, "running", str(reason), event_status="skipped"), True
    except (BackupError, OSError, ValueError, KeyError, TypeError) as exc:
        code = exc.code if isinstance(exc, BackupError) else "backup_error"
        if code == "backup_error":
            logger.warning("DB backup check failed (%s)", type(exc).__name__)
        unavailable = (BackupError, ExecutionError, psycopg.Error, SQLiteError, OSError, ValueError, KeyError,
                       TypeError)
        backup = None
        if code in {"db_service_stopped", "db_server_stopped"}:
            try:
                backup = stop_backup(runner, store, aws, nodes, bucket, run.run_id)
                evidence = STOP_REUSED
                say(f"중지 시점 백업 사용 · {shown_backup(backup.backup_id, backup.created_at)}")
            except StopBackupUnavailable as reason:
                say(f"중지 시점 백업을 쓸 수 없음: {reason}")
            except unavailable as error:
                logger.warning("Stop-time DB backup could not be checked (%s)", type(error).__name__)
                say("중지 시점 백업을 확인하지 못함")
        if backup is None:
            try:
                backup = previous_backup(runner, store, aws, bucket, run.run_id)
            except unavailable as error:
                logger.warning("Previous DB backup could not be checked (%s)", type(error).__name__)
            if backup is None:
                runner.update(store, run, STEP, "running", code, event_status="failed")
                raise ExecutionError(code) from None
            evidence = REUSED
            say("새 DB 백업 실패. 직전 삭제에서 확인한 백업으로 진행")
    if evidence != STOP_REUSED:
        say(f"DB 백업 확인 · {shown_backup(backup.backup_id, backup.created_at)}")
    return runner.update(store, run, STEP, "running", evidence, backup.backup_id, event_status="succeeded"), True
