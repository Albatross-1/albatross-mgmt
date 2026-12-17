"""Versioned Ansible source and durable stack-scoped deployment history."""  # 배포 작업 큐의 용도와 사용 조건을 설명한다

import hashlib  # 배포 작업 큐에 필요한 hashlib 모듈을 불러온다
import json  # 배포 작업 큐에 필요한 json 모듈을 불러온다
import re  # 배포 작업 큐에 필요한 re 모듈을 불러온다
import sqlite3  # 배포 작업 큐에 필요한 sqlite3 모듈을 불러온다
from contextlib import closing, contextmanager  # contextlib에서 closing, contextmanager을 가져온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime, timedelta, timezone  # datetime에서 UTC 등 4개 이름을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from time import monotonic, sleep  # time에서 monotonic, sleep을 가져온다
from uuid import uuid4  # uuid에서 uuid4를 가져온다

PLAYBOOKS = (  # 배포 작업 큐의 PLAYBOOKS을 정한다
    "deploy.yml", "prepare-hosts.yml", "deploy-scap.yml",  # deploy를 배포 작업 큐 처리에 사용한다
    "deploy-db.yml", "deploy-api.yml", "deploy-web.yml", "deploy-priority-proxy.yml", "backup-db.yml",  # deploy를 배포 작업 큐 처리에 사용한다
)  # 배포 작업 큐의 인수 구성을 마친다
ROLE_NAMES = ("example_db", "example_api", "example_web", "priority_proxy")  # 배포 작업 큐의 역할 이름 목록을 정한다
SUPPORT_FILES = (  # 배포 작업 큐의 SUPPORT_FILES을 정한다
    "files/postgres_recovery.py", "files/extract_ubuntu_scap.py", "tasks/db-aws-cli.yml",  # 파일 목록을 배포 작업 큐 처리에 사용한다
    "vars/Ubuntu.yml", "callback_plugins/albatross_progress.py", "verify-example-deployment.yml",  # vars을 배포 작업 큐 처리에 사용한다
)  # 배포 작업 큐의 인수 구성을 마친다
PATRONI_DEPLOYMENT_FILES = ("deploy-patroni-app-db.yml", "tasks/read-patroni-db-role.yml")  # 배포 작업 큐의 PATRONI_DEPLOYMENT_FILES을 정한다
OPTIONAL_DEPLOYMENT_FILES = (
    "prepare-postgres-activity.yml", "tasks/postgres-activity.yml", "tasks/postgres-logging.yml",  # 초기 설치와 기존 클러스터의 공통 작업
    "tasks/postgres-log-storage.yml", "templates/var-log-albatrosspg.mount.j2",  # 원문 로그 공간의 크기 제한
    "files/postgres_log_guard.py",  # OS만 재부팅해도 DB 시작 전에 로그 공간을 다시 확인한다.
    "files/postgres_log_reader.py", "files/postgres_sql.py",  # 읽은 위치만 보관하고 SQL 입력값은 가린다.
    "files/postgres_activity.py", "files/albatross-postgres-logs.service",  # DB 역할과 복제 상태 수집
    "deploy-patroni-bootstrap.yml", "templates/etcd-bootstrap.yml.j2",  # deploy를 배포 작업 큐 처리에 사용한다
    "prepare-example-workloads.yml", "verify-deployment-inputs.yml",  # prepare를 배포 작업 큐 처리에 사용한다
    "templates/patroni-bootstrap.yml.j2", "templates/etcd-bootstrap.service.j2",  # templates을 배포 작업 큐 처리에 사용한다
    "templates/patroni-bootstrap.service.j2",  # templates을 배포 작업 큐 처리에 사용한다
    "tasks/prepare-debian-repositories.yml",  # tasks을 배포 작업 큐 처리에 사용한다
    "deploy-observability.yml", "files/service_health.py", "tasks/telegraf-nginx-log-access.yml",  # deploy를 배포 작업 큐 처리에 사용한다
    "templates/telegraf.conf.j2", "templates/telegraf.service.j2",  # templates을 배포 작업 큐 처리에 사용한다
    "roles/example_web/files/nginx_runtime.py",  # 역할 목록을 배포 작업 큐 처리에 사용한다
    "roles/example_web/files/albatross-nginx-runtime.conf",  # 역할 목록을 배포 작업 큐 처리에 사용한다
)  # 배포 작업 큐의 인수 구성을 마친다
RUNNING = ("queued", "running")  # 배포 작업 큐의 실행 중인을 정한다
RECOVERY_QUEUE_AGE = timedelta(minutes=2)  # timedelta 호출 결과를 RECOVERY_QUEUE_AGE 값으로 사용한다
AUTO_RECOVERY_COOLDOWN = timedelta(minutes=5)  # timedelta 호출 결과를 AUTO_RECOVERY_COOLDOWN 값으로 사용한다
AUTO_RECOVERY_WINDOW = timedelta(hours=1)  # timedelta 호출 결과를 AUTO_RECOVERY_WINDOW 값으로 사용한다
AUTO_RECOVERY_LIMIT = 3  # 배포 작업 큐의 자동 복구 한도를 정한다
REVISION = re.compile(r"[0-9a-f]{64}")  # 리비전 검사에 쓸 정규식을 미리 컴파일한다
PUBLIC_PATH = re.compile(r"[a-zA-Z0-9_./-]{1,180}")  # 공개 경로 검사에 쓸 정규식을 미리 컴파일한다
PRIVATE_PART = re.compile(r"(?:^|[./_-])(?:secrets?|vault|private|credentials|inventory|known_hosts|id_rsa|id_ed25519)(?:[./_-]|$)", re.I)  # PRIVATE_PART 검사에 쓸 정규식을 미리 컴파일한다
SECRET = re.compile(r"-----BEGIN [^\n]{0,40}PRIVATE KEY-----|\$ANSIBLE_VAULT;|<\s*(?:key|tls-auth|tls-crypt)\s*>", re.I)  # 비밀 값 검사에 쓸 정규식을 미리 컴파일한다
CHECKOUT_DIRECTORIES = {"roles", "tasks", "templates", "files", "vars", "callback_plugins"}  # 배포 작업 큐의 CHECKOUT_DIRECTORIES을 정한다
CHECKOUT_SUFFIXES = {".yml", ".yaml", ".j2", ".py", ".sh", ".json", ".conf", ".sql", ".service", ".timer"}  # 배포 작업 큐의 CHECKOUT_SUFFIXES을 정한다


# The installed worker and API share this module, including on VMs whose
# update command copies only the original host runtime files.
ROLE_ACTION = {"web": "restart_nginx", "api": "restart_fastapi"}  # 배포 작업 큐의 역할 작업을 정한다
DB_ROLES = {"db", "db_standby"}  # 배포 작업 큐의 DB 역할 목록을 정한다
ROLE_ACTION.update({role: "start_patroni" for role in DB_ROLES})  # 역할 작업을 갱신한다
EC2_START_ROLES = {*ROLE_ACTION, "db", "db_standby"}  # 배포 작업 큐의 EC2 시작 역할 목록을 정한다
INSTANCE_ID = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})")  # 인스턴스 ID 검사에 쓸 정규식을 미리 컴파일한다
SERVICE_LABEL = {"web": "nginx", "api": "fastapi", **dict.fromkeys(DB_ROLES, "postgresql")}  # 배포 작업 큐의 서비스 라벨을 정한다


def scoped_instance(result, instance_id, account, vpc, project, *, private_ip=None):  # 결과, 인스턴스 ID를 받아 배포 작업 큐의 scoped_instance 작업을 처리한다
    matches = [  # 배포 작업 큐의 matches을 정한다
        instance  # 인스턴스를 scoped_instance 처리에 사용한다
        for reservation in result.get("Reservations", [])  # 배포 작업 큐에서 reservation을 하나씩 처리한다
        if reservation.get("OwnerId") == account  # 소유자 ID 값이 비교 기준과 일치하는지 확인한다
        for instance in reservation.get("Instances", [])  # 배포 작업 큐에서 인스턴스를 하나씩 처리한다
        if instance.get("InstanceId") == instance_id and instance.get("VpcId") == vpc  # 인스턴스 ID 값이 비교 기준과 일치하는지 확인한다
        and (private_ip is None or instance.get("PrivateIpAddress") == private_ip)  # 사설 IP 주소 값이 있는지 확인한다
    ]  # scoped_instance의 값 구성을 마친다
    if len(matches) != 1:  # 배포 작업 큐에서 항목 수가 허용 범위에 있는지 확인한다
        return None  # 배포 작업 큐 결과가 없음을 반환한다
    instance = matches[0]  # 지정한 위치에서 인스턴스를 읽는다
    tags = {tag["Key"]: tag["Value"] for tag in instance.get("Tags", [])}  # 키 항목을 읽어 태그 목록 값으로 사용한다
    role = tags.get("Role")  # 역할을 읽고 키가 없을 때의 처리를 정한다
    if tags.get("Project") != project or role not in EC2_START_ROLES:  # 프로젝트 값이 비교 기준과 일치하는지 확인한다
        return None  # 배포 작업 큐 결과가 없음을 반환한다
    return instance["State"]["Name"], role, tags  # 배포 작업 큐 처리 결과를 호출부에 반환한다


def manual_start_allowed(tags):  # 태그 목록을 받아 배포 작업 큐의 manual_start_allowed 작업을 처리한다
    return (tags.get("AutoRecover", "").lower() == "false"  # 배포 작업 큐의 조건 충족 여부를 반환한다
            and tags.get("AlbatrossManualRecovery", "").lower() == "true")  # AlbatrossManualRecovery 조건도 함께 만족해야 한다


def action_allowed(role, action):  # 역할, 작업을 받아 배포 작업 큐의 action_allowed 작업을 처리한다
    if action == "start_ec2":  # 작업 값이 비교 기준과 일치하는지 확인한다
        return role in EC2_START_ROLES  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    return role in ROLE_ACTION and ROLE_ACTION[role] == action  # 배포 작업 큐의 조건 충족 여부를 반환한다


def operation_for(state, role, tags, *, service_state="unknown", target_states=()):  # 상태, 역할을 받아 배포 작업 큐의 operation_for 작업을 처리한다
    if role not in EC2_START_ROLES:  # 역할 조건이 성립하지 않는 경우를 처리한다
        return None, "target_unregistered"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if state == "stopped":  # 상태 값이 비교 기준과 일치하는지 확인한다
        return ("start_ec2", None) if manual_start_allowed(tags) else (None, "manual_start_disabled")  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if state != "running":  # 상태 값이 비교 기준과 일치하는지 확인한다
        return None, "ec2_state_changing"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if role not in ROLE_ACTION:  # 역할 조건이 성립하지 않는 경우를 처리한다
        return None, "ec2_already_running"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if role in DB_ROLES:  # 역할 조건에 따라 배포 작업 큐 처리를 나눈다
        if service_state == "unhealthy":  # 서비스 상태 값이 비교 기준과 일치하는지 확인한다
            return "start_patroni", None  # 배포 작업 큐 처리 결과를 호출부에 반환한다
        return None, "already_healthy" if service_state == "healthy" else "monitoring_unavailable"  # 배포 작업 큐의 조건 충족 여부를 반환한다
    if not target_states:  # target_states 조건이 성립하지 않는 경우를 처리한다
        return None, "target_health_unavailable"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if service_state == "unhealthy" or "unhealthy" in target_states:  # 서비스 상태 값이 비교 기준과 일치하는지 확인한다
        return ROLE_ACTION[role], None  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if service_state == "healthy" or all(value == "healthy" for value in target_states):  # 서비스 상태 값이 비교 기준과 일치하는지 확인한다
        return None, "already_healthy"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    return None, "monitoring_unavailable"  # 배포 작업 큐 처리 결과를 호출부에 반환한다


def ec2_checks_ok(result, instance_id):  # 결과, 인스턴스 ID를 받아 배포 작업 큐의 ec2_checks_ok 작업을 처리한다
    return any(  # any 호출 결과를 반환한다
        entry.get("InstanceId") == instance_id  # 배포 작업 큐에서 get을 호출한다
        and entry.get("InstanceState", {}).get("Name") == "running"  # 인스턴스 상태 조건도 함께 만족해야 한다
        and entry.get("SystemStatus", {}).get("Status") == "ok"  # SystemStatus 조건도 함께 만족해야 한다
        and entry.get("InstanceStatus", {}).get("Status") == "ok"  # 인스턴스 상태 조건도 함께 만족해야 한다
        for entry in result.get("InstanceStatuses", [])  # 배포 작업 큐에서 항목을 하나씩 처리한다
    )  # ec2_checks_ok의 인수 구성을 마친다


