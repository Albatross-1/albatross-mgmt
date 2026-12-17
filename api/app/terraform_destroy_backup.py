"""웹 인프라 삭제 직전에 Patroni DB를 S3에 백업하고, 확인된 백업이 있을 때만 삭제를 이어 간다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다

import logging  # 인프라 삭제 전 백업에 필요한 logging 모듈을 불러온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from datetime import datetime  # datetime에서 datetime를 가져온다
from sqlite3 import Error as SQLiteError  # sqlite3에서 Error as SQLiteError을 가져온다
from time import monotonic, sleep  # time에서 monotonic, sleep을 가져온다

import psycopg  # 인프라 삭제 전 백업에 필요한 psycopg 모듈을 불러온다
from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다

from .ansible_workflow import (  # noqa: F401 - BACKUP과 BACKUP_RESULT는 이 모듈의 공개 이름으로 유지한다.
    BACKUP, BACKUP_ID, BACKUP_RESULT, DELIVERY_SECONDS, MISSING_OBJECT, PROBE, PROBE_RESULT, PROBE_SECONDS,  # 백업을 관련 항목에 포함한다
    Backup, BackupError, BackupSkipped, aws_backup_error, backups_disabled, create_backup, last_stop_backup,  # 백업을 관련 항목에 포함한다
    run_script, shown_backup, verified_backup,  # 실행 스크립트를 관련 항목에 포함한다
)  # 인프라 삭제 전 백업의 인수 구성을 마친다
from .db_cutover import read_s3_json  # db_cutover에서 read_s3_json을 가져온다
from .terraform_backup_retention import BackupRetention, registered_backup_bucket, retained_bucket_exists  # terraform_backup_retention에서 BackupRetention 등 3개 이름을 가져온다
from .terraform_execution import SOURCE, ExecutionError, TerraformExecutor  # terraform_execution에서 SOURCE 등 3개 이름을 가져온다
from .terraform_runs import TerraformRunDetail, TerraformRunStore  # terraform_runs에서 TerraformRunDetail, TerraformRunStore를 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 인프라 삭제 전 백업 로그를 구분한다
STEP = "backup_database"  # 인프라 삭제 전 백업의 단계를 정한다
SKIP_STEP = "skip_backup"  # 인프라 삭제 전 백업의 SKIP_STEP을 정한다
STARTED = "terraform_destroy_started"  # 인프라 삭제 전 백업의 시작을 정한다
VERIFIED = "backup_verified"  # 인프라 삭제 전 백업의 VERIFIED를 정한다
REUSED = "previous_backup_reused"  # 인프라 삭제 전 백업의 REUSED를 정한다
STOP_REUSED = "stop_backup_reused"  # 인프라 삭제 전 백업의 STOP_REUSED를 정한다
DB_ROLES = {"db", "db_standby"}  # 인프라 삭제 전 백업의 DB 역할 목록을 정한다
DOCUMENT = "AWS-RunShellScript"  # 인프라 삭제 전 백업의 문서를 정한다
TOTAL_SECONDS = 15 * 60  # 인프라 삭제 전 백업의 합계 초를 정한다
AWS_OPTIONS = Config(connect_timeout=5, read_timeout=10, retries={"mode": "standard", "total_max_attempts": 3})  # Config 호출 결과를 AWS 옵션 값으로 사용한다

MESSAGES = {  # 인프라 삭제 전 백업의 MESSAGES을 정한다
    "db_server_stopped": "DB 백업을 하지 못해 삭제를 중단했습니다. DB EC2가 실행 중이 아닙니다. EC2를 시작하고 서비스를 확인한 뒤 다시 삭제하세요.",  # db_server_stopped 항목에 대응하는 값을 지정한다
    "db_ssm_offline": "DB 백업을 하지 못해 삭제를 중단했습니다. DB EC2의 SSM 연결이 끊겼습니다. SSM Agent와 네트워크를 확인한 뒤 다시 삭제하세요.",  # db_ssm_offline 항목에 대응하는 값을 지정한다
    "db_probe_failed": "DB 백업을 하지 못해 삭제를 중단했습니다. DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.",  # DB 응답 검사 실패 항목에 대응하는 값을 지정한다
    "db_service_stopped": "DB 백업을 하지 못해 삭제를 중단했습니다. PostgreSQL이 중지되어 있습니다. 서비스 가동 후 다시 삭제하세요.",  # db_service_stopped 항목에 대응하는 값을 지정한다
    "backup_service_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. DB 서버에 백업 서비스가 없습니다. 서비스 가동을 다시 실행한 뒤 삭제하세요.",  # 백업 서비스 누락된 항목에 대응하는 값을 지정한다
    "backup_primary_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. 쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다. Patroni 상태를 확인한 뒤 다시 삭제하세요.",  # 백업 Primary 누락된 항목에 대응하는 값을 지정한다
    "backup_disabled": "이 스택은 S3 백업이 꺼져 있어 삭제 전 백업을 할 수 없습니다.",  # 백업 비활성 상태 값에 표시할 문구를 연결한다
    "backup_bucket_missing": "DB 백업을 하지 못해 삭제를 중단했습니다. 이 스택의 백업 S3 버킷을 찾지 못했습니다.",  # 백업 버킷 누락된 항목에 대응하는 값을 지정한다
    "backup_permission_denied": "DB 백업을 하지 못해 삭제를 중단했습니다. 관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.",  # backup_permission_denied 항목에 대응하는 값을 지정한다
    "backup_aws_unavailable": "DB 백업을 하지 못해 삭제를 중단했습니다. AWS에 연결하지 못했습니다. AWS 로그인과 네트워크를 확인하세요.",  # backup_aws_unavailable 항목에 대응하는 값을 지정한다
    "backup_upload_failed": "DB 백업을 S3에 올리지 못해 삭제를 중단했습니다. DB 서버의 S3 쓰기 권한과 연결을 확인하세요.",  # backup_upload_failed 항목에 대응하는 값을 지정한다
    "backup_failed": "DB 백업 서비스가 실패해 삭제를 중단했습니다. DB 서버에서 albatross-db-backup.service 로그를 확인하세요.",  # 백업 실패 항목에 대응하는 값을 지정한다
    "backup_timeout": "DB 백업이 제한 시간 안에 끝나지 않아 삭제를 중단했습니다. 잠시 뒤 다시 삭제하면 실행 중인 백업에 이어서 확인합니다.",  # 백업 제한 시간 항목에 대응하는 값을 지정한다
    "backup_unverified": "DB 백업 서비스는 끝났지만 S3에서 완료된 백업을 확인하지 못해 삭제를 중단했습니다.",  # 백업 확인 필요 항목에 대응하는 값을 지정한다
    "backup_error": "DB 백업 확인 중 오류가 발생해 삭제를 중단했습니다. 관리 API 로그를 확인하세요.",  # 백업 오류 항목에 대응하는 값을 지정한다
}  # 인프라 삭제 전 백업의 처리 범위를 닫는다

# 결과는 정해진 한 줄만 읽는다. 스크립트와 확인 절차는 서비스 중지와 함께 쓰는 ansible_workflow.py에 있다.


class StopBackupUnavailable(Exception):  # 인프라 삭제 전 백업 관련 데이터와 동작을 StopBackupUnavailable 클래스에 모은다
    """중지 시점 백업으로 삭제를 이어 갈 수 없는 이유."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다


