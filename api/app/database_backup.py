from contextlib import closing  # contextlib에서 closing을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

import boto3  # DB 백업에 필요한 boto3 모듈을 불러온다
import psycopg  # DB 백업에 필요한 psycopg 모듈을 불러온다
from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import AwareDatetime, BaseModel, Field  # pydantic에서 AwareDatetime 등 3개 이름을 가져온다

from .backup_timer import configured_calendar
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .db_cutover import CutoverError, RecoveryConfig  # db_cutover에서 CutoverError, RecoveryConfig을 가져온다
from .db_recovery import latest_backup  # db_recovery에서 latest_backup을 가져온다
from .stacks import StackConfig  # stacks에서 StackConfig을 가져온다
from .terraform_runs import TerraformRunStore  # terraform_runs에서 TerraformRunStore를 가져온다
from .terraform_topology import verified_dashboard_state  # terraform_topology에서 verified_dashboard_state를 가져온다


class BackupDestination(BaseModel):  # DB 백업 요청이나 응답에서 BackupDestination을 검증할 기준을 정한다
    bucket_name: str  # 버킷 이름 필드의 자료형을 지정한다
    region: str  # 리전 필드의 자료형을 지정한다
    configured_source_instance_id: str  # 설정 여부 원본 인스턴스 ID 필드의 자료형을 지정한다


class ObservedBackup(BaseModel):  # DB 백업 요청이나 응답에서 ObservedBackup을 검증할 기준을 정한다
    backup_id: str  # 백업 ID 필드의 자료형을 지정한다
    source_instance_id: str  # 원본 인스턴스 ID 필드의 자료형을 지정한다
    created_at: datetime | None  # 생성 시각 필드의 자료형을 지정한다
    observed_at: datetime  # 관측 시각 필드의 자료형을 지정한다
    evidence: Literal["s3_manifest"] = "s3_manifest"  # DB 백업의 판정 근거를 정한다


class BackupSchedule(BaseModel):  # DB 백업 요청이나 응답에서 BackupSchedule를 검증할 기준을 정한다
    status: Literal["active", "inactive"]  # 상태 필드의 자료형을 지정한다
    on_calendar: str | None = Field(default=None, min_length=1, max_length=160)  # on_calendar 필드의 허용값과 기본 동작을 지정한다
    enabled: bool  # 사용 여부 필드의 자료형을 지정한다
    next_run_at: AwareDatetime | None = None  # 다음 실행 시각 값이 아직 없음을 나타낸다
    observed_at: AwareDatetime  # 관측 시각 필드의 자료형을 지정한다


class BackupScheduleObservation(BackupSchedule):  # DB 백업 관련 데이터와 동작을 BackupScheduleObservation 클래스에 모은다
    vpc_id: str  # VPC ID 필드의 자료형을 지정한다
    source_instance_id: str  # 원본 인스턴스 ID 필드의 자료형을 지정한다


class DatabaseBackup(BaseModel):  # DB 백업 요청이나 응답에서 DatabaseBackup을 검증할 기준을 정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    status: Literal["verified", "no_backup", "not_configured", "unavailable"]  # 상태 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    destination: BackupDestination | None = None  # destination 값이 아직 없음을 나타낸다
    latest_backup: ObservedBackup | None = None  # 최근 백업 값이 아직 없음을 나타낸다
    configured_on_calendar: str | None = None  # 타이머 관측이 없을 때만 사용하는 Ansible 설정
    schedule: BackupSchedule | None = None  # 일정 값이 아직 없음을 나타낸다


def read_backup_schedule(stack: StackConfig, backup: RecoveryConfig,
                         enrolled_sources: set[str] | None = None) -> BackupSchedule | None:  # DB 백업에서 백업 일정을 읽는다
    if stack.database_backup_schedule_file is None:  # stack.database_backup_schedule_file 값이 있는지 확인한다
        return None  # DB 백업 결과가 없음을 반환한다
    try:  # DB 백업 작업 중 발생할 예외를 이 범위에서 처리한다
        with stack.database_backup_schedule_file.open("rb") as record:  # DB 백업 처리 후 자원을 정리할 수 있게 범위를 정한다
            observed = BackupScheduleObservation.model_validate_json(record.read(4096))  # model_validate_json 호출 결과를 관측 값으로 사용한다
    except (OSError, ValueError):  # DB 백업에서 OSError, ValueError을 받아 처리한다
        return None  # DB 백업 결과가 없음을 반환한다
    if observed.vpc_id != backup.vpc_id or observed.source_instance_id not in (enrolled_sources or {backup.primary_id}):  # DB 백업의 VPC 식별자 조건을 검사한다
        return None  # DB 백업 결과가 없음을 반환한다
    return BackupSchedule.model_validate(observed.model_dump(exclude={"vpc_id", "source_instance_id"}))  # model_validate 호출 결과를 반환한다


