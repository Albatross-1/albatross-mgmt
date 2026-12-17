"""Restore one enrolled database from a selected backup and switch its private DNS."""  # DB 복구의 용도와 사용 조건을 설명한다

import argparse  # DB 복구에 필요한 argparse 모듈을 불러온다
import json  # DB 복구에 필요한 json 모듈을 불러온다
import logging  # DB 복구에 필요한 logging 모듈을 불러온다
import os  # DB 복구에 필요한 os 모듈을 불러온다
import re  # DB 복구에 필요한 re 모듈을 불러온다
import shlex  # DB 복구에 필요한 shlex 모듈을 불러온다
import subprocess  # DB 복구에 필요한 subprocess 모듈을 불러온다
import sys  # DB 복구에 필요한 sys 모듈을 불러온다
from collections.abc import Callable  # collections.abc에서 Callable를 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from tempfile import TemporaryDirectory  # tempfile에서 TemporaryDirectory를 가져온다
from time import sleep  # time에서 sleep을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

import boto3  # DB 복구에 필요한 boto3 모듈을 불러온다
import psycopg  # DB 복구에 필요한 psycopg 모듈을 불러온다
from botocore.exceptions import (  # botocore.exceptions 모듈에서 DB 복구에 필요한 이름을 가져온다
    BotoCoreError, ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError,  # BotoCoreError을 관련 항목에 포함한다
)  # DB 복구의 인수 구성을 마친다

from .db_cutover import (  # db_cutover 모듈에서 DB 복구에 필요한 이름을 가져온다
    BackupManifest, CutoverError, PrimaryNotFenced, RecoveryConfig, cutover, destination, enrolled_databases,  # 백업 매니페스트를 관련 항목에 포함한다
    route_record, source_backup, verified_receipt, wait_for_change,  # 경로 기록을 관련 항목에 포함한다
)  # DB 복구의 인수 구성을 마친다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .incidents import IncidentStore, Phase  # incidents에서 IncidentStore, Phase를 가져온다
from .recovery_status import (  # recovery_status 모듈에서 DB 복구에 필요한 이름을 가져온다
    WATCH_FILENAME, RecoveryPhase, RecoveryStatus, RecoveryWatch, WatchPhase, read_recovery_status,  # WATCH_FILENAME를 관련 항목에 포함한다
    write_recovery_status, write_recovery_watch,  # write_recovery_status을 관련 항목에 포함한다
)  # DB 복구의 인수 구성을 마친다

logger = logging.getLogger(__name__)  # 모듈 이름으로 DB 복구 로그를 구분한다

RECOVERY_EVENTS: dict[RecoveryPhase, tuple[Phase, str]] = {  # DB 복구의 복구 이벤트 목록을 정한다
    "restoring": ("restore_started", "Ansible"),  # restoring 항목에 대응하는 값을 지정한다
    "switching_dns": ("dns_started", "Route 53"),  # switching_dns 항목에 대응하는 값을 지정한다
    "dns_active": ("dns_confirmed", "Route 53"),  # DNS 활성 항목에 대응하는 값을 지정한다
    "dns_observed": ("dns_confirmed", "Route 53"),  # DNS 관측 항목에 대응하는 값을 지정한다
    "restore_failed": ("failed", "Ansible · S3"),  # 복원 실패 항목에 대응하는 값을 지정한다
    "dns_failed": ("failed", "Route 53"),  # DNS 실패 항목에 대응하는 값을 지정한다
}  # DB 복구의 처리 범위를 닫는다


def latest_backup(s3, config: RecoveryConfig, *, enrolled_sources: set[str] | None = None) -> BackupManifest:  # DB 복구의 latest_backup 결과를 BackupManifest 형식으로 반환한다
    archives = {}  # archives 항목을 모을 빈 공간을 준비한다
    manifests = []  # manifests 항목을 모을 빈 공간을 준비한다
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=config.backup_bucket, Prefix="backups/")  # get_paginator 호출 결과를 페이지 목록 값으로 사용한다
    for page in pages:  # DB 복구에서 페이지를 하나씩 처리한다
        for item in page.get("Contents", []):  # DB 복구에서 항목을 하나씩 처리한다
            entry = re.fullmatch(r"backups/([a-f0-9]{32})/(data\.dump|manifest\.json)", item["Key"])  # fullmatch 호출 결과를 항목 값으로 사용한다
            if not entry:  # 항목 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            backup_id, name = entry.groups()  # 백업 ID, 이름을 결과에서 나누어 받는다
            if name == "data.dump":  # 이름 값이 비교 기준과 일치하는지 확인한다
                archives[backup_id] = item["Size"]  # archives에 키별 값을 기록한다
            else:  # DB 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
                manifests.append((item["LastModified"], backup_id))  # manifests에 항목을 추가한다

    latest = None  # 최근 값이 아직 없음을 나타낸다
    latest_order = None  # latest_order 값이 아직 없음을 나타낸다
    for uploaded_at, backup_id in manifests:  # DB 복구에서 uploaded_at, backup_id를 하나씩 처리한다
        if not archives.get(backup_id):  # archives.get 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            manifest = source_backup(s3, config, backup_id, enrolled_sources=enrolled_sources)  # source_backup 호출 결과를 매니페스트 값으로 사용한다
        except ValueError:  # DB 복구에서 ValueError을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        except ClientError as exc:  # DB 복구에서 ClientError을 받아 처리한다
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:  # 오류 조건에 따라 DB 복구 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        if manifest.archive_bytes != archives[backup_id]:  # manifest.archive_bytes 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        order = (manifest.created_at is not None, manifest.created_at or uploaded_at, uploaded_at, backup_id)  # order 값을 결정할 조건을 비교한다
        if latest_order is None or order > latest_order:  # latest_order 값이 있는지 확인한다
            latest = manifest  # DB 복구의 최근을 정한다
            latest_order = order  # DB 복구의 latest_order을 정한다
    if latest is not None:  # 최근 값이 있는지 확인한다
        return latest  # 최근을 호출부에 반환한다
    raise CutoverError("현재 운영 DB와 일치하는 완료 백업을 S3에서 찾지 못했습니다.")  # DB 복구에서 CutoverError을 호출부에 전달한다