def database_nodes(state: dict) -> dict[str, str]:  # 인프라 삭제 전 백업의 database_nodes 결과를 dict[str, str] 형식으로 반환한다
    """state가 관리하는 운영 DB EC2의 ID와 역할을 반환한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    nodes = {}  # 노드 목록 항목을 모을 빈 공간을 준비한다
    for resource in state.get("resources") or []:  # 인프라 삭제 전 백업에서 리소스를 하나씩 처리한다
        if resource["mode"] != "managed" or resource["type"] != "aws_instance":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        for instance in resource["instances"]:  # 인프라 삭제 전 백업에서 인스턴스를 하나씩 처리한다
            attributes = instance.get("attributes") or {}  # attributes을 읽고 키가 없을 때의 처리를 정한다
            role = (attributes.get("tags") or attributes.get("tags_all") or {}).get("Role")  # 태그 목록 항목을 읽어 역할 값으로 사용한다
            if not instance.get("deposed") and role in DB_ROLES and attributes.get("id"):  # deposed 조건이 성립하지 않는 경우를 처리한다
                nodes[attributes["id"]] = role  # 노드 목록에 키별 값을 기록한다
    return nodes  # 노드 목록을 호출부에 반환한다


def patroni_state(state: dict) -> bool:  # 인프라 삭제 전 백업에서 patroni_state 조건을 판정한다
    if "db_standby" in database_nodes(state).values():  # 인프라 삭제 전 백업 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
        return True  # 인프라 삭제 전 백업 조건의 판정 결과를 참으로 반환한다
    # 일부만 삭제된 state에서 Standby EC2가 먼저 사라졌어도 출력에는 남을 수 있다.
    outputs = ((state.get("outputs") or {}).get("instances") or {}).get("value")  # 출력값을 읽고 키가 없을 때의 처리를 정한다
    return isinstance(outputs, dict) and any(  # isinstance 호출 결과를 반환한다
        isinstance(node, dict) and node.get("role") == "db_standby" for node in outputs.values())  # 인프라 삭제 전 백업에서 isinstance를 호출한다


def backup_failure(run: TerraformRunDetail | None) -> str | None:  # 인프라 삭제 전 백업의 backup_failure 결과를 str | None 형식으로 반환한다
    """삭제가 DB 백업 단계에서 멈춘 실행이면 실패 코드를 반환한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    if run is None or run.source != SOURCE or run.status != "failed" or run.events[0].step != "destroy":  # 실패 값이 있는지 확인한다
        return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다
    failed = next((event for event in reversed(run.events) if event.step == STEP), None)  # 실패 값을 결정할 조건을 비교한다
    return failed.evidence if failed and failed.status == "failed" else None  # 인프라 삭제 전 백업의 조건 충족 여부를 반환한다