def read_database_backup(stack: StackConfig) -> DatabaseBackup:  # DB 백업에서 데이터베이스 백업을 읽는다
    verified = verified_dashboard_state(stack)  # verified_dashboard_state 호출 결과를 verified 값으로 사용한다
    result = DatabaseBackup(stack_id=stack.stack_id, status="unavailable")  # DatabaseBackup 호출 결과를 결과 값으로 사용한다
    if verified is None:  # verified 값이 있는지 확인한다
        return result  # 결과를 호출부에 반환한다
    _, state = verified  # _, 상태를 결과에서 나누어 받는다
    settings = state.get("outputs", {}).get("database_recovery", {}).get("value")  # 출력값 항목을 읽어 설정 값으로 사용한다
    if not settings:  # 설정 조건이 성립하지 않는 경우를 처리한다
        result.status = "not_configured"  # DB 백업의 result.status을 정한다
        return result  # 결과를 호출부에 반환한다

    try:  # DB 백업 작업 중 발생할 예외를 이 범위에서 처리한다
        backup = RecoveryConfig.model_validate(settings)  # model_validate 호출 결과를 백업 값으로 사용한다
    except ValueError:  # DB 백업에서 ValueError을 받아 처리한다
        return result  # 결과를 호출부에 반환한다
    if stack.project != backup.backup_project or stack.region != backup.backup_region or not backup.vpc_id:  # DB 백업의 VPC 식별자 조건을 검사한다
        return result  # 결과를 호출부에 반환한다
    managed_ids = {  # DB 백업의 관리 대상 ID 목록을 정한다
        (resource["type"], item["attributes"]["id"])  # 리소스를 read_database_backup 처리에 사용한다
        for resource in state["resources"]  # DB 백업에서 리소스를 하나씩 처리한다
        if resource["mode"] == "managed" and resource["type"] in {"aws_vpc", "aws_instance", "aws_s3_bucket"}  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        for item in resource["instances"] if not item.get("deposed") and item["attributes"].get("id")  # DB 백업에서 항목을 하나씩 처리한다
    }  # read_database_backup의 처리 범위를 닫는다
    retained = state["outputs"].get("retained_database_backup_bucket", {}).get("value")  # 출력값 항목을 읽어 retained 값으로 사용한다
    linked = ("aws_s3_bucket", backup.backup_bucket) in managed_ids or retained == backup.backup_bucket  # linked 값을 결정할 조건을 비교한다
    if not {("aws_vpc", backup.vpc_id), ("aws_instance", backup.primary_id)} <= managed_ids:  # DB 백업의 VPC 식별자 조건을 검사한다
        if not linked:  # linked 조건이 성립하지 않는 경우를 처리한다
            result.status = "not_configured"  # DB 백업의 result.status을 정한다
        return result  # 결과를 호출부에 반환한다
    if not linked:  # linked 조건이 성립하지 않는 경우를 처리한다
        # A failed destroy can detach the bucket while both the VPC and DB are still managed.
        try:  # DB 백업 작업 중 발생할 예외를 이 범위에서 처리한다
            preserved = (not retained and backup.backup_bucket in  # preserved 값을 결정할 조건을 비교한다
                         TerraformRunStore(database_dsn()).retained_backup_buckets(stack.stack_id, incomplete_only=True))  # DB 백업에서 TerraformRunStore를 호출한다
        except (psycopg.Error, ValueError):  # DB 백업에서 Error, ValueError을 받아 처리한다
            return result  # 결과를 호출부에 반환한다
        if not preserved:  # preserved 조건이 성립하지 않는 경우를 처리한다
            result.status = "not_configured"  # DB 백업의 result.status을 정한다
            return result  # 결과를 호출부에 반환한다
    result.vpc_id = backup.vpc_id  # DB 백업의 result.vpc_id를 정한다
    result.destination = BackupDestination(bucket_name=backup.backup_bucket, region=backup.backup_region,  # BackupDestination 호출 결과를 result.destination 값으로 사용한다
                                           configured_source_instance_id=backup.primary_id)  # DB 백업의 설정 여부 원본 인스턴스 ID를 정한다
    instances = state.get("outputs", {}).get("instances", {}).get("value") or {}  # 출력값 항목을 읽어 인스턴스 목록 값으로 사용한다
    enrolled_sources = {backup.primary_id}  # DB 백업의 enrolled_sources을 정한다
    for instance in instances.values():  # DB 백업에서 인스턴스를 하나씩 처리한다
        if instance.get("role") == "db_standby" and ("aws_instance", instance.get("id")) in managed_ids:  # 역할 값이 비교 기준과 일치하는지 확인한다
            enrolled_sources.add(instance["id"])  # enrolled_sources에 항목을 추가한다

    # 승격된 Standby의 타이머도 같은 VPC와 검증된 DB 인스턴스에 한해 인정한다.
    result.schedule = read_backup_schedule(stack, backup, enrolled_sources)
    if result.schedule is None:
        result.configured_on_calendar = configured_calendar(stack, backup.vpc_id)

    try:
        s3 = boto3.client("s3", region_name=backup.backup_region, config=Config(  # client 호출 결과를 S3 값으로 사용한다
            connect_timeout=3, read_timeout=5, retries={"mode": "standard", "total_max_attempts": 2},  # DB 백업의 connect_timeout을 정한다
        ))  # read_database_backup의 인수 구성을 마친다
        with closing(s3):  # DB 백업 처리 후 자원을 정리할 수 있게 범위를 정한다
            observed = latest_backup(s3, backup, enrolled_sources=enrolled_sources)  # latest_backup 호출 결과를 관측 값으로 사용한다
    except CutoverError:  # DB 백업에서 CutoverError을 받아 처리한다
        result.status = "no_backup"  # DB 백업의 result.status을 정한다
        return result  # 결과를 호출부에 반환한다
    except (BotoCoreError, ClientError, ValueError):  # DB 백업에서 BotoCoreError, ClientError, ValueError을 받아 처리한다
        return result  # 결과를 호출부에 반환한다

    result.status = "verified"  # DB 백업의 result.status을 정한다
    result.latest_backup = ObservedBackup(backup_id=observed.backup_id, source_instance_id=observed.source_instance_id,  # ObservedBackup 호출 결과를 result.latest_backup 값으로 사용한다
                                          created_at=observed.created_at, observed_at=datetime.now(UTC))  # 현재 시점을 생성 시각 값으로 기록한다
    return result  # 결과를 호출부에 반환한다
