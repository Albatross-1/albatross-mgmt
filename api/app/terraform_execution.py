import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Literal
from uuid import UUID

import boto3
import psycopg
from botocore.exceptions import BotoCoreError, ClientError
from lark.exceptions import LarkError
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

from . import terraform_telegram
from .deployment_console import DashboardConsole, dashboard_console, relay_command
from .stack_state import api_roots, matches_vpc, owned_scope, state_root
from .core.origin import OriginConfigurationError, operation_origin
from .stacks import StackConfig, StackId, VpcId, selected_stack, web_registry_path
from .terraform_backup_retention import (
    BUCKET_NAME, RETAINED_BUCKET_VARIABLE, BackupRetention, backup_retention,
    registered_backup_bucket, retained_bucket_exists,
)
from .terraform_configurations import (
    APPROVAL as CONFIGURATION_APPROVAL, DEFAULT, WORKTREE, AppliedConfiguration, ConfigurationApplyAttempt,
    BlockedAction, BlockedResourceChange, ConfigurationChoice, ConfigurationPlan, ExternalBackend,
    ROOT_FILES, TEAM_DEFAULTS_FILE, SavedConfigurationPlan, catalog_source, catalogue, configuration_modes,
    has_root_files, parse_configuration, snapshot_source, validate_backend, validate_sandbox_root, without_legacy_account_guard,
)
from .terraform_runs import ACTIVE, RunStatus, TerraformEvent, TerraformRunDetail, TerraformRunStore
from .terraform_sandbox import sandbox_socket
from .terraform_source_policy import EXTERNAL_VPC_RESOURCES, blocks
from .terraform_variables import (
    APPROVED_PLAN_EVIDENCE, DESIRED_COUNT, AppliedVariables, EditableVariable, EditableVariables,
    PlannedResourceChange, SavedVariablePlan, StateFingerprint, VariablePlanPreview, VariablePlanRequest, VariableValues,
)

if sys.platform == "linux":
    import fcntl

logger = logging.getLogger(__name__)
SOURCE = "dashboard"
PLAN_TTL = timedelta(minutes=5)
Operation = Literal["apply", "destroy"]
BACKUP_REUSE_PLAN_ERRORS = {
    "backup_reuse_history_unavailable": "이 스택의 DB 백업 보존 이력을 읽지 못했습니다.",
    "backup_reuse_ambiguous": "이 스택에서 마지막으로 보존한 DB 백업 버킷을 한 개로 확인하지 못했습니다.",
    "backup_reuse_unavailable": "보존한 DB 백업 S3를 확인하지 못했습니다. 해당 버킷의 리전과 AWS 조회 권한을 확인하세요.",
}
NONEMPTY_BUCKET = re.compile(r"deleting S3 Bucket \(([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])\):.*\bBucketNotEmpty\b")


SAFE_RESOURCE_ADDRESS = re.compile(r"[\w.\[\]*-]{1,512}")


def plan_address(address: str) -> str:
    return re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", address)


def blocking_resource_action(item: dict) -> BlockedAction | None:
    change = item["change"]
    actions = change["actions"]
    if "delete" in actions:
        return "replace" if "create" in actions else "delete"
    if item.get("previous_address"):
        return "move"
    if change.get("importing"):
        return "import"
    if not actions or set(actions) - {"create", "update", "read", "no-op"}:
        return "unsupported"
    return None


def public_blocked_changes(plan: dict) -> list[BlockedResourceChange]:
    blocked = []
    for item in plan.get("resource_changes", ()):
        action = blocking_resource_action(item)
        if action and isinstance(item.get("address"), str):
            address = plan_address(item["address"])
            if SAFE_RESOURCE_ADDRESS.fullmatch(address):
                blocked.append(BlockedResourceChange(address=address, action=action))
    return blocked


class ExecutionError(Exception):
    def __init__(self, code: str, aws_id: str | None = None):
        self.code = code
        self.aws_id = aws_id
        super().__init__(code)


class TerraformTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    stack_id: StackId
    project: str
    region: str
    root: Path
    lineage: UUID
    workload_aws_account_id: str | None = Field(
        default=None, pattern=r"^[0-9]{12}$",
        validation_alias=AliasChoices("workload_aws_account_id", "aws_account_id"),
    )
    variable_editing_enabled: bool = False
    configuration_id: str | None = None
    vpc_id: VpcId | None = None
    bound_vpc_id: VpcId | None = None
    web_managed: bool = False
    terraform_only: bool = False

    @model_validator(mode="before")
    @classmethod
    def read_legacy_registry(cls, values):
        if isinstance(values, dict):
            return {key: value for key, value in values.items()
                    if key not in {"configuration_sha256", "source_git_ref"}}
        return values

def json_digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def write_runtime_json(destination: Path, payload: dict):
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as pending:
        path = Path(pending.name)
        try:
            pending.write(json.dumps(payload).encode())
            pending.flush()
            os.fsync(pending.fileno())
            path.replace(destination)
        finally:
            path.unlink(missing_ok=True)


def load_runner(stack: StackConfig) -> "TerraformExecutor":
    registry_file = os.getenv("MGMT_TERRAFORM_TARGETS_FILE")
    runtime_dir = os.getenv("MGMT_TERRAFORM_RUN_DIR")
    executable = shutil.which("terraform")
    if stack.legacy or not runtime_dir or not executable or sys.platform != "linux":
        raise ExecutionError("runner_disabled")

    try:
        operation_origin()
    except OriginConfigurationError as exc:
        raise ExecutionError(str(exc)) from None
    if stack.terraform_lineage:
        web_path = web_registry_path()
        if not web_path or not stack.configuration_id:
            raise ExecutionError("stack_observation_only")
        root = (state_root(api_roots(web_path), stack.state_source) if stack.state_source
                else web_path.parent / stack.stack_id)
        target = TerraformTarget(stack_id=stack.stack_id, project=stack.project, region=stack.region,
                                 root=root, lineage=stack.terraform_lineage, web_managed=True,
                                 terraform_only=stack.vpc_mode == "terraform",
                                 configuration_id=stack.configuration_id, vpc_id=None if stack.state_source else stack.vpc_id,
                                 bound_vpc_id=stack.vpc_id if stack.state_source else None,
                                 workload_aws_account_id=stack.vpc_owner if stack.state_source else None)
        return TerraformExecutor(target, Path(runtime_dir), executable)
    if not registry_file:
        raise ExecutionError("runner_disabled")
    targets = [TerraformTarget.model_validate(item) for item in json.loads(Path(registry_file).read_bytes())]
    for values in ([target.stack_id for target in targets], [target.lineage for target in targets],
                   [target.root.resolve() for target in targets]):
        if len(set(values)) != len(targets):
            raise ExecutionError("configuration_changed")
    target = next((item for item in targets if item.stack_id == stack.stack_id), None)
    if target is None:
        raise ExecutionError("target_unregistered")
    if (target.project, target.region) != (stack.project, stack.region):
        raise ExecutionError("configuration_changed")
    return TerraformExecutor(target, Path(runtime_dir), executable)


