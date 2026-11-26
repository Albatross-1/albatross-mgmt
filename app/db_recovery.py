"""Restore one enrolled database from a selected backup and switch its private DNS."""

import argparse
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import sleep

import boto3
from botocore.exceptions import (
    BotoCoreError, ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError,
)

from .db_cutover import (
    BackupManifest, CutoverError, PrimaryNotFenced, RecoveryConfig, cutover, destination, enrolled_databases,
    source_backup, verified_receipt, wait_for_change,
)
from .recovery_status import (
    WATCH_FILENAME, RecoveryPhase, RecoveryStatus, RecoveryWatch, WatchPhase, read_recovery_status,
    write_recovery_status, write_recovery_watch,
)


def latest_backup(s3, config: RecoveryConfig) -> BackupManifest:
    archives = {}
    manifests = []
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=config.backup_bucket, Prefix="backups/")
    for page in pages:
        for item in page.get("Contents", []):
            entry = re.fullmatch(r"backups/([a-f0-9]{32})/(data\.dump|manifest\.json)", item["Key"])
            if not entry:
                continue
            backup_id, name = entry.groups()
            if name == "data.dump":
                archives[backup_id] = item["Size"]
            else:
                manifests.append((item["LastModified"], backup_id))

    latest = None
    latest_order = None
    for uploaded_at, backup_id in manifests:
        if not archives.get(backup_id):
            continue
        try:
            manifest = source_backup(s3, config, backup_id)
        except ValueError:
            continue
        except ClientError as exc:
            if exc.response["Error"]["Code"] in {"NoSuchKey", "404"}:
                continue
            raise
        if manifest.archive_bytes != archives[backup_id]:
            continue
        order = (manifest.created_at is not None, manifest.created_at or uploaded_at, uploaded_at, backup_id)
        if latest_order is None or order > latest_order:
            latest = manifest
            latest_order = order
    if latest is not None:
        return latest
    raise CutoverError("현재 운영 DB와 일치하는 완료 백업을 S3에서 찾지 못했습니다.")


def matching_recovery(previous: RecoveryStatus | None, config: RecoveryConfig, vpc: str, endpoint: str) -> RecoveryStatus | None:
    if previous and (
        previous.region == config.backup_region and previous.project == config.backup_project
        and previous.vpc_id == vpc and previous.primary_id == config.primary_id
        and previous.endpoint == endpoint and previous.hosted_zone_id in {None, config.hosted_zone_id}
    ):
        return previous
    return None


def select_latest_backup(ec2, s3, route53, config: RecoveryConfig, target: str, journal: Path) -> str:
    vpc, address, record = destination(ec2, route53, config, target)
    previous = matching_recovery(read_recovery_status(journal), config, vpc, record["Name"])
    if previous and previous.target_id == target:
        return previous.backup_id
    if record["ResourceRecords"][0]["Value"] == address:
        raise CutoverError("이미 활성화된 복구 DB는 적용에 사용한 --backup-id를 지정해 확인하세요.")
    return latest_backup(s3, config).backup_id


def wait_for_primary_stop(
    ec2, config: RecoveryConfig, target: str, *, heartbeat: Callable[[], None] | None = None,
) -> None:
    print("운영 DB EC2의 중지 또는 종료를 기다립니다.", file=sys.stderr, flush=True)
    errors = 0
    while True:
        try:
            enrolled_databases(ec2, config, target)
        except PrimaryNotFenced:
            errors = 0
            if heartbeat is not None:
                heartbeat()
            sleep(5)
        except (ClientError, ConnectionClosedError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError) as exc:
            if isinstance(exc, ClientError):
                code = exc.response.get("Error", {}).get("Code")
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
                if status not in {429, 500, 502, 503, 504} and code not in {"Throttling", "ThrottlingException", "RequestLimitExceeded"}:
                    raise
            errors += 1
            if errors > 5:
                raise
            sleep(min(5 * 2 ** (errors - 1), 30))
        else:
            return