def matching_recovery(previous: RecoveryStatus | None, config: RecoveryConfig, vpc: str, endpoint: str) -> RecoveryStatus | None:  # DB 복구의 matching_recovery 결과를 RecoveryStatus | None 형식으로 반환한다
    if previous and (  # 이전 조건에 따라 DB 복구 처리를 나눈다
        previous.region == config.backup_region and previous.project == config.backup_project  # DB 복구 값과 기대값을 비교한다
        and previous.vpc_id == vpc and previous.primary_id == config.primary_id  # previous.vpc_id 조건도 함께 만족해야 한다
        and previous.endpoint == endpoint and previous.hosted_zone_id in {None, config.hosted_zone_id}  # previous.endpoint 조건도 함께 만족해야 한다
    ):  # matching_recovery의 인수 구성을 마친다
        return previous  # 이전을 호출부에 반환한다
    return None  # DB 복구 결과가 없음을 반환한다


def select_latest_backup(ec2, s3, route53, config: RecoveryConfig, target: str, journal: Path) -> str:  # DB 복구에서 최근 백업을 선택한다
    vpc, address, record = destination(ec2, route53, config, target)  # VPC, 주소, 기록을 결과에서 나누어 받는다
    previous = matching_recovery(read_recovery_status(journal), config, vpc, record["Name"])  # matching_recovery 호출 결과를 이전 값으로 사용한다
    if previous and previous.target_id == target:  # 이전 값이 비교 기준과 일치하는지 확인한다
        return previous.backup_id  # previous.backup_id를 호출부에 반환한다
    if record["ResourceRecords"][0]["Value"] == address:  # 리소스 기록 목록 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("이미 활성화된 복구 DB는 적용에 사용한 --backup-id를 지정해 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
    return latest_backup(s3, config).backup_id  # latest_backup 호출 결과를 반환한다


def wait_for_primary_stop(  # DB 복구에서 for_primary_stop을 기다린다
    ec2, config: RecoveryConfig, target: str, *, heartbeat: Callable[[], None] | None = None,  # EC2를 관련 항목에 포함한다
) -> tuple[str, str]:  # wait_for_primary_stop 호출부에서 받을 반환 형식을 지정한다
    print("운영 DB EC2의 중지 또는 종료를 기다립니다.", file=sys.stderr, flush=True)  # DB 복구에서 print을 호출한다
    errors = 0  # DB 복구의 오류 목록을 정한다
    while True:  # DB 복구의 반복을 계속할 조건을 확인한다
        try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            enrolled = enrolled_databases(ec2, config, target)  # enrolled_databases 호출 결과를 enrolled 값으로 사용한다
        except PrimaryNotFenced:  # DB 복구에서 처리 중 발생한 오류를 받아 처리한다
            errors = 0  # DB 복구의 오류 목록을 정한다
            if heartbeat is not None:  # heartbeat 값이 있는지 확인한다
                heartbeat()  # DB 복구에서 heartbeat을 호출한다
            sleep(5)  # DB 복구에서 sleep을 호출한다
        except (ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError) as exc:  # DB 복구에서 ClientError, ConnectionClosedError, ConnectTimeoutError을 받아 처리한다
            if isinstance(exc, ClientError):  # DB 복구 값의 자료형을 검사한다
                code = exc.response.get("Error", {}).get("Code")  # 오류 항목을 읽어 코드 값으로 사용한다
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)  # 응답 메타데이터 항목을 읽어 상태 값으로 사용한다
                if status not in {429, 500, 502, 503, 504} and code not in {"Throttling", "ThrottlingException", "RequestLimitExceeded"}:  # 상태 조건이 성립하지 않는 경우를 처리한다
                    raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
            errors += 1  # 오류 목록을 wait_for_primary_stop 처리에 사용한다
            if errors > 5:  # 오류 목록 조건에 따라 DB 복구 처리를 나눈다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
            sleep(min(5 * 2 ** (errors - 1), 30))  # DB 복구에서 sleep을 호출한다
        else:  # DB 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
            return enrolled  # enrolled를 호출부에 반환한다


