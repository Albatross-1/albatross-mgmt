"""Switch the project private DB record after a fenced, verified restore."""

import argparse
import json
import re
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Literal

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import AwareDatetime, BaseModel, Field


class CutoverError(ValueError):
    pass


class PrimaryNotFenced(CutoverError):
    pass


class RecoveryConfig(BaseModel):
    backup_bucket: str
    backup_region: str
    backup_project: str
    hosted_zone_id: str
    primary_id: str
    primary_private_ip: IPv4Address
    restore_ids: list[str]
    vpc_id: str | None = None
    primary_availability_zone: str | None = None
    db_app_networks: list[IPv4Network] | None = None


class BackupIdentity(BaseModel):
    schema_version: Literal[1] = Field(alias="schema")
    project: str
    source_instance_id: str
    database: str
    backup_id: str
    archive_sha256: str


class BackupManifest(BackupIdentity):
    archive_bytes: int | None = Field(default=None, gt=0)
    created_at: AwareDatetime | None = None


class RestoreReceipt(BackupIdentity):
    instance_id: str
    verified: Literal[True]


def read_s3_json(s3, bucket: str, key: str):
    reply = s3.get_object(Bucket=bucket, Key=key)
    with reply["Body"] as body:
        blob = body.read(16_385)
    if len(blob) > 16_384:
        raise CutoverError("백업 확인 파일이 예상 크기를 초과했습니다.")
    return json.loads(blob)


def describe_instance(ec2, instance_id: str):
    try:
        result = ec2.describe_instances(InstanceIds=[instance_id])
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "InvalidInstanceID.NotFound":
            return None
        raise
    return next(
        (node for reservation in result["Reservations"] for node in reservation["Instances"]
         if node["InstanceId"] == instance_id),
        None,
    )


def verify_role(node, project: str, role: str):
    tags = {tag["Key"]: tag["Value"] for tag in node.get("Tags", [])}
    if tags.get("Project") != project or tags.get("Role") != role:
        raise CutoverError("인스턴스의 Project 또는 Role 태그가 복구 구성과 다릅니다.")


def verify_released_address(ec2, vpc_id: str, address: IPv4Address):
    interfaces = ec2.get_paginator("describe_network_interfaces").paginate(Filters=[
        {"Name": "vpc-id", "Values": [vpc_id]},
        {"Name": "addresses.private-ip-address", "Values": [str(address)]},
    ])
    if any(page["NetworkInterfaces"] for page in interfaces):
        raise CutoverError("기존 운영 DB 주소가 아직 VPC 네트워크 인터페이스에 할당되어 있습니다.")


def enrolled_databases(ec2, config: RecoveryConfig, target_id: str):
    if target_id not in config.restore_ids or target_id == config.primary_id:
        raise CutoverError("등록된 복구 EC2를 지정하세요.")
    target = describe_instance(ec2, target_id)
    if not target or target["State"]["Name"] != "running":
        raise CutoverError("등록된 복구 EC2가 실행 중인지 확인하세요.")
    verify_role(target, config.backup_project, "db_restore")
    vpc = target.get("VpcId")
    if not vpc or (config.vpc_id and vpc != config.vpc_id):
        raise CutoverError("복구 EC2가 Terraform에 등록된 프로젝트 VPC에 있어야 합니다.")
    zone = target.get("Placement", {}).get("AvailabilityZone")
    target_address = IPv4Address(target["PrivateIpAddress"])
    if target_address == config.primary_private_ip:
        raise CutoverError("복구 EC2에 운영 DB와 다른 프라이빗 IP가 필요합니다.")

    source = describe_instance(ec2, config.primary_id)
    if source is None:
        if not config.vpc_id or not config.primary_availability_zone:
            raise CutoverError("운영 EC2가 조회되지 않습니다. 최초 배포 시 저장한 VPC와 운영 DB의 AZ가 필요합니다.")
        primary_zone = config.primary_availability_zone
        verify_released_address(ec2, vpc, config.primary_private_ip)
    else:
        verify_role(source, config.backup_project, "db")
        if source.get("VpcId") != vpc:
            raise CutoverError("같은 프로젝트 VPC의 복구 인스턴스를 사용하세요.")
        if source.get("PrivateIpAddress", str(config.primary_private_ip)) != str(config.primary_private_ip):
            raise CutoverError("운영 DB IP가 배포 인벤토리와 다릅니다.")
        primary_zone = source.get("Placement", {}).get("AvailabilityZone") or config.primary_availability_zone
        if config.primary_availability_zone and primary_zone != config.primary_availability_zone:
            raise CutoverError("운영 DB의 AZ가 배포 인벤토리와 다릅니다.")

    if not zone or not primary_zone or primary_zone == zone:
        raise CutoverError("운영 DB와 다른 AZ의 복구 인스턴스를 사용하세요.")
    if source is not None and source["State"]["Name"] not in {"stopped", "terminated"}:
        raise PrimaryNotFenced("전환 전에 운영 EC2가 중지 또는 종료되어야 합니다.")
    return vpc, str(target_address)