def unfinished_destroys(store: TerraformRunStore, stack_id: str, current=None):  # 저장소, 스택 ID를 받아 인프라 삭제 전 백업의 unfinished_destroys 작업을 처리한다
    """마지막 적용이나 삭제 완료 이후에 실패한 삭제를 최신순으로 반환한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    for summary in store.list(stack_id, 100):  # 인프라 삭제 전 백업에서 요약을 하나씩 처리한다
        if summary.run_id == current:  # summary.run_id 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        run = store.detail(stack_id, summary.run_id) if summary.source == SOURCE and summary.status == "failed" else None  # 실행 값을 결정할 조건을 비교한다
        if run is None or run.events[0].step != "destroy":  # destroy 값이 있는지 확인한다
            return  # 인프라 삭제 전 백업 처리를 여기서 끝낸다
        yield run  # 인프라 삭제 전 백업 결과를 하나씩 넘기고 다음 호출을 기다린다


def needs_backup(state: dict, store: TerraformRunStore, stack_id: str, current=None) -> bool:  # 인프라 삭제 전 백업에서 backup 조건을 확인한다
    if patroni_state(state):  # patroni_state 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
        return True  # 인프라 삭제 전 백업 조건의 판정 결과를 참으로 반환한다
    # 출력까지 정리된 뒤 DB 한 대만 남으면 단일 DB처럼 보인다. 앞선 삭제 기록으로 구분한다.
    return bool(database_nodes(state)) and any(  # bool 호출 결과를 반환한다
        event.step in {STEP, SKIP_STEP}  # 인프라 삭제 전 백업 값의 목록 포함 여부를 검사한다
        for run in unfinished_destroys(store, stack_id, current) for event in run.events)  # 인프라 삭제 전 백업에서 실행을 하나씩 처리한다


def service_started_since(services, stack_id: str, moment: datetime) -> bool:  # 인프라 삭제 전 백업에서 service_started_since 조건을 판정한다
    records = [(row["action"], row["updated_at"]) for row in services.deployments(stack_id)]  # 기록 목록 값을 결정할 조건을 비교한다
    records += [("recovery", row["updated_at"]) for row in services.recent_recovery(stack_id)]  # 인프라 삭제 전 백업의 각 항목을 조건에 맞춰 변환한다
    return any(action != "stop" and datetime.fromisoformat(updated) >= moment for action, updated in records)  # any 호출 결과를 반환한다


def check_skip(runner: TerraformExecutor, store: TerraformRunStore, failed_run_id) -> str:  # 인프라 삭제 전 백업에서 check_skip을 호출할 때 필요한 입력과 처리 순서를 정의한다
    """예외 삭제를 허용할 실패 코드를 반환한다. 실행 잠금을 잡은 상태에서 호출한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    from .service_lifecycle import service_store  # service_lifecycle에서 service_store를 가져온다

    stack_id = runner.target.stack_id  # 인프라 삭제 전 백업의 스택 ID를 정한다
    latest = store.list(stack_id, 1)  # list 호출 결과를 최근 값으로 사용한다
    run = store.detail(stack_id, failed_run_id) if latest and latest[0].run_id == failed_run_id else None  # 실행 값을 결정할 조건을 비교한다
    code = backup_failure(run)  # backup_failure 호출 결과를 코드 값으로 사용한다
    if code is None:  # 코드 값이 있는지 확인한다
        raise ExecutionError("backup_skip_unavailable")  # 인프라 삭제 전 백업 처리를 중단하고 backup_skip_unavailable 오류를 알린다
    services = service_store(stack_id, web_managed=runner.target.web_managed)  # service_store 호출 결과를 서비스 목록 값으로 사용한다
    try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
        if services is not None and service_started_since(services, stack_id, run.updated_at):  # 서비스 목록 값이 있는지 확인한다
            raise ExecutionError("backup_skip_unavailable")  # 인프라 삭제 전 백업 처리를 중단하고 backup_skip_unavailable 오류를 알린다
    except (OSError, SQLiteError):  # 인프라 삭제 전 백업에서 OSError, SQLiteError을 받아 처리한다
        raise ExecutionError("service_state_unavailable") from None  # 인프라 삭제 전 백업 처리를 중단하고 service_state_unavailable 오류를 알린다
    return code  # 코드를 호출부에 반환한다


