"""Switch the project private DB record after a fenced, verified restore."""  # DB 전환의 용도와 사용 조건을 설명한다

import argparse  # DB 전환에 필요한 argparse 모듈을 불러온다
import json  # DB 전환에 필요한 json 모듈을 불러온다
import re  # DB 전환에 필요한 re 모듈을 불러온다
from collections.abc import Callable  # collections.abc에서 Callable를 가져온다
from ipaddress import IPv4Address, IPv4Network  # ipaddress에서 IPv4Address, IPv4Network을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다

import boto3  # DB 전환에 필요한 boto3 모듈을 불러온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import AwareDatetime, BaseModel, Field  # pydantic에서 AwareDatetime 등 3개 이름을 가져온다


class CutoverError(ValueError):  # DB 전환 관련 데이터와 동작을 CutoverError 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


class PrimaryNotFenced(CutoverError):  # DB 전환 관련 데이터와 동작을 PrimaryNotFenced 클래스에 모은다
    pass  # 이 분기에서는 추가 처리 없이 진행한다


class RecoveryConfig(BaseModel):  # DB 전환 요청이나 응답에서 RecoveryConfig을 검증할 기준을 정한다
    backup_bucket: str  # 백업 버킷 필드의 자료형을 지정한다
    backup_region: str  # 백업 리전 필드의 자료형을 지정한다
    backup_project: str  # 백업 프로젝트 필드의 자료형을 지정한다
    hosted_zone_id: str  # hosted_zone_id 필드의 자료형을 지정한다
    primary_id: str  # Primary ID 필드의 자료형을 지정한다
    primary_private_ip: IPv4Address  # Primary 사설 IP 필드의 자료형을 지정한다
    restore_ids: list[str]  # 복원 ID 목록 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    primary_availability_zone: str | None = None  # Primary 가용 영역 값이 아직 없음을 나타낸다
    db_app_networks: list[IPv4Network] | None = None  # db_app_networks 값이 아직 없음을 나타낸다


class BackupIdentity(BaseModel):  # DB 전환 요청이나 응답에서 BackupIdentity를 검증할 기준을 정한다
    schema_version: Literal[1] = Field(alias="schema")  # 스키마 버전 필드의 허용값과 기본 동작을 지정한다
    project: str  # 프로젝트 필드의 자료형을 지정한다
    source_instance_id: str  # 원본 인스턴스 ID 필드의 자료형을 지정한다
    database: str  # 데이터베이스 필드의 자료형을 지정한다
    backup_id: str  # 백업 ID 필드의 자료형을 지정한다
    archive_sha256: str  # archive_sha256 필드의 자료형을 지정한다


class BackupManifest(BackupIdentity):  # DB 전환 관련 데이터와 동작을 BackupManifest 클래스에 모은다
    archive_bytes: int | None = Field(default=None, gt=0)  # archive_bytes 필드의 허용값과 기본 동작을 지정한다
    created_at: AwareDatetime | None = None  # 생성 시각 값이 아직 없음을 나타낸다


class RestoreReceipt(BackupIdentity):  # DB 전환 관련 데이터와 동작을 RestoreReceipt 클래스에 모은다
    instance_id: str  # 인스턴스 ID 필드의 자료형을 지정한다
    verified: Literal[True]  # verified 필드의 자료형을 지정한다


def read_s3_json(s3, bucket: str, key: str):  # DB 전환에서 s3_json을 읽는다
    reply = s3.get_object(Bucket=bucket, Key=key)  # get_object 호출 결과를 reply 값으로 사용한다
    with reply["Body"] as body:  # DB 전환 처리 후 자원을 정리할 수 있게 범위를 정한다
        blob = body.read(16_385)  # read 호출 결과를 blob 값으로 사용한다
    if len(blob) > 16_384:  # DB 전환에서 항목 수가 허용 범위에 있는지 확인한다
        raise CutoverError("백업 확인 파일이 예상 크기를 초과했습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return json.loads(blob)  # loads 호출 결과를 반환한다


def describe_instance(ec2, instance_id: str):  # DB 전환에서 인스턴스를 조회한다
    try:  # DB 전환 작업 중 발생할 예외를 이 범위에서 처리한다
        result = ec2.describe_instances(InstanceIds=[instance_id])  # describe_instances 호출 결과를 결과 값으로 사용한다
    except ClientError as exc:  # DB 전환에서 ClientError을 받아 처리한다
        if exc.response["Error"]["Code"] == "InvalidInstanceID.NotFound":  # 오류 값이 비교 기준과 일치하는지 확인한다
            return None  # DB 전환 결과가 없음을 반환한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    return next(  # next 호출 결과를 반환한다
        (node for reservation in result["Reservations"] for node in reservation["Instances"]  # DB 전환의 각 항목을 조건에 맞춰 변환한다
         if node["InstanceId"] == instance_id),  # 인스턴스 ID 값이 비교 기준과 일치하는지 확인한다
        None,  # None를 관련 항목에 포함한다
    )  # describe_instance의 인수 구성을 마친다