def source_backup(s3, config: RecoveryConfig, backup_id: str, *, enrolled_sources: set[str] | None = None) -> BackupManifest:
    if not re.fullmatch(r"[a-f0-9]{32}", backup_id):
        raise CutoverError("백업 작업 ID를 확인하세요.")
    manifest = BackupManifest.model_validate(read_s3_json(s3, config.backup_bucket, f"backups/{backup_id}/manifest.json"))
    if (
        manifest.source_instance_id not in (enrolled_sources if enrolled_sources is not None else {config.primary_id})
        or manifest.project != config.backup_project or manifest.backup_id != backup_id
        or not re.fullmatch(r"[a-f0-9]{64}", manifest.archive_sha256)
    ):
        raise CutoverError("백업 확인 파일이 운영 DB와 일치하지 않습니다.")
    return manifest


def verified_receipt(s3, config: RecoveryConfig, target_id: str, backup_id: str) -> RestoreReceipt:
    manifest = source_backup(s3, config, backup_id)
    receipt = RestoreReceipt.model_validate(read_s3_json(s3, config.backup_bucket, f"receipts/{target_id}/{backup_id}.json"))
    identity_fields = set(BackupIdentity.model_fields)
    if (
        receipt.instance_id != target_id
        or receipt.model_dump(include=identity_fields) != manifest.model_dump(include=identity_fields)
    ):
        raise CutoverError("복구 확인서가 원본 백업 및 대상 EC2와 일치하지 않습니다.")
    return receipt


def route_record(route53, config: RecoveryConfig, vpc_id: str):
    zone = route53.get_hosted_zone(Id=config.hosted_zone_id)
    if not zone["HostedZone"].get("Config", {}).get("PrivateZone") or not any(
        network["VPCId"] == vpc_id and network["VPCRegion"] == config.backup_region
        for network in zone.get("VPCs", [])
    ):
        raise CutoverError("프로젝트 VPC에 연결된 사설 DNS 영역을 지정하세요.")
    name = "db." + zone["HostedZone"]["Name"].rstrip(".") + "."
    records = route53.list_resource_record_sets(
        HostedZoneId=config.hosted_zone_id, StartRecordName=name, StartRecordType="A", MaxItems="1",
    )["ResourceRecordSets"]
    if not records:
        raise CutoverError("운영 DB DNS 레코드를 찾지 못했습니다.")
    record = records[0]
    if (
        record["Name"] != name or record["Type"] != "A"
        or set(record) != {"Name", "Type", "TTL", "ResourceRecords"}
        or len(record["ResourceRecords"]) != 1
    ):
        raise CutoverError("DB DNS의 단일 A 레코드를 확인하세요.")
    return record


def destination(ec2, route53, config: RecoveryConfig, target_id: str):
    vpc_id, target_address = enrolled_databases(ec2, config, target_id)
    record = route_record(route53, config, vpc_id)
    current_address = record["ResourceRecords"][0]["Value"]
    if current_address not in {str(config.primary_private_ip), target_address}:
        raise CutoverError("DB DNS가 예상 운영 또는 복구 주소를 가리키지 않습니다.")
    return vpc_id, target_address, record


def wait_for_change(route53, change_id: str):
    route53.get_waiter("resource_record_sets_changed").wait(Id=change_id, WaiterConfig={"Delay": 5, "MaxAttempts": 12})


def cutover(
    ec2, s3, route53, config: RecoveryConfig, target_id: str, backup_id: str,
    *, apply: bool, on_change: Callable[[str], None] | None = None,
):
    vpc_id, target_address, record = destination(ec2, route53, config, target_id)
    receipt = verified_receipt(s3, config, target_id, backup_id)
    current_address = record["ResourceRecords"][0]["Value"]
    details = {
        "endpoint": record["Name"], "database": receipt.database, "backup_id": backup_id,
        "recovery_instance": target_id, "current_ip": current_address, "recovery_ip": target_address,
    }
    if current_address == target_address:
        return {**details, "state": "already_active"}
    if not apply:
        return {**details, "state": "verified"}

    updated = {**record, "ResourceRecords": [{"Value": target_address}]}
    if enrolled_databases(ec2, config, target_id) != (vpc_id, target_address):
        raise CutoverError("DNS 전환 직전 복구 EC2의 네트워크 주소가 변경됐습니다.")
    result = route53.change_resource_record_sets(
        HostedZoneId=config.hosted_zone_id,
        ChangeBatch={
            "Comment": f"Verified database restore {backup_id}",
            "Changes": [{"Action": "DELETE", "ResourceRecordSet": record}, {"Action": "CREATE", "ResourceRecordSet": updated}],
        },
    )
    change = result["ChangeInfo"]["Id"]
    if on_change is not None:
        on_change(change)
    wait_for_change(route53, change)
    if enrolled_databases(ec2, config, target_id) != (vpc_id, target_address):
        raise CutoverError("DNS 전파 중 복구 EC2의 네트워크 주소가 변경됐습니다.")
    return {**details, "state": "active", "previous_ip": current_address, "current_ip": target_address, "change_id": change}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Terraform database_recovery JSON output")
    parser.add_argument("--target", required=True, help="Recovery instance ID")
    parser.add_argument("--backup-id", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        config = RecoveryConfig.model_validate_json(args.config.read_bytes())
        session = boto3.Session(region_name=config.backup_region)
        result = cutover(
            session.client("ec2"), session.client("s3"), session.client("route53"),
            config, args.target, args.backup_id, apply=args.apply,
        )
    except (OSError, ValueError, BotoCoreError, ClientError) as exc:
        parser.exit(1, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