def aws_failure(exc: Exception) -> BackupError:  # 인프라 삭제 전 백업의 aws_failure 결과를 BackupError 형식으로 반환한다
    code = exc.response.get("Error", {}).get("Code") if isinstance(exc, ClientError) else None  # 오류 항목을 읽어 코드 값으로 사용한다
    failure = aws_backup_error(code)  # aws_backup_error 호출 결과를 실패 값으로 사용한다
    if failure == "backup_aws_unavailable":  # 실패 값이 비교 기준과 일치하는지 확인한다
        logger.warning("DB backup AWS request failed (%s)", type(exc).__name__)  # 인프라 삭제 전 백업 처리 중 확인한 내용을 로그에 남긴다
    return BackupError(failure)  # BackupError 호출 결과를 반환한다


class BackupAws:  # 인프라 삭제 전 백업 관련 데이터와 동작을 BackupAws 클래스에 모은다
    """공통 백업 절차가 쓰는 AWS 요청을 관리 API의 boto3 세션으로 보낸다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다

    def __init__(self, session, region: str):  # 인프라 삭제 전 백업 객체의 초기 상태와 사용할 자원을 설정한다
        self.session, self.region = session, region  # self을 __init__ 처리에 사용한다

    def client(self, name: str):  # 인프라 삭제 전 백업에서 지정한 AWS 서비스와 리전에 맞는 클라이언트를 얻는다
        return self.session.client(name, region_name=self.region, config=AWS_OPTIONS)  # client 호출 결과를 반환한다

    def instances(self, nodes: list[str]) -> dict[str, tuple[str, datetime | None]]:  # 인프라 삭제 전 백업의 instances 결과를 dict[str, tuple[str, datetime | 형식으로 반환한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            found = self.client("ec2").describe_instances(InstanceIds=nodes)  # client 호출 결과를 found 값으로 사용한다
        except (BotoCoreError, ClientError) as exc:  # 인프라 삭제 전 백업에서 BotoCoreError, ClientError을 받아 처리한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        return {node["InstanceId"]: (node["State"]["Name"], node.get("LaunchTime"))  # 인프라 삭제 전 백업 처리 결과를 호출부에 반환한다
                for reservation in found["Reservations"] for node in reservation["Instances"]}  # 인프라 삭제 전 백업에서 reservation을 하나씩 처리한다

    def online(self, nodes: list[str]) -> set[str]:  # 인프라 삭제 전 백업의 online 결과를 set[str] 형식으로 반환한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            listed = self.client("ssm").describe_instance_information(  # client 호출 결과를 listed 값으로 사용한다
                Filters=[{"Key": "InstanceIds", "Values": nodes}])  # 인프라 삭제 전 백업의 Filters을 정한다
        except (BotoCoreError, ClientError) as exc:  # 인프라 삭제 전 백업에서 BotoCoreError, ClientError을 받아 처리한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        return {node["InstanceId"] for node in listed["InstanceInformationList"] if node.get("PingStatus") == "Online"}  # 인프라 삭제 전 백업의 조건 충족 여부를 반환한다

    def send(self, nodes: list[str], script: str, seconds: int) -> str:  # 인프라 삭제 전 백업의 send 결과를 str 형식으로 반환한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            return self.client("ssm").send_command(  # client 호출 결과를 반환한다
                InstanceIds=nodes, DocumentName=DOCUMENT, TimeoutSeconds=DELIVERY_SECONDS,  # 인프라 삭제 전 백업의 인스턴스 ID 목록을 정한다
                Comment="Albatross pre-destroy backup",  # 인프라 삭제 전 백업의 Comment을 정한다
                Parameters={"commands": [script], "executionTimeout": [str(seconds)]},  # 인프라 삭제 전 백업의 Parameters을 정한다
            )["Command"]["CommandId"]  # 명령을 send 처리에 사용한다
        except (BotoCoreError, ClientError) as exc:  # 인프라 삭제 전 백업에서 BotoCoreError, ClientError을 받아 처리한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다

    def reply(self, command: str, node: str) -> dict | None:  # 인프라 삭제 전 백업의 reply 결과를 dict | None 형식으로 반환한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            return self.client("ssm").get_command_invocation(CommandId=command, InstanceId=node)  # client 호출 결과를 반환한다
        except (BotoCoreError, ClientError) as exc:  # 인프라 삭제 전 백업에서 BotoCoreError, ClientError을 받아 처리한다
            if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") == "InvocationDoesNotExist":  # 인프라 삭제 전 백업 값의 자료형을 검사한다
                return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다

    def bucket_exists(self, bucket: str) -> bool:  # 인프라 삭제 전 백업에서 bucket_exists 조건을 판정한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            return retained_bucket_exists(self.session, bucket, self.region)  # retained_bucket_exists 호출 결과를 반환한다
        except (BotoCoreError, ClientError) as exc:  # 인프라 삭제 전 백업에서 BotoCoreError, ClientError을 받아 처리한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except ValueError:  # 인프라 삭제 전 백업에서 ValueError을 받아 처리한다
            return False  # 인프라 삭제 전 백업 조건의 판정 결과를 거짓으로 반환한다

    def stored_backup(self, bucket: str, identity: str) -> tuple[dict, int]:  # 인프라 삭제 전 백업의 stored_backup 결과를 tuple[dict, int] 형식으로 반환한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            with closing(self.client("s3")) as s3:  # 인프라 삭제 전 백업 처리 후 자원을 정리할 수 있게 범위를 정한다
                manifest = read_s3_json(s3, bucket, f"backups/{identity}/manifest.json")  # read_s3_json 호출 결과를 매니페스트 값으로 사용한다
                return manifest, s3.head_object(Bucket=bucket, Key=f"backups/{identity}/data.dump")["ContentLength"]  # 인프라 삭제 전 백업 처리 결과를 호출부에 반환한다
        except ClientError as exc:  # 인프라 삭제 전 백업에서 ClientError을 받아 처리한다
            if exc.response.get("Error", {}).get("Code") in MISSING_OBJECT:  # 오류 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
                raise BackupError("backup_unverified") from None  # 인프라 삭제 전 백업 처리를 중단하고 backup_unverified 오류를 알린다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except BotoCoreError as exc:  # 인프라 삭제 전 백업에서 BotoCoreError을 받아 처리한다
            raise aws_failure(exc) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다


def backup_bucket(state: dict, retention: BackupRetention, retained: str | None, project: str, region: str) -> str | None:  # 인프라 삭제 전 백업의 backup_bucket 결과를 str | None 형식으로 반환한다
    if bucket := registered_backup_bucket(state, project, region) or retained:  # 버킷 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
        return bucket  # 버킷을 호출부에 반환한다
    return next(iter(retention.buckets)) if len(retention.buckets) == 1 else None  # next 호출 결과를 반환한다


def candidate_buckets(store: TerraformRunStore, stack_id: str, bucket: str | None, current) -> list[str]:  # 인프라 삭제 전 백업의 candidate_buckets 결과를 list[str] 형식으로 반환한다
    # 버킷은 첫 삭제에서만 state에서 분리되므로 이어진 실행 전체에서 이름을 모은다.
    return sorted({event.aws_id for run in unfinished_destroys(store, stack_id, current) for event in run.events  # sorted 호출 결과를 반환한다
                   if event.step == "retain_backup" and event.aws_id} | ({bucket} if bucket else set()))  # event.step 값이 비교 기준과 일치하는지 확인한다


def stored_in(aws: BackupAws, buckets: list[str], project: str, identity: str) -> Backup | None:  # 인프라 삭제 전 백업의 stored_in 결과를 Backup | None 형식으로 반환한다
    for name in buckets:  # 인프라 삭제 전 백업에서 이름을 하나씩 처리한다
        try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            return verified_backup(aws, name, project, identity, None)  # verified_backup 호출 결과를 반환한다
        except BackupError:  # 인프라 삭제 전 백업에서 BackupError을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
    return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다


def previous_backup(runner: TerraformExecutor, store: TerraformRunStore, aws: BackupAws, bucket: str | None,  # 실행기, 저장소를 받아 인프라 삭제 전 백업의 previous_backup 작업을 처리한다
                    current) -> Backup | None:  # 현재를 previous_backup 처리에 사용한다
    """직전 삭제가 확인한 백업을 찾는다. 그 뒤 적용이나 서비스 가동이 있었으면 쓰지 않는다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    from .service_lifecycle import service_store  # service_lifecycle에서 service_store를 가져온다

    target = runner.target  # 인프라 삭제 전 백업의 대상을 정한다
    services = service_store(target.stack_id, web_managed=target.web_managed)  # service_store 호출 결과를 서비스 목록 값으로 사용한다
    if services is None:  # 서비스 목록 값이 있는지 확인한다
        return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다
    for run in unfinished_destroys(store, target.stack_id, current):  # 인프라 삭제 전 백업에서 실행을 하나씩 처리한다
        saved = next((event for event in run.events if event.step == STEP and event.status == "succeeded"  # 저장된 값을 결정할 조건을 비교한다
                      and event.evidence in {VERIFIED, STOP_REUSED} and BACKUP_ID.fullmatch(event.aws_id or "")), None)  # event.evidence 조건도 함께 만족해야 한다
        if saved is None or not any(event.evidence == STARTED for event in run.events):  # 저장된 값이 있는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if service_started_since(services, target.stack_id, saved.observed_at):  # 인프라 삭제 전 백업의 스택 식별자 조건을 검사한다
            return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다
        return stored_in(aws, candidate_buckets(store, target.stack_id, bucket, current), target.project, saved.aws_id)  # stored_in 호출 결과를 반환한다
    return None  # 인프라 삭제 전 백업 결과가 없음을 반환한다