def verify_role(node, project: str, role: str):  # DB 전환에서 역할을 검증한다
    tags = {tag["Key"]: tag["Value"] for tag in node.get("Tags", [])}  # 키 항목을 읽어 태그 목록 값으로 사용한다
    if tags.get("Project") != project or tags.get("Role") != role:  # 프로젝트 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("인스턴스의 Project 또는 Role 태그가 복구 구성과 다릅니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다


def verify_released_address(ec2, vpc_id: str, address: IPv4Address):  # DB 전환에서 verify_released_address을 호출할 때 필요한 입력과 처리 순서를 정의한다
    interfaces = ec2.get_paginator("describe_network_interfaces").paginate(Filters=[  # get_paginator 호출 결과를 interfaces 값으로 사용한다
        {"Name": "vpc-id", "Values": [vpc_id]},  # 이름을 verify_released_address 처리에 사용한다
        {"Name": "addresses.private-ip-address", "Values": [str(address)]},  # 이름을 verify_released_address 처리에 사용한다
    ])  # verify_released_address의 값 구성을 마친다
    if any(page["NetworkInterfaces"] for page in interfaces):  # DB 전환에서 항목 중 하나라도 조건을 만족하는지 확인한다
        raise CutoverError("기존 운영 DB 주소가 아직 VPC 네트워크 인터페이스에 할당되어 있습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다


def enrolled_databases(ec2, config: RecoveryConfig, target_id: str):  # EC2, 설정을 받아 DB 전환의 enrolled_databases 작업을 처리한다
    if target_id not in config.restore_ids or target_id == config.primary_id:  # 대상 ID 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("등록된 복구 EC2를 지정하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    target = describe_instance(ec2, target_id)  # describe_instance 호출 결과를 대상 값으로 사용한다
    if not target or target["State"]["Name"] != "running":  # 상태 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("등록된 복구 EC2가 실행 중인지 확인하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    verify_role(target, config.backup_project, "db_restore")  # DB 전환에서 verify_role를 호출한다
    vpc = target.get("VpcId")  # VPC ID 항목을 읽어 VPC 값으로 사용한다
    if not vpc or (config.vpc_id and vpc != config.vpc_id):  # DB 전환의 VPC 식별자 조건을 검사한다
        raise CutoverError("복구 EC2가 Terraform에 등록된 프로젝트 VPC에 있어야 합니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    zone = target.get("Placement", {}).get("AvailabilityZone")  # Placement 항목을 읽어 영역 값으로 사용한다
    target_address = IPv4Address(target["PrivateIpAddress"])  # IPv4Address 호출 결과를 대상 주소 값으로 사용한다
    if target_address == config.primary_private_ip:  # 대상 주소 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("복구 EC2에 운영 DB와 다른 프라이빗 IP가 필요합니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다

    source = describe_instance(ec2, config.primary_id)  # describe_instance 호출 결과를 원본 값으로 사용한다
    if source is None:  # 원본 값이 있는지 확인한다
        if not config.vpc_id or not config.primary_availability_zone:  # DB 전환의 VPC 식별자 조건을 검사한다
            raise CutoverError("운영 EC2가 조회되지 않습니다. 최초 배포 시 저장한 VPC와 운영 DB의 AZ가 필요합니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
        primary_zone = config.primary_availability_zone  # DB 전환의 Primary 영역을 정한다
        verify_released_address(ec2, vpc, config.primary_private_ip)  # DB 전환에서 verify_released_address을 호출한다
    else:  # DB 전환에서 앞 조건에 해당하지 않는 경우를 처리한다
        verify_role(source, config.backup_project, "db")  # DB 전환에서 verify_role를 호출한다
        if source.get("VpcId") != vpc:  # VPC ID 값이 비교 기준과 일치하는지 확인한다
            raise CutoverError("같은 프로젝트 VPC의 복구 인스턴스를 사용하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
        if source.get("PrivateIpAddress", str(config.primary_private_ip)) != str(config.primary_private_ip):  # 사설 IP 주소 값이 비교 기준과 일치하는지 확인한다
            raise CutoverError("운영 DB IP가 배포 인벤토리와 다릅니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
        primary_zone = source.get("Placement", {}).get("AvailabilityZone") or config.primary_availability_zone  # Placement 항목을 읽어 Primary 영역 값으로 사용한다
        if config.primary_availability_zone and primary_zone != config.primary_availability_zone:  # config.primary_availability_zone 값이 비교 기준과 일치하는지 확인한다
            raise CutoverError("운영 DB의 AZ가 배포 인벤토리와 다릅니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다

    if not zone or not primary_zone or primary_zone == zone:  # 영역 값이 비교 기준과 일치하는지 확인한다
        raise CutoverError("운영 DB와 다른 AZ의 복구 인스턴스를 사용하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    if source is not None and source["State"]["Name"] not in {"stopped", "terminated"}:  # 상태 값이 있는지 확인한다
        raise PrimaryNotFenced("전환 전에 운영 EC2가 중지 또는 종료되어야 합니다.")  # DB 전환에서 PrimaryNotFenced를 호출부에 전달한다
    return vpc, str(target_address)  # DB 전환 처리 결과를 호출부에 반환한다


def source_backup(s3, config: RecoveryConfig, backup_id: str, *, enrolled_sources: set[str] | None = None) -> BackupManifest:  # DB 전환의 source_backup 결과를 BackupManifest 형식으로 반환한다
    if not re.fullmatch(r"[a-f0-9]{32}", backup_id):  # re.fullmatch 조건이 성립하지 않는 경우를 처리한다
        raise CutoverError("백업 작업 ID를 확인하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    manifest = BackupManifest.model_validate(read_s3_json(s3, config.backup_bucket, f"backups/{backup_id}/manifest.json"))  # model_validate 호출 결과를 매니페스트 값으로 사용한다
    if (  # DB 전환 조건에 따라 DB 전환 처리를 나눈다
        manifest.source_instance_id not in (enrolled_sources if enrolled_sources is not None else {config.primary_id})  # DB 전환 값의 목록 포함 여부를 검사한다
        or manifest.project != config.backup_project or manifest.backup_id != backup_id  # 앞 조건이 거짓이면 이 조건도 검사한다
        or not re.fullmatch(r"[a-f0-9]{64}", manifest.archive_sha256)  # 앞 조건이 거짓이면 이 조건도 검사한다
    ):  # source_backup의 인수 구성을 마친다
        raise CutoverError("백업 확인 파일이 운영 DB와 일치하지 않습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return manifest  # 매니페스트를 호출부에 반환한다


def verified_receipt(s3, config: RecoveryConfig, target_id: str, backup_id: str) -> RestoreReceipt:  # DB 전환의 verified_receipt 결과를 RestoreReceipt 형식으로 반환한다
    manifest = source_backup(s3, config, backup_id)  # source_backup 호출 결과를 매니페스트 값으로 사용한다
    receipt = RestoreReceipt.model_validate(read_s3_json(s3, config.backup_bucket, f"receipts/{target_id}/{backup_id}.json"))  # model_validate 호출 결과를 receipt 값으로 사용한다
    identity_fields = set(BackupIdentity.model_fields)  # DB 전환의 identity_fields을 정한다
    if (  # DB 전환 조건에 따라 DB 전환 처리를 나눈다
        receipt.instance_id != target_id  # DB 전환 값과 기대값을 비교한다
        or receipt.model_dump(include=identity_fields) != manifest.model_dump(include=identity_fields)  # 앞 조건이 거짓이면 이 조건도 검사한다
    ):  # verified_receipt의 인수 구성을 마친다
        raise CutoverError("복구 확인서가 원본 백업 및 대상 EC2와 일치하지 않습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return receipt  # receipt을 호출부에 반환한다


def route_record(route53, config: RecoveryConfig, vpc_id: str):  # route53, 설정을 받아 DB 전환의 route_record 작업을 처리한다
    zone = route53.get_hosted_zone(Id=config.hosted_zone_id)  # get_hosted_zone 호출 결과를 영역 값으로 사용한다
    if not zone["HostedZone"].get("Config", {}).get("PrivateZone") or not any(  # HostedZone 조건이 성립하지 않는 경우를 처리한다
        network["VPCId"] == vpc_id and network["VPCRegion"] == config.backup_region  # DB 전환 값과 기대값을 비교한다
        for network in zone.get("VPCs", [])  # DB 전환에서 네트워크를 하나씩 처리한다
    ):  # route_record의 인수 구성을 마친다
        raise CutoverError("프로젝트 VPC에 연결된 사설 DNS 영역을 지정하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    name = "db." + zone["HostedZone"]["Name"].rstrip(".") + "."  # DB 전환의 이름을 정한다
    records = route53.list_resource_record_sets(  # list_resource_record_sets 호출 결과를 기록 목록 값으로 사용한다
        HostedZoneId=config.hosted_zone_id, StartRecordName=name, StartRecordType="A", MaxItems="1",  # DB 전환의 HostedZoneId를 정한다
    )["ResourceRecordSets"]  # ResourceRecordSets을 route_record 처리에 사용한다
    if not records:  # 기록 목록 조건이 성립하지 않는 경우를 처리한다
        raise CutoverError("운영 DB DNS 레코드를 찾지 못했습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    record = records[0]  # 지정한 위치에서 기록을 읽는다
    if (  # DB 전환 조건에 따라 DB 전환 처리를 나눈다
        record["Name"] != name or record["Type"] != "A"  # DB 전환 값과 기대값을 비교한다
        or set(record) != {"Name", "Type", "TTL", "ResourceRecords"}  # 앞 조건이 거짓이면 이 조건도 검사한다
        or len(record["ResourceRecords"]) != 1  # 앞 조건이 거짓이면 이 조건도 검사한다
    ):  # route_record의 인수 구성을 마친다
        raise CutoverError("DB DNS의 단일 A 레코드를 확인하세요.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return record  # 기록을 호출부에 반환한다


def destination(ec2, route53, config: RecoveryConfig, target_id: str):  # EC2, route53를 받아 DB 전환의 destination 작업을 처리한다
    vpc_id, target_address = enrolled_databases(ec2, config, target_id)  # VPC ID, 대상 주소를 결과에서 나누어 받는다
    record = route_record(route53, config, vpc_id)  # route_record 호출 결과를 기록 값으로 사용한다
    current_address = record["ResourceRecords"][0]["Value"]  # DB 전환의 현재 주소를 정한다
    if current_address not in {str(config.primary_private_ip), target_address}:  # 현재 주소 조건이 성립하지 않는 경우를 처리한다
        raise CutoverError("DB DNS가 예상 운영 또는 복구 주소를 가리키지 않습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return vpc_id, target_address, record  # DB 전환 처리 결과를 호출부에 반환한다


def wait_for_change(route53, change_id: str):  # DB 전환에서 for_change를 기다린다
    route53.get_waiter("resource_record_sets_changed").wait(Id=change_id, WaiterConfig={"Delay": 5, "MaxAttempts": 12})  # DB 전환에서 get_waiter을 호출한다


def cutover(  # DB 전환에서 cutover 작업을 처리한다
    ec2, s3, route53, config: RecoveryConfig, target_id: str, backup_id: str,  # EC2를 관련 항목에 포함한다
    *, apply: bool, on_change: Callable[[str], None] | None = None,  # apply를 cutover 처리에 사용한다
):  # cutover의 인수 구성을 마친다
    vpc_id, target_address, record = destination(ec2, route53, config, target_id)  # VPC ID, 대상 주소, 기록을 결과에서 나누어 받는다
    receipt = verified_receipt(s3, config, target_id, backup_id)  # verified_receipt 호출 결과를 receipt 값으로 사용한다
    current_address = record["ResourceRecords"][0]["Value"]  # DB 전환의 현재 주소를 정한다
    details = {  # DB 전환의 상세 내역을 정한다
        "endpoint": record["Name"], "database": receipt.database, "backup_id": backup_id,  # 엔드포인트 항목에 대응하는 값을 지정한다
        "recovery_instance": target_id, "current_ip": current_address, "recovery_ip": target_address,  # 복구 인스턴스 항목에 대응하는 값을 지정한다
    }  # cutover의 처리 범위를 닫는다
    if current_address == target_address:  # 현재 주소 값이 비교 기준과 일치하는지 확인한다
        return {**details, "state": "already_active"}  # DB 전환 처리 결과를 호출부에 반환한다
    if not apply:  # apply 조건이 성립하지 않는 경우를 처리한다
        return {**details, "state": "verified"}  # DB 전환 처리 결과를 호출부에 반환한다

    updated = {**record, "ResourceRecords": [{"Value": target_address}]}  # DB 전환의 수정을 정한다
    if enrolled_databases(ec2, config, target_id) != (vpc_id, target_address):  # DB 전환의 VPC 식별자 조건을 검사한다
        raise CutoverError("DNS 전환 직전 복구 EC2의 네트워크 주소가 변경됐습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    result = route53.change_resource_record_sets(  # change_resource_record_sets 호출 결과를 결과 값으로 사용한다
        HostedZoneId=config.hosted_zone_id,  # DB 전환의 HostedZoneId를 정한다
        ChangeBatch={  # DB 전환의 ChangeBatch을 정한다
            "Comment": f"Verified database restore {backup_id}",  # Comment 항목에 대응하는 값을 지정한다
            "Changes": [{"Action": "DELETE", "ResourceRecordSet": record}, {"Action": "CREATE", "ResourceRecordSet": updated}],  # 변경 목록 항목에 대응하는 값을 지정한다
        },  # cutover의 처리 범위를 닫는다
    )  # cutover의 인수 구성을 마친다
    change = result["ChangeInfo"]["Id"]  # DB 전환의 변경을 정한다
    if on_change is not None:  # on_change 값이 있는지 확인한다
        on_change(change)  # DB 전환에서 on_change를 호출한다
    wait_for_change(route53, change)  # DB 전환에서 wait_for_change를 호출한다
    if enrolled_databases(ec2, config, target_id) != (vpc_id, target_address):  # DB 전환의 VPC 식별자 조건을 검사한다
        raise CutoverError("DNS 전파 중 복구 EC2의 네트워크 주소가 변경됐습니다.")  # DB 전환에서 CutoverError을 호출부에 전달한다
    return {**details, "state": "active", "previous_ip": current_address, "current_ip": target_address, "change_id": change}  # DB 전환 처리 결과를 호출부에 반환한다


def main():  # DB 전환에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description=__doc__)  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("--config", required=True, type=Path, help="Terraform database_recovery JSON output")  # DB 전환에서 add_argument을 호출한다
    parser.add_argument("--target", required=True, help="Recovery instance ID")  # DB 전환에서 add_argument을 호출한다
    parser.add_argument("--backup-id", required=True)  # DB 전환에서 add_argument을 호출한다
    parser.add_argument("--apply", action="store_true")  # DB 전환에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다
    try:  # DB 전환 작업 중 발생할 예외를 이 범위에서 처리한다
        config = RecoveryConfig.model_validate_json(args.config.read_bytes())  # model_validate_json 호출 결과를 설정 값으로 사용한다
        session = boto3.Session(region_name=config.backup_region)  # Session 호출 결과를 세션 값으로 사용한다
        result = cutover(  # cutover 호출 결과를 결과 값으로 사용한다
            session.client("ec2"), session.client("s3"), session.client("route53"),  # DB 전환에서 client을 호출한다
            config, args.target, args.backup_id, apply=args.apply,  # 설정을 관련 항목에 포함한다
        )  # main의 인수 구성을 마친다
    except (OSError, ValueError, BotoCoreError, ClientError) as exc:  # DB 전환에서 OSError, ValueError, BotoCoreError을 받아 처리한다
        parser.exit(1, str(exc) + "\n")  # DB 전환에서 exit을 호출한다
    print(json.dumps(result, ensure_ascii=False))  # DB 전환에서 print을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # DB 전환에서 main을 호출한다