# DB 백업: 인프라 삭제(관리 API, boto3)와 서비스 중지(호스트 워커, AWS CLI)가 함께 쓴다.
# 기존 VM의 업데이트 도구는 정해진 파일만 복사하므로 새 모듈로 나누지 않고 표준 라이브러리만 사용한다.
STOP_BACKUP_STEP = "stop_backup"  # 배포 작업 큐의 STOP_BACKUP_STEP을 정한다
BACKUP_ID = re.compile(r"[a-f0-9]{32}")  # 백업 ID 검사에 쓸 정규식을 미리 컴파일한다
BUCKET_NAME = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")  # 버킷 이름 검사에 쓸 정규식을 미리 컴파일한다
KST = timezone(timedelta(hours=9))  # timezone 호출 결과를 KST 값으로 사용한다
DELIVERY_SECONDS = 60  # 배포 작업 큐의 DELIVERY_SECONDS을 정한다
PROBE_SECONDS = 60  # 배포 작업 큐의 응답 검사 초를 정한다
POLL_SECONDS = 3  # 배포 작업 큐의 POLL_SECONDS을 정한다
POLL_ERRORS = 5  # 배포 작업 큐의 POLL_ERRORS을 정한다
DENIED = {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "403", "Forbidden"}  # 배포 작업 큐의 DENIED를 정한다
MISSING_OBJECT = {"NoSuchKey", "NoSuchBucket", "404", "NotFound"}  # 배포 작업 큐의 MISSING_OBJECT을 정한다

# 서비스 중지 화면과 로그에 쓰는 짧은 이유. 삭제 화면의 문구는 terraform_destroy_backup.py에 있다.
BACKUP_REASONS = {  # 배포 작업 큐의 BACKUP_REASONS을 정한다
    # db_server_stopped 값에 표시할 문구를 연결한다
    "db_server_stopped": "실행 중이 아닌 DB EC2가 있습니다.",
    # db_ssm_offline 항목에 대응하는 값을 지정한다
    "db_ssm_offline": "DB EC2의 SSM 연결이 끊겼습니다.",
    # DB 응답 검사 실패 항목에 대응하는 값을 지정한다
    "db_probe_failed": "DB 서버의 PostgreSQL 상태를 확인하지 못했습니다.",
    # db_service_stopped 값에 표시할 문구를 연결한다
    "db_service_stopped": "중지된 PostgreSQL이 있습니다.",
    # 백업 서비스 누락된 항목에 대응하는 값을 지정한다
    "backup_service_missing": "DB 서버에 백업 서비스가 없습니다.",
    # 백업 Primary 누락된 값에 표시할 문구를 연결한다
    "backup_primary_missing": "쓰기 가능한 Primary DB를 한 대로 확인하지 못했습니다.",
    # 백업 버킷 누락된 값에 표시할 문구를 연결한다
    "backup_bucket_missing": "이 스택의 백업 S3 버킷을 찾지 못했습니다.",
    # backup_permission_denied 값에 표시할 문구를 연결한다
    "backup_permission_denied": "관리 VM의 AWS 계정에 EC2·SSM 또는 백업 S3 권한이 없습니다.",
    # backup_aws_unavailable 항목에 대응하는 값을 지정한다
    "backup_aws_unavailable": "AWS에 연결하지 못했습니다.",
    # backup_upload_failed 값에 표시할 문구를 연결한다
    "backup_upload_failed": "백업을 S3에 올리지 못했습니다.",
    # 백업 실패 항목에 대응하는 값을 지정한다
    "backup_failed": "DB 서버의 백업 서비스가 실패했습니다.",
    # 백업 제한 시간 값에 표시할 문구를 연결한다
    "backup_timeout": "백업이 제한 시간 안에 끝나지 않았습니다.",
    # 백업 확인 필요 항목에 대응하는 값을 지정한다
    "backup_unverified": "S3에서 완료된 백업을 확인하지 못했습니다.",
    # 백업 오류 값에 표시할 문구를 연결한다
    "backup_error": "백업 확인 중 오류가 발생했습니다.",
    # stop_backup_missing 값에 표시할 문구를 연결한다
    "stop_backup_missing": "이미 중지된 상태이고, 앞선 중지에서 확인한 백업이 없습니다.",
}  # 배포 작업 큐의 처리 범위를 닫는다

# 결과는 정해진 한 줄만 출력한다. 서비스 로그 원문은 관리 VM으로 가져오지 않는다.
# 본문 1행 · 배포 작업 큐에 원문 줄바꿈을 유지한다
# 본문 2행 · 데이터를 배포 작업 큐 본문에 포함한다
# 본문 3행 · 미확인, 상태를 배포 작업 큐 본문에 포함한다
# 본문 4행 · DB, 백업, 서비스를 배포 작업 큐 본문에 포함한다
# 본문 5행 · 실행, PostgreSQL, 제한 시간을 배포 작업 큐 본문에 포함한다
# 본문 6행 · 배포 작업 큐에 원문 줄바꿈을 유지한다
# 본문 7행 · Primary, Standby, 상태를 배포 작업 큐 본문에 포함한다
# 본문 8행 · 데이터, PostgreSQL을 배포 작업 큐 본문에 포함한다
# 본문 9행 · 활성, 서비스, 상태를 배포 작업 큐 본문에 포함한다
# 본문 10행 · 배포 작업 큐에 원문 줄바꿈을 유지한다
# 본문 11행 · DB, 상태를 배포 작업 큐 본문에 포함한다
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
"""  # 배포 작업 큐 본문을 구분한다
PROBE_RESULT = re.compile(r"^albatross-db state=(absent|stopped|primary|standby) unit=(yes|no) apps=(\d+|unknown)$", re.M)  # 응답 검사 결과 검사에 쓸 정규식을 미리 컴파일한다

# 본문 1행 · 배포 작업 큐에 원문 줄바꿈을 유지한다
# 본문 2행 · 날짜를 배포 작업 큐 본문에 포함한다
# 본문 3행 · 시작, DB, 백업을 배포 작업 큐 본문에 포함한다
# 본문 4행 · 코드를 배포 작업 큐 본문에 포함한다
# 본문 5행 · 배포 작업 큐에 원문 줄바꿈을 유지한다
# 본문 6행 · 로그, DB, 백업을 배포 작업 큐 본문에 포함한다
# 본문 7행 · 식별 정보, 로그, 백업 ID를 배포 작업 큐 본문에 포함한다
# 본문 8행 · 코드, 식별 정보, 백업을 배포 작업 큐 본문에 포함한다
# 본문 9행 · 코드, 로그, standby_skipped를 배포 작업 큐 본문에 포함한다
# 본문 10행 · 로그, AWS, 백업을 배포 작업 큐 본문에 포함한다
# 본문 11행 · 로그, 역할, 백업을 배포 작업 큐 본문에 포함한다
# 본문 12행 · 백업, 결과, 실패를 배포 작업 큐 본문에 포함한다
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
"""  # 배포 작업 큐 본문을 구분한다
BACKUP_RESULT = re.compile(r"^albatross-backup result=([0-9a-f]{32}|standby|upload|role|failed)$", re.M)  # 백업 결과 검사에 쓸 정규식을 미리 컴파일한다


class BackupError(Exception):  # 배포 작업 큐 관련 데이터와 동작을 BackupError 클래스에 모은다
    """백업을 확인하지 못한 이유."""  # 배포 작업 큐 모듈의 책임을 문서화한다

    def __init__(self, code: str):  # 배포 작업 큐 객체의 초기 상태와 사용할 자원을 설정한다
        super().__init__(code)  # 배포 작업 큐에서 super을 호출한다
        self.code = code  # 배포 작업 큐의 코드를 정한다


class BackupSkipped(Exception):  # 배포 작업 큐 관련 데이터와 동작을 BackupSkipped 클래스에 모은다
    """백업할 데이터가 없다고 확인된 경우."""  # 배포 작업 큐 모듈의 책임을 문서화한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class Backup:  # 배포 작업 큐 관련 데이터와 동작을 Backup 클래스에 모은다
    backup_id: str  # 백업 ID 필드의 자료형을 지정한다
    created_at: datetime | None  # 생성 시각 필드의 자료형을 지정한다


def aws_backup_error(code: str | None) -> str:  # 배포 작업 큐의 aws_backup_error 결과를 str 형식으로 반환한다
    """AWS 오류 코드를 백업 실패 코드로 바꾼다."""  # 배포 작업 큐 모듈의 책임을 문서화한다
    if code in DENIED:  # 코드 조건에 따라 배포 작업 큐 처리를 나눈다
        return "backup_permission_denied"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    if code in {"InvalidInstanceID.NotFound", "InvalidInstanceID.Malformed"}:  # 코드 조건에 따라 배포 작업 큐 처리를 나눈다
        return "db_server_stopped"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
    return "db_ssm_offline" if code == "InvalidInstanceId" else "backup_aws_unavailable"  # 배포 작업 큐의 조건 충족 여부를 반환한다


def registered_backup_bucket(state: dict, project: str, region: str) -> str | None:  # 배포 작업 큐의 registered_backup_bucket 결과를 str | None 형식으로 반환한다
    output = (state.get("outputs", {}).get("database_recovery") or {}).get("value")  # 출력값 항목을 읽어 출력 값으로 사용한다
    if not isinstance(output, dict) or (output.get("backup_project"), output.get("backup_region")) != (project, region):  # 배포 작업 큐에서 예상한 자료형과 다른지 확인한다
        return None  # 배포 작업 큐 결과가 없음을 반환한다
    name = output.get("backup_bucket")  # 백업 버킷 항목을 읽어 이름 값으로 사용한다
    return name if isinstance(name, str) and BUCKET_NAME.fullmatch(name) else None  # 배포 작업 큐 처리 결과를 호출부에 반환한다


def backups_disabled(state: dict) -> bool:  # 배포 작업 큐에서 backups_disabled 조건을 판정한다
    # 백업을 끈 구성은 다른 출력은 있지만 복구 출력과 버킷이 없다.
    outputs = state.get("outputs") or {}  # 출력값을 읽고 키가 없을 때의 처리를 정한다
    return bool(outputs.get("instances")) and not (outputs.get("database_recovery") or {}).get("value")  # bool 호출 결과를 반환한다


def run_script(aws, nodes: list[str], script: str, pattern: re.Pattern, deadline: float, limit: float,  # 배포 작업 큐에서 스크립트를 실행한다
               failure: str, *, clock=monotonic, pause=sleep) -> dict[str, re.Match]:  # 실패 값을 결정할 조건을 비교한다
    """같은 스크립트를 여러 노드에서 실행하고 약속한 결과 한 줄만 읽는다."""  # 배포 작업 큐 모듈의 책임을 문서화한다
    seconds = int(min(limit, deadline - clock()))  # 배포 작업 큐의 초를 정한다
    if seconds < 1:  # 초 조건에 따라 배포 작업 큐 처리를 나눈다
        raise BackupError("backup_timeout")  # 배포 작업 큐 처리를 중단하고 backup_timeout 오류를 알린다
    command = aws.send(nodes, script, seconds)  # send 호출 결과를 명령 값으로 사용한다
    # SSM이 제한 시간 종료를 알리는 시간을 조금 더 둔다.
    end = clock() + seconds + DELIVERY_SECONDS  # clock 호출 결과를 종료 값으로 사용한다
    results, waiting, errors = {}, set(nodes), 0  # 결과 목록, waiting, 오류 목록을 결과에서 나누어 받는다
    while waiting:  # 배포 작업 큐의 반복을 계속할 조건을 확인한다
        if clock() >= end:  # clock 조건에 따라 배포 작업 큐 처리를 나눈다
            raise BackupError("backup_timeout")  # 배포 작업 큐 처리를 중단하고 backup_timeout 오류를 알린다
        pause(POLL_SECONDS)  # 배포 작업 큐에서 pause를 호출한다
        for node in sorted(waiting):  # 배포 작업 큐에서 노드를 하나씩 처리한다
            try:  # 배포 작업 큐 작업 중 발생할 예외를 이 범위에서 처리한다
                reply = aws.reply(command, node)  # reply 호출 결과를 reply 값으로 사용한다
            except BackupError as exc:  # 배포 작업 큐에서 BackupError을 받아 처리한다
                errors += 1  # 오류 목록을 run_script 처리에 사용한다
                if exc.code == "backup_permission_denied" or errors > POLL_ERRORS:  # exc.code 값이 비교 기준과 일치하는지 확인한다
                    raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if reply is None or reply["Status"] in {"Pending", "InProgress", "Delayed", "Cancelling"}:  # 상태 값이 있는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if reply["Status"] == "TimedOut":  # 상태 값이 비교 기준과 일치하는지 확인한다
                undelivered = reply.get("StatusDetails") in {"DeliveryTimedOut", "Delivery Timed Out"}  # 상태 상세 내역 항목을 읽어 undelivered 값으로 사용한다
                raise BackupError("db_ssm_offline" if undelivered else "backup_timeout")  # 배포 작업 큐 처리를 중단하고 db_ssm_offline 오류를 알린다
            match = pattern.search(reply.get("StandardOutputContent", "")) if reply["Status"] == "Success" else None  # StandardOutputContent 항목을 읽어 일치 결과 값으로 사용한다
            if match is None:  # 일치 결과 값이 있는지 확인한다
                undeliverable = reply.get("StatusDetails") in {"Undeliverable", "Terminated"}  # 상태 상세 내역 항목을 읽어 undeliverable 값으로 사용한다
                raise BackupError("db_ssm_offline" if undeliverable else failure)  # 배포 작업 큐 처리를 중단하고 db_ssm_offline 오류를 알린다
            results[node] = match  # 결과 목록에 키별 값을 기록한다
            waiting.discard(node)  # waiting을 목록에서 뺀다
    return results  # 결과 목록을 호출부에 반환한다