def recover(
    ec2, s3, route53, config: RecoveryConfig, target: str, backup: str,
    *, restore, publish, apply: bool, previous: RecoveryStatus | None = None, verify: Callable[[str], None] | None = None,
):
    vpc_id, address, record = destination(ec2, route53, config, target)
    previous = matching_recovery(previous, config, vpc_id, record["Name"])
    same_request = previous is not None and (previous.target_id, previous.backup_id) == (target, backup)
    change_id = None
    if (
        apply and previous and previous.hosted_zone_id == config.hosted_zone_id
        and previous.phase in {"switching_dns", "dns_failed"} and previous.change_id
    ):
        if not same_request:
            raise CutoverError("전파를 확인 중인 작업과 같은 복구 대상 및 백업을 지정하세요.")
        change_id = previous.change_id
    source = source_backup(s3, config, backup)

    def record_phase(phase: RecoveryPhase):
        publish(RecoveryStatus(
            region=config.backup_region, project=config.backup_project, vpc_id=vpc_id,
            primary_id=config.primary_id, target_id=target, backup_id=backup,
            backup_created_at=source.created_at, endpoint=record["Name"], phase=phase, updated_at=datetime.now(UTC),
            hosted_zone_id=config.hosted_zone_id, change_id=change_id,
        ))

    def confirm_record():
        result = cutover(ec2, s3, route53, config, target, backup, apply=False)
        if result["state"] != "already_active":
            raise CutoverError("복구 대상의 DB DNS 레코드를 확인하지 못했습니다.")
        return result

    def submitted(identifier: str):
        nonlocal change_id
        change_id = identifier
        record_phase("switching_dns")

    if change_id is None:
        if record["ResourceRecords"][0]["Value"] == address:
            if previous and previous.phase in {"dns_active", "dns_observed"} and not same_request:
                raise CutoverError("현재 사용 중인 복구 기록과 같은 대상 및 백업을 지정하세요.")
            result = confirm_record()
            already_confirmed = previous and same_request and (
                previous.phase == "dns_observed"
                or (previous.phase == "dns_active" and previous.change_id and previous.hosted_zone_id == config.hosted_zone_id)
            )
            if apply and not already_confirmed:
                if verify is None:
                    raise CutoverError("복구 DB에서 현재 백업 식별자와 앱 조회를 직접 확인해야 합니다.")
                verify(address)
                result = confirm_record()
                record_phase("dns_observed")
            return result
        if not apply:
            return {"state": "ready_to_restore", "endpoint": record["Name"], "database": source.database,
                    "backup_id": backup, "backup_created_at": source.created_at.isoformat() if source.created_at else None,
                    "recovery_instance": target, "recovery_ip": address}

        record_phase("restoring")
        try:
            restore(address)
            verified_receipt(s3, config, target, backup)
        except (OSError, LookupError, ValueError, BotoCoreError, ClientError, subprocess.SubprocessError, KeyboardInterrupt):
            record_phase("restore_failed")
            raise

    record_phase("switching_dns")
    try:
        if change_id is not None:
            wait_for_change(route53, change_id)
            result = {**confirm_record(), "change_id": change_id}
        else:
            result = cutover(ec2, s3, route53, config, target, backup, apply=True, on_change=submitted)
    except (OSError, LookupError, ValueError, BotoCoreError, ClientError, KeyboardInterrupt):
        record_phase("dns_failed")
        raise
    record_phase("dns_active" if change_id is not None else "dns_observed")
    return result


