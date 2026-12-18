"""등록한 스택의 마지막 인프라 삭제 때 남긴 전용 백업만 정리한다."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import sleep, time
import json

from botocore.config import Config
from botocore.exceptions import ClientError

from .stack_registration import registration_error
from .terraform.persistent_source import DATABASE_BACKUP
from .terraform.persistent_state import PersistentState, verify_tags, valid_name, checksum
from .terraform.contracts import write_runtime_json


def blocked():
    return registration_error(409, "STACK_BACKUP_UNVERIFIED",
                              "전용 백업의 소유권 또는 내용을 확인할 수 없습니다. 스택을 유지합니다.")


def absent(exc: ClientError) -> bool:
    return (exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404
            and not exc.response.get("ResponseMetadata", {}).get("HTTPHeaders", {}).get("x-amz-bucket-region")
            and exc.response.get("Error", {}).get("Code") in {"404", "NoSuchBucket", "NotFound"})


@dataclass
class Backup:
    s3: object
    identity: dict
    journal: Path
    versions: list[tuple[str, str, bool]]
    missing: bool = False

    @property
    def params(self):
        return {"Bucket": self.identity["bucket"], "ExpectedBucketOwner": self.identity["account"]}

    def verify_owner(self, info=None):
        if info is None:
            info = self.s3.head_bucket(**self.params)
        region = info.get("BucketRegion") or info["ResponseMetadata"]["HTTPHeaders"].get("x-amz-bucket-region")
        project = self.identity["stack_id"]
        if region != self.identity["region"]:
            raise blocked()
        verify_tags(self.s3, self.params, project)
        if self.s3.get_bucket_versioning(**self.params).get("Status") != "Enabled":
            raise blocked()
        if self.s3.list_multipart_uploads(**self.params, MaxUploads=1).get("Uploads"):
            raise registration_error(409, "STACK_BACKUP_BUSY", "S3 업로드를 마친 뒤 다시 확인하세요.")

    def inventory(self):
        entries = []
        for page in self.s3.get_paginator("list_object_versions").paginate(**self.params):
            for key in ("Versions", "DeleteMarkers"):
                for item in page.get(key, ()):
                    if not item["Key"].startswith(("backups/", "receipts/")) or not item["VersionId"]:
                        raise blocked()
                    entries.append((item["Key"], item["VersionId"], key == "DeleteMarkers"))
        return sorted(entries)

    def summary(self):
        markers = sum(entry[2] for entry in self.versions)
        return {"bucket": self.identity["bucket"], "versions": len(self.versions) - markers,
                "markers": markers, "removed": self.missing}

    def digest(self):
        return sha256(json.dumps([self.identity, self.missing, self.versions],
                                 sort_keys=True).encode()).hexdigest()

    def prepare_destroy(self, runner, lock, fingerprint):
        persistent = PersistentState(runner, lock, self.identity["account"], self.identity["bucket"])
        # 인프라를 지운 뒤에는 세트가 없어도 소유권을 확인한 기존 백업의 전용 구성을 사용한다.
        persistent.prepare(DATABASE_BACKUP)
        imported = not persistent.check_state(allow_empty=True)
        if imported:
            # 가져오기 계획은 버킷·설정 5개의 주소만 허용한다. 리소스 생성/삭제는 거부한다.
            digest, _ = persistent.plan("import")
            persistent.apply("import", digest)
        persistent.check_state()
        digest, actions = persistent.plan("delete")
        evidence = {"identity": self.identity, "preview": fingerprint, "plan": digest,
                    "expires": int(time()) + 600, "state": checksum(persistent.state)}
        write_runtime_json(persistent.folder / "delete.json", evidence)
        return {"digest": digest, "actions": [address for address, _ in actions], "imported": imported}

    def destroy(self, runner, lock, fingerprint, plan):
        persistent = PersistentState(runner, lock, self.identity["account"], self.identity["bucket"])
        if self.missing:
            persistent.check_state(destroyed=True)
            return
        evidence_path = persistent.folder / "delete.json"
        if not plan or not evidence_path.is_file() or evidence_path.is_symlink():
            raise blocked()
        evidence = json.loads(evidence_path.read_bytes())
        if (evidence.get("plan") != plan or evidence.get("identity") != self.identity
                or evidence.get("preview") != fingerprint or time() >= evidence.get("expires", 0)
                or evidence.get("state") != checksum(persistent.state)):
            raise registration_error(409, "STACK_PLAN_CHANGED", "삭제 계획이 바뀌었거나 만료됐습니다. 다시 확인하세요.")
        persistent.check_state()
        self.verify_owner()
        if self.inventory() != self.versions:
            raise registration_error(409, "STACK_BACKUP_CHANGED", "백업이 변경됐습니다. 삭제 계획을 다시 확인하세요.")
        # 구성과 승인한 계획이 일치할 때만 삭제 시작 기록을 남긴다.
        persistent.apply("delete", plan, before_apply=lambda: write_runtime_json(self.journal, self.identity))
        self.wait_for_absence()

    def wait_for_absence(self):
        # Terraform이 삭제를 마쳐도 첫 HEAD가 직전 응답을 돌려줄 수 있다. 조회만 재시도한다.
        for pause in (0, 1, 2, 4, 6):
            if pause:
                sleep(pause)
            try:
                self.s3.head_bucket(**self.params)
            except ClientError as exc:
                if absent(exc):
                    return
                raise
        raise registration_error(409, "STACK_BACKUP_PENDING",
                                 "Terraform 삭제가 끝났습니다. 잠시 뒤 ‘다시 확인’을 눌러 등록을 정리하세요.")


def inspect_backup(runner, run_id, name: str, previous_vpc: str | None):
    target = runner.target
    session = runner.aws_session()
    config = Config(connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 2})

    def client(service):
        return session.client(service, region_name=target.region, config=config)

    account = client("sts").get_caller_identity()["Account"]
    if not valid_name(account, target.project, name):
        raise blocked()
    ec2 = client("ec2")
    for field, value in (("tag:Project", target.project), ("vpc-id", previous_vpc)):
        if value and ec2.describe_vpcs(Filters=[{"Name": field, "Values": [value]}])["Vpcs"]:
            raise registration_error(409, "STACK_VPC_EXISTS", "AWS에 VPC가 남아 있습니다. 인프라를 확인하세요.")
    identity = {"stack_id": target.stack_id, "lineage": str(target.lineage), "destroy": str(run_id),
                "bucket": name, "region": target.region, "account": account}
    backup = Backup(client("s3"), identity, runner.runtime / "stack-removal.json", [])
    try:
        head = backup.s3.head_bucket(**backup.params)
    except ClientError as exc:
        if not absent(exc) or not backup.journal.is_file() or json.loads(backup.journal.read_bytes()) != identity:
            raise
        backup.missing = True
        return backup
    backup.verify_owner(head)
    backup.versions = backup.inventory()
    return backup