def check_database(probes: dict[str, re.Match]):  # 배포 작업 큐에서 데이터베이스를 점검한다
    observed = [match.groups() for match in probes.values()]  # 관측 값을 결정할 조건을 비교한다
    installed = [row for row in observed if row[0] != "absent"]  # installed 값을 결정할 조건을 비교한다
    if not installed:  # installed 조건이 성립하지 않는 경우를 처리한다
        raise BackupSkipped("database_not_installed")  # 배포 작업 큐 처리를 중단하고 database_not_installed 오류를 알린다
    if any(state == "stopped" for state, _, _ in installed):  # 배포 작업 큐에서 항목 중 하나라도 조건을 만족하는지 확인한다
        raise BackupError("db_service_stopped")  # 배포 작업 큐 처리를 중단하고 db_service_stopped 오류를 알린다
    if any(unit == "no" for _, unit, _ in installed):  # 배포 작업 큐에서 항목 중 하나라도 조건을 만족하는지 확인한다
        if all(apps == "0" for _, _, apps in installed):  # 배포 작업 큐에서 모든 항목이 조건을 만족하는지 확인한다
            raise BackupSkipped("application_database_absent")  # 배포 작업 큐 처리를 중단하고 application_database_absent 오류를 알린다
        raise BackupError("backup_service_missing")  # 배포 작업 큐 처리를 중단하고 backup_service_missing 오류를 알린다
    if sum(state == "primary" for state, _, _ in installed) != 1:  # sum 값이 비교 기준과 일치하는지 확인한다
        raise BackupError("backup_primary_missing")  # 배포 작업 큐 처리를 중단하고 backup_primary_missing 오류를 알린다


def verified_backup(aws, bucket: str, project: str, identity: str, sources: set[str] | None) -> Backup:  # 배포 작업 큐의 verified_backup 결과를 Backup 형식으로 반환한다
    """완료 표시와 덤프가 모두 있고 크기가 맞는지 확인한다."""  # 배포 작업 큐 모듈의 책임을 문서화한다
    try:  # 배포 작업 큐 작업 중 발생할 예외를 이 범위에서 처리한다
        manifest, size = aws.stored_backup(bucket, identity)  # 매니페스트, 크기를 결과에서 나누어 받는다
        created = manifest.get("created_at")  # 생성 시각 항목을 읽어 생성 값으로 사용한다
        created = datetime.fromisoformat(created) if created is not None else None  # 생성 값을 결정할 조건을 비교한다
        valid = (manifest["schema"] == 1 and (manifest["project"], manifest["backup_id"]) == (project, identity)  # 유효한 값을 결정할 조건을 비교한다
                 and (sources is None or manifest["source_instance_id"] in sources)  # 원본 인스턴스 ID 값이 있는지 확인한다
                 and all(isinstance(manifest[key], str) for key in ("source_instance_id", "database", "archive_sha256"))  # 원본 인스턴스 ID 조건도 함께 만족해야 한다
                 and type(manifest["archive_bytes"]) is int and 0 < manifest["archive_bytes"] == size  # archive_bytes 조건도 함께 만족해야 한다
                 and (created is None or created.tzinfo is not None))  # 생성 값이 있는지 확인한다
    except (AttributeError, KeyError, TypeError, ValueError):  # 배포 작업 큐에서 AttributeError, KeyError, TypeError을 받아 처리한다
        valid = False  # 유효한을 거짓으로 설정한다
    if not valid:  # 유효한 조건이 성립하지 않는 경우를 처리한다
        raise BackupError("backup_unverified")  # 배포 작업 큐 처리를 중단하고 backup_unverified 오류를 알린다
    return Backup(identity, created)  # Backup 호출 결과를 반환한다


def create_backup(aws, project: str, nodes: list[str], bucket: str | None, disabled: bool, say, *, limit: float,  # 배포 작업 큐에서 백업을 만든다
                  clock=monotonic, pause=sleep) -> Backup:  # clock 값을 결정할 조건을 비교한다
    """두 DB에서 백업 서비스를 실행하고 S3의 새 백업을 확인한다."""  # 배포 작업 큐 모듈의 책임을 문서화한다
    deadline = clock() + limit  # clock 호출 결과를 마감 시각 값으로 사용한다
    if {node for node, (state, _) in aws.instances(nodes).items() if state == "running"} != set(nodes):  # 배포 작업 큐 값이 비교 기준과 일치하는지 확인한다
        raise BackupError("db_server_stopped")  # 배포 작업 큐 처리를 중단하고 db_server_stopped 오류를 알린다
    if aws.online(nodes) != set(nodes):  # aws.online 값이 비교 기준과 일치하는지 확인한다
        raise BackupError("db_ssm_offline")  # 배포 작업 큐 처리를 중단하고 db_ssm_offline 오류를 알린다
    check_database(run_script(aws, nodes, PROBE, PROBE_RESULT, deadline, PROBE_SECONDS, "db_probe_failed",  # 배포 작업 큐에서 check_database를 호출한다
                              clock=clock, pause=pause))  # 배포 작업 큐의 clock을 정한다
    if bucket is None:  # 버킷 값이 있는지 확인한다
        raise BackupError("backup_disabled" if disabled else "backup_bucket_missing")  # 배포 작업 큐 처리를 중단하고 backup_disabled 오류를 알린다
    if not aws.bucket_exists(bucket):  # aws.bucket_exists 조건이 성립하지 않는 경우를 처리한다
        raise BackupError("backup_bucket_missing")  # 배포 작업 큐 처리를 중단하고 backup_bucket_missing 오류를 알린다
    say("DB 백업 실행 중")  # 배포 작업 큐에서 say를 호출한다
    results = {node: match[1] for node, match in run_script(  # 결과 목록 값을 결정할 조건을 비교한다
        aws, nodes, BACKUP, BACKUP_RESULT, deadline, limit, "backup_failed", clock=clock, pause=pause).items()}  # AWS을 관련 항목에 포함한다
    created = [(node, identity) for node, identity in results.items() if BACKUP_ID.fullmatch(identity)]  # 생성 값을 결정할 조건을 비교한다
    if not created:  # 생성 조건이 성립하지 않는 경우를 처리한다
        outcomes = set(results.values())  # 배포 작업 큐의 outcomes을 정한다
        raise BackupError("backup_upload_failed" if "upload" in outcomes else "backup_failed" if "failed" in outcomes  # 배포 작업 큐 처리를 중단하고 backup_upload_failed 오류를 알린다
                          else "backup_primary_missing")  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
    node, identity = created[0]  # 노드, 식별 정보를 결과에서 나누어 받는다
    return verified_backup(aws, bucket, project, identity, {node})  # verified_backup 호출 결과를 반환한다


def shown_backup(identity: str, created: datetime | None) -> str:  # 배포 작업 큐의 shown_backup 결과를 str 형식으로 반환한다
    time = created.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST") if created else "시각 미확인"  # 조건에 맞춰 시각을 선택한다
    return f"{identity} · {time}"  # 배포 작업 큐 처리 결과를 호출부에 반환한다


def last_stop_backup(runs: list[dict]) -> dict | None:  # 배포 작업 큐의 last_stop_backup 결과를 dict | None 형식으로 반환한다
    """최신순 실행에서 이어진 중지의 마지막 백업 기록을 찾는다. 가동이 있었거나 마지막 시도가 실패했으면 없다."""  # 배포 작업 큐 모듈의 책임을 문서화한다
    for run in runs:  # 배포 작업 큐에서 실행을 하나씩 처리한다
        if run["action"] != "stop":  # 작업 값이 비교 기준과 일치하는지 확인한다
            return None  # 배포 작업 큐 결과가 없음을 반환한다
        # 이미 중지된 상태를 확인했거나 백업 전에 끝난 실행은 앞선 중지의 결과를 바꾸지 않는다.
        if attempts := [event for event in run["events"] if event["step"] == STOP_BACKUP_STEP]:  # 이벤트 목록 값이 비교 기준과 일치하는지 확인한다
            found = attempts[-1]  # 지정한 위치에서 found를 읽는다
            return found if found["status"] == "succeeded" and BACKUP_ID.fullmatch(found.get("backup_id") or "") else None  # 배포 작업 큐의 조건 충족 여부를 반환한다
    return None  # 배포 작업 큐 결과가 없음을 반환한다


class WorkflowError(ValueError):  # 배포 작업 큐 관련 데이터와 동작을 WorkflowError 클래스에 모은다
    def __init__(self, code):  # 배포 작업 큐 객체의 초기 상태와 사용할 자원을 설정한다
        self.code = code  # 배포 작업 큐의 코드를 정한다
        super().__init__(code)  # 배포 작업 큐에서 super을 호출한다


def now():  # 배포 작업 큐에서 시간 비교에 사용할 현재 시각을 반환한다
    return datetime.now(UTC).isoformat()  # now 호출 결과를 반환한다


def encode(value):  # 배포 작업 큐에서 교환 형식으로 인코딩한다
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))  # dumps 호출 결과를 반환한다


def digest(files):  # 배포 작업 큐에서 내용 변경을 비교할 해시를 계산한다
    return hashlib.sha256(encode(files).encode()).hexdigest()  # sha256 호출 결과를 반환한다


def deployment_source(root: Path) -> dict[str, str]:  # 배포 작업 큐의 deployment_source 결과를 dict[str, str] 형식으로 반환한다
    root = root.resolve(strict=True)  # resolve 호출 결과를 루트 값으로 사용한다
    paths = {root / name for name in (*PLAYBOOKS, *SUPPORT_FILES)}  # 경로 목록 값을 결정할 조건을 비교한다
    patroni_paths = {root / name for name in PATRONI_DEPLOYMENT_FILES}  # patroni_paths 값을 결정할 조건을 비교한다
    if any(path.exists() or path.is_symlink() for path in patroni_paths):  # 배포 작업 큐에서 항목 중 하나라도 조건을 만족하는지 확인한다
        paths.update(patroni_paths)  # 경로 목록을 갱신한다
    for name in OPTIONAL_DEPLOYMENT_FILES:  # 배포 작업 큐에서 이름을 하나씩 처리한다
        path = root / name  # 배포 작업 큐의 경로를 정한다
        if path.exists() or path.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            paths.add(path)  # 경로 목록에 항목을 추가한다
    for role in ROLE_NAMES:  # 배포 작업 큐에서 역할을 하나씩 처리한다
        prefix = root / "roles" / role  # 배포 작업 큐의 접두사를 정한다
        paths.add(prefix / "tasks/main.yml")  # 경로 목록에 항목을 추가한다
        paths.update(file for file in prefix.rglob("*") if file.suffix in {".yaml", ".yml", ".j2"} and file.is_file())  # 경로 목록을 갱신한다
    files = {}  # 파일 목록 항목을 모을 빈 공간을 준비한다
    for file in sorted(paths):  # 배포 작업 큐에서 파일을 하나씩 처리한다
        path = file.relative_to(root).as_posix()  # relative_to 호출 결과를 경로 값으로 사용한다
        if (  # 배포 작업 큐 조건에 따라 배포 작업 큐 처리를 나눈다
            not PUBLIC_PATH.fullmatch(path) or PRIVATE_PART.search(path)  # 미확인을 deployment_source 처리에 사용한다
            or not file.is_file() or file.resolve() != file or file.stat().st_size > 256 * 1024  # 앞 조건이 거짓이면 이 조건도 검사한다
        ):  # deployment_source의 인수 구성을 마친다
            raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
        content = file.read_text(encoding="utf-8")  # read_text 호출 결과를 내용 값으로 사용한다
        if SECRET.search(content):  # SECRET.search 조건에 따라 배포 작업 큐 처리를 나눈다
            raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
        files[path] = content  # 파일 목록에 키별 값을 기록한다
    return files  # 파일 목록을 호출부에 반환한다


def pinned_source(root: Path, revision: str) -> dict[str, str]:  # 배포 작업 큐의 pinned_source 결과를 dict[str, str] 형식으로 반환한다
    files = deployment_source(root)  # deployment_source 호출 결과를 파일 목록 값으로 사용한다
    if digest(files) != revision:  # 해시 값 값이 비교 기준과 일치하는지 확인한다
        raise WorkflowError("source_changed")  # 배포 작업 큐 처리를 중단하고 source_changed 오류를 알린다
    return files  # 파일 목록을 호출부에 반환한다