def infrastructure_changed_since(store: TerraformRunStore, stack_id: str, moment: datetime, current) -> bool:  # 인프라 삭제 전 백업에서 infrastructure_changed_since 조건을 판정한다
    """백업 뒤에 실패한 삭제 말고 다른 Terraform 실행이 있었는지 확인한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    unfinished = {run.run_id for run in unfinished_destroys(store, stack_id, current)}  # unfinished 값을 결정할 조건을 비교한다
    return any(run.run_id != current and run.run_id not in unfinished and run.updated_at >= moment  # any 호출 결과를 반환한다
               for run in store.list(stack_id, 100))  # 인프라 삭제 전 백업에서 실행을 하나씩 처리한다


def databases_off_since(aws: BackupAws, nodes: list[str], moment: datetime) -> bool:  # 인프라 삭제 전 백업에서 databases_off_since 조건을 판정한다
    """모든 DB가 꺼져 있고, 백업 뒤에 EC2를 다시 켠 적이 없는지 확인한다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    states = aws.instances(nodes)  # instances 호출 결과를 states 값으로 사용한다
    if states.keys() != set(nodes) or any(  # states.keys 값이 비교 기준과 일치하는지 확인한다
        state not in {"running", "stopped", "shutting-down", "terminated"} or launched is None or launched >= moment  # 인프라 삭제 전 백업 값의 목록 포함 여부를 검사한다
        for state, launched in states.values()  # 인프라 삭제 전 백업에서 state, launched를 하나씩 처리한다
    ):  # databases_off_since의 인수 구성을 마친다
        return False  # 인프라 삭제 전 백업 조건의 판정 결과를 거짓으로 반환한다
    running = [node for node in nodes if states[node][0] == "running"]  # 실행 중인 값을 결정할 조건을 비교한다
    if not running:  # 실행 중인 조건이 성립하지 않는 경우를 처리한다
        return True  # 인프라 삭제 전 백업 조건의 판정 결과를 참으로 반환한다
    if aws.online(running) != set(running):  # aws.online 값이 비교 기준과 일치하는지 확인한다
        return False  # 인프라 삭제 전 백업 조건의 판정 결과를 거짓으로 반환한다
    probes = run_script(aws, running, PROBE, PROBE_RESULT, monotonic() + PROBE_SECONDS, PROBE_SECONDS,  # 현재 시점을 응답 검사 목록 값으로 기록한다
                        "db_probe_failed", clock=monotonic, pause=sleep)  # DB 응답 검사 실패를 databases_off_since 처리에 사용한다
    return all(match[1] in {"stopped", "absent"} for match in probes.values())  # all 호출 결과를 반환한다


