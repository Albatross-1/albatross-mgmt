"""스택 수명과 함께하는 별도 로컬 Terraform 루트. VPC state는 이 실행기에 전달하지 않는다."""
from __future__ import annotations

from hashlib import sha256
import json
import logging
import re

from botocore.exceptions import BotoCoreError

from .contracts import ExecutionError, write_runtime_json
from .persistent_source import BUCKET, DATABASE_BACKUP, RESOURCES, read_profile


def verify_tags(client, params, project):
    expected = {"ManagedBy": "Terraform", "AlbatrossDatabaseBackup": "true",
                "Project": project, "Name": f"{project}-database-backups"}
    tags = {tag["Key"]: tag["Value"] for tag in client.get_bucket_tagging(**params)["TagSet"]}
    if not expected.items() <= tags.items():
        raise ExecutionError("persistent_scope")


def checksum(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ExecutionError("persistent_plan_changed")
    return sha256(path.read_bytes()).hexdigest()


def valid_name(account, project, bucket):
    return (re.fullmatch(r"\d{12}", account) and len(bucket) <= 63
            and re.fullmatch(r"[a-z0-9.-]+-" + account + "-" + re.escape(project[:10].strip("-"))
                             + r"-[a-z0-9]+", bucket))


def inspect_changes(plan, name, *, destroy=False, importing=False):
    """승인할 주소, 동작과 실제 버킷을 대조한다. 가져오기는 AWS 설정을 바꾸지 않는다."""
    if not plan.get("complete") or plan.get("errored") or plan.get("action_invocations"):
        raise ExecutionError("persistent_plan_invalid")
    seen, actions = set(), []
    for row in plan.get("resource_changes", []):
        address, change = row["address"], row["change"]
        if (address not in RESOURCES or address in seen or row.get("previous_address")
                or row.get("provider_name") != "registry.terraform.io/hashicorp/aws"):
            raise ExecutionError("persistent_scope")
        seen.add(address)
        op = change["actions"]
        if op not in ([["delete"]] if destroy else [["create"], ["no-op"], ["update"]]):
            raise ExecutionError("persistent_scope")
        before, after = change.get("before"), change.get("after")
        if not (before or after) or any(v.get("bucket") != name for v in (before, after) if v):
            raise ExecutionError("persistent_scope")
        if address == BUCKET and (before if destroy else after).get("force_destroy") is not True:
            raise ExecutionError("persistent_scope")
        adoption = change.get("importing")
        if adoption and (not importing or adoption.get("id") != name):
            raise ExecutionError("persistent_scope")
        if importing:
            if not adoption or op == ["create"]:
                raise ExecutionError("persistent_import_conflict")
            if op == ["update"]:
                # force_destroy는 state에만 기록하며 원격 속성 변경은 허용하지 않는다.
                if address != BUCKET or dict(before, force_destroy=True) != after:
                    changed = [k for k in before.keys() | after.keys() if before.get(k) != after.get(k)]
                    logging.getLogger(__name__).warning("Import %s would change fields %s", address, sorted(changed))
                    raise ExecutionError("persistent_import_conflict")
        if op != ["no-op"] or adoption:
            actions.append((address, "import" if adoption else op[0]))
    if seen != RESOURCES:
        raise ExecutionError("persistent_scope")
    return actions


class PersistentState:
    def __init__(self, runner, lock, account, bucket, console=None):
        self.runner, self.lock, self.console = runner, lock, console
        target = runner.target
        if (not target.web_managed or target.terraform_only or target.bound_vpc_id or target.vpc_id
                or target.stack_id != target.project or not valid_name(account, target.project, bucket)):
            raise ExecutionError("persistent_scope")
        self.folder = runner.runtime / "persistent"
        self.state = self.folder / "terraform.tfstate"
        self.params = {"account": account, "bucket_name": bucket, "project": target.project, "region": target.region}
        self.bucket = bucket

    def prepare(self, profile: str):
        # 원본 전체를 먼저 확인한다. 누락되거나 잘못된 구성으로 기존 실행 사본을 덮지 않는다.
        files = read_profile(profile)
        for folder in (self.folder, self.runner.plugin_cache):
            folder.mkdir(mode=0o700, exist_ok=True)
            if folder.resolve(strict=True) != folder or not folder.is_dir():
                raise ExecutionError("persistent_scope")
        for item in self.folder.iterdir():
            if (item.is_symlink() or item.is_mount() or item.name not in {
                "main.tf", ".terraform.lock.hcl", "terraform.tfvars.json", "terraform.tfstate",
                "terraform.tfstate.backup", ".terraform", "create.tfplan", "delete.tfplan", "import.tfplan",
                "delete.json", "import.tf.json", "destroying.json"
            }):
                raise ExecutionError("persistent_scope")
        variables = self.folder / "terraform.tfvars.json"
        if variables.exists() and json.loads(variables.read_bytes()) != self.params:
            raise ExecutionError("persistent_scope")
        self.check_state(allow_empty=True)
        for filename, content in files.items():
            path = self.folder / filename
            if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
                raise ExecutionError("persistent_scope")
            path.write_bytes(content)
        write_runtime_json(variables, self.params)
        (self.folder / "import.tf.json").unlink(missing_ok=True)
        self.run("init", "-input=false", "-no-color", "-backend=false", "-lockfile=readonly")

    def run(self, operation, *args):
        env = {**self.runner.environment, "TF_DATA_DIR": str(self.folder / ".terraform"),
               "TF_PLUGIN_CACHE_DIR": str(self.runner.plugin_cache)}
        if operation in {"plan", "apply"}:
            try:
                session = self.runner.aws_session()
                credentials = session.get_credentials().get_frozen_credentials()
            except (BotoCoreError, AttributeError):
                raise ExecutionError("backup_reuse_unavailable") from None
            env.update(AWS_ACCESS_KEY_ID=credentials.access_key, AWS_SECRET_ACCESS_KEY=credentials.secret_key)
            if credentials.token:
                env["AWS_SESSION_TOKEN"] = credentials.token
        return self.runner.run_command(
            self.lock, operation, (self.runner.executable, operation, *args), env, self.folder,
            isolated=False, failure="persistent_" + operation + "_failed", timeout=240, console=self.console,
        )

    def check_state(self, *, allow_empty=False, destroyed=False):
        if not self.state.is_file() and allow_empty:
            return False
        checksum(self.state)
        document = json.loads(self.state.read_bytes())
        if (document.get("version") != 4 or not document.get("lineage")
                or document["lineage"] == str(self.runner.target.lineage)):
            raise ExecutionError("persistent_scope")
        resources = document["resources"]
        if not resources and (allow_empty or destroyed):
            return False
        if destroyed:
            raise ExecutionError("persistent_destroy_incomplete")
        addresses = set()
        for resource in resources:
            address = resource["type"] + "." + resource["name"]
            if (resource.get("module") or resource["mode"] != "managed" or address not in RESOURCES
                    or address in addresses or len(resource["instances"]) != 1):
                raise ExecutionError("persistent_scope")
            attributes = resource["instances"][0]["attributes"]
            if attributes.get("bucket") != self.bucket:
                raise ExecutionError("persistent_scope")
            addresses.add(address)
        if BUCKET not in addresses or (not allow_empty and addresses != RESOURCES):
            raise ExecutionError("persistent_scope")
        return True

    def plan(self, kind):
        path = self.folder / (kind + ".tfplan")
        path.unlink(missing_ok=True)
        options = ["-destroy"] if kind == "delete" else []
        if kind == "import":
            write_runtime_json(self.folder / "import.tf.json",
                               {"import": [{"to": address, "id": self.bucket} for address in sorted(RESOURCES)]})
        try:
            self.run("plan", "-input=false", "-lock-timeout=0s", "-no-color", *options, "-out=" + str(path))
            path.chmod(0o600)
            doc = json.loads(self.run("show", "-json", str(path)))
            actions = inspect_changes(doc, self.bucket, destroy=kind == "delete", importing=kind == "import")
            return checksum(path), actions
        finally:
            (self.folder / "import.tf.json").unlink(missing_ok=True)

    def verify_plan(self, kind, expected):
        path = self.folder / (kind + ".tfplan")
        if not expected or checksum(path) != expected:
            raise ExecutionError("persistent_plan_changed")
        # 승인 전 공통 폴더가 바뀌면 생성·가져오기·삭제 모두 새 계획이 필요하다.
        for name, content in read_profile(DATABASE_BACKUP).items():
            if checksum(self.folder / name) != sha256(content).hexdigest():
                raise ExecutionError("persistent_plan_changed")
        return path

    def apply(self, kind, expected, *, before_apply=None):
        path = self.verify_plan(kind, expected)
        if before_apply is not None:
            before_apply()
        self.run("apply", "-input=false", "-no-color", "-lock-timeout=0s", str(path))
        self.check_state(destroyed=kind == "delete")
        path.unlink(missing_ok=True)