def recover(  # DB 복구에서 recover 작업을 처리한다
    ec2, s3, route53, config: RecoveryConfig, target: str, backup: str,  # EC2를 관련 항목에 포함한다
    *, restore, publish, apply: bool, previous: RecoveryStatus | None = None, verify: Callable[[str], None] | None = None,  # 복원을 recover 처리에 사용한다
    on_restore_verified: Callable[[], None] | None = None,  # on_restore_verified 값이 아직 없음을 나타낸다
):  # recover의 인수 구성을 마친다
    vpc_id, address, record = destination(ec2, route53, config, target)  # VPC ID, 주소, 기록을 결과에서 나누어 받는다
    previous = matching_recovery(previous, config, vpc_id, record["Name"])  # matching_recovery 호출 결과를 이전 값으로 사용한다
    same_request = previous is not None and (previous.target_id, previous.backup_id) == (target, backup)  # same_request 값을 결정할 조건을 비교한다
    change_id = None  # 변경 ID 값이 아직 없음을 나타낸다
    if (  # DB 복구 조건에 따라 DB 복구 처리를 나눈다
        apply and previous and previous.hosted_zone_id == config.hosted_zone_id  # DB 복구 값과 기대값을 비교한다
        and previous.phase in {"switching_dns", "dns_failed"} and previous.change_id  # previous.phase 조건도 함께 만족해야 한다
    ):  # recover의 인수 구성을 마친다
        if not same_request:  # same_request 조건이 성립하지 않는 경우를 처리한다
            raise CutoverError("전파를 확인 중인 작업과 같은 복구 대상 및 백업을 지정하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        change_id = previous.change_id  # DB 복구의 변경 ID를 정한다
    source = source_backup(s3, config, backup)  # source_backup 호출 결과를 원본 값으로 사용한다

    def record_phase(phase: RecoveryPhase):  # DB 복구에서 단계를 기록한다
        publish(RecoveryStatus(  # DB 복구에서 publish을 호출한다
            region=config.backup_region, project=config.backup_project, vpc_id=vpc_id,  # DB 복구의 리전을 정한다
            primary_id=config.primary_id, target_id=target, backup_id=backup,  # DB 복구의 Primary ID를 정한다
            backup_created_at=source.created_at, endpoint=record["Name"], phase=phase, updated_at=datetime.now(UTC),  # 현재 시점을 백업 생성 시각 값으로 기록한다
            hosted_zone_id=config.hosted_zone_id, change_id=change_id,  # DB 복구의 hosted_zone_id를 정한다
        ))  # record_phase의 인수 구성을 마친다

    def confirm_record():  # DB 복구에서 기록을 확인한다
        result = cutover(ec2, s3, route53, config, target, backup, apply=False)  # cutover 호출 결과를 결과 값으로 사용한다
        if result["state"] != "already_active":  # 상태 값이 비교 기준과 일치하는지 확인한다
            raise CutoverError("복구 대상의 DB DNS 레코드를 확인하지 못했습니다.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        return result  # 결과를 호출부에 반환한다

    def submitted(identifier: str):  # 식별자를 받아 DB 복구의 submitted 작업을 처리한다
        nonlocal change_id  # nonlocal을 submitted 처리에 사용한다
        change_id = identifier  # DB 복구의 변경 ID를 정한다
        record_phase("switching_dns")  # DB 복구에서 record_phase를 호출한다

    if change_id is None:  # 변경 ID 값이 있는지 확인한다
        if record["ResourceRecords"][0]["Value"] == address:  # 리소스 기록 목록 값이 비교 기준과 일치하는지 확인한다
            if previous and previous.phase in {"dns_active", "dns_observed"} and not same_request:  # 이전 조건이 성립하지 않는 경우를 처리한다
                raise CutoverError("현재 사용 중인 복구 기록과 같은 대상 및 백업을 지정하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
            result = confirm_record()  # confirm_record 호출 결과를 결과 값으로 사용한다
            already_confirmed = previous and same_request and (  # already_confirmed 값을 결정할 조건을 비교한다
                previous.phase == "dns_observed"  # DB 복구 값과 기대값을 비교한다
                or (previous.phase == "dns_active" and previous.change_id and previous.hosted_zone_id == config.hosted_zone_id)  # 앞 조건이 거짓이면 이 조건도 검사한다
            )  # recover의 인수 구성을 마친다
            if apply and not already_confirmed:  # apply 조건이 성립하지 않는 경우를 처리한다
                if verify is None:  # verify 값이 있는지 확인한다
                    raise CutoverError("복구 DB에서 현재 백업 식별자와 앱 조회를 직접 확인해야 합니다.")  # DB 복구에서 CutoverError을 호출부에 전달한다
                verify(address)  # DB 복구에서 verify를 호출한다
                result = confirm_record()  # confirm_record 호출 결과를 결과 값으로 사용한다
                record_phase("dns_observed")  # DB 복구에서 record_phase를 호출한다
            return result  # 결과를 호출부에 반환한다
        if not apply:  # apply 조건이 성립하지 않는 경우를 처리한다
            return {"state": "ready_to_restore", "endpoint": record["Name"], "database": source.database,  # DB 복구 처리 결과를 호출부에 반환한다
                    "backup_id": backup, "backup_created_at": source.created_at.isoformat() if source.created_at else None,  # 백업 ID 항목에 대응하는 값을 지정한다
                    "recovery_instance": target, "recovery_ip": address}  # 복구 인스턴스 항목에 대응하는 값을 지정한다

        record_phase("restoring")  # DB 복구에서 record_phase를 호출한다
        try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            restore(address)  # DB 복구에서 restore를 호출한다
            verified_receipt(s3, config, target, backup)  # DB 복구에서 verified_receipt을 호출한다
        except (OSError, LookupError, ValueError, BotoCoreError, ClientError, subprocess.SubprocessError, KeyboardInterrupt):  # DB 복구에서 OSError, LookupError, ValueError을 받아 처리한다
            record_phase("restore_failed")  # DB 복구에서 record_phase를 호출한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        if on_restore_verified:  # on_restore_verified 조건에 따라 DB 복구 처리를 나눈다
            on_restore_verified()  # DB 복구에서 on_restore_verified를 호출한다

    record_phase("switching_dns")  # DB 복구에서 record_phase를 호출한다
    try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        if change_id is not None:  # 변경 ID 값이 있는지 확인한다
            wait_for_change(route53, change_id)  # DB 복구에서 wait_for_change를 호출한다
            result = {**confirm_record(), "change_id": change_id}  # DB 복구의 결과를 정한다
        else:  # DB 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
            result = cutover(ec2, s3, route53, config, target, backup, apply=True, on_change=submitted)  # cutover 호출 결과를 결과 값으로 사용한다
    except (OSError, LookupError, ValueError, BotoCoreError, ClientError, KeyboardInterrupt):  # DB 복구에서 OSError, LookupError, ValueError을 받아 처리한다
        record_phase("dns_failed")  # DB 복구에서 record_phase를 호출한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    record_phase("dns_active" if change_id is not None else "dns_observed")  # DB 복구에서 record_phase를 호출한다
    return result  # 결과를 호출부에 반환한다


def run_restore(  # DB 복구에서 복원을 실행한다
    inventory: Path, variables: Path, config: RecoveryConfig, target: str, backup: str, address: str,  # 인벤토리 필드의 자료형을 지정한다
    *, ask_vault_pass: bool, vault_password_file: Path | None = None, playbook_dir: Path | None = None,  # ask_vault_pass을 run_restore 처리에 사용한다
    ssh_files: tuple[Path, Path] | None = None, verify_only: bool = False,  # DB 복구의 SSH 파일 목록을 정한다
    vpc_id: str | None = None, incident_id: UUID | None = None,  # DB 복구의 VPC ID를 정한다
):  # run_restore의 인수 구성을 마친다
    data = json.loads(inventory.read_bytes())  # JSON을 해석해 데이터를 얻는다
    enrolled = data["all"]  # 지정한 위치에서 enrolled를 읽는다
    hosts = enrolled["children"]["db_restore"]["hosts"]  # DB 복구의 호스트 목록을 정한다
    host = hosts.get(target)  # get 호출 결과를 호스트 값으로 사용한다
    if not host or host.get("albatross_node_id") != target or host.get("ansible_host") != address:  # albatross_node_id 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("Ansible 복구 인벤토리의 EC2 ID와 프라이빗 주소를 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다

    if ssh_files:  # SSH 파일 목록 조건에 따라 DB 복구 처리를 나눈다
        if not re.fullmatch(r"i-[a-f0-9]+", target):  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
            raise CutoverError("복구 인벤토리의 EC2 ID 형식을 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        identity, known_hosts = ssh_files  # 식별 정보, known_hosts을 결과에서 나누어 받는다
        host = {  # DB 복구의 호스트를 정한다
            **host,  # 호스트를 run_restore 처리에 사용한다
            "ansible_private_key_file": str(identity),  # Ansible 사설 키 파일 항목에 대응하는 값을 지정한다
            "ansible_ssh_common_args": shlex.join([  # ansible_ssh_common_args 항목에 대응하는 값을 지정한다
                "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}",  # StrictHostKeyChecking을 run_restore 처리에 사용한다
                "-o", f"HostKeyAlias={target}", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",  # HostKeyAlias을 run_restore 처리에 사용한다
                "-o", "PreferredAuthentications=publickey", "-o", "ForwardAgent=no",  # PreferredAuthentications을 run_restore 처리에 사용한다
            ]),  # run_restore의 값 구성을 마친다
        }  # run_restore의 처리 범위를 닫는다

    checkout = playbook_dir or Path(__file__).resolve().parents[2] / "ansible" / "audit"  # 체크아웃 값을 결정할 조건을 비교한다
    extra = {**host, **config.model_dump(mode="json", exclude_none=True), "db_backup_id": backup,  # DB 복구의 extra를 정한다
             "albatross_node_id": target, "ansible_connection": "ssh"}  # albatross_node_id 항목에 대응하는 값을 지정한다
    if networks := enrolled.get("vars", {}).get("db_app_networks"):  # vars 조건에 따라 DB 복구 처리를 나눈다
        extra["db_app_networks"] = networks  # extra에 키별 값을 기록한다
    if verify_only:  # verify_only 조건에 따라 DB 복구 처리를 나눈다
        extra["db_verify_only"] = True  # extra에 키별 값을 기록한다
    playbook = "recover-db.yml" if extra.get("db_app_networks") and not verify_only else "restore-db.yml"  # recover-db.yml 항목을 읽어 playbook 값으로 사용한다
    plugins = checkout / "callback_plugins"  # DB 복구의 plugins을 정한다
    vpc_id = vpc_id or config.vpc_id  # VPC ID 값을 결정할 조건을 비교한다
    env = None  # 환경변수 값이 아직 없음을 나타낸다
    if verify_only:  # verify_only 조건에 따라 DB 복구 처리를 나눈다
        if os.getenv("ALBATROSS_PROGRESS_DIR"):  # os.getenv 조건에 따라 DB 복구 처리를 나눈다
            env = {**os.environ, "ALBATROSS_PROGRESS_DIR": ""}  # 환경변수를 ALBATROSS_PROGRESS_DIR에서 읽는다
    elif vpc_id and (plugins / "albatross_progress.py").is_file():  # DB 복구의 VPC 식별자 조건을 검사한다
        env = os.environ.copy()  # 환경변수를 실행 환경에서 읽는다
        callbacks = env.get("ANSIBLE_CALLBACKS_ENABLED", "")  # ANSIBLE_CALLBACKS_ENABLED 항목을 읽어 callbacks 값으로 사용한다
        if "albatross_progress" not in [name.strip() for name in callbacks.split(",")]:  # albatross_progress 조건이 성립하지 않는 경우를 처리한다
            env["ANSIBLE_CALLBACKS_ENABLED"] = ",".join(filter(None, (callbacks, "albatross_progress")))  # 환경변수에 키별 값을 기록한다
        plugin_path = str(plugins.resolve())  # DB 복구의 plugin_path을 정한다
        plugin_paths = env.get("ANSIBLE_CALLBACK_PLUGINS", "")  # ANSIBLE_CALLBACK_PLUGINS 항목을 읽어 plugin_paths 값으로 사용한다
        if plugin_path not in plugin_paths.split(os.pathsep):  # plugin_path 조건이 성립하지 않는 경우를 처리한다
            env["ANSIBLE_CALLBACK_PLUGINS"] = os.pathsep.join(filter(None, (plugin_paths, plugin_path)))  # 환경변수에 키별 값을 기록한다
        progress_dir = env.get("MGMT_ANSIBLE_PROGRESS_DIR") or env.get("ALBATROSS_PROGRESS_DIR")  # MGMT_ANSIBLE_PROGRESS_DIR 항목을 읽어 progress_dir 값으로 사용한다
        progress_path = Path(progress_dir).resolve() if progress_dir else inventory.resolve().parent / "ansible-progress"  # 조건에 맞춰 진행률 경로를 선택한다
        env["ALBATROSS_PROGRESS_DIR"] = str(progress_path)  # 환경변수에 키별 값을 기록한다
        env["ALBATROSS_PROGRESS_VPC_ID"] = vpc_id  # 환경변수에 키별 값을 기록한다
        env["ALBATROSS_PROGRESS_INVENTORY_SET"] = env.get("ALBATROSS_PROGRESS_INVENTORY_SET") or config.backup_project  # 환경변수에 키별 값을 기록한다
        env["ALBATROSS_PROGRESS_TARGET_ID"] = target  # 환경변수에 키별 값을 기록한다
        if incident_id is None:  # 사고 ID 값이 있는지 확인한다
            env.pop("ALBATROSS_PROGRESS_INCIDENT_ID", None)  # DB 복구에서 pop을 호출한다
        else:  # DB 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
            env["ALBATROSS_PROGRESS_INCIDENT_ID"] = str(incident_id)  # 환경변수에 키별 값을 기록한다

    with TemporaryDirectory(prefix="albatross-db-restore-") as temporary:  # DB 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
        frozen = Path(temporary) / "inventory.json"  # Path 호출 결과를 frozen 값으로 사용한다
        frozen.write_text(json.dumps({"db_restore": {"hosts": {target: host}}}), encoding="utf-8")  # DB 복구에서 write_text을 호출한다
        args = ["ansible-playbook", "-i", str(frozen), str(checkout / playbook), "--limit", target,  # DB 복구의 인수를 정한다
                "-e", f"@{variables}", "-e", json.dumps(extra)]  # 변수 목록을 run_restore 처리에 사용한다
        if ask_vault_pass:  # ask_vault_pass 조건에 따라 DB 복구 처리를 나눈다
            args.append("--ask-vault-pass")  # 인수에 항목을 추가한다
        elif vault_password_file:  # vault_password_file 조건에 따라 DB 복구 처리를 나눈다
            args.extend(("--vault-password-file", str(vault_password_file)))  # 인수에 항목을 추가한다
        subprocess.run(args, cwd=checkout, check=True, env=env)  # DB 복구에서 run을 호출한다


def main():  # DB 복구에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description=__doc__)  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("--config", required=True, type=Path, help="Terraform database-recovery.json")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--inventory", required=True, type=Path, help="Terraform deployment.json")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--variables", required=True, type=Path, help="Ansible Vault with the application DB variables")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--target", help="Recovery EC2 ID; optional when exactly one target is enrolled")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--playbook-dir", type=Path, help="Directory containing the recovery playbooks")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--ssh-key", type=Path, help="Recovery SSH identity path visible to this process")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--known-hosts", type=Path, help="Verified SSH host-key file, keyed by EC2 ID")  # DB 복구에서 add_argument을 호출한다
    backups = parser.add_mutually_exclusive_group(required=True)  # add_mutually_exclusive_group 호출 결과를 백업 목록 값으로 사용한다
    backups.add_argument("--backup-id", help="Restore a specific backup")  # DB 복구에서 add_argument을 호출한다
    backups.add_argument("--latest", action="store_true", help="Use the latest complete backup or retry the current recovery")  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--watch", action="store_true", help="Wait for the enrolled primary to stop or terminate before one recovery")  # DB 복구에서 add_argument을 호출한다
    vault = parser.add_mutually_exclusive_group()  # add_mutually_exclusive_group 호출 결과를 vault 값으로 사용한다
    vault.add_argument("--ask-vault-pass", action="store_true")  # DB 복구에서 add_argument을 호출한다
    vault.add_argument("--vault-password-file", type=Path)  # DB 복구에서 add_argument을 호출한다
    parser.add_argument("--apply", action="store_true")  # DB 복구에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다

    def publish_watch(phase: WatchPhase):  # DB 복구에서 watch을 게시한다
        if args.watch and args.apply and config.vpc_id:  # DB 복구의 VPC 식별자 조건을 검사한다
            write_recovery_watch(path.with_name(WATCH_FILENAME), RecoveryWatch(  # DB 복구에서 write_recovery_watch을 호출한다
                region=config.backup_region, project=config.backup_project, vpc_id=config.vpc_id,  # DB 복구의 리전을 정한다
                primary_id=config.primary_id, target_id=target, phase=phase, updated_at=datetime.now(UTC),  # 현재 시점을 Primary ID 값으로 기록한다
            ))  # publish_watch의 인수 구성을 마친다

    def execute():  # DB 복구에서 execute 작업을 처리한다
        incident_id = None  # 사고 ID 값이 아직 없음을 나타낸다
        incidents = None  # 사고 목록 값이 아직 없음을 나타낸다
        restore_vpc_id = None  # 복원 VPC ID 값이 아직 없음을 나타낸다

        def record_event(kind: Phase, at: datetime, source: str, subject: str, evidence: str | None = None,  # DB 복구에서 이벤트를 기록한다
                         *, backup_used: tuple[str, datetime | None] | None = None):  # backup_used를 record_event 처리에 사용한다
            if incidents is None or incident_id is None:  # 사고 목록 값이 있는지 확인한다
                return  # DB 복구 처리를 여기서 끝낸다
            try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                incidents.record(incident_id, kind, at, source, subject, evidence, backup=backup_used)  # DB 복구에서 record를 호출한다
            except psycopg.Error as exc:  # DB 복구에서 Error을 받아 처리한다
                logger.warning("Could not save incident %s stage %s (%s)", incident_id, kind, type(exc).__name__)  # DB 복구 처리 중 확인한 내용을 로그에 남긴다

        def publish(status: RecoveryStatus):  # 상태를 받아 DB 복구의 publish 작업을 처리한다
            nonlocal restore_vpc_id  # nonlocal을 publish 처리에 사용한다
            if status.phase == "restoring":  # status.phase 값이 비교 기준과 일치하는지 확인한다
                restore_vpc_id = status.vpc_id  # DB 복구의 복원 VPC ID를 정한다
            stage, source = RECOVERY_EVENTS[status.phase]  # stage, 원본을 결과에서 나누어 받는다
            subject = status.endpoint if status.phase.startswith(("switching_dns", "dns_")) else status.target_id  # 조건에 맞춰 subject을 선택한다
            evidence = {  # DB 복구의 판정 근거를 정한다
                "restoring": status.backup_id,  # restoring 항목에 대응하는 값을 지정한다
                "dns_observed": "복구 DB 레코드 확인",  # DNS 관측 값에 표시할 문구를 연결한다
                "restore_failed": "백업 복원 또는 확인서 검증 실패",  # 복원 실패 값에 표시할 문구를 연결한다
                "dns_failed": "사설 DNS 전환 확인 실패",  # DNS 실패 값에 표시할 문구를 연결한다
            }.get(status.phase, status.change_id)  # publish의 처리 단계를 마친다
            record_event(stage, status.updated_at, source, subject, evidence,  # DB 복구에서 record_event을 호출한다
                         backup_used=(status.backup_id, status.backup_created_at))  # DB 복구의 backup_used를 정한다
            write_recovery_status(path, status.model_copy(update={"incident_id": incident_id}))  # DB 복구에서 write_recovery_status을 호출한다

        try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            enrolled = None  # enrolled 값이 아직 없음을 나타낸다
            if args.watch:  # args.watch 조건에 따라 DB 복구 처리를 나눈다
                enrolled = wait_for_primary_stop(ec2, config, target, heartbeat=lambda: publish_watch("waiting"))  # wait_for_primary_stop 호출 결과를 enrolled 값으로 사용한다
            if args.apply and os.getenv("MGMT_ENV") == "prod":  # args.apply 값이 비교 기준과 일치하는지 확인한다
                vpc_id, address = enrolled or enrolled_databases(ec2, config, target)  # VPC ID, 주소를 결과에서 나누어 받는다
                detected_at = datetime.now(UTC)  # 현재 시점을 감지 시각 값으로 기록한다
                dns = route_record(route53, config, vpc_id)  # route_record 호출 결과를 DNS 값으로 사용한다
                try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                    incidents = IncidentStore(database_dsn())  # IncidentStore 호출 결과를 사고 목록 값으로 사용한다
                    incident_id = incidents.begin(  # begin 호출 결과를 사고 ID 값으로 사용한다
                        config.backup_region, config.backup_project, vpc_id, config.primary_id, target, detected_at,  # 설정을 execute 처리에 사용한다
                        new_incident=dns["ResourceRecords"][0]["Value"] != address,  # 신규 사고 값을 결정할 조건을 비교한다
                    )  # execute의 인수 구성을 마친다
                except (psycopg.Error, ValueError) as exc:  # DB 복구에서 Error, ValueError을 받아 처리한다
                    logger.warning("Could not start an incident record (%s)", type(exc).__name__)  # DB 복구 처리 중 확인한 내용을 로그에 남긴다
            if args.watch:  # args.watch 조건에 따라 DB 복구 처리를 나눈다
                publish_watch("fenced")  # DB 복구에서 publish_watch을 호출한다
            backup = args.backup_id if args.backup_id is not None else select_latest_backup(  # 백업 값을 결정할 조건을 비교한다
                ec2, s3, route53, config, target, path,  # EC2를 관련 항목에 포함한다
            )  # execute의 인수 구성을 마친다

            def run(address: str, *, verify_only: bool = False):  # 주소, verify_only를 받아 DB 복구의 run 작업을 처리한다
                run_restore(  # DB 복구에서 run_restore를 호출한다
                    args.inventory.resolve(), args.variables.resolve(), config, target, backup, address,  # DB 복구에서 resolve를 호출한다
                    ask_vault_pass=args.ask_vault_pass, vault_password_file=vault_password_file,  # DB 복구의 ask_vault_pass을 정한다
                    playbook_dir=playbook_dir, ssh_files=ssh_files, verify_only=verify_only,  # DB 복구의 playbook_dir을 정한다
                    vpc_id=restore_vpc_id, incident_id=incident_id,  # DB 복구의 VPC ID를 정한다
                )  # run의 인수 구성을 마친다

            result = recover(  # recover 호출 결과를 결과 값으로 사용한다
                ec2, s3, route53, config, target, backup,  # EC2를 관련 항목에 포함한다
                restore=run, verify=lambda address: run(address, verify_only=True),  # DB 복구의 복원을 정한다
                publish=publish, apply=args.apply,  # DB 복구의 publish을 정한다
                previous=read_recovery_status(path) if args.apply else None,  # 조건에 맞춰 이전을 선택한다
                on_restore_verified=lambda: record_event(  # DB 복구의 on_restore_verified를 정한다
                    "restore_verified", datetime.now(UTC), "S3", target, "복구 확인서 검증",  # ‘복구 확인서 검증’ 문구를 DB 복구에 포함한다
                ),  # execute의 인수 구성을 마친다
            )  # execute의 인수 구성을 마친다
        except (OSError, LookupError, ValueError, BotoCoreError, ClientError, subprocess.SubprocessError, KeyboardInterrupt):  # DB 복구에서 OSError, LookupError, ValueError을 받아 처리한다
            record_event("failed", datetime.now(UTC), "MGMT", target, "복구 작업 종료 로그 확인 필요")  # DB 복구에서 record_event을 호출한다
            publish_watch("failed")  # DB 복구에서 publish_watch을 호출한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        publish_watch("completed")  # DB 복구에서 publish_watch을 호출한다
        return result  # 결과를 호출부에 반환한다

    try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        if (args.ssh_key is None) != (args.known_hosts is None):  # args.ssh_key 값이 있는지 확인한다
            raise CutoverError("복구 SSH 키와 검증한 호스트 키 파일을 함께 지정하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        playbook_dir = args.playbook_dir.resolve(strict=True) if args.playbook_dir else None  # 조건에 맞춰 playbook_dir을 선택한다
        ssh_files = (args.ssh_key.resolve(strict=True), args.known_hosts.resolve(strict=True)) if args.ssh_key else None  # 조건에 맞춰 SSH 파일 목록을 선택한다
        if ssh_files and not all(file.is_file() for file in (*ssh_files, args.inventory, args.variables)):  # SSH 파일 목록 조건이 성립하지 않는 경우를 처리한다
            raise CutoverError("복구 SSH 설정과 Ansible 인벤토리·Vault 파일의 경로를 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        vault_password_file = args.vault_password_file.resolve(strict=True) if args.vault_password_file else None  # 조건에 맞춰 vault_password_file를 선택한다
        if args.apply and vault_password_file:  # args.apply 조건에 따라 DB 복구 처리를 나눈다
            vault_check = subprocess.run(  # run 호출 결과를 vault_check 값으로 사용한다
                ["ansible-vault", "view", "--vault-password-file", str(vault_password_file), str(args.variables.resolve())],  # Ansible를 main 처리에 사용한다
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,  # DB 복구의 stdin을 정한다
            )  # main의 인수 구성을 마친다
            if vault_check.returncode:  # vault_check.returncode 조건에 따라 DB 복구 처리를 나눈다
                raise CutoverError("복구용 Ansible Vault와 암호 파일을 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
        config = RecoveryConfig.model_validate_json(args.config.read_bytes())  # model_validate_json 호출 결과를 설정 값으로 사용한다
        path = args.config.resolve().with_name("database-recovery-status.json")  # resolve 호출 결과를 경로 값으로 사용한다
        target = args.target  # DB 복구의 대상을 정한다
        if target is None:  # 대상 값이 있는지 확인한다
            if len(config.restore_ids) != 1:  # DB 복구에서 항목 수가 허용 범위에 있는지 확인한다
                raise CutoverError("복구 EC2가 여러 대이거나 등록되지 않았습니다. --target을 확인하세요.")  # DB 복구에서 CutoverError을 호출부에 전달한다
            target = config.restore_ids[0]  # 지정한 위치에서 대상을 읽는다
        session = boto3.Session(region_name=config.backup_region)  # Session 호출 결과를 세션 값으로 사용한다
        ec2, s3, route53 = session.client("ec2"), session.client("s3"), session.client("route53")  # EC2, S3, route53를 결과에서 나누어 받는다
        if args.apply:  # args.apply 조건에 따라 DB 복구 처리를 나눈다
            import fcntl  # DB 복구에 필요한 fcntl 모듈을 불러온다

            with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:  # 같은 DB 복구 작업이 겹치지 않도록 잠금을 유지한다
                try:  # DB 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # DB 복구에서 flock을 호출한다
                except BlockingIOError:  # DB 복구에서 BlockingIOError을 받아 처리한다
                    raise CutoverError("이 관리 서버에서 DB 복구가 진행 중입니다.") from None  # DB 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
                result = execute()  # DB 복구의 SQL과 인수를 DB에 전달한다
        else:  # DB 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
            result = execute()  # DB 복구의 SQL과 인수를 DB에 전달한다
    except CutoverError as exc:  # DB 복구에서 CutoverError을 받아 처리한다
        parser.exit(1, f"{exc}\n")  # DB 복구에서 exit을 호출한다
    except (OSError, LookupError, ValueError, ImportError, BotoCoreError, ClientError, subprocess.SubprocessError) as exc:  # DB 복구에서 OSError, LookupError, ValueError을 받아 처리한다
        parser.exit(1, f"DB 복구 작업을 마치지 못했습니다 ({type(exc).__name__}).\n")  # DB 복구에서 exit을 호출한다
    except KeyboardInterrupt:  # DB 복구에서 처리 중 발생한 오류를 받아 처리한다
        parser.exit(130, "DB 복구 작업이 중단됐습니다.\n")  # DB 복구에서 exit을 호출한다
    print(json.dumps(result, ensure_ascii=False))  # DB 복구에서 print을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # DB 복구에서 main을 호출한다