def stop_backup(runner: TerraformExecutor, store: TerraformRunStore, aws: BackupAws, nodes: list[str],  # 인프라 삭제 전 백업에서 백업을 중지한다
                bucket: str | None, current) -> Backup:  # 버킷 필드의 자료형을 지정한다
    """마지막 서비스 중지가 만든 백업을 찾는다. 쓸 수 없으면 이유를 예외로 알린다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    from .service_lifecycle import service_store  # service_lifecycle에서 service_store를 가져온다

    target = runner.target  # 인프라 삭제 전 백업의 대상을 정한다
    services = service_store(target.stack_id, web_managed=target.web_managed)  # service_store 호출 결과를 서비스 목록 값으로 사용한다
    saved = last_stop_backup(services.deployments(target.stack_id)) if services is not None else None  # 저장된 값을 결정할 조건을 비교한다
    if saved is None:  # 저장된 값이 있는지 확인한다
        raise StopBackupUnavailable("마지막 서비스 작업이 백업에 성공한 중지가 아님")  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 호출부에 전달한다
    moment = datetime.fromisoformat(saved.get("verified_at") or saved["observed_at"])  # verified_at 항목을 읽어 moment 값으로 사용한다
    if service_started_since(services, target.stack_id, moment):  # 인프라 삭제 전 백업의 스택 식별자 조건을 검사한다
        raise StopBackupUnavailable("백업 뒤에 서비스 가동이나 서버 복구 작업이 있음")  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 호출부에 전달한다
    if infrastructure_changed_since(store, target.stack_id, moment, current):  # 인프라 삭제 전 백업의 스택 식별자 조건을 검사한다
        raise StopBackupUnavailable("백업 뒤에 인프라 작업이 있음")  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 호출부에 전달한다
    if not databases_off_since(aws, nodes, moment):  # databases_off_since 조건이 성립하지 않는 경우를 처리한다
        raise StopBackupUnavailable("모든 DB가 중지 뒤로 계속 꺼져 있었는지 확인하지 못함")  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 호출부에 전달한다
    backup = stored_in(aws, candidate_buckets(store, target.stack_id, bucket, current), target.project,  # stored_in 호출 결과를 백업 값으로 사용한다
                       saved["backup_id"])  # 저장된을 stop_backup 처리에 사용한다
    if backup is None:  # 백업 값이 있는지 확인한다
        raise StopBackupUnavailable("S3에서 백업을 확인하지 못함")  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 호출부에 전달한다
    return backup  # 백업을 호출부에 반환한다


def prepare_destroy(runner: TerraformExecutor, store: TerraformRunStore, run: TerraformRunDetail, state: dict,  # 인프라 삭제 전 백업에서 destroy를 준비한다
                    retention: BackupRetention, retained: str | None, console) -> tuple[TerraformRunDetail, bool]:  # retention 필드의 자료형을 지정한다
    """백업을 확인한 실행 기록과 백업 단계의 적용 여부를 반환한다. 실패하면 삭제 전에 예외를 낸다."""  # 인프라 삭제 전 백업 모듈의 책임을 문서화한다
    def say(text: str):  # 문자열을 받아 인프라 삭제 전 백업의 say 작업을 처리한다
        if console:  # console 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
            console.append("log", stream="stdout", text=text)  # console에 항목을 추가한다

    target = runner.target  # 인프라 삭제 전 백업의 대상을 정한다
    nodes = sorted(database_nodes(state))  # sorted 호출 결과를 노드 목록 값으로 사용한다
    if not nodes and not patroni_state(state):  # 노드 목록 조건이 성립하지 않는 경우를 처리한다
        say("삭제할 DB 서버 없음 · DB 백업 생략")  # 인프라 삭제 전 백업에서 say를 호출한다
        return run, False  # 인프라 삭제 전 백업 처리 결과를 호출부에 반환한다
    bucket = backup_bucket(state, retention, retained, target.project, target.region)  # backup_bucket 호출 결과를 버킷 값으로 사용한다
    try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
        if nodes and not needs_backup(state, store, target.stack_id, run.run_id):  # 인프라 삭제 전 백업의 스택 식별자 조건을 검사한다
            return run, False  # 인프라 삭제 전 백업 처리 결과를 호출부에 반환한다
        if bucket is None and len(names := store.retained_backup_buckets(target.stack_id, incomplete_only=True)) == 1:  # 버킷 값이 있는지 확인한다
            # 일부만 삭제돼 출력이 사라졌어도 앞선 실행이 보존한 버킷을 쓴다.
            bucket, = names  # 버킷을 관련 항목에 포함한다
    except psycopg.Error:  # 인프라 삭제 전 백업에서 Error을 받아 처리한다
        raise ExecutionError("runner_error") from None  # 인프라 삭제 전 백업 처리를 중단하고 runner_error 오류를 알린다

    if any(event.step == SKIP_STEP for event in run.events):  # 인프라 삭제 전 백업에서 항목 중 하나라도 조건을 만족하는지 확인한다
        say("운영자 승인으로 DB 백업 없이 삭제")  # 인프라 삭제 전 백업에서 say를 호출한다
        return run, True  # 인프라 삭제 전 백업 처리 결과를 호출부에 반환한다
    run = runner.update(store, run, STEP, "running")  # update 호출 결과를 실행 값으로 사용한다
    if not nodes:  # 노드 목록 조건이 성립하지 않는 경우를 처리한다
        say("DB 백업 건너뜀: 삭제할 DB 서버 없음")  # 인프라 삭제 전 백업에서 say를 호출한다
        return runner.update(store, run, STEP, "running", "database_server_absent", event_status="skipped"), True  # update 호출 결과를 반환한다

    say("삭제 전 DB 상태 확인 중")  # 인프라 삭제 전 백업에서 say를 호출한다
    aws = BackupAws(runner.aws_session(), target.region)  # BackupAws 호출 결과를 AWS 값으로 사용한다
    evidence = VERIFIED  # 인프라 삭제 전 백업의 판정 근거를 정한다
    try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
        backup = create_backup(aws, target.project, nodes, bucket, backups_disabled(state), say, limit=TOTAL_SECONDS,  # create_backup 호출 결과를 백업 값으로 사용한다
                               clock=monotonic, pause=sleep)  # 인프라 삭제 전 백업의 clock을 정한다
    except BackupSkipped as reason:  # 인프라 삭제 전 백업에서 처리 중 발생한 오류를 받아 처리한다
        say("DB 백업 건너뜀: " + ("PostgreSQL 설치 전" if str(reason) == "database_not_installed" else "앱 DB 없음"))  # 인프라 삭제 전 백업에서 say를 호출한다
        return runner.update(store, run, STEP, "running", str(reason), event_status="skipped"), True  # update 호출 결과를 반환한다
    except (BackupError, OSError, ValueError, KeyError, TypeError) as exc:  # 인프라 삭제 전 백업에서 BackupError, OSError, ValueError을 받아 처리한다
        code = exc.code if isinstance(exc, BackupError) else "backup_error"  # 조건에 맞춰 코드를 선택한다
        if code == "backup_error":  # 코드 값이 비교 기준과 일치하는지 확인한다
            logger.warning("DB backup check failed (%s)", type(exc).__name__)  # 인프라 삭제 전 백업 처리 중 확인한 내용을 로그에 남긴다
        unavailable = (BackupError, ExecutionError, psycopg.Error, SQLiteError, OSError, ValueError, KeyError,  # 인프라 삭제 전 백업의 unavailable를 정한다
                       TypeError)  # 자료형 오류를 prepare_destroy 처리에 사용한다
        backup = None  # 백업 값이 아직 없음을 나타낸다
        if code in {"db_service_stopped", "db_server_stopped"}:  # 코드 조건에 따라 인프라 삭제 전 백업 처리를 나눈다
            try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
                backup = stop_backup(runner, store, aws, nodes, bucket, run.run_id)  # stop_backup 호출 결과를 백업 값으로 사용한다
                evidence = STOP_REUSED  # 인프라 삭제 전 백업의 판정 근거를 정한다
                say(f"중지 시점 백업 사용 · {shown_backup(backup.backup_id, backup.created_at)}")  # 인프라 삭제 전 백업에서 say를 호출한다
            except StopBackupUnavailable as reason:  # 인프라 삭제 전 백업에서 StopBackupUnavailable를 받아 처리한다
                say(f"중지 시점 백업을 쓸 수 없음: {reason}")  # 인프라 삭제 전 백업에서 say를 호출한다
            except unavailable as error:  # 인프라 삭제 전 백업에서 처리 중 발생한 오류를 받아 처리한다
                logger.warning("Stop-time DB backup could not be checked (%s)", type(error).__name__)  # 인프라 삭제 전 백업 처리 중 확인한 내용을 로그에 남긴다
                say("중지 시점 백업을 확인하지 못함")  # 인프라 삭제 전 백업에서 say를 호출한다
        if backup is None:  # 백업 값이 있는지 확인한다
            try:  # 인프라 삭제 전 백업 작업 중 발생할 예외를 이 범위에서 처리한다
                backup = previous_backup(runner, store, aws, bucket, run.run_id)  # previous_backup 호출 결과를 백업 값으로 사용한다
            except unavailable as error:  # 인프라 삭제 전 백업에서 처리 중 발생한 오류를 받아 처리한다
                logger.warning("Previous DB backup could not be checked (%s)", type(error).__name__)  # 인프라 삭제 전 백업 처리 중 확인한 내용을 로그에 남긴다
            if backup is None:  # 백업 값이 있는지 확인한다
                runner.update(store, run, STEP, "running", code, event_status="failed")  # 실행기를 갱신한다
                raise ExecutionError(code) from None  # 인프라 삭제 전 백업의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
            evidence = REUSED  # 인프라 삭제 전 백업의 판정 근거를 정한다
            say("새 DB 백업 실패. 직전 삭제에서 확인한 백업으로 진행")  # 인프라 삭제 전 백업에서 say를 호출한다
    if evidence != STOP_REUSED:  # 판정 근거 값이 비교 기준과 일치하는지 확인한다
        say(f"DB 백업 확인 · {shown_backup(backup.backup_id, backup.created_at)}")  # 인프라 삭제 전 백업에서 say를 호출한다
    return runner.update(store, run, STEP, "running", evidence, backup.backup_id, event_status="succeeded"), True  # update 호출 결과를 반환한다
