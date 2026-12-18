"""DB 백업을 명시한 웹 구성만 인프라 계획에 별도 Terraform 계획을 추가한다."""
from hashlib import sha256
import json
from pathlib import Path

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from lark.exceptions import LarkError

from .contracts import ExecutionError
from .persistent_source import DATABASE_BACKUP
from .persistent_state import PersistentState, valid_name, verify_tags
from ..terraform_configurations import parse_configuration
from ..terraform_variables import PlannedResourceChange


def selected_backup_profile(runner, configuration) -> str | None:
    target = runner.target
    if (not configuration or target.terraform_only or not target.web_managed
            or target.vpc_id or target.bound_vpc_id):
        return None
    descriptor = configuration / "albatross-stack.json"
    if not descriptor.is_file():
        return None
    profile = json.loads(descriptor.read_bytes()).get("persistent")
    if profile is not None and profile != DATABASE_BACKUP:
        raise ExecutionError("persistent_scope")
    return profile


def backups_enabled(configuration: Path):
    """Terraform과 같은 순서로 기본값과 자동 입력을 읽는다. 실제 계획의 출력도 다시 대조한다."""
    source = configuration / "database-backup.tf"
    if not source.is_file():
        raise ExecutionError("persistent_scope")
    try:
        parsed = parse_configuration(source.read_bytes(), json_format=False)
        value = next(var["enable_db_backups"]["default"] for var in parsed["variable"]
                     if "enable_db_backups" in var)
        paths = [configuration / "terraform.tfvars", configuration / "terraform.tfvars.json"]
        paths.extend(sorted([*configuration.glob("*.auto.tfvars"), *configuration.glob("*.auto.tfvars.json")]))
        for path in paths:
            if path.is_file():
                inputs = parse_configuration(path.read_bytes(), json_format=path.suffix == ".json")
                value = inputs.get("enable_db_backups", value)
    except (StopIteration, LarkError, ValueError, TypeError, KeyError):
        raise ExecutionError("persistent_scope") from None
    if not isinstance(value, bool):
        raise ExecutionError("persistent_scope")
    return value


def account_id(runner):
    return runner.aws_session().client("sts", region_name=runner.target.region,
        config=Config(connect_timeout=3, read_timeout=8, retries={"total_max_attempts": 2})
    ).get_caller_identity()["Account"]


def state_bucket(runner):
    path = runner.runtime / "persistent" / "terraform.tfstate"
    if path.is_symlink() or path.parent.is_symlink():
        raise ExecutionError("persistent_scope")
    if not path.is_file():
        return None
    inputs = path.parent / "terraform.tfvars.json"
    if inputs.is_symlink() or not inputs.is_file():
        raise ExecutionError("persistent_scope")
    try:
        params = json.loads(inputs.read_bytes())
        persistent = PersistentState(runner, None, params["account"], params["bucket_name"])
        if persistent.params != params:
            raise ExecutionError("persistent_scope")
        # 배포 뒤 백업을 껐거나 인프라 삭제를 다시 해도 전용 버킷의 이력을 남긴다.
        if persistent.check_state(allow_empty=True):
            return persistent.bucket
    except (KeyError, ValueError, TypeError):
        raise ExecutionError("persistent_scope") from None
    return None


def plan_backup(runner, lock, configuration: Path, stored, console, *, profile: str):
    """보존 버킷은 가져오고 신규 버킷은 스택별로 고정한 이름을 두 계획에 똑같이 전달한다."""
    target = runner.target
    current = json.loads((runner.root / "terraform.tfstate").read_bytes())
    if any(r["type"] == "aws_s3_bucket" and r["name"] == "database" and r["instances"]
           for r in current["resources"]):
        # 기존에 가동 중인 단일 state는 인프라 삭제 전까지 그대로 둔다.
        return []
    try:
        account = account_id(runner)
        owned = state_bucket(runner)
        retained = stored.retained_backup_bucket
        if owned and retained and owned != retained:
            raise ExecutionError("persistent_scope")
        bucket = owned or retained
        if not bucket:
            settings = parse_configuration((configuration / "team.auto.tfvars").read_bytes(), json_format=False)
            prefix = settings["team_defaults"].get("db_backup_bucket_prefix", "albatross-db")
            token = sha256(str(target.lineage).encode()).hexdigest()
            stem = f"{prefix}-{account}-{target.project[:10].strip('-')}-"
            if len(stem) > 47:
                raise ExecutionError("persistent_scope")
            bucket = stem + token[:63 - len(stem)]
        if not valid_name(account, target.project, bucket):
            raise ExecutionError("persistent_scope")
        persistence = PersistentState(runner, lock, account, bucket, console)
        if retained and not owned:
            s3 = runner.aws_session().client("s3", region_name=target.region)
            verify_tags(s3, {"Bucket": bucket, "ExpectedBucketOwner": account}, target.project)
        persistence.prepare(profile)
        kind = "import" if retained and not owned else "create"
        digest, actions = persistence.plan(kind)
    except (BotoCoreError, ClientError):
        raise ExecutionError("backup_reuse_unavailable") from None
    stored.retained_backup_bucket = bucket
    stored.persistent_account = account
    stored.persistent_kind = kind
    stored.persistent_digest = digest
    return [PlannedResourceChange(address="persistent." + address,
                                  actions=["read" if action == "import" else action])
            for address, action in actions]


def apply_backup(runner, lock, stored, console):
    if not stored.persistent_digest:
        return
    persistent = PersistentState(runner, lock, stored.persistent_account, stored.retained_backup_bucket, console)
    persistent.apply(stored.persistent_kind, stored.persistent_digest)
    outputs = json.loads(persistent.state.read_bytes())["outputs"]
    if outputs.get("bucket_name", {}).get("value") != stored.retained_backup_bucket:
        raise ExecutionError("persistent_scope")