def checkout_source(root: Path) -> dict[str, str]:  # 배포 작업 큐의 checkout_source 결과를 dict[str, str] 형식으로 반환한다
    """Take an operator workspace snapshot without inventory or credential files."""  # 배포 작업 큐의 용도와 사용 조건을 설명한다
    if not root.is_absolute() or root.resolve(strict=True) != root:  # root.is_absolute 값이 비교 기준과 일치하는지 확인한다
        raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
    paths = list(root.glob("*.yml")) + list(root.glob("*.yaml"))  # 배포 작업 큐의 경로 목록을 정한다
    for folder in CHECKOUT_DIRECTORIES:  # 배포 작업 큐에서 폴더를 하나씩 처리한다
        paths.extend((root / folder).rglob("*"))  # 경로 목록에 항목을 추가한다
    files = {}  # 파일 목록 항목을 모을 빈 공간을 준비한다
    size = 0  # 배포 작업 큐의 크기를 정한다
    for path in sorted(paths):  # 배포 작업 큐에서 경로를 하나씩 처리한다
        name = path.relative_to(root).as_posix()  # relative_to 호출 결과를 이름 값으로 사용한다
        if (path.suffix not in CHECKOUT_SUFFIXES or PRIVATE_PART.search(name)  # path.suffix 조건이 성립하지 않는 경우를 처리한다
                or any(part.startswith(".") for part in path.relative_to(root).parts)):  # 앞 조건이 거짓이면 이 조건도 검사한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if not PUBLIC_PATH.fullmatch(name) or path.resolve() != path or not path.is_file():  # PUBLIC_PATH.fullmatch 값이 비교 기준과 일치하는지 확인한다
            raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
        with path.open("rb") as reader:  # 배포 작업 큐 처리 후 자원을 정리할 수 있게 범위를 정한다
            data = reader.read(256 * 1024 + 1)  # read 호출 결과를 데이터 값으로 사용한다
        size += len(data)  # 크기를 checkout_source 처리에 사용한다
        if len(data) > 256 * 1024 or size > 4 * 1024 * 1024 or len(files) >= 512:  # 배포 작업 큐에서 항목 수가 허용 범위에 있는지 확인한다
            raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
        content = data.decode("utf-8")  # decode 호출 결과를 내용 값으로 사용한다
        if SECRET.search(content):  # SECRET.search 조건에 따라 배포 작업 큐 처리를 나눈다
            raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
        files[name] = content  # 파일 목록에 키별 값을 기록한다
    if "deploy.yml" not in files:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
        raise WorkflowError("source_unavailable")  # 배포 작업 큐 처리를 중단하고 source_unavailable 오류를 알린다
    return files  # 파일 목록을 호출부에 반환한다


TEAM_VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?")  # TEAM_VERSION 검사에 쓸 정규식을 미리 컴파일한다
TEAM_IMAGE_REF = r"ghcr\.io/albatross-1/albatross-mgmt-{repo}@sha256:[0-9a-f]{{64}}"  # 배포 작업 큐의 TEAM_IMAGE_REF을 정한다
TEAM_IMAGES = {  # 배포 작업 큐의 TEAM_IMAGES을 정한다
    "web": "MGMT_FE_IMAGE", "api": "MGMT_API_IMAGE",  # Web 항목에 대응하는 값을 지정한다
    "worker": "MGMT_WORKER_IMAGE", "ansible": "MGMT_ANSIBLE_IMAGE",  # 워커 항목에 대응하는 값을 지정한다
}  # 배포 작업 큐의 처리 범위를 닫는다