def run_restore(
    inventory: Path, variables: Path, config: RecoveryConfig, target: str, backup: str, address: str,
    *, ask_vault_pass: bool, vault_password_file: Path | None = None, playbook_dir: Path | None = None,
    ssh_files: tuple[Path, Path] | None = None, verify_only: bool = False,
):
    data = json.loads(inventory.read_bytes())
    enrolled = data["all"]
    hosts = enrolled["children"]["db_restore"]["hosts"]
    host = hosts.get(target)
    if not host or host.get("albatross_node_id") != target or host.get("ansible_host") != address:
        raise CutoverError("Ansible 복구 인벤토리의 EC2 ID와 프라이빗 주소를 확인하세요.")

    if ssh_files:
        if not re.fullmatch(r"i-[a-f0-9]+", target):
            raise CutoverError("복구 인벤토리의 EC2 ID 형식을 확인하세요.")
        identity, known_hosts = ssh_files
        host = {
            **host,
            "ansible_private_key_file": str(identity),
            "ansible_ssh_common_args": shlex.join([
                "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}",
                "-o", f"HostKeyAlias={target}", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
                "-o", "PreferredAuthentications=publickey", "-o", "ForwardAgent=no",
            ]),
        }

    checkout = playbook_dir or Path(__file__).resolve().parents[2] / "mgmt-ansible"
    extra = {**host, **config.model_dump(mode="json", exclude_none=True), "db_backup_id": backup,
             "albatross_node_id": target, "ansible_connection": "ssh"}
    if networks := enrolled.get("vars", {}).get("db_app_networks"):
        extra["db_app_networks"] = networks
    if verify_only:
        extra["db_verify_only"] = True
    playbook = "recover-db.yml" if extra.get("db_app_networks") and not verify_only else "restore-db.yml"
    with TemporaryDirectory(prefix="albatross-db-restore-") as temporary:
        frozen = Path(temporary) / "inventory.json"
        frozen.write_text(json.dumps({"db_restore": {"hosts": {target: host}}}), encoding="utf-8")
        args = ["ansible-playbook", "-i", str(frozen), str(checkout / playbook), "--limit", target,
                "-e", f"@{variables}", "-e", json.dumps(extra)]
        if ask_vault_pass:
            args.append("--ask-vault-pass")
        elif vault_password_file:
            args.extend(("--vault-password-file", str(vault_password_file)))
        subprocess.run(args, cwd=checkout, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path, help="Terraform database-recovery.json")
    parser.add_argument("--inventory", required=True, type=Path, help="Terraform deployment.json")
    parser.add_argument("--variables", required=True, type=Path, help="Ansible Vault with the application DB variables")
    parser.add_argument("--target", help="Recovery EC2 ID; optional when exactly one target is enrolled")
    parser.add_argument("--playbook-dir", type=Path, help="Directory containing the recovery playbooks")
    parser.add_argument("--ssh-key", type=Path, help="Recovery SSH identity path visible to this process")
    parser.add_argument("--known-hosts", type=Path, help="Verified SSH host-key file, keyed by EC2 ID")
    backups = parser.add_mutually_exclusive_group(required=True)
    backups.add_argument("--backup-id", help="Restore a specific backup")
    backups.add_argument("--latest", action="store_true", help="Use the latest complete backup or retry the current recovery")
    parser.add_argument("--watch", action="store_true", help="Wait for the enrolled primary to stop or terminate before one recovery")
    vault = parser.add_mutually_exclusive_group()
    vault.add_argument("--ask-vault-pass", action="store_true")
    vault.add_argument("--vault-password-file", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    def publish_watch(phase: WatchPhase):
        if args.watch and args.apply and config.vpc_id:
            write_recovery_watch(path.with_name(WATCH_FILENAME), RecoveryWatch(
                region=config.backup_region, project=config.backup_project, vpc_id=config.vpc_id,
                primary_id=config.primary_id, target_id=target, phase=phase, updated_at=datetime.now(UTC),
            ))

    def execute():
        try:
            if args.watch:
                wait_for_primary_stop(ec2, config, target, heartbeat=lambda: publish_watch("waiting"))
                publish_watch("fenced")
            backup = args.backup_id if args.backup_id is not None else select_latest_backup(
                ec2, s3, route53, config, target, path,
            )

            def run(address: str, *, verify_only: bool = False):
                run_restore(
                    args.inventory.resolve(), args.variables.resolve(), config, target, backup, address,
                    ask_vault_pass=args.ask_vault_pass, vault_password_file=vault_password_file,
                    playbook_dir=playbook_dir, ssh_files=ssh_files, verify_only=verify_only,
                )

            result = recover(
                ec2, s3, route53, config, target, backup,
                restore=run, verify=lambda address: run(address, verify_only=True),
                publish=lambda status: write_recovery_status(path, status), apply=args.apply,
                previous=read_recovery_status(path) if args.apply else None,
            )
        except (OSError, LookupError, ValueError, BotoCoreError, ClientError, subprocess.SubprocessError):
            publish_watch("failed")
            raise
        publish_watch("completed")
        return result

    try:
        if (args.ssh_key is None) != (args.known_hosts is None):
            raise CutoverError("복구 SSH 키와 검증한 호스트 키 파일을 함께 지정하세요.")
        playbook_dir = args.playbook_dir.resolve(strict=True) if args.playbook_dir else None
        ssh_files = (args.ssh_key.resolve(strict=True), args.known_hosts.resolve(strict=True)) if args.ssh_key else None
        if ssh_files and not all(file.is_file() for file in (*ssh_files, args.inventory, args.variables)):
            raise CutoverError("복구 SSH 설정과 Ansible 인벤토리·Vault 파일의 경로를 확인하세요.")
        vault_password_file = args.vault_password_file.resolve(strict=True) if args.vault_password_file else None
        if args.apply and vault_password_file:
            vault_check = subprocess.run(
                ["ansible-vault", "view", "--vault-password-file", str(vault_password_file), str(args.variables.resolve())],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
            )
            if vault_check.returncode:
                raise CutoverError("복구용 Ansible Vault와 암호 파일을 확인하세요.")
        config = RecoveryConfig.model_validate_json(args.config.read_bytes())
        path = args.config.resolve().with_name("database-recovery-status.json")
        target = args.target
        if target is None:
            if len(config.restore_ids) != 1:
                raise CutoverError("복구 EC2가 여러 대이거나 등록되지 않았습니다. --target을 확인하세요.")
            target = config.restore_ids[0]
        session = boto3.Session(region_name=config.backup_region)
        ec2, s3, route53 = session.client("ec2"), session.client("s3"), session.client("route53")
        if args.apply:
            import fcntl

            with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise CutoverError("이 관리 서버에서 DB 복구가 진행 중입니다.") from None
                result = execute()
        else:
            result = execute()
    except CutoverError as exc:
        parser.exit(1, f"{exc}\n")
    except (OSError, LookupError, ValueError, ImportError, BotoCoreError, ClientError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"DB 복구 작업을 마치지 못했습니다 ({type(exc).__name__}).\n")
    except KeyboardInterrupt:
        parser.exit(130, "DB 복구 작업이 중단됐습니다.\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