class TerraformExecutor:
    def __init__(self, target: TerraformTarget, runtime: Path, executable: str):
        self.target = target
        self.root = target.root
        self.runtime = runtime / str(target.lineage)
        if not runtime.is_dir() or runtime.is_symlink():
            raise ExecutionError("runner_disabled")
        self.runtime.mkdir(mode=0o700, exist_ok=True)
        if self.runtime.is_symlink() or self.runtime.stat().st_mode & 0o077:
            raise ExecutionError("runner_disabled")
        self.executable = executable
        self.variable_preview_path = self.runtime / "variable-preview.json"
        self.variable_plan_path = self.runtime / "variable.tfplan"
        self.applied_variables_path = self.runtime / "applied-variables.json"
        self.configuration_preview = self.runtime / "configuration-preview.json"
        self.configuration_plan = self.runtime / "configuration.tfplan"
        self.applied_configuration_path = self.runtime / "applied-configuration.json"
        self.configuration_apply_path = self.runtime / "configuration-apply.json"
        self.plugin_cache = self.runtime / "sandbox-plugin-cache"
        self.environment = {
            "PATH": os.defpath,
            "HOME": os.environ["HOME"],
            "TF_IN_AUTOMATION": "1",
            "TF_INPUT": "0",
            "TF_DATA_DIR": str(self.root / ".terraform"),
            "TF_CLI_CONFIG_FILE": os.devnull,
            "TF_WORKSPACE": "default",
            "AWS_EC2_METADATA_DISABLED": "true",
        }
        self.environment.update({
            variable_name: os.environ[variable_name] for variable_name in (
                "AWS_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_CA_BUNDLE",
            ) if variable_name in os.environ
        })
        self.environment.update(AWS_REGION=target.region, AWS_DEFAULT_REGION=target.region)

    def verified_state(self) -> StateFingerprint:
        if not self.root.is_absolute() or self.root.resolve(strict=True) != self.root:
            raise ExecutionError("configuration_changed")
        data_dir = self.root / ".terraform"
        backend = data_dir / "terraform.tfstate"
        if data_dir.is_symlink() or backend.is_symlink() or backend.exists():
            # The registered roots use Terraform's implicit local backend and default state file.
            raise ExecutionError("configuration_changed")
        state_path = self.root / "terraform.tfstate"
        if state_path.is_symlink() or not state_path.is_file() or state_path.stat().st_nlink != 1:
            raise ExecutionError("state_changed")
        state = state_path.read_bytes()
        try:
            version = json.loads(state)
            serial = version["serial"]
            lineage = version["lineage"]
            if self.target.bound_vpc_id:
                scope = owned_scope(version)
                if (scope.vpc_id, scope.region, scope.project, scope.account) != (
                    self.target.bound_vpc_id, self.target.region, self.target.project, self.target.workload_aws_account_id,
                ):
                    raise ExecutionError("configuration_scope")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ExecutionError("state_changed") from None
        if lineage != str(self.target.lineage) or type(serial) is not int or serial < 0:
            raise ExecutionError("state_changed")
        return StateFingerprint(digest=hashlib.sha256(state).hexdigest(), serial=serial)

    @staticmethod
    def remove_legacy_account_guard(root: Path):
        # Team templates copied before this release contain this provider setting.
        # Preserve the variable because existing input files and custom code may still use it.
        path = root / "variables.tf"
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            return
        source = path.read_bytes()
        replacement = without_legacy_account_guard(source)
        if source == replacement:
            return
        with tempfile.NamedTemporaryFile(dir=root, prefix=".albatross-source-", delete=False) as pending:
            temporary = Path(pending.name)
            try:
                pending.write(replacement)
                pending.flush()
                temporary.chmod(path.stat().st_mode & 0o777)
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)

    def validate_registered_root(self):
        # Legacy roots can still be used to destroy already-applied infrastructure.
        if not has_root_files(self.root):
            raise ExecutionError("configuration_unavailable")
        for path in self.root.iterdir():
            if path.name.endswith(ROOT_FILES):
                if path.is_symlink() or not path.is_file():
                    raise ExecutionError("configuration_unavailable")
                try:
                    validate_backend(path.name, path.read_bytes())
                except ValueError:
                    raise ExecutionError("configuration_unavailable") from None

    def aws_session(self):
        return boto3.Session(profile_name=self.environment.get("AWS_PROFILE"))

    def reserve(self) -> IO[bytes]:
        lock = (self.runtime / "execution.lock").open("a+b")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (self.root / ".terraform.tfstate.lock.info").exists():
                raise ExecutionError("state_busy")
            if self.target.web_managed and selected_stack(self.target.stack_id).terraform_lineage != self.target.lineage:
                raise ExecutionError("state_changed")
        except BlockingIOError:
            lock.close()
            raise ExecutionError("state_busy") from None
        except BaseException:
            lock.close()
            raise
        return lock

    def check_bound_vpc(self):
        if not self.target.bound_vpc_id:
            return
        from .inventory import describe_vpc

        self.verified_state()
        scope = owned_scope(json.loads((self.root / "terraform.tfstate").read_bytes()))
        try:
            vpc = describe_vpc(self.aws_session().client("ec2", region_name=scope.region), scope.vpc_id)
        except (BotoCoreError, ClientError):
            raise ExecutionError("sandbox_aws_unavailable") from None
        if not vpc or not matches_vpc(scope, self.target.region, vpc):
            raise ExecutionError("configuration_scope")

    def command(self, lock: IO[bytes], *args: str, failure: str, timeout: int | None = 300,
                console: DashboardConsole | None = None, configuration: Path | None = None,
                data_directory: Path | None = None) -> bytes:
        with ExitStack() as context:
            if configuration is None:
                command = (self.executable, *args)
                environment = self.environment
                if data_directory is not None:
                    environment = {**environment, "TF_DATA_DIR": str(data_directory),
                                   "TF_PLUGIN_CACHE_DIR": str(self.plugin_cache)}
                plan_output = None
            else:
                command, environment, plan_output = self.sandbox_command(context, lock, args, configuration)
            result = TerraformExecutor.run_command(lock, args[0], command, environment, configuration or self.root,
                                                   isolated=configuration is not None,
                                                   failure=failure, timeout=timeout, console=console)
            if plan_output:
                source, destination = plan_output
                source.replace(destination)
            return result

    def requires_aws(self, configuration: Path) -> bool:
        if not self.target.terraform_only:
            return True
        # init resolves providers for the root and local modules before Plan.
        providers = configuration / ".terraform.lock.hcl"
        if not providers.is_file():
            return False
        return re.search(rb'(?m)^[ \t]*provider\s+"registry\.terraform\.io/hashicorp/aws"\s*\{',
                         providers.read_bytes()) is not None

    def sandbox_command(self, context: ExitStack, lock: IO[bytes], args: tuple[str, ...], configuration: Path):
        if not Path(sandbox_socket()).is_socket():
            raise ExecutionError("sandbox_unavailable")
        exchange = Path(context.enter_context(tempfile.TemporaryDirectory(dir=self.runtime)))
        arguments = list(args)
        output = None
        if args[0] == "plan":
            destination = Path(args[-1].removeprefix("-out="))
            arguments[-1] = "-out=/exchange/plan"
            output = (exchange / "plan", destination)
        elif args[0] in {"show", "apply"}:
            shutil.copyfile(args[-1], exchange / "plan")
            arguments[-1] = "/exchange/plan"
        arguments = ["-state=/state/terraform.tfstate" if item.startswith("-state=") else item for item in arguments]
        environment = {"MGMT_TERRAFORM_SANDBOX_SOCKET": sandbox_socket(),
                       "AWS_REGION": self.target.region, "AWS_DEFAULT_REGION": self.target.region}
        if not self.target.terraform_only:
            environment.update(TF_VAR_project=self.target.project, TF_VAR_aws_region=self.target.region)
        if self.target.workload_aws_account_id:
            environment["TF_VAR_aws_account_id"] = self.target.workload_aws_account_id
        if args[0] in {"plan", "apply", "destroy"} and self.requires_aws(configuration):
            try:
                credentials = self.aws_session().get_credentials()
                if self.target.terraform_only and credentials is None:
                    raise ExecutionError("sandbox_aws_unavailable")
                if credentials is not None:
                    resolved = credentials.get_frozen_credentials()
                    environment.update(AWS_ACCESS_KEY_ID=resolved.access_key, AWS_SECRET_ACCESS_KEY=resolved.secret_key)
                    if resolved.token:
                        environment["AWS_SESSION_TOKEN"] = resolved.token
            except BotoCoreError:
                raise ExecutionError("sandbox_aws_unavailable") from None
        command = (sys.executable, str(Path(__file__).with_name("terraform_sandbox.py")),
                   str(lock.fileno()), str(configuration), str(self.root), str(exchange), str(self.plugin_cache),
                   *arguments)
        return command, environment, output

    @staticmethod
    def run_command(lock, operation, command, environment, directory, *, isolated, failure, timeout, console) -> bytes:
        options = {"cwd": directory, "env": environment, "stdin": subprocess.DEVNULL,
                   "pass_fds": (lock.fileno(),), "timeout": timeout}
        def publish_stderr(output):
            if console and output:
                for line in output.decode(errors="replace").splitlines():
                    console.publish("stderr", line)

        try:
            if (console and operation in {"init", "plan", "apply", "destroy"}) or failure == "destroy_failed":
                bucket = None

                def publish(stream: str, line: str):
                    nonlocal bucket
                    if failure == "destroy_failed" and stream == "stderr" and (match := NONEMPTY_BUCKET.search(line)):
                        bucket = match[1]
                        if console:
                            console.append("log", stream=stream, text=f"S3 {bucket}: BucketNotEmpty")
                    elif console:
                        console.publish(stream, line)

                publisher = publish if failure == "destroy_failed" else console.publish
                code = relay_command(command, publisher, **options)
                if code:
                    if isolated and code == 125:
                        raise ExecutionError("sandbox_unavailable")
                    if bucket:
                        raise ExecutionError("backup_bucket_not_empty", bucket)
                    raise ExecutionError(failure)
                return b""
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE if console else subprocess.DEVNULL,
                                    check=True, **options)
            publish_stderr(result.stderr)
        except subprocess.CalledProcessError as exc:
            publish_stderr(exc.stderr)
            if isolated and exc.returncode == 125:
                raise ExecutionError("sandbox_unavailable") from None
            raise ExecutionError(failure) from None
        except (OSError, subprocess.SubprocessError):
            raise ExecutionError(failure) from None
        return result.stdout

    def plan(self, lock: IO[bytes], path: Path, console: DashboardConsole | None = None,
             *, values: VariableValues | None = None, configuration: Path | None = None,
             retained_backup_bucket: str | None = None) -> dict:
        state = self.state_option(configuration)
        variables = (f"-var={DESIRED_COUNT}={values.ingress_desired_count}",) if values else ()
        variables += self.scope_variables()
        if retained_backup_bucket:
            variables += (f"-var={RETAINED_BUCKET_VARIABLE}={retained_backup_bucket}",)
        options = {"configuration": configuration} if configuration is not None else {}
        if configuration is None:
            self.remove_legacy_account_guard(self.root)
        self.command(lock, "plan", "-input=false", "-lock-timeout=0s", "-no-color", *state, *variables,
                     f"-out={path}", failure="plan_failed", console=console, **options)
        data = json.loads(self.command(lock, "show", "-json", str(path), failure="plan_failed", console=console, **options))
        if (data.get("format_version", "").split(".")[0] != "1" or data.get("complete") is not True
                or data.get("errored") or data.get("action_invocations")):
            raise ExecutionError("plan_unsupported")
        return data

    def scope_variables(self) -> tuple[str, ...]:
        if self.target.terraform_only or not self.target.configuration_id:
            return ()
        arguments = (f"-var=project={self.target.project}", f"-var=aws_region={self.target.region}")
        return arguments + (f"-var=existing_vpc_id={self.target.vpc_id}",) if self.target.vpc_id else arguments

    def state_option(self, configuration: Path | None) -> tuple[str, ...]:
        return (f"-state={self.root / 'terraform.tfstate'}",) if configuration is not None else ()

    def inspect_plan(self, plan: dict):
        for item in plan.get("resource_changes", ()):
            if blocking_resource_action(item):
                raise ExecutionError("apply_destructive")
            actions = item["change"]["actions"]
            if self.target.configuration_id and item.get("mode") == "managed":
                after = item["change"].get("after") or {}
                if after.get("region") not in (None, self.target.region):
                    raise ExecutionError("folder_region_mismatch" if self.target.terraform_only else "configuration_scope")
                if self.target.bound_vpc_id and (
                    after.get("vpc_id") not in (None, self.target.bound_vpc_id)
                    or (item.get("type") == "aws_vpc" and
                        (actions == ["create"] or after.get("id") != self.target.bound_vpc_id))
                ):
                    raise ExecutionError("configuration_scope")
                if self.target.vpc_id and (item.get("type") in EXTERNAL_VPC_RESOURCES
                                           or after.get("vpc_id") not in (None, self.target.vpc_id)):
                    raise ExecutionError("external_vpc_protected")
                if not self.target.terraform_only and item.get("type") == "aws_vpc":
                    labels = after.get("tags_all") or after.get("tags") or {}
                    if labels.get("Project") != self.target.project:
                        raise ExecutionError("configuration_scope")
        if self.target.vpc_id and plan.get("variables", {}).get("existing_vpc_id", {}).get("value") != self.target.vpc_id:
            raise ExecutionError("external_vpc_protected")
        if self.target.bound_vpc_id and (
            plan.get("planned_values", {}).get("outputs", {}).get("vpc_id", {}).get("value") != self.target.bound_vpc_id
        ):
            raise ExecutionError("configuration_scope")

    def require_variable_editor(self):
        if not self.target.variable_editing_enabled or self.active_configuration_root() is not None:
            raise ExecutionError("variable_editing_disabled")

    def applied_variables(self) -> AppliedVariables:
        try:
            return AppliedVariables.model_validate_json(self.applied_variables_path.read_bytes())
        except FileNotFoundError:
            return AppliedVariables()

    def variable_revision(self, state: StateFingerprint, applied: AppliedVariables) -> str:
        return json_digest({
            "target": self.target.model_dump(mode="json", exclude={"workload_aws_account_id"}),
            "state": state.model_dump(mode="json"),
            "applied": applied.model_dump(mode="json"),
        })

    def editable_variables(self) -> EditableVariables:
        self.require_variable_editor()
        applied = self.applied_variables()
        return EditableVariables(revision=self.variable_revision(self.verified_state(), applied), variables=[
            EditableVariable(value=applied.values.ingress_desired_count),
        ])

    def stored_variable_plan(self) -> SavedVariablePlan | None:
        try:
            return SavedVariablePlan.model_validate_json(self.variable_preview_path.read_bytes())
        except FileNotFoundError:
            return None

    def write_variable_plan(self, stored: SavedVariablePlan):
        write_runtime_json(self.variable_preview_path, stored.model_dump(mode="json"))

    def read_variable_plan(self, plan_id: UUID) -> SavedVariablePlan:
        self.require_variable_editor()
        stored = self.stored_variable_plan()
        if stored is None or stored.preview.plan_id != plan_id:
            raise ExecutionError("plan_not_found")
        if stored.preview.expires_at and stored.preview.expires_at <= datetime.now(UTC):
            raise ExecutionError("plan_expired")
        return stored

    def invalidate_variable_plan(self):
        self.variable_preview_path.unlink(missing_ok=True)
        self.variable_plan_path.unlink(missing_ok=True)

    def open_variable_draft(self, draft: VariablePlanRequest, plan_id: UUID) -> SavedVariablePlan:
        self.require_variable_editor()
        state = self.verified_state()
        if draft.revision != self.variable_revision(state, self.applied_variables()):
            raise ExecutionError("revision_conflict")
        return SavedVariablePlan(preview=VariablePlanPreview(plan_id=plan_id, status="planning"), draft=draft, state=state)

    def check_variable_draft(self, stored: SavedVariablePlan, state: StateFingerprint):
        if stored.state != state:
            raise ExecutionError("stale_plan")

    def prepare_variable_plan(self, lock: IO[bytes], stored: SavedVariablePlan):
        with lock:
            plan_id = stored.preview.plan_id
            try:
                self.require_variable_editor()
                self.validate_registered_root()
                self.check_variable_draft(stored, self.verified_state())
                console = dashboard_console(self.target.stack_id, str(plan_id))
                plan = self.plan(lock, self.variable_plan_path, console, values=stored.draft.values)
                self.inspect_plan(plan)
                planned = plan.get("variables", {}).get(DESIRED_COUNT, {}).get("value")
                requested = stored.draft.values.ingress_desired_count
                # Terraform's saved JSON may represent -var input as its original CLI string.
                if type(planned) not in (int, str) or planned not in (requested, str(requested)):
                    raise ExecutionError("plan_unsupported")
                changes = [
                    PlannedResourceChange(address=item["address"], actions=item["change"]["actions"])
                    for item in plan.get("resource_changes", ()) if item["change"]["actions"] != ["no-op"]
                ]
                self.check_variable_draft(stored, self.verified_state())
                self.variable_plan_path.chmod(0o600)
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="ready", changes=changes,
                                                     expires_at=datetime.now(UTC) + PLAN_TTL)
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                self.variable_plan_path.unlink(missing_ok=True)
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="failed", error=error_code(exc))
            self.write_variable_plan(stored)

    def verify_variable_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedVariablePlan:
        stored = self.read_variable_plan(plan_id)
        if (stored.preview.status != "ready" or not stored.preview.expires_at
                or self.variable_plan_path.is_symlink() or not self.variable_plan_path.is_file()):
            raise ExecutionError("plan_not_ready")
        self.check_variable_draft(stored, state)
        return stored

    def configuration_root(self, plan_id: UUID) -> Path:
        return self.runtime / f"configuration-{plan_id}"

    def applied_configuration(self) -> AppliedConfiguration | None:
        try:
            return AppliedConfiguration.model_validate_json(self.applied_configuration_path.read_bytes())
        except FileNotFoundError:
            return None

    def active_configuration_root(self, active: AppliedConfiguration | None = None) -> Path | None:
        active = active or self.applied_configuration()
        if not active or active.configuration_id == DEFAULT:
            return None
        path = self.configuration_root(active.plan_id)
        if path.is_symlink() or not path.is_dir() or path.resolve() != path:
            raise ExecutionError("configuration_unavailable")
        return path

    @staticmethod
    def configuration_options(path: Path | None) -> dict:
        return {"configuration": path} if path is not None else {}

    def configurations(self):
        active = self.applied_configuration()
        names = self.configuration_catalog()
        worktree = self.worktree_source() is not None
        choices = [ConfigurationChoice(id=name, label=name) for name in names]
        if worktree:
            label = "연결한 Terraform 작업 폴더" if self.target.bound_vpc_id else "Git 작업 트리"
            choices.insert(0, ConfigurationChoice(id=WORKTREE, label=label))
        elif not choices and not self.target.configuration_id:
            choices.append(ConfigurationChoice(id=DEFAULT, label="기본 구성"))
        selected = next((name for name in (active.configuration_id if active else None, self.target.configuration_id)
                         if any(choice.id == name for choice in choices)), None)
        selected = selected or (choices[0].id if choices else self.target.configuration_id)
        return {"active_configuration_id": selected, "configurations": choices}

    def configuration_catalog(self):
        if self.target.bound_vpc_id:
            return {}
        catalog = catalogue()
        if self.target.terraform_only:
            name = self.target.configuration_id
            root = catalog.get(name)
            return {name: root} if root and "terraform" in configuration_modes(root) else {}
        mode = "existing" if self.target.vpc_id else "new"
        choices = {}
        for name, root in catalog.items():
            modes = configuration_modes(root)
            if mode in modes:
                choices[name] = root
            elif mode == "new" and "terraform" in modes and (
                not self.target.web_managed or name == self.target.configuration_id
            ):
                # Preserve pre-existing custom registrations and legacy runner roots.
                choices[name] = root
        return choices

    def worktree_source(self) -> Path | None:
        if self.target.bound_vpc_id:
            return self.root if has_root_files(self.root) else None
        if self.target.configuration_id:
            return None
        if directory := catalog_source():
            source = directory / self.target.stack_id
            if not source.is_symlink() and source.is_dir() and has_root_files(source):
                return source
        return None

    def resolve_configuration(self, name: str) -> Path | None:
        if self.target.terraform_only and name != self.target.configuration_id:
            raise ExecutionError("configuration_not_found")
        configurations = self.configuration_catalog()
        if name == DEFAULT and not (self.target.configuration_id or self.worktree_source() or configurations):
            return None
        if name == WORKTREE:
            source = self.worktree_source()
            if source is None:
                raise ExecutionError("configuration_unavailable")
            return source
        if path := configurations.get(name):
            return path
        raise ExecutionError("configuration_not_found")

    def checkout_inputs(self, destination: Path):
        files = {
            input_path.name for input_path in self.root.iterdir() if input_path.name.endswith((".tfvars", ".tfvars.json"))
        }
        # The team installer writes this registered input file. Keep local PEM inputs with the snapshot.
        inputs = self.root / "terraform.tfvars.json"
        values = json.loads(inputs.read_bytes()) if inputs.is_file() else {}
        if directory := values.get("lab_certificate_directory"):
            roles = ["alb", "vpn"] if values.get("client_vpn") else ["alb"]
            files.update(str(Path(directory) / f"{role}{suffix}") for role in roles
                         for suffix in (".crt", ".key", "-ca.crt"))
        for name in sorted(files):
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ExecutionError("configuration_unavailable")
            source = self.root / relative
            if source.resolve(strict=True) != source or not source.is_file():
                raise ExecutionError("configuration_unavailable")
            target = destination / relative
            if name == TEAM_DEFAULTS_FILE and target.is_file() and not target.is_symlink():
                continue
            if target.exists() or target.is_symlink():
                raise ExecutionError("configuration_unavailable")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = source.read_bytes()
            target.write_bytes(data)
            target.chmod(0o600)

    def stored_configuration_plan(self) -> SavedConfigurationPlan | None:
        try:
            return SavedConfigurationPlan.model_validate_json(self.configuration_preview.read_bytes())
        except FileNotFoundError:
            return None

    def write_configuration_plan(self, stored: SavedConfigurationPlan):
        write_runtime_json(self.configuration_preview, stored.model_dump(mode="json"))

    def read_configuration_plan(self, plan_id: UUID) -> SavedConfigurationPlan:
        stored = self.stored_configuration_plan()
        if stored is None or stored.preview.plan_id != plan_id:
            raise ExecutionError("plan_not_found")
        if stored.preview.expires_at and stored.preview.expires_at <= datetime.now(UTC):
            raise ExecutionError("plan_expired")
        return stored

    def discard_configuration_root(self, plan_id: UUID):
        path = self.configuration_root(plan_id)
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)

    def invalidate_configuration_plan(self):
        stored = self.stored_configuration_plan()
        self.configuration_preview.unlink(missing_ok=True)
        self.configuration_plan.unlink(missing_ok=True)
        active = self.applied_configuration()
        if stored and (not active or stored.preview.plan_id != active.plan_id):
            self.discard_configuration_root(stored.preview.plan_id)

    def open_configuration_draft(self, name: str, plan_id: UUID) -> SavedConfigurationPlan:
        self.resolve_configuration(name)
        state = self.verified_state()
        return SavedConfigurationPlan(
            preview=ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="planning"), state=state,
        )

    @staticmethod
    def check_configuration_state(stored: SavedConfigurationPlan, state: StateFingerprint):
        if stored.state != state:
            raise ExecutionError("stale_plan")

    def find_retained_backup(self, configuration: Path, store: TerraformRunStore) -> str | None:
        source = configuration / "database-backup.tf"
        if not source.is_file() or not any(
            RETAINED_BUCKET_VARIABLE in group for group in blocks(
                parse_configuration(source.read_bytes(), json_format=False), "variable",
            )
        ):
            return None
        state = json.loads((self.root / "terraform.tfstate").read_bytes())
        if any(
            resource["mode"] == "managed" and resource["type"] == "aws_s3_bucket"
            and resource["name"] == "database" and resource["instances"]
            for resource in state["resources"]
        ):
            return None
        attached_bucket = registered_backup_bucket(state, self.target.project, self.target.region)
        if attached_bucket:
            buckets = [attached_bucket]
        else:
            try:
                buckets = store.retained_backup_buckets(self.target.stack_id)
            except psycopg.Error:
                raise ExecutionError("backup_reuse_history_unavailable") from None
        if not buckets:
            return None
        if len(buckets) != 1 or not BUCKET_NAME.fullmatch(buckets[0]):
            raise ExecutionError("backup_reuse_ambiguous")
        bucket = buckets[0]
        try:
            return bucket if retained_bucket_exists(self.aws_session(), bucket, self.target.region) else None
        except (BotoCoreError, ClientError, ValueError, KeyError):
            raise ExecutionError("backup_reuse_unavailable") from None

    def prepare_configuration_plan(self, lock: IO[bytes], stored: SavedConfigurationPlan, store: TerraformRunStore):
        with lock:
            plan_id = stored.preview.plan_id
            name = stored.preview.configuration_id
            console = dashboard_console(self.target.stack_id, str(plan_id))
            if console:
                console.append("run", status="running", exit_code=None)
            succeeded = False
            keep_snapshot = False
            plan = None
            try:
                self.check_bound_vpc()
                source = self.resolve_configuration(name)
                configuration = None
                applied = self.applied_variables()
                worktree = name == WORKTREE
                values = applied.values if (source is None or worktree) and applied.plan_id else None
                if source is not None:
                    configuration = self.configuration_root(plan_id)
                    configuration.mkdir(mode=0o700)
                    try:
                        snapshot_source(source, configuration, worktree=worktree)
                        if worktree:
                            self.checkout_inputs(configuration)
                    except ExternalBackend:
                        raise ExecutionError("external_backend_unsupported" if self.target.terraform_only
                                             else "configuration_unavailable") from None
                    except (OSError, ValueError):
                        raise ExecutionError("configuration_unavailable") from None
                    self.prepare_isolated_root(lock, configuration, console=console)
                    stored.isolated = True
                else:
                    self.validate_registered_root()
                self.check_configuration_state(stored, self.verified_state())
                if not self.target.terraform_only:
                    stored.retained_backup_bucket = self.find_retained_backup(configuration or self.root, store)
                if console and stored.retained_backup_bucket:
                    console.append("log", stream="stdout",
                                   text=f"DB 백업 S3 재사용 예정 · {stored.retained_backup_bucket}")
                plan = self.plan(lock, self.configuration_plan, console, values=values,
                                 retained_backup_bucket=stored.retained_backup_bucket,
                                 **self.configuration_options(configuration))
                self.inspect_plan(plan)
                self.check_configuration_state(stored, self.verified_state())
                if plan.get("applyable") is False:
                    if any(item["change"]["actions"] != ["no-op"] for item in plan.get("resource_changes", ())):
                        raise ExecutionError("plan_unsupported")
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="no_changes")
                    if console:
                        console.append("log", stream="stdout", text="변경 없음 · 추가 0 · 변경 0 · 삭제 0")
                elif plan.get("applyable") is True:
                    self.configuration_plan.chmod(0o600)
                    changes = [PlannedResourceChange(
                        address=plan_address(item["address"]),
                        actions=item["change"]["actions"],
                    ) for item in plan.get("resource_changes", ()) if item["change"]["actions"] != ["no-op"]]
                    try:
                        if not self.target.terraform_only:
                            stored.telegram_generation = terraform_telegram.planned_generation(name, plan)
                    except terraform_telegram.TelegramError as exc:
                        raise ExecutionError(str(exc)) from None
                    output_count = sum(
                        change.get("actions") != ["no-op"] for change in plan.get("output_changes", {}).values()
                    ) if self.target.terraform_only else 0
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="ready",
                                                       output_change_count=output_count,
                                                       telegram_sync=stored.telegram_generation is not None,
                                                       changes=changes, expires_at=datetime.now(UTC) + PLAN_TTL)
                    keep_snapshot = True
                else:
                    raise ExecutionError("plan_unsupported")
                succeeded = True
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                failure = error_code(exc)
                blocked = public_blocked_changes(plan) if failure == "apply_destructive" and plan is not None else []
                stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="failed",
                                                   error=failure, blocked_changes=blocked)
                if console:
                    message = (terraform_telegram.MESSAGES.get(failure)
                               or BACKUP_REUSE_PLAN_ERRORS.get(failure, f"Terraform Plan 실패 ({failure})."))
                    console.append("log", stream="stderr", text=message)
            finally:
                if not keep_snapshot:
                    self.configuration_plan.unlink(missing_ok=True)
                    self.discard_configuration_root(plan_id)
                self.write_configuration_plan(stored)
                if console:
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else 1)

    def verify_configuration_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedConfigurationPlan:
        stored = self.read_configuration_plan(plan_id)
        if self.target.terraform_only and stored.preview.configuration_id != self.target.configuration_id:
            raise ExecutionError("configuration_scope")
        if (stored.preview.status != "ready" or not stored.preview.expires_at
                or (stored.preview.configuration_id != DEFAULT and not stored.isolated)
                or self.configuration_plan.is_symlink() or not self.configuration_plan.is_file()):
            raise ExecutionError("plan_not_ready")
        self.check_configuration_state(stored, state)
        return stored

    def prepare_isolated_root(self, lock: IO[bytes], configuration: Path, *, console: DashboardConsole | None = None):
        if not self.target.terraform_only:
            self.remove_legacy_account_guard(configuration)
        try:
            validate_sandbox_root(configuration, protect_vpc=bool(self.target.vpc_id),
                                  terraform_only=self.target.terraform_only)
        except (OSError, ValueError, AttributeError, TypeError, RecursionError, LarkError):
            raise ExecutionError("folder_source_unsupported" if self.target.terraform_only else "configuration_unsafe") from None
        self.plugin_cache.mkdir(mode=0o700, exist_ok=True)
        (configuration / ".terraform").mkdir(mode=0o700, exist_ok=True)
        if self.plugin_cache.is_symlink() or (configuration / ".terraform").is_symlink():
            raise ExecutionError("configuration_unavailable")
        prepared = configuration / ".albatross-terraform" / "albatross-initialized"
        if prepared.is_file() and not prepared.is_symlink():
            return
        self.command(lock, "init", "-backend=false", "-input=false", "-no-color",
                     failure="configuration_init_failed", configuration=configuration, console=console)
        prepared.parent.mkdir(mode=0o700, exist_ok=True)
        prepared.touch(mode=0o600)

    @staticmethod
    def update(store: TerraformRunStore, run: TerraformRunDetail, step: str, status: RunStatus,
               evidence: str | None = None, aws_id: str | None = None, *,
               result_revision: str | None = None, event_status: RunStatus | None = None) -> TerraformRunDetail:
        # Keep the event order if the VM clock is corrected during an execution.
        now = max(datetime.now(UTC), run.updated_at)
        event = TerraformEvent(
            seq=len(run.events) + 1, source=SOURCE, step=step, status=event_status or status,
            observed_at=now, evidence=evidence, aws_id=aws_id,
        )
        next_run = TerraformRunDetail.model_validate({
            **run.model_dump(exclude={"events"}), "status": status, "updated_at": now,
            "result_revision": result_revision or run.result_revision,
            "started_at": run.started_at or (now if status == "running" else None),
            "finished_at": now if status not in ACTIVE else None, "events": [*run.events, event],
        })
        store.record(next_run)
        return next_run

    def reconcile(self, store: TerraformRunStore):
        # A restarted API may inherit unfinished history. Holding the state lock
        # also proves that no Terraform child from the old process still runs.
        self.finish_configuration_apply()
        for summary in store.list(self.target.stack_id, 100):
            if summary.source == SOURCE and summary.status in ACTIVE:
                run = store.detail(self.target.stack_id, summary.run_id)
                if run is not None:
                    recorded = (run.events[0].evidence == APPROVED_PLAN_EVIDENCE
                                and self.applied_variables().plan_id == run.run_id)
                    self.update(store, run, run.events[0].step, "succeeded" if recorded else "failed",
                                "approved_values_recorded" if recorded else "execution_interrupted")
        if stored := self.stored_variable_plan():
            if stored.preview.status == "planning":
                self.variable_plan_path.unlink(missing_ok=True)
                stored.preview = VariablePlanPreview(plan_id=stored.preview.plan_id, status="failed",
                                                     error="execution_interrupted")
                self.write_variable_plan(stored)
            elif stored.preview.expires_at and stored.preview.expires_at <= datetime.now(UTC):
                self.variable_plan_path.unlink(missing_ok=True)
        if plan := self.stored_configuration_plan():
            interrupted = plan.preview.status == "planning"
            expired = plan.preview.expires_at and plan.preview.expires_at <= datetime.now(UTC)
            if interrupted or expired:
                self.configuration_plan.unlink(missing_ok=True)
                active = self.applied_configuration()
                if not active or active.plan_id != plan.preview.plan_id:
                    self.discard_configuration_root(plan.preview.plan_id)
            if interrupted:
                plan.preview.status = "failed"
                plan.preview.error = "execution_interrupted"
                self.write_configuration_plan(plan)

    def has_pending_work(self, store: TerraformRunStore) -> bool:
        if self.configuration_apply_path.exists():
            return True
        if any(run.source == SOURCE and run.status in ACTIVE for run in store.list(self.target.stack_id, 100)):
            return True
        if stored := self.stored_variable_plan():
            if stored.preview.status == "planning" or (stored.preview.expires_at
                    and stored.preview.expires_at <= datetime.now(UTC) and self.variable_plan_path.exists()):
                return True
        if plan := self.stored_configuration_plan():
            if plan.preview.status == "planning" or (plan.preview.expires_at
                    and plan.preview.expires_at <= datetime.now(UTC) and self.configuration_plan.exists()):
                return True
        return False

    def detach_backup_state(self, lock: IO[bytes], retention: BackupRetention, expected: StateFingerprint):
        if self.verified_state() != expected:
            raise ExecutionError("state_changed")
        path = self.root / "terraform.tfstate"
        # The empty work directory has no provider/backend configuration. Only the registered local state is touched.
        environment = {key: self.environment[key] for key in (
            "PATH", "HOME", "TF_IN_AUTOMATION", "TF_INPUT", "TF_CLI_CONFIG_FILE", "TF_WORKSPACE",
        )}
        environment["CHECKPOINT_DISABLE"] = "1"
        with tempfile.TemporaryDirectory(dir=self.runtime) as directory:
            command = (self.executable, "state", "rm", f"-state={path}", "-lock-timeout=0s",
                       *sorted(retention.backup_addresses))
            self.run_command(lock, "state", command, environment, Path(directory),
                             isolated=False, failure="backup_retention_failed", timeout=30, console=None)
        self.verified_state()
        current = backup_retention(json.loads(path.read_bytes()), self.target.project, self.target.region)
        if current.backup_addresses or current.other_addresses != retention.other_addresses:
            raise ExecutionError("backup_retention_failed")

    def destroy(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail,
                console: DashboardConsole | None, *, data_directory: Path) -> TerraformRunDetail:
        from .service_lifecycle import guard_terraform, terraform_state
        from .terraform_destroy_backup import STARTED, prepare_destroy
        from .terraform_ecs_cleanup import queue_task_definitions

        guard_terraform(self, destroy=True)
        expected = terraform_state(self)
        path = self.root / "terraform.tfstate"
        state = json.loads(path.read_bytes())
        resources = state["resources"]
        if self.target.vpc_id and any(resource["mode"] == "managed" and resource["type"] in EXTERNAL_VPC_RESOURCES
                                     for resource in resources):
            raise ExecutionError("external_vpc_protected")
        if self.target.terraform_only:
            # No VPC ownership, backup detachment or external cleanup for a plain root.
            # Destroy with the applied snapshot, even if the source folder was removed.
            active = self.applied_configuration()
            if not resources and not state.get("outputs"):
                self.invalidate_configuration_plan()
                if console:
                    console.append("log", stream="stdout", text="삭제 대상 없음")
                return run
            if not active or active.configuration_id != self.target.configuration_id:
                raise ExecutionError("configuration_unavailable")
            configuration = self.active_configuration_root(active)
            if configuration is None:
                raise ExecutionError("configuration_unavailable")
            self.prepare_isolated_root(lock, configuration, console=console)
            if terraform_state(self) != expected:
                raise ExecutionError("state_changed")
            self.invalidate_configuration_plan()
            self.destroy_resources(lock, console, path, configuration, (), self.configuration_options(configuration))
            return run
        retention = backup_retention(state, self.target.project, self.target.region)
        if retention.backup_addresses & retention.other_addresses:
            # A deposed instance can share an address with a different object.
            raise ExecutionError("backup_retention_failed")
        has_deletions = bool(retention.other_addresses)
        active = None
        configuration = None
        command_options = {}
        backup_checked = False
        if has_deletions:
            active = self.applied_configuration()
            configuration = self.active_configuration_root(active)
            if configuration is None:
                self.validate_registered_root()
                self.remove_legacy_account_guard(self.root)
                if self.plugin_cache.is_symlink():
                    raise ExecutionError("configuration_init_failed")
                self.plugin_cache.mkdir(mode=0o700, exist_ok=True)
                # A registered root can point at a provider cache visible only to host Terraform.
                command_options = {"data_directory": data_directory}
                self.command(lock, "init", "-backend=false", "-input=false", "-lockfile=readonly", "-no-color",
                             failure="configuration_init_failed", console=console, **command_options)
            else:
                self.prepare_isolated_root(lock, configuration, console=console)
                command_options = self.configuration_options(configuration)
            # 여기서 멈추면 state와 저장된 계획, AWS 리소스가 모두 그대로 남는다.
            run, backup_checked = prepare_destroy(self, store, run, state, retention,
                                                  active.retained_backup_bucket if active else None, console)
            if backup_checked:
                guard_terraform(self, destroy=True)
                if terraform_state(self) != expected:
                    raise ExecutionError("state_changed")
        self.invalidate_variable_plan()
        self.invalidate_configuration_plan()
        if retention.backup_addresses:
            self.detach_backup_state(lock, retention, expected)
        retained_buckets = set(retention.buckets)
        if active and active.retained_backup_bucket:
            retained = state.get("outputs", {}).get("retained_database_backup_bucket", {}).get("value")
            if retained == active.retained_backup_bucket:
                retained_buckets.add(active.retained_backup_bucket)
        if retained_buckets:
            for bucket in sorted(retained_buckets):
                run = self.update(store, run, "retain_backup", "running", "backup_bucket_retained", bucket,
                                  event_status="succeeded")
            if console:
                console.append("log", stream="stdout", text="DB 백업 S3 보존")
        if not has_deletions:
            if console:
                console.append("log", stream="stdout", text="삭제 대상 없음")
            return run
        cleanup_count = queue_task_definitions(self, run.run_id, resources)
        variables = ()
        applied = self.applied_variables()
        if applied.plan_id and (configuration is None or active.configuration_id == WORKTREE):
            variables = (f"-var={DESIRED_COUNT}={applied.values.ingress_desired_count}",)
        variables += self.scope_variables()
        if active and active.retained_backup_bucket:
            variables += (f"-var={RETAINED_BUCKET_VARIABLE}={active.retained_backup_bucket}",)
        if backup_checked:
            run = self.update(store, run, "destroy", "running", STARTED)
        self.destroy_resources(lock, console, path, configuration, variables, command_options)
        if console and cleanup_count:
            console.append("log", stream="stdout",
                           text=f"ECS cleanup: {cleanup_count} task definition revision(s) queued for separate cleanup.")
        return run

    def destroy_resources(self, lock: IO[bytes], console: DashboardConsole | None, path: Path,
                          configuration: Path | None, variables: tuple[str, ...], command_options: dict):
        self.command(lock, "destroy", "-auto-approve", "-input=false", "-lock-timeout=0s", "-no-color",
                     *self.state_option(configuration), *variables, failure="destroy_failed", timeout=None,
                     console=console, **command_options)
        self.verified_state()
        remaining = json.loads(path.read_bytes())["resources"]
        if any(resource["mode"] == "managed" and resource["instances"] for resource in remaining):
            raise ExecutionError("destroy_incomplete")

    def execute(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail, operation: Operation,
                approval: str | None = None):
        with lock, tempfile.TemporaryDirectory(dir=self.runtime) as directory:
            path = Path(directory) / "approved.tfplan"
            console = dashboard_console(self.target.stack_id, str(run.run_id))
            if console:
                console.append("run", status="running", exit_code=None)
            succeeded = False
            try:
                run = self.update(store, run, "preflight", "running")
                state = self.verified_state()
                if operation == "destroy":
                    run = self.update(store, run, operation, "running")
                    run = self.destroy(lock, store, run, console, data_directory=path.parent / "terraform-data")
                else:
                    run = self.apply_plan(lock, store, run, approval, state, path, console)
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                failure = error_code(exc)
                if console:
                    from .terraform_destroy_backup import MESSAGES as BACKUP_MESSAGES

                    message = ("Terraform 공급자나 모듈을 준비하지 못했습니다. 관리 VM의 레지스트리 연결과 .terraform.lock.hcl을 확인하세요."
                               if failure == "configuration_init_failed" else f"Terraform run failed ({failure}).")
                    console.append("log", stream="stderr", text=terraform_telegram.MESSAGES.get(failure) or BACKUP_MESSAGES.get(failure, message))
                # Read back steps written by apply_plan before appending a terminal event.
                run = store.detail(self.target.stack_id, run.run_id) or run
                self.update(store, run, operation, "failed", failure,
                            exc.aws_id if isinstance(exc, ExecutionError) else None)
            else:
                result_revision = None
                if operation == "apply":
                    try:
                        result_revision = self.verified_state().digest
                    except (ExecutionError, OSError):
                        logger.warning("Terraform apply succeeded but its result state could not be read")
                self.update(store, run, operation, "succeeded", result_revision=result_revision)
                succeeded = True
            finally:
                if console:
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else None)

    def finish_configuration_apply(self, *, succeeded: bool = False):
        try:
            attempt = ConfigurationApplyAttempt.model_validate_json(self.configuration_apply_path.read_bytes())
        except FileNotFoundError:
            return
        candidate = attempt.configuration
        active = self.applied_configuration()
        # A partial apply can leave resources that require the attempted configuration for destroy.
        if succeeded or active == candidate or self.verified_state() != attempt.before:
            if active != candidate:
                write_runtime_json(self.applied_configuration_path, candidate.model_dump(mode="json"))
            if active is not None and active != candidate:
                self.discard_configuration_root(active.plan_id)
        else:
            self.discard_configuration_root(candidate.plan_id)
        self.configuration_apply_path.unlink()

    def apply_plan(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail,
                   approval: str | None, state: StateFingerprint, path: Path,
                   console: DashboardConsole | None) -> TerraformRunDetail:
        self.check_bound_vpc()
        configuration = None
        approved_values = None
        candidate = None
        telegram_generation = None
        if approval == CONFIGURATION_APPROVAL:
            stored = self.verify_configuration_plan(run.run_id, state)
            name = stored.preview.configuration_id
            telegram_generation = stored.telegram_generation
            if name != DEFAULT:
                configuration = self.configuration_root(run.run_id)
                if configuration.is_symlink() or not configuration.is_dir():
                    raise ExecutionError("plan_not_ready")
            self.configuration_plan.rename(path)
            self.invalidate_variable_plan()
            run = self.update(store, run, "verify_plan", "running")
            candidate = AppliedConfiguration(plan_id=run.run_id, configuration_id=name,
                                             retained_backup_bucket=stored.retained_backup_bucket)
        elif approval == APPROVED_PLAN_EVIDENCE:
            stored = self.verify_variable_plan(run.run_id, state)
            approved_values = stored.draft.values
            self.variable_plan_path.rename(path)
            self.invalidate_variable_plan()
            self.invalidate_configuration_plan()
            run = self.update(store, run, "verify_plan", "running")
        else:
            if (self.target.terraform_only or self.target.variable_editing_enabled
                    or self.active_configuration_root() is not None or catalog_source()):
                raise ExecutionError("plan_approval_required")
            self.validate_registered_root()
            self.invalidate_configuration_plan()
            run = self.update(store, run, "plan", "running")
            self.inspect_plan(self.plan(lock, path, console))
        if self.verified_state() != state:
            raise ExecutionError("state_changed")
        if telegram_generation is not None:
            try:
                changed = terraform_telegram.sync_parameters(self.aws_session(), self.target.region, telegram_generation)
            except (terraform_telegram.TelegramError, BotoCoreError, ClientError) as exc:
                # The consumed plan has no apply attempt. Keep the prior active snapshot intact.
                self.invalidate_configuration_plan()
                code = str(exc) if isinstance(exc, terraform_telegram.TelegramError) else "telegram_sync_failed"
                raise ExecutionError(code) from None
            if console:
                console.append("log", stream="stdout", text="Telegram 설정 SSM 저장 완료" if changed
                               else "기존 Telegram 설정 유지")
        run = self.update(store, run, "apply", "running")
        if candidate is not None:
            attempt = ConfigurationApplyAttempt(configuration=candidate, before=state)
            write_runtime_json(self.configuration_apply_path, attempt.model_dump(mode="json"))
            self.configuration_preview.unlink(missing_ok=True)
        try:
            self.command(lock, "apply", "-input=false", "-lock-timeout=0s", "-no-color",
                         *self.state_option(configuration), str(path), failure="apply_failed", timeout=None,
                         console=console, **self.configuration_options(configuration))
        except ExecutionError:
            self.finish_configuration_apply()
            raise
        self.finish_configuration_apply(succeeded=True)
        if approved_values:
            applied = AppliedVariables(plan_id=run.run_id, values=approved_values)
            write_runtime_json(self.applied_variables_path, applied.model_dump(mode="json"))
        return run


def error_code(exc: Exception) -> str:
    if isinstance(exc, ExecutionError):
        return exc.code
    logger.warning("Terraform execution error (%s)", type(exc).__name__)
    return "runner_error"


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check",))
    parser.add_argument("value")
    args = parser.parse_args()
    try:
        executor = load_runner(selected_stack(args.value))
        with executor.reserve() as lock:
            executor.verified_state()
            executor.validate_registered_root()
            executor.command(lock, "validate", "-no-color", failure="validate_failed")
        print(f"{args.value}: registered state and Terraform validate passed")
    except (ExecutionError, OSError, ValueError) as exc:
        parser.exit(1, f"Terraform runner check: {error_code(exc)}\n")


if __name__ == "__main__":
    main()