def public_release(version: str, manifest: dict) -> dict:  # 배포 작업 큐의 public_release 결과를 dict 형식으로 반환한다
    """Expose only the verified team pins. Never export host paths or environment settings."""  # 배포 작업 큐의 용도와 사용 조건을 설명한다
    if (not TEAM_VERSION.fullmatch(version) or manifest["version"] != version  # 버전 값이 비교 기준과 일치하는지 확인한다
            or not re.fullmatch("[0-9a-f]{40}", manifest["source"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise ValueError("Invalid team release")  # 배포 작업 큐에서 ValueError을 호출부에 전달한다
    images = {}  # 이미지 목록 항목을 모을 빈 공간을 준비한다
    for role, key in TEAM_IMAGES.items():  # 배포 작업 큐에서 role, key를 하나씩 처리한다
        image = manifest["images"][key]  # 배포 작업 큐의 이미지를 정한다
        repo = "web" if role == "web" else "api"  # 저장소 값을 결정할 조건을 비교한다
        if not re.fullmatch(TEAM_IMAGE_REF.format(repo=repo), image):  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
            raise ValueError("Invalid team image")  # 배포 작업 큐에서 ValueError을 호출부에 전달한다
        images[role] = image  # 이미지 목록에 키별 값을 기록한다
    return {"version": version, "source": manifest["source"], "images": images}  # 배포 작업 큐 처리 결과를 호출부에 반환한다


class _DrillRecords:  # 배포 작업 큐 관련 데이터와 동작을 _DrillRecords 클래스에 모은다
    """복구 훈련의 접수부터 결과 기록까지 관리한다."""  # 배포 작업 큐 모듈의 책임을 문서화한다

    def drill_history(self, stack, vpc, instance=None):  # 스택, VPC를 받아 배포 작업 큐의 drill_history 작업을 처리한다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(db)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            # 본문 1행 · 조회한 행, DB, 복구 훈련 목록을 배포 작업 큐 본문에 포함한다
            rows = db.execute("""SELECT * FROM recovery_drills WHERE stack=? AND vpc=?
                AND (? IS NULL OR instance_id=?) ORDER BY rowid DESC LIMIT 24""",  # 인스턴스 ID 조건에 맞는 행을 가려낸다
                              (stack, vpc, instance, instance))  # 스택을 drill_history 처리에 사용한다
            items = [dict(row) for row in rows]  # 항목 목록 값을 결정할 조건을 비교한다
            # 본문 1행 · 개수, DB, 복구 훈련 목록을 배포 작업 큐 본문에 포함한다
            count = db.execute("""SELECT count(*) FROM recovery_drills WHERE stack=? AND vpc=?
                AND (? IS NULL OR instance_id=?) AND kind!='fault' AND samples!='[]'""",  # 인스턴스 ID 조건에 맞는 행을 가려낸다
                               (stack, vpc, instance, instance)).fetchone()[0]  # 스택을 drill_history 처리에 사용한다
            return items, count  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def drill_replay(self, stack, request, vpc, instance, settings):  # 스택, 요청을 받아 배포 작업 큐의 drill_replay 작업을 처리한다
        with self.transaction() as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = db.execute("SELECT * FROM recovery_drills WHERE stack=? AND request=?", (stack, request)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if row and (row["vpc"], row["instance_id"], row["settings"]) != (vpc, instance, encode(settings)):  # VPC 값이 비교 기준과 일치하는지 확인한다
                raise WorkflowError("idempotency_conflict")  # 배포 작업 큐 처리를 중단하고 idempotency_conflict 오류를 알린다
            return dict(row) if row else None  # dict 호출 결과를 반환한다

    def submit_drill(self, stack, request, vpc, instance, settings, account, role, digest, targets, name):  # 배포 작업 큐에서 훈련을 접수한다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(db)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            if self._recovery_busy(db, stack) or db.execute(  # self._recovery_busy 조건에 따라 배포 작업 큐 처리를 나눈다
                "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued','running')", (stack,)  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            # 본문 1행 · DB, 복구 훈련 목록, 스택을 배포 작업 큐 본문에 포함한다
            ).fetchone() or db.execute("""SELECT 1 FROM recovery_drills WHERE stack=? AND vpc=?
                AND status='waiting'""", (stack, vpc)).fetchone():  # 상태 조건에 맞는 행을 가려낸다
                raise WorkflowError("drill_busy")  # 배포 작업 큐 처리를 중단하고 drill_busy 오류를 알린다
            if not db.execute("SELECT 1 FROM drill_workers WHERE stack=? AND observed_at>=?",  # db.execute 조건이 성립하지 않는 경우를 처리한다
                              (stack, (datetime.now(UTC)-timedelta(seconds=45)).isoformat())).fetchone():  # 스택을 submit_drill 처리에 사용한다
                raise WorkflowError("drill_worker_missing")  # 배포 작업 큐 처리를 중단하고 drill_worker_missing 오류를 알린다
            policy = db.execute("""SELECT * FROM recovery_policies WHERE stack=? AND vpc=? AND instance_id=?""",  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
                                (stack, vpc, instance)).fetchone()  # 스택을 submit_drill 처리에 사용한다
            if (not policy and role in DB_ROLES and settings["revision"] == 0 and settings["kind"] == "fault"):  # 리비전 값이 비교 기준과 일치하는지 확인한다
                # Existing lab VPCs have no DB policy. First drill explicitly confirms manual mode.
                policy = {"revision": 0, "auto_restart": False, "maintenance": False}  # 배포 작업 큐의 정책을 정한다
            if (not policy or policy["revision"] != settings["revision"]  # 리비전 값이 비교 기준과 일치하는지 확인한다
                    or (settings["kind"] != "fault" and not policy["maintenance"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
                raise WorkflowError("auto_policy_changed")  # 배포 작업 큐 처리를 중단하고 auto_policy_changed 오류를 알린다
            if settings["kind"] == "fault" and policy["auto_restart"] and not policy["maintenance"]:  # 유형 값이 비교 기준과 일치하는지 확인한다
                current = datetime.now(UTC)  # 현재 시점을 현재 값으로 기록한다
                # 본문 1행 · 개수, 마지막을 결과에서 나누어 받는다
                # 본문 2행 · 계정, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
                count, last = db.execute("""SELECT COUNT(*), MAX(created_at) FROM recovery_runs
                    WHERE account=? AND vpc=? AND instance_id=? AND trigger_kind='automatic'
                    AND action <> 'start_ec2' AND created_at>=?""",  # 작업, 생성 시각 조건에 맞는 행을 가려낸다
                    (account, vpc, instance, (current - AUTO_RECOVERY_WINDOW).isoformat())).fetchone()  # 계정을 submit_drill 처리에 사용한다
                if count >= AUTO_RECOVERY_LIMIT or (last and last > (current - AUTO_RECOVERY_COOLDOWN).isoformat()):  # 개수 조건에 따라 배포 작업 큐 처리를 나눈다
                    raise WorkflowError("auto_cooldown")  # 배포 작업 큐 처리를 중단하고 auto_cooldown 오류를 알린다
            at, rid = now(), str(uuid4())  # 시각, rid를 결과에서 나누어 받는다
            # 본문 1행 · DB, 복구 훈련 목록, 실행 ID를 배포 작업 큐 본문에 포함한다
            db.execute("""INSERT INTO recovery_drills(run_id,stack,request,vpc,instance_id,account,role,state_digest,
                targets,settings,name,kind,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,?)""",  # 대상 목록, 설정, 이름을 배포 작업 큐 본문에 포함한다
                       (rid, stack, request, vpc, instance, account, role, digest, encode(targets), encode(settings),  # rid를 submit_drill 처리에 사용한다
                        name, settings["kind"], at, at))  # 이름을 관련 항목에 포함한다
            return dict(db.execute("SELECT * FROM recovery_drills WHERE run_id=?", (rid,)).fetchone())  # dict 호출 결과를 반환한다

    def waiting_drills(self):  # 배포 작업 큐에서 waiting_drills 작업을 처리한다
        with self.transaction() as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            return [dict(row) for row in db.execute("SELECT * FROM recovery_drills WHERE status='waiting'")]  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def close_external_drill(self, rid):  # 배포 작업 큐에서 external_drill을 닫는다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · DB, 복구 훈련 목록, 상태를 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 상태 조건에 맞는 행을 가려낸다
            db.execute("""UPDATE recovery_drills SET status='external',updated_at=? WHERE run_id=?
                AND status='waiting' AND NOT EXISTS (SELECT 1 FROM recovery_runs WHERE
                run_id=recovery_drills.recovery_id AND status IN ('queued','auto_queued','running'))""", (now(), rid))  # 실행 ID, 복구 훈련 목록, 복구 ID를 배포 작업 큐 본문에 포함한다

    def claim_drill(self, stack):  # 배포 작업 큐에서 훈련을 가져온다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(db)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            row = db.execute("SELECT * FROM recovery_drills WHERE stack=? AND status='queued'", (stack,)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if row:  # 행 조건에 따라 배포 작업 큐 처리를 나눈다
                db.execute("UPDATE recovery_drills SET status='running',code='preflight',updated_at=? WHERE run_id=?",  # recovery_drills 갱신할 행을 지정한다
                           (now(), row["run_id"]))  # now를 claim_drill 처리에 사용한다
                return dict(row)  # dict 호출 결과를 반환한다

    def cancel_drill(self, stack, vpc, rid):  # 배포 작업 큐에서 훈련을 취소한다
        # Emergency stop must not wait for the Terraform reservation held by the worker.
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · DB, 복구 훈련 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 코드, 상태, 대기를 배포 작업 큐 본문에 포함한다
            # 본문 3행 · 상태, 대기, 수정 시각을 배포 작업 큐 본문에 포함한다
            return db.execute("""UPDATE recovery_drills SET stop=1,
                code=CASE WHEN status='queued' THEN 'cancelled' ELSE code END,
                status=CASE WHEN status='queued' THEN 'stopped' ELSE status END, updated_at=?
                WHERE stack=? AND vpc=? AND run_id=? AND kind!='fault' AND status IN ('queued','running')""",  # 스택, VPC, 실행 ID 조건에 맞는 행을 가려낸다
                              (now(), stack, vpc, rid)).rowcount  # now를 cancel_drill 처리에 사용한다

    def drill_cancelled(self, rid):  # rid를 받아 배포 작업 큐의 drill_cancelled 작업을 처리한다
        with self.transaction() as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            return not db.execute("SELECT 1 FROM recovery_drills WHERE run_id=? AND status='running' AND stop=0",  # 배포 작업 큐의 조건 충족 여부를 반환한다
                                  (rid,)).fetchone()  # rid를 drill_cancelled 처리에 사용한다

    def drill_result(self, rid, code, status="running", sample=None, incident=None):  # rid, 코드를 받아 배포 작업 큐의 drill_result 작업을 처리한다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = db.execute("SELECT samples FROM recovery_drills WHERE run_id=? AND status='running'", (rid,)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if row:  # 행 조건에 따라 배포 작업 큐 처리를 나눈다
                data = json.loads(row["samples"])  # JSON을 해석해 데이터를 얻는다
                if sample:  # 측정값 조건에 따라 배포 작업 큐 처리를 나눈다
                    data.append(sample)  # 데이터에 항목을 추가한다
                # 본문 1행 · DB, 복구 훈련 목록, 상태를 배포 작업 큐 본문에 포함한다
                db.execute("""UPDATE recovery_drills SET status=?,code=?,updated_at=?,samples=?,
                    incident_at=coalesce(incident_at,?) WHERE run_id=?""", (status, code, now(), encode(data), incident, rid))  # 사고 시각, 실행 ID, 상태를 배포 작업 큐 본문에 포함한다



class _RecoveryRecords:  # 배포 작업 큐 관련 데이터와 동작을 _RecoveryRecords 클래스에 모은다
    """복구 정책, 실행 잠금과 서버별 복구 이력을 관리한다."""  # 배포 작업 큐 모듈의 책임을 문서화한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def _expire_recovery(connection):  # 연결을 받아 배포 작업 큐의 _expire_recovery 작업을 처리한다
        cutoff = (datetime.now(UTC) - RECOVERY_QUEUE_AGE).isoformat()  # 현재 시점을 cutoff 값으로 기록한다
        # 본문 1행 · 연결, 복구 훈련 목록, 상태를 배포 작업 큐 본문에 포함한다
        connection.execute("""UPDATE recovery_drills SET status='failed',code='queue_expired',updated_at=?
            WHERE status='queued' AND created_at<?""", (now(), cutoff))  # 상태, 생성 시각 조건에 맞는 행을 가려낸다
        # 본문 1행 · 연결, 복구 실행 목록, 상태를 배포 작업 큐 본문에 포함한다
        connection.execute("""UPDATE recovery_runs SET status='failed', code='queue_expired', updated_at=?
            WHERE status IN ('queued', 'auto_queued') AND created_at<?""", (now(), cutoff))  # 상태, 생성 시각 조건에 맞는 행을 가려낸다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def _recovery_busy(connection, stack):  # 연결, 스택을 받아 배포 작업 큐의 _recovery_busy 작업을 처리한다
        if connection.execute("SELECT 1 FROM recovery_drills WHERE stack=? AND status IN ('queued','running')",  # connection.execute 조건에 따라 배포 작업 큐 처리를 나눈다
                              (stack,)).fetchone():  # 스택을 _recovery_busy 처리에 사용한다
            return True  # 배포 작업 큐 조건의 판정 결과를 참으로 반환한다
        # 본문 1행 · 연결, 복구 실행 목록을 배포 작업 큐 본문에 포함한다
        return connection.execute("""SELECT 1 FROM recovery_runs
            WHERE stack=? AND status IN ('queued', 'auto_queued', 'running') LIMIT 1""", (stack,)).fetchone() is not None  # 스택, 상태 조건에 맞는 행을 가려낸다

    def recovery_busy(self, stack, *, waiting_vpc=None):  # 스택, waiting_vpc를 받아 배포 작업 큐의 recovery_busy 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            # 본문 1행 · waiting_vpc, 연결, 복구 훈련 목록을 배포 작업 큐 본문에 포함한다
            if waiting_vpc and connection.execute("""SELECT 1 FROM recovery_drills
                    WHERE stack=? AND vpc=? AND status='waiting'""", (stack, waiting_vpc)).fetchone():  # 스택, VPC, 상태 조건에 맞는 행을 가려낸다
                return True  # 배포 작업 큐 조건의 판정 결과를 참으로 반환한다
            return self._recovery_busy(connection, stack)  # _recovery_busy 호출 결과를 반환한다

    def recovery_heartbeat(self, stacks, *, automatic=False, drills=False):  # 스택 목록, 자동을 받아 배포 작업 큐의 recovery_heartbeat 작업을 처리한다
        timestamp = now()  # now 호출 결과를 기록 시각 값으로 사용한다
        rows = [(stack, timestamp) for stack in stacks]  # 조회한 행 값을 결정할 조건을 비교한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            connection.execute("DELETE FROM drill_workers")  # drill_workers 삭제할 행을 지정한다
            if drills:  # 훈련 목록 조건에 따라 배포 작업 큐 처리를 나눈다
                connection.executemany("INSERT INTO drill_workers VALUES (?, ?)", rows)  # drill_workers 기록을 추가한다
            connection.execute("DELETE FROM recovery_workers")  # recovery_workers 삭제할 행을 지정한다
            connection.executemany("INSERT INTO recovery_workers VALUES (?, ?)", rows)  # recovery_workers 기록을 추가한다
            connection.execute("DELETE FROM auto_recovery_workers")  # auto_recovery_workers 삭제할 행을 지정한다
            if automatic:  # 자동 조건에 따라 배포 작업 큐 처리를 나눈다
                connection.executemany("INSERT INTO auto_recovery_workers VALUES (?, ?)", rows)  # auto_recovery_workers 기록을 추가한다

    def recovery_available(self, stack, *, automatic=False):  # 스택, 자동을 받아 배포 작업 큐의 recovery_available 작업을 처리한다
        table = ("recovery_workers JOIN auto_recovery_workers USING (stack, observed_at)"  # 배포 작업 큐의 표를 정한다
                 if automatic else "recovery_workers")  # 자동 조건에 따라 배포 작업 큐 처리를 나눈다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            worker = connection.execute(f"SELECT observed_at FROM {table} WHERE stack=?", (stack,)).fetchone()  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
        return bool(worker and timedelta(0) <= datetime.now(UTC) - datetime.fromisoformat(worker[0])  # bool 호출 결과를 반환한다
                    <= timedelta(seconds=30))  # timedelta를 recovery_available 처리에 사용한다

    def recovery_policy(self, stack, vpc, instance_id):  # 스택, VPC를 받아 배포 작업 큐의 recovery_policy 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 행, 연결, 자동 재시작을 배포 작업 큐 본문에 포함한다
            row = connection.execute("""SELECT auto_restart, maintenance, revision FROM recovery_policies
                WHERE stack=? AND vpc=? AND instance_id=?""", (stack, vpc, instance_id)).fetchone()  # 스택, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
            return dict(row) if row else dict(auto_restart=False, maintenance=False, revision=0)  # dict 호출 결과를 반환한다

    def set_recovery_policy(self, stack, vpc, instance_id, *, auto_restart, maintenance):  # 배포 작업 큐에서 복구 정책을 설정한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 연결, 복구 훈련 목록, 스택을 배포 작업 큐 본문에 포함한다
            if connection.execute("""SELECT 1 FROM recovery_drills WHERE stack=? AND vpc=? AND instance_id=?
                    AND status IN ('queued','running')""", (stack, vpc, instance_id)).fetchone():  # 상태 조건에 맞는 행을 가려낸다
                raise WorkflowError("drill_busy")  # 배포 작업 큐 처리를 중단하고 drill_busy 오류를 알린다
            # 본문 1행 · 변경된, 연결, 복구 정책 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 배포 작업 큐에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            # 본문 3행 · 자동 재시작, 리비전, 복구 정책 목록을 배포 작업 큐 본문에 포함한다
            # 본문 4행 · 자동 재시작 조건에 맞는 행을 가려낸다
            changed = connection.execute("""INSERT INTO recovery_policies VALUES (?, ?, ?, ?, ?, 1)
                ON CONFLICT (stack, vpc, instance_id) DO UPDATE SET
                    auto_restart=excluded.auto_restart, maintenance=excluded.maintenance, revision=recovery_policies.revision+1
                WHERE recovery_policies.auto_restart<>excluded.auto_restart
                    OR recovery_policies.maintenance<>excluded.maintenance""",  # maintenance 조건에 맞는 행을 가려낸다
                                         (stack, vpc, instance_id, auto_restart, maintenance)).rowcount  # 스택을 set_recovery_policy 처리에 사용한다
            if changed:  # 변경된 조건에 따라 배포 작업 큐 처리를 나눈다
                # 본문 1행 · 연결, 복구 실행 목록, 상태를 배포 작업 큐 본문에 포함한다
                connection.execute("""UPDATE recovery_runs SET status='failed', code=?, updated_at=?
                    WHERE stack=? AND vpc=? AND instance_id=? AND status='auto_queued'""",  # 스택, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
                                   ("maintenance_active" if maintenance else "auto_policy_changed", now(), stack, vpc, instance_id))  # maintenance_active를 set_recovery_policy 처리에 사용한다

    def automatic_recovery_targets(self):  # 배포 작업 큐에서 automatic_recovery_targets 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 연결, 스택, VPC를 배포 작업 큐 본문에 포함한다
            return connection.execute("""SELECT stack, vpc, instance_id, revision FROM recovery_policies
                WHERE auto_restart=1 AND maintenance=0 ORDER BY stack, vpc, instance_id""").fetchall()  # 자동 재시작, maintenance 조건에 맞는 행을 가려낸다

    def recovery_intent(self, stack, vpc):  # 스택, VPC를 받아 배포 작업 큐의 recovery_intent 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # App releases share the deployment queue but do not start or stop the stack.
            # Keep in-flight operations, other VPCs and unknown actions as barriers.
            # 본문 1행 · 최근, 연결, 작업을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, 원본 유형, 작업 조건에 맞는 행을 가려낸다
            # 본문 3행 · VPC, 상태 조건에 맞는 행을 가려낸다
            latest = connection.execute("""SELECT action, status, vpc FROM deployments
                WHERE stack=? AND NOT (source_kind='app' AND action IN ('update_web','update_api')
                    AND vpc IS ? AND status IN ('succeeded','failed'))
                ORDER BY rowid DESC LIMIT 1""", (stack, vpc)).fetchone()  # 배포 작업 큐에서 조회 결과의 정렬 순서를 정한다
        if latest and latest["action"] == "stop":  # 작업 값이 비교 기준과 일치하는지 확인한다
            return "stopped"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
        if latest and (latest["action"], latest["status"], latest["vpc"]) == ("start", "succeeded", vpc):  # 작업 값이 비교 기준과 일치하는지 확인한다
            return "running"  # 배포 작업 큐 처리 결과를 호출부에 반환한다
        return "unknown"  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def recovery_run(self, stack, run_id):  # 스택, 실행 ID를 받아 배포 작업 큐의 recovery_run 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            row = connection.execute("SELECT * FROM recovery_runs WHERE stack=? AND run_id=?",  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                                     (stack, run_id)).fetchone()  # 스택을 recovery_run 처리에 사용한다
        return dict(row) if row else None  # dict 호출 결과를 반환한다

    def restart_counts(self, stack, vpc, instance_id):  # 스택, VPC를 받아 배포 작업 큐의 restart_counts 작업을 처리한다
        # Count only confirmed service changes, including runs outside the recent list.
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 조회한 행, 연결, 계기 유형을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
            # 본문 3행 · 작업, 코드 조건에 맞는 행을 가려낸다
            rows = connection.execute("""SELECT trigger_kind, COUNT(*) AS total FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND status='succeeded'
                AND action IN ('restart_nginx', 'restart_fastapi', 'start_patroni') AND code='service_recovered'
                GROUP BY trigger_kind""", (stack, vpc, instance_id)).fetchall()  # 배포 작업 큐에서 합계를 구할 그룹을 구분한다
        return {"automatic": 0, "manual": 0, **{row["trigger_kind"]: row["total"] for row in rows}}  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def server_counts(self, stack, vpc, instance_id):  # 스택, VPC를 받아 배포 작업 큐의 server_counts 작업을 처리한다
        with self.transaction() as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 조회한 행, DB, 계기 유형을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
            # 본문 3행 · 계기 유형, 코드 조건에 맞는 행을 가려낸다
            # 본문 4행 · 계기 유형, 코드 조건에 맞는 행을 가려낸다
            rows = db.execute("""SELECT trigger_kind, COUNT(*) AS total FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND status='succeeded' AND action='start_ec2'
                AND ((trigger_kind='automatic' AND code='ec2_recovered')
                     OR (trigger_kind='manual' AND code='ec2_started'))
                GROUP BY trigger_kind""", (stack, vpc, instance_id)).fetchall()  # 배포 작업 큐에서 합계를 구할 그룹을 구분한다
        return {"automatic": 0, "manual": 0, **{row["trigger_kind"]: row["total"] for row in rows}}  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def record_monitored_start(self, *, stack, vpc, account, instance, role, name, demo_id,  # 배포 작업 큐에서 monitored_start을 기록한다
                               outage, requested, running, restored):  # outage를 관련 항목에 포함한다
        # Import only an observed result. No queued command is ever exposed to a worker.
        evidence = encode(dict(origin="simulation", drill_id=demo_id, server_name=name,  # encode 호출 결과를 판정 근거 값으로 사용한다
                               incident_at=outage, ec2_state="stopped"))  # 배포 작업 큐의 사고 시각을 정한다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · DB, 복구 실행 목록, 실행 ID를 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 역할, 작업, 상태를 배포 작업 큐 본문에 포함한다
            # 본문 3행 · 배포 작업 큐에서 열 순서에 맞춰 저장할 값을 바인딩한다
            inserted = db.execute("""INSERT INTO recovery_runs(run_id,stack,request,account,vpc,instance_id,
                role,action,status,state_digest,targets,evidence,created_at,updated_at,code,trigger_kind)
                VALUES(?,?,?,?,?,?,?,'start_ec2','succeeded','','[]',?,?,?,'monitor_start','automatic')
                ON CONFLICT(stack,request) DO NOTHING""",  # 배포 작업 큐에서 같은 키가 이미 있을 때의 처리 방법을 정한다
                (demo_id, stack, "monitor:" + demo_id, account, vpc, instance, role, evidence, requested, requested))  # 모의 장애 ID를 record_monitored_start 처리에 사용한다
            if inserted.rowcount:  # inserted.rowcount 조건에 따라 배포 작업 큐 처리를 나눈다
                for at, code in ((running, "ec2_running"), (restored, "ec2_recovered")):  # 배포 작업 큐에서 at, code를 하나씩 처리한다
                    db.execute("UPDATE recovery_runs SET updated_at=?,code=? WHERE run_id=?", (at, code, demo_id))  # recovery_runs 갱신할 행을 지정한다

    def recovery_summary(self, stack, vpc):  # 스택, VPC를 받아 배포 작업 큐의 recovery_summary 작업을 처리한다
        """Aggregate the entire VPC history, independently of the recent list limit."""  # 배포 작업 큐의 용도와 사용 조건을 설명한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 행, 연결을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            # 본문 3행 · 상태를 배포 작업 큐 본문에 포함한다
            # 본문 4행 · 상태, 실패를 배포 작업 큐 본문에 포함한다
            # 본문 5행 · 상태, verification_required, 확인 필요를 배포 작업 큐 본문에 포함한다
            # 본문 6행 · 상태, 수정 시각, 생성 시각을 배포 작업 큐 본문에 포함한다
            # 본문 7행 · AS을 저장할 열을 정의한다
            # 본문 8행 · AS을 저장할 열을 정의한다
            row = connection.execute("""
                SELECT COUNT(*) AS total,
                    COUNT(CASE WHEN status='succeeded' THEN 1 END) AS succeeded,
                    COUNT(CASE WHEN status='failed' THEN 1 END) AS failed,
                    COUNT(CASE WHEN status='verification_required' THEN 1 END) AS unverified,
                    AVG(CASE WHEN status='succeeded' AND updated_at >= created_at THEN
                        CAST(strftime('%s', substr(updated_at,1,19)) AS INTEGER)
                        - CAST(strftime('%s', substr(created_at,1,19)) AS INTEGER) END) AS mean_seconds
                FROM recovery_runs WHERE stack=? AND vpc=?""", (stack, vpc)).fetchone()  # recovery_runs 테이블에서 조회한다
        return dict(row)  # dict 호출 결과를 반환한다

    def recovery_events(self, run_id):  # 실행 ID를 받아 배포 작업 큐의 recovery_events 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            return [dict(row) for row in connection.execute(  # 배포 작업 큐 처리 결과를 호출부에 반환한다
                "SELECT at, code FROM recovery_events WHERE run_id=? ORDER BY rowid", (run_id,))]  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다

    def manual_demo_request(self, stack, vpc, instance, demo_id):  # 스택, VPC를 받아 배포 작업 큐의 manual_demo_request 작업을 처리한다
        # Only a request explicitly linked at submission can extend observation.
        with self.transaction() as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 조회한 행, DB, 생성 시각을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
            rows = db.execute("""SELECT created_at, evidence FROM recovery_runs
                WHERE stack=? AND vpc=? AND instance_id=? AND action='start_ec2'
                AND trigger_kind='manual' ORDER BY rowid DESC""", (stack, vpc, instance))  # 계기 유형 조건에 맞는 행을 가려낸다
            for row in rows:  # 배포 작업 큐에서 행을 하나씩 처리한다
                evidence = json.loads(row["evidence"])  # JSON을 해석해 판정 근거를 얻는다
                if evidence.get("origin") == "simulation" and evidence.get("drill_id") == demo_id:  # 출처 값이 비교 기준과 일치하는지 확인한다
                    return datetime.fromisoformat(row["created_at"])  # fromisoformat 호출 결과를 반환한다
        return None  # 배포 작업 큐 결과가 없음을 반환한다

    def recent_recovery(self, stack, instance_id=None, *, vpc=None):  # 스택, 인스턴스 ID를 받아 배포 작업 큐의 recent_recovery 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            # 본문 1행 · 조회한 행, 연결, 복구 실행 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, 인스턴스 ID, VPC 조건에 맞는 행을 가려낸다
            rows = connection.execute("""SELECT * FROM recovery_runs
                WHERE stack=? AND (? IS NULL OR instance_id=?) AND (? IS NULL OR vpc=?)
                ORDER BY rowid DESC LIMIT 12""", (stack, instance_id, instance_id, vpc, vpc)).fetchall()  # 배포 작업 큐에서 조회 결과의 정렬 순서를 정한다
        return [dict(row) for row in rows]  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def _recovery_replay(connection, stack, request, instance_id, action):  # 연결, 스택을 받아 배포 작업 큐의 _recovery_replay 작업을 처리한다
        row = connection.execute("SELECT * FROM recovery_runs WHERE stack=? AND request=?",  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                                 (stack, request)).fetchone()  # 스택을 _recovery_replay 처리에 사용한다
        if row and (row["instance_id"], row["action"]) != (instance_id, action):  # 인스턴스 ID 값이 비교 기준과 일치하는지 확인한다
            raise WorkflowError("idempotency_conflict")  # 배포 작업 큐 처리를 중단하고 idempotency_conflict 오류를 알린다
        return dict(row) if row else None  # dict 호출 결과를 반환한다

    def recovery_replay(self, stack, request, instance_id, action):  # 스택, 요청을 받아 배포 작업 큐의 recovery_replay 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            return self._recovery_replay(connection, stack, request, instance_id, action)  # _recovery_replay 호출 결과를 반환한다

    def submit_recovery(self, stack, request, instance_id, action, *, account, vpc, role, state_digest, targets, evidence,  # 배포 작업 큐에서 복구를 접수한다
                        policy_revision=None):  # 배포 작업 큐의 정책 리비전을 정한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            if prior := self._recovery_replay(connection, stack, request, instance_id, action):  # prior 조건에 따라 배포 작업 큐 처리를 나눈다
                return prior  # prior을 호출부에 반환한다
            if self._recovery_busy(connection, stack) or connection.execute(  # self._recovery_busy 조건에 따라 배포 작업 큐 처리를 나눈다
                "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued', 'running')", (stack,),  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            ).fetchone():  # fetchone를 submit_recovery 처리에 사용한다
                raise WorkflowError("deployment_busy")  # 배포 작업 큐 처리를 중단하고 deployment_busy 오류를 알린다
            # 본문 1행 · 연결, 복구 실행 목록, 계정을 배포 작업 큐 본문에 포함한다
            if connection.execute("""SELECT 1 FROM recovery_runs WHERE account=? AND vpc=? AND instance_id=?
                AND status IN ('queued', 'auto_queued', 'running')""", (account, vpc, instance_id)).fetchone():  # 상태 조건에 맞는 행을 가려낸다
                raise WorkflowError("deployment_busy")  # 배포 작업 큐 처리를 중단하고 deployment_busy 오류를 알린다
            trigger, status = "manual", "queued"  # 계기, 상태를 결과에서 나누어 받는다
            if policy_revision is not None:  # 정책 리비전 값이 있는지 확인한다
                # Older workers only claim 'queued' jobs during a rolling update or rollback.
                trigger, status = "automatic", "auto_queued"  # 계기, 상태를 결과에서 나누어 받는다
                # 본문 1행 · 연결, 복구 정책 목록을 배포 작업 큐 본문에 포함한다
                if not connection.execute("""SELECT 1 FROM recovery_policies WHERE stack=? AND vpc=? AND instance_id=?
                    AND auto_restart=1 AND maintenance=0 AND revision=?""",  # 자동 재시작, maintenance, 리비전 조건에 맞는 행을 가려낸다
                                          (stack, vpc, instance_id, policy_revision)).fetchone():  # 스택을 submit_recovery 처리에 사용한다
                    raise WorkflowError("auto_policy_changed")  # 배포 작업 큐 처리를 중단하고 auto_policy_changed 오류를 알린다
                current = datetime.now(UTC)  # 현재 시점을 현재 값으로 기록한다
                # 본문 1행 · 개수, 마지막을 결과에서 나누어 받는다
                # 본문 2행 · 계정, VPC, 인스턴스 ID 조건에 맞는 행을 가려낸다
                count, last = connection.execute("""SELECT COUNT(*), MAX(created_at) FROM recovery_runs
                    WHERE account=? AND vpc=? AND instance_id=? AND trigger_kind='automatic'
                    AND action <> 'start_ec2' AND created_at>=?""",  # 작업, 생성 시각 조건에 맞는 행을 가려낸다
                                                 (account, vpc, instance_id, (current - AUTO_RECOVERY_WINDOW).isoformat())).fetchone()  # 계정을 submit_recovery 처리에 사용한다
                if count >= AUTO_RECOVERY_LIMIT or (last and last > (current - AUTO_RECOVERY_COOLDOWN).isoformat()):  # 개수 조건에 따라 배포 작업 큐 처리를 나눈다
                    raise WorkflowError("auto_cooldown")  # 배포 작업 큐 처리를 중단하고 auto_cooldown 오류를 알린다
            run_id, timestamp = str(uuid4()), now()  # 실행 ID, 기록 시각을 결과에서 나누어 받는다
            if action != "start_ec2":  # 작업 값이 비교 기준과 일치하는지 확인한다
                # 본문 1행 · 훈련, 연결, 복구 훈련 목록을 배포 작업 큐 본문에 포함한다
                # 본문 2행 · 인스턴스 ID, 계정, 역할 조건에 맞는 행을 가려낸다
                drill = connection.execute("""SELECT * FROM recovery_drills WHERE stack=? AND vpc=?
                    AND instance_id=? AND account=? AND role=? AND incident_at IS NOT NULL
                    AND status='waiting' ORDER BY rowid DESC LIMIT 1""", (stack, vpc, instance_id, account, role)).fetchone()  # 상태 조건에 맞는 행을 가려낸다
                if drill:  # 훈련 조건에 따라 배포 작업 큐 처리를 나눈다
                    evidence = dict(evidence, drill_id=drill["run_id"], incident_at=drill["incident_at"],  # 배포 작업 큐의 판정 근거를 정한다
                                    origin="simulation" if drill["kind"] == "fault" else "maintenance")  # 출처 값을 결정할 조건을 비교한다
                    if drill["kind"] == "fault":  # 유형 값이 비교 기준과 일치하는지 확인한다
                        # Preserve the stop evidence after the drill leaves the recent history window.
                        evidence["drill_requested_at"] = drill["created_at"]  # 판정 근거에 키별 값을 기록한다
                        evidence["service_stop_confirmed"] = any(  # 판정 근거에 키별 값을 기록한다
                            sample.get("at") == drill["incident_at"] and sample.get("service") is False  # 배포 작업 큐에서 get을 호출한다
                            for sample in json.loads(drill["samples"]) if isinstance(sample, dict)  # 배포 작업 큐에서 측정값을 하나씩 처리한다
                        )  # submit_recovery의 인수 구성을 마친다
                    connection.execute("UPDATE recovery_drills SET recovery_id=? WHERE run_id=?",  # recovery_drills 갱신할 행을 지정한다
                                       (run_id, drill["run_id"]))  # 실행 ID를 submit_recovery 처리에 사용한다
            # 본문 1행 · 연결, 복구 실행 목록, 실행 ID를 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 역할, 작업, 상태를 배포 작업 큐 본문에 포함한다
            connection.execute("""INSERT INTO recovery_runs (run_id, stack, request, account, vpc, instance_id,
                role, action, status, state_digest, targets, evidence, created_at, updated_at, code, trigger_kind, policy_revision)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?)""",  # 배포 작업 큐에서 열 순서에 맞춰 저장할 값을 바인딩한다
                               (run_id, stack, request, account, vpc, instance_id, role, action, status, state_digest,  # 실행 ID를 submit_recovery 처리에 사용한다
                                encode(targets), encode(evidence), timestamp, timestamp, trigger, policy_revision))  # 배포 작업 큐에서 encode를 호출한다
            return dict(connection.execute("SELECT * FROM recovery_runs WHERE run_id=?", (run_id,)).fetchone())  # dict 호출 결과를 반환한다

    def claim_recovery(self, stack):  # 배포 작업 큐에서 복구를 가져온다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            # 본문 1행 · 행, 연결, 복구 실행 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, 상태 조건에 맞는 행을 가려낸다
            row = connection.execute("""SELECT * FROM recovery_runs WHERE stack=? AND status IN ('queued', 'auto_queued')
                AND NOT EXISTS (SELECT 1 FROM recovery_runs WHERE stack=? AND status='running')
                ORDER BY rowid LIMIT 1""", (stack, stack)).fetchone()  # 배포 작업 큐에서 조회 결과의 정렬 순서를 정한다
            if row is None:  # 행 값이 있는지 확인한다
                return None  # 배포 작업 큐 결과가 없음을 반환한다
            # 본문 1행 · 연결, 복구 실행 목록, 상태를 배포 작업 큐 본문에 포함한다
            connection.execute("""UPDATE recovery_runs SET status='running', code='preflight', updated_at=?
                WHERE run_id=?""", (now(), row["run_id"]))  # 실행 ID 조건에 맞는 행을 가려낸다
            return dict(row)  # dict 호출 결과를 반환한다

    def record_recovery(self, run_id, code, status="running"):  # 배포 작업 큐에서 복구를 기록한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 연결, 복구 실행 목록, 코드를 배포 작업 큐 본문에 포함한다
            connection.execute("""UPDATE recovery_runs SET code=?, status=?, updated_at=?
                WHERE run_id=? AND status='running'""", (code, status, now(), run_id))  # 실행 ID, 상태 조건에 맞는 행을 가려낸다
            if status == "succeeded":  # 상태 값이 비교 기준과 일치하는지 확인한다
                # 본문 1행 · 연결, 복구 훈련 목록, 상태를 배포 작업 큐 본문에 포함한다
                # 본문 2행 · 복구 ID, 상태 조건에 맞는 행을 가려낸다
                connection.execute("""UPDATE recovery_drills SET status='recovered',updated_at=?
                    WHERE recovery_id=? AND status='waiting' AND EXISTS (
                    SELECT 1 FROM recovery_runs WHERE run_id=? AND status='succeeded')""", (now(), run_id, run_id))  # 배포 작업 큐에 필요한 열과 조회 대상을 정한다



class DeploymentStore(_DrillRecords, _RecoveryRecords):  # 배포 작업 큐 관련 데이터와 동작을 DeploymentStore 클래스에 모은다
    """호스트 워커와 API가 같은 SQLite 트랜잭션 경계를 사용한다."""  # 배포 작업 큐 모듈의 책임을 문서화한다

    def __init__(self, directory):  # 배포 작업 큐 객체의 초기 상태와 사용할 자원을 설정한다
        self.path = Path(directory) / "workspace.sqlite3"  # Path 호출 결과를 경로 값으로 사용한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · ID, 스택, 요청을 저장할 열을 정의한다
            # 본문 3행 · 리비전, retry_of, 상태를 저장할 열을 정의한다
            # 본문 4행 · 시작, 수정, 이벤트 목록을 저장할 열을 정의한다
            # 본문 5행 · VPC, vpn, 원본 유형을 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS deployments (
                id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL,
                revision TEXT NOT NULL, retry_of TEXT, status TEXT NOT NULL,
                started TEXT NOT NULL, updated TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]',
                vpc TEXT, vpn TEXT, source_kind TEXT NOT NULL DEFAULT 'approved', UNIQUE(stack, request)
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(deployments)")}  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
            if "source_kind" not in columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE deployments ADD COLUMN source_kind TEXT NOT NULL DEFAULT 'approved'")  # deployments 테이블 구조를 맞춘다
            if "action" not in columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE deployments ADD COLUMN action TEXT NOT NULL DEFAULT 'start'")  # deployments 테이블 구조를 맞춘다
            if "state_digest" not in columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE deployments ADD COLUMN state_digest TEXT")  # deployments 테이블 구조를 맞춘다
            if "source_files" not in columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE deployments ADD COLUMN source_files TEXT")  # deployments 테이블 구조를 맞춘다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · sequence, confirmed_at, 릴리스를 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS console_releases (
                sequence INTEGER PRIMARY KEY, confirmed_at TEXT NOT NULL, release TEXT NOT NULL
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 스택, VPC, 역할을 저장할 열을 정의한다
            # 본문 3행 · 사용 여부, 버전을 저장할 열을 정의한다
            # 본문 4행 · 현재, 이전, 최근을 저장할 열을 정의한다
            # 본문 5행 · 사유를 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS app_releases (
                stack TEXT NOT NULL, vpc TEXT NOT NULL, role TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0,
                current TEXT, previous TEXT, latest TEXT, attempted TEXT, checked TEXT,
                reason TEXT, PRIMARY KEY(stack,vpc,role)
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 연결, delivery_history를 배포 작업 큐 본문에 포함한다
            connection.execute("""CREATE INDEX IF NOT EXISTS delivery_history
                ON deployments(stack, vpc, source_kind, started DESC)""")  # 배포 작업 큐에서 인덱스나 조인의 기준 열을 정한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 스택, 상태 파일 해시, 관측 시각을 저장할 열을 정의한다
            # 본문 3행 · VPC, 상태, 코드를 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS service_observations (
                stack TEXT PRIMARY KEY, state_digest TEXT NOT NULL, observed_at TEXT NOT NULL,
                vpc TEXT, state TEXT NOT NULL, code TEXT NOT NULL
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 실행 ID, 스택, 요청을 저장할 열을 정의한다
            # 본문 3행 · 계정, VPC, 인스턴스 ID를 저장할 열을 정의한다
            # 본문 4행 · 역할, 작업, 상태를 저장할 열을 정의한다
            # 본문 5행 · 상태 파일 해시, 대상 목록, 판정 근거를 저장할 열을 정의한다
            # 본문 6행 · 생성 시각, 수정 시각, 코드를 저장할 열을 정의한다
            # 본문 7행 · 배포 작업 큐에서 같은 값의 중복 저장을 막는다
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_runs (
                run_id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL,
                account TEXT NOT NULL, vpc TEXT NOT NULL, instance_id TEXT NOT NULL,
                role TEXT NOT NULL, action TEXT NOT NULL, status TEXT NOT NULL,
                state_digest TEXT NOT NULL, targets TEXT NOT NULL, evidence TEXT NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, code TEXT NOT NULL,
                UNIQUE(stack, request)
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 연결, 복구 실행 목록 스택을 배포 작업 큐 본문에 포함한다
            connection.execute("""CREATE INDEX IF NOT EXISTS recovery_runs_stack
                ON recovery_runs(stack, created_at DESC)""")  # 배포 작업 큐에서 인덱스나 조인의 기준 열을 정한다
            recovery_columns = {row["name"] for row in connection.execute("PRAGMA table_info(recovery_runs)")}  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
            if "trigger_kind" not in recovery_columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE recovery_runs ADD COLUMN trigger_kind TEXT NOT NULL DEFAULT 'manual'")  # recovery_runs 테이블 구조를 맞춘다
            if "policy_revision" not in recovery_columns:  # 배포 작업 큐 조건이 성립하지 않는 경우를 처리한다
                connection.execute("ALTER TABLE recovery_runs ADD COLUMN policy_revision INTEGER")  # recovery_runs 테이블 구조를 맞춘다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 실행 ID, 시각, 코드를 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_events (
                run_id TEXT NOT NULL, at TEXT NOT NULL, code TEXT NOT NULL
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            connection.execute("""CREATE INDEX IF NOT EXISTS recovery_event_run ON recovery_events(run_id)""")  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · 연결, recovery_event_insert, 복구 실행 목록을 배포 작업 큐 본문에 포함한다
            connection.execute("""CREATE TRIGGER IF NOT EXISTS recovery_event_insert AFTER INSERT ON recovery_runs
                BEGIN INSERT INTO recovery_events VALUES (NEW.run_id, NEW.created_at, NEW.code); END""")  # 복구 이벤트 목록, 실행 ID, 생성 시각을 배포 작업 큐 본문에 포함한다
            # 본문 1행 · 연결, 복구 이벤트 변경, 코드를 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 코드를 배포 작업 큐 본문에 포함한다
            connection.execute("""CREATE TRIGGER IF NOT EXISTS recovery_event_change AFTER UPDATE OF code ON recovery_runs
                WHEN NEW.code <> OLD.code
                BEGIN INSERT INTO recovery_events VALUES (NEW.run_id, NEW.updated_at, NEW.code); END""")  # 복구 이벤트 목록, 실행 ID, 수정 시각을 배포 작업 큐 본문에 포함한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 스택, 관측 시각을 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 스택, 관측 시각을 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS auto_recovery_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 스택, VPC, 인스턴스 ID를 저장할 열을 정의한다
            # 본문 3행 · 자동 재시작, maintenance, 리비전을 저장할 열을 정의한다
            # 본문 4행 · 배포 작업 큐에서 한 행을 식별할 기본 키를 정한다
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_policies (
                stack TEXT NOT NULL, vpc TEXT NOT NULL, instance_id TEXT NOT NULL,
                auto_restart INTEGER NOT NULL, maintenance INTEGER NOT NULL, revision INTEGER NOT NULL,
                PRIMARY KEY (stack, vpc, instance_id)
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다

            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            # 본문 2행 · 실행 ID, 스택, 요청을 저장할 열을 정의한다
            # 본문 3행 · 인스턴스 ID, 계정, 역할을 저장할 열을 정의한다
            # 본문 4행 · 대상 목록, 설정, 이름을 저장할 열을 정의한다
            # 본문 5행 · 상태, 생성 시각, 수정 시각을 저장할 열을 정의한다
            # 본문 6행 · 측정값 목록, stop을 저장할 열을 정의한다
            # 본문 7행 · 사고 시각, 복구 ID, 코드를 저장할 열을 정의한다
            connection.execute("""CREATE TABLE IF NOT EXISTS recovery_drills (
                run_id TEXT PRIMARY KEY, stack TEXT NOT NULL, request TEXT NOT NULL, vpc TEXT NOT NULL,
                instance_id TEXT NOT NULL, account TEXT NOT NULL, role TEXT NOT NULL, state_digest TEXT NOT NULL,
                targets TEXT NOT NULL, settings TEXT NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                samples TEXT NOT NULL DEFAULT '[]', stop INTEGER NOT NULL DEFAULT 0,
                incident_at TEXT, recovery_id TEXT, code TEXT NOT NULL DEFAULT 'queued', UNIQUE(stack, request)
            )""")  # 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 1행 · 연결, 훈련 목록 범위를 배포 작업 큐 본문에 포함한다
            connection.execute("""CREATE INDEX IF NOT EXISTS drills_scope
                ON recovery_drills(stack,vpc,instance_id,status)""")  # 배포 작업 큐에서 인덱스나 조인의 기준 열을 정한다
            # 본문 1행 · 배포 작업 큐 테이블을 초기화한다
            connection.execute("""CREATE TABLE IF NOT EXISTS drill_workers (
                stack TEXT PRIMARY KEY, observed_at TEXT NOT NULL)""")  # 스택, 관측 시각을 저장할 열을 정의한다

    @contextmanager  # 작업 전후의 자원 관리를 한 곳에서 처리한다
    def transaction(self, write=False):  # 배포 작업 큐에서 DB 작업에 사용할 트랜잭션의 범위를 관리한다
        with closing(sqlite3.connect(self.path, timeout=10)) as connection, connection:  # 배포 작업 큐 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.row_factory = sqlite3.Row  # 배포 작업 큐의 connection.row_factory를 정한다
            if write:  # write 조건에 따라 배포 작업 큐 처리를 나눈다
                connection.execute("BEGIN IMMEDIATE")  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
            yield connection  # 배포 작업 큐 결과를 하나씩 넘기고 다음 호출을 기다린다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def response(row):  # 행을 받아 배포 작업 큐의 response 작업을 처리한다
        if row is None:  # 행 값이 있는지 확인한다
            raise WorkflowError("deployment_not_found")  # 배포 작업 큐 처리를 중단하고 deployment_not_found 오류를 알린다
        return {  # 배포 작업 큐 처리 결과를 호출부에 반환한다
            "stack_id": row["stack"], "run_id": row["id"], "source_revision": row["revision"],  # 스택 ID 항목에 대응하는 값을 지정한다
            "source_kind": row["source_kind"], "retry_of": row["retry_of"], "status": row["status"],  # 원본 유형 항목에 대응하는 값을 지정한다
            "action": row["action"],  # 작업 항목에 대응하는 값을 지정한다
            "created_at": row["started"], "updated_at": row["updated"], "vpc_id": row["vpc"],  # 생성 시각 항목에 대응하는 값을 지정한다
            "vpn_endpoint_id": row["vpn"], "events": json.loads(row["events"]),  # vpn_endpoint_id 항목에 대응하는 값을 지정한다
        }  # response의 처리 범위를 닫는다

    def replay(self, stack, request, retry_of, action):  # 배포 작업 큐에서 같은 요청의 기존 실행 결과를 찾는다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND request=?", (stack, request)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
        if row:  # 행 조건에 따라 배포 작업 큐 처리를 나눈다
            if (retry_of, action) != (row["retry_of"], row["action"]):  # retry_of 값이 비교 기준과 일치하는지 확인한다
                raise WorkflowError("idempotency_conflict")  # 배포 작업 큐 처리를 중단하고 idempotency_conflict 오류를 알린다
            return self.response(row)  # response 호출 결과를 반환한다

    def active(self, stack):  # 배포 작업 큐에서 진행 중인 작업이 있는지 확인한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND status IN (?, ?)",  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                                     (stack, *RUNNING)).fetchone()  # 스택을 active 처리에 사용한다
        return self.response(row) if row else None  # response 호출 결과를 반환한다

    def has_successful_start(self, stack, excluding):  # 배포 작업 큐에서 successful_start 조건을 확인한다
        # A completed start can have created database credentials. A stop cannot.
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute(  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
                "SELECT 1 FROM deployments WHERE stack=? AND id<>? AND action='start' AND status='succeeded' LIMIT 1",  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                (stack, excluding),  # 스택을 has_successful_start 처리에 사용한다
            ).fetchone()  # fetchone를 has_successful_start 처리에 사용한다
        return row is not None  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def observation(self, stack):  # 스택을 받아 배포 작업 큐의 observation 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute("SELECT * FROM service_observations WHERE stack=?", (stack,)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
        return dict(row) if row else None  # dict 호출 결과를 반환한다

    def record_console_release(self, version, manifest):  # 배포 작업 큐에서 console_release를 기록한다
        data = encode(public_release(version, manifest))  # encode 호출 결과를 데이터 값으로 사용한다
        with self.transaction(write=True) as db:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            last = db.execute("SELECT release FROM console_releases ORDER BY sequence DESC LIMIT 1").fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if last and last["release"] == data:  # 릴리스 값이 비교 기준과 일치하는지 확인한다
                return  # 배포 작업 큐 처리를 여기서 끝낸다
            db.execute("INSERT INTO console_releases(confirmed_at,release) VALUES (?,?)", (now(), data))  # console_releases 기록을 추가한다
            db.execute("DELETE FROM console_releases WHERE sequence <= (SELECT max(sequence)-20 FROM console_releases)")  # console_releases 삭제할 행을 지정한다

    def observe(self, stack, state_digest, vpc, state, code):  # 스택, 상태 파일 해시를 받아 배포 작업 큐의 observe 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 연결, 서비스 관측 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 스택, 상태 파일 해시, 관측 시각을 배포 작업 큐 본문에 포함한다
            # 본문 3행 · 배포 작업 큐에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            connection.execute("""INSERT INTO service_observations
                (stack, state_digest, observed_at, vpc, state, code) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(stack) DO UPDATE SET state_digest=excluded.state_digest,
                observed_at=excluded.observed_at, vpc=excluded.vpc, state=excluded.state, code=excluded.code""",  # 관측 시각, VPC, 상태를 배포 작업 큐 본문에 포함한다
                               (stack, state_digest, now(), vpc, state, code))  # 스택을 observe 처리에 사용한다
            # 정상 가동을 확인한 VPC에서만 기본 정책을 만든다. 수동 해제와 롤백은 유지한다.
            if vpc and state == "running" and code == "services_observed":  # VPC 값이 비교 기준과 일치하는지 확인한다
                # 본문 1행 · 연결, app_releases, 스택을 배포 작업 큐 본문에 포함한다
                connection.executemany("""INSERT INTO app_releases (stack,vpc,role,enabled)
                    VALUES (?,?,?,1) ON CONFLICT(stack,vpc,role) DO NOTHING""",  # 배포 작업 큐에서 열 순서에 맞춰 저장할 값을 바인딩한다
                    [(stack, vpc, "web"), (stack, vpc, "api")])  # 스택을 observe 처리에 사용한다

    def submit(self, stack, request, revision, retry_of, action="start", state_digest=None, *, source_files=None):  # 스택, 요청을 받아 배포 작업 큐의 submit 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute("SELECT * FROM deployments WHERE stack=? AND request=?", (stack, request)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if row:  # 행 조건에 따라 배포 작업 큐 처리를 나눈다
                if (retry_of, action) != (row["retry_of"], row["action"]):  # retry_of 값이 비교 기준과 일치하는지 확인한다
                    raise WorkflowError("idempotency_conflict")  # 배포 작업 큐 처리를 중단하고 idempotency_conflict 오류를 알린다
                return self.response(row)  # response 호출 결과를 반환한다
            if retry_of:  # retry_of 조건에 따라 배포 작업 큐 처리를 나눈다
                prior = connection.execute(  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
                    "SELECT status, action FROM deployments WHERE stack=? AND id=?", (stack, retry_of)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                if not prior or (prior["status"], prior["action"]) != ("failed", action):  # 상태 값이 비교 기준과 일치하는지 확인한다
                    raise WorkflowError("invalid_retry")  # 배포 작업 큐 처리를 중단하고 invalid_retry 오류를 알린다
            current = connection.execute(  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
                "SELECT id FROM deployments WHERE stack=? AND status IN (?, ?)", (stack, *RUNNING)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            self._expire_recovery(connection)  # 배포 작업 큐에서 _expire_recovery를 호출한다
            if current or self._recovery_busy(connection, stack):  # 현재 조건에 따라 배포 작업 큐 처리를 나눈다
                raise WorkflowError("deployment_busy")  # 배포 작업 큐 처리를 중단하고 deployment_busy 오류를 알린다
            timestamp = now()  # now 호출 결과를 기록 시각 값으로 사용한다
            ident = str(uuid4())  # 배포 작업 큐의 ident을 정한다
            source_kind = "worktree" if source_files is not None else "release"  # 원본 유형 값을 결정할 조건을 비교한다
            # 본문 1행 · 연결, 배포 목록을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · ID, 스택, 요청을 배포 작업 큐 본문에 포함한다
            connection.execute("""INSERT INTO deployments
                (id, stack, request, revision, retry_of, status, started, updated, source_kind, action, state_digest, source_files)
                VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)""",  # 배포 작업 큐에서 열 순서에 맞춰 저장할 값을 바인딩한다
                (ident, stack, request, revision, retry_of, timestamp, timestamp, source_kind, action,  # ident을 submit 처리에 사용한다
                 state_digest, encode(source_files) if source_files is not None else None))  # 상태 파일 해시를 관련 항목에 포함한다
            connection.execute("DELETE FROM service_observations WHERE stack=?", (stack,))  # service_observations 삭제할 행을 지정한다
            row = connection.execute("SELECT * FROM deployments WHERE id=?", (ident,)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
        return self.response(row)  # response 호출 결과를 반환한다

    def deployments(self, stack, run_id=None):  # 스택, 실행 ID를 받아 배포 작업 큐의 deployments 작업을 처리한다
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            if run_id:  # 실행 ID 조건에 따라 배포 작업 큐 처리를 나눈다
                row = connection.execute("SELECT * FROM deployments WHERE stack=? AND id=?", (stack, run_id)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                return self.response(row)  # response 호출 결과를 반환한다
            rows = connection.execute("SELECT * FROM deployments WHERE stack=? AND source_kind!='app' ORDER BY rowid DESC LIMIT 20",  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
                                      (stack,)).fetchall()  # 스택을 deployments 처리에 사용한다
            return [self.response(row) for row in rows]  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def latest_deployment(self, stack):  # 스택을 받아 배포 작업 큐의 latest_deployment 작업을 처리한다
        # Count the same bounded history as deployments(), without reading older events
        # or the worktree snapshots. A single statement keeps both values consistent.
        with self.transaction() as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 행, 연결을 배포 작업 큐 본문에 포함한다
            # 본문 2행 · 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 3행 · 배포 작업 큐에 필요한 열과 조회 대상을 정한다
            # 본문 4행 · 배포 작업 큐 쿼리에 열이나 매개변수를 연결한다
            # 본문 5행 · 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            # 본문 6행 · VPC, 이벤트 목록, 개수를 배포 작업 큐 본문에 포함한다
            # 본문 7행 · deployments 테이블에서 조회한다
            row = connection.execute("""
                WITH recent AS (
                    SELECT rowid AS seq FROM deployments WHERE stack=? AND source_kind!='app' ORDER BY rowid DESC LIMIT 20
                )
                SELECT stack, id, revision, source_kind, retry_of, status, action, started, updated,
                       vpc, vpn, events, (SELECT count(*) FROM recent) - 1 AS previous_count
                FROM deployments WHERE rowid=(SELECT max(seq) FROM recent)
            """, (stack,)).fetchone()  # 스택을 배포 작업 큐 본문에 포함한다
        return ([self.response(row)], row["previous_count"]) if row else ([], 0)  # 배포 작업 큐 처리 결과를 호출부에 반환한다

    def claim_deployment(self, stack):  # 배포 작업 큐에서 배포를 가져온다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 행, 연결, 배포 목록을 배포 작업 큐 본문에 포함한다
            row = connection.execute("""SELECT * FROM deployments WHERE status='queued' AND stack=?
                                      ORDER BY rowid LIMIT 1""", (stack,)).fetchone()  # 배포 작업 큐에서 조회 결과의 정렬 순서를 정한다
            if row is None:  # 행 값이 있는지 확인한다
                return None  # 배포 작업 큐 결과가 없음을 반환한다
            connection.execute("UPDATE deployments SET status='running', updated=? WHERE id=?", (now(), row["id"]))  # deployments 갱신할 행을 지정한다
            claimed = connection.execute("SELECT * FROM deployments WHERE id=?", (row["id"],)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            run = {**self.response(claimed), "state_digest": claimed["state_digest"]}  # 배포 작업 큐의 실행을 정한다
            if claimed["source_files"] is not None:  # 원본 파일 목록 값이 있는지 확인한다
                run["source_files"] = json.loads(claimed["source_files"])  # 실행에 키별 값을 기록한다
            return run  # 실행을 호출부에 반환한다

    def record(self, ident, step, status, code, *, vpc=None, vpn=None, finished=None, recovery_nodes=(), backup=None):  # ident, 단계를 받아 배포 작업 큐의 record 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            row = connection.execute("SELECT * FROM deployments WHERE id=? AND status='running'", (ident,)).fetchone()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            if row is None:  # 행 값이 있는지 확인한다
                return  # 배포 작업 큐 처리를 여기서 끝낸다
            if finished and row["source_kind"] == "app":  # 원본 유형 값이 비교 기준과 일치하는지 확인한다
                scope = (row["stack"], row["vpc"], row["action"].removeprefix("update_"))  # 배포 작업 큐의 범위를 정한다
                if finished == "succeeded":  # 종료 값이 비교 기준과 일치하는지 확인한다
                    # 본문 1행 · 연결, app_releases, 이전을 배포 작업 큐 본문에 포함한다
                    connection.execute("""UPDATE app_releases SET previous=current, current=?, reason=NULL,
                        version=version+1 WHERE stack=? AND vpc=? AND role=?""", (row["revision"], *scope))  # 버전, 스택, VPC를 배포 작업 큐 본문에 포함한다
                else:  # 배포 작업 큐에서 앞 조건에 해당하지 않는 경우를 처리한다
                    # 본문 1행 · 연결, app_releases, 사유를 배포 작업 큐 본문에 포함한다
                    connection.execute("""UPDATE app_releases SET reason=?, version=version+1
                        WHERE stack=? AND vpc=? AND role=?""", (code, *scope))  # 스택, VPC, 역할 조건에 맞는 행을 가려낸다
            if finished == "succeeded" and row["action"] == "start" and row["vpc"]:  # succeeded 값이 비교 기준과 일치하는지 확인한다
                # A later deployment must respect each operator's opt-out and maintenance flag.
                # 본문 1행 · 연결, 복구 정책 목록을 배포 작업 큐 본문에 포함한다
                connection.executemany("""INSERT OR IGNORE INTO recovery_policies
                    (stack, vpc, instance_id, auto_restart, maintenance, revision) VALUES (?, ?, ?, 1, 0, 1)""",  # 스택, VPC, 인스턴스 ID를 배포 작업 큐 본문에 포함한다
                    [(row["stack"], row["vpc"], node) for node in recovery_nodes])  # 배포 작업 큐의 각 항목을 조건에 맞춰 변환한다
            events = json.loads(row["events"])  # JSON을 해석해 이벤트 목록을 얻는다
            observed = now()  # now 호출 결과를 관측 값으로 사용한다
            events.append({"seq": len(events) + 1, "step": step, "status": status, "code": code, "observed_at": observed,  # 이벤트 목록에 항목을 추가한다
                           **(backup or {})})  # 백업을 record 처리에 사용한다
            connection.execute(  # 배포 작업 큐의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · deployments 갱신할 행을 지정한다
                """UPDATE deployments SET events=?, updated=?, status=?, vpc=coalesce(?,vpc), vpn=coalesce(?,vpn),
                   source_files=CASE WHEN ? IS NULL THEN source_files END WHERE id=?""",  # 원본 파일 목록, ID를 배포 작업 큐 본문에 포함한다
                (encode(events), observed, finished or "running", vpc, vpn, finished, ident))  # encode를 record 처리에 사용한다

    def interrupted(self):  # 배포 작업 큐에서 interrupted 작업을 처리한다
        with self.transaction(write=True) as connection:  # 배포 작업 큐 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 연결, 복구 훈련 목록, 상태를 배포 작업 큐 본문에 포함한다
            connection.execute("""UPDATE recovery_drills SET status='verification_required',
                code='worker_interrupted',updated_at=? WHERE status='running'""", (now(),))  # 코드, worker_interrupted, 수정 시각을 배포 작업 큐 본문에 포함한다
            rows = connection.execute("SELECT id FROM deployments WHERE status='running'").fetchall()  # 배포 작업 큐 조회 결과에 포함할 열을 선택한다
            # 본문 1행 · 연결, 복구 실행 목록, 상태를 배포 작업 큐 본문에 포함한다
            connection.execute("""UPDATE recovery_runs SET status='verification_required',
                code='worker_interrupted', updated_at=? WHERE status='running'""", (now(),))  # 코드, worker_interrupted, 수정 시각을 배포 작업 큐 본문에 포함한다
        for row in rows:  # 배포 작업 큐에서 행을 하나씩 처리한다
            self.record(row["id"], "deployment", "failed", "worker_interrupted", finished="failed")  # 배포 작업 큐에서 record를 호출한다
