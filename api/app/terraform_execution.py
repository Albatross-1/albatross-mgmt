import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Literal
from urllib.parse import urlsplit
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from pydantic import BaseModel, ConfigDict, Field

from .deployment_console import DashboardConsole, dashboard_console, relay_command
from .stacks import StackConfig, StackId, selected_stack
from .terraform_configurations import (
    APPROVAL as CONFIGURATION_APPROVAL, DEFAULT, WORKTREE, AppliedConfiguration, ConfigurationChoice, ConfigurationPlan,
    SavedConfigurationPlan, catalogue, has_root_files, source_digest,
)
from .terraform_runs import ACTIVE, TerraformEvent, TerraformRunDetail, TerraformRunStore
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
NONEMPTY_BUCKET = re.compile(r"deleting S3 Bucket \(([a-z0-9][a-z0-9.-]{1,61}[a-z0-9])\):.*\bBucketNotEmpty\b")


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
    configuration_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    aws_account_id: str | None = Field(default=None, pattern=r"^[0-9]{12}$")
    variable_editing_enabled: bool = False
    source_git_ref: str | None = Field(default=None, pattern=r"^refs/(?:heads|tags)/[A-Za-z0-9][A-Za-z0-9_./-]{0,127}$")


class Preview(BaseModel):
    plan_id: UUID
    status: Literal["planning", "ready", "failed"]
    expires_at: datetime | None = None
    resources: list[str] = Field(default_factory=list)
    error: str | None = None


def configuration_digest(root: Path) -> str:
    inputs = sorted(
        path for path in root.iterdir()
        if path.name == ".terraform.lock.hcl" or path.name.endswith((".tf", ".tf.json", ".tfvars", ".tfvars.json"))
    )
    if not any(path.name.endswith((".tf", ".tf.json")) for path in inputs):
        raise ExecutionError("configuration_changed")
    manifest = []
    for path in inputs:
        if path.is_symlink() or not path.is_file():
            raise ExecutionError("configuration_changed")
        manifest.append((path.name, file_digest(path)))
    return json_digest(manifest)


def file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def configured_origin() -> str:
    origin = os.getenv("MGMT_TERRAFORM_ORIGIN", "")
    url = urlsplit(origin)
    if url.scheme not in ("http", "https") or url.netloc != origin.split("://")[-1] or (
        url.hostname not in ("127.0.0.1", "localhost", "::1") or url.username or url.port is None
    ):
        raise ExecutionError("runner_disabled")
    return origin


def load_runner(stack: StackConfig) -> "TerraformExecutor":
    registry_file = os.getenv("MGMT_TERRAFORM_TARGETS_FILE")
    runtime_dir = os.getenv("MGMT_TERRAFORM_RUN_DIR")
    executable = shutil.which("terraform")
    if stack.legacy or not registry_file or not runtime_dir or not executable or sys.platform != "linux":
        raise ExecutionError("runner_disabled")

    configured_origin()
    targets = [TerraformTarget.model_validate(item) for item in json.loads(Path(registry_file).read_bytes())]
    for values in ([target.stack_id for target in targets], [target.lineage for target in targets],
                   [target.root.resolve() for target in targets]):
        if len(set(values)) != len(targets):
            raise ExecutionError("configuration_changed")
    target = next((item for item in targets if item.stack_id == stack.stack_id), None)
    if target is None:
        raise ExecutionError("target_unregistered")
    if (target.project, target.region) != (stack.project, stack.region) or (
        target.aws_account_id is None and os.getenv("MGMT_TERRAFORM_ALLOW_LOCAL") != "1"
    ):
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
        self.preview_path = self.runtime / "preview.json"
        self.plan_path = self.runtime / "destroy.tfplan"
        self.variable_preview_path = self.runtime / "variable-preview.json"
        self.variable_plan_path = self.runtime / "variable.tfplan"
        self.applied_variables_path = self.runtime / "applied-variables.json"
        self.configuration_preview = self.runtime / "configuration-preview.json"
        self.configuration_plan = self.runtime / "configuration.tfplan"
        self.applied_configuration_path = self.runtime / "applied-configuration.json"
        self.plugin_cache = self.runtime / "configuration-plugin-cache"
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
        if target.aws_account_id:
            self.environment.update({
                k: os.environ[k] for k in (
                    "AWS_PROFILE", "AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "AWS_CA_BUNDLE",
                ) if k in os.environ
            })
            self.environment.update(AWS_REGION=target.region, AWS_DEFAULT_REGION=target.region)

    def verified_state(self) -> StateFingerprint:
        if not self.root.is_absolute() or self.root.resolve(strict=True) != self.root:
            raise ExecutionError("configuration_changed")
        if configuration_digest(self.root) != self.target.configuration_sha256:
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
        except (ValueError, KeyError, TypeError):
            raise ExecutionError("state_changed") from None
        if lineage != str(self.target.lineage) or type(serial) is not int or serial < 0:
            raise ExecutionError("state_changed")
        return StateFingerprint(digest=hashlib.sha256(state).hexdigest(), serial=serial)

    def verify_configuration(self) -> str:
        return self.verified_state().digest

    def verify_account(self):
        if not self.target.aws_account_id:
            return
        try:
            session = boto3.Session(profile_name=self.environment.get("AWS_PROFILE", "default"))
            sts = session.client("sts", region_name=self.target.region, config=Config(
                connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 2},
            ))
            account = sts.get_caller_identity()["Account"]
        except (BotoCoreError, ClientError):
            raise ExecutionError("aws_credentials") from None
        if account != self.target.aws_account_id:
            raise ExecutionError("aws_account_mismatch")
        return session

    def reserve(self) -> IO[bytes]:
        lock = (self.runtime / "execution.lock").open("a+b")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise ExecutionError("state_busy") from None
        return lock

    def command(self, lock: IO[bytes], *args: str, failure: str, timeout: int | None = 300,
                console: DashboardConsole | None = None, configuration: Path | None = None) -> bytes:
        command = (self.executable, *args)
        environment = self.environment
        if configuration is not None:
            environment = {**environment, "TF_DATA_DIR": str(configuration / ".terraform"),
                           "TF_PLUGIN_CACHE_DIR": str(self.plugin_cache),
                           "TF_VAR_project": self.target.project, "TF_VAR_aws_region": self.target.region}
            if self.target.aws_account_id:
                environment["TF_VAR_aws_account_id"] = self.target.aws_account_id
        options = {"cwd": configuration or self.root, "env": environment, "stdin": subprocess.DEVNULL,
                   "pass_fds": (lock.fileno(),), "timeout": timeout}
        try:
            if (console and args[0] in {"plan", "apply"}) or failure == "destroy_failed":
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
                    if bucket:
                        raise ExecutionError("backup_bucket_not_empty", bucket)
                    raise ExecutionError(failure)
                return b""
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, **options)
        except (OSError, subprocess.SubprocessError):
            raise ExecutionError(failure) from None
        return result.stdout

    def plan(self, lock: IO[bytes], path: Path, operation: Operation, console: DashboardConsole | None = None,
             *, values: VariableValues | None = None, configuration: Path | None = None) -> dict:
        flags = ("-destroy",) if operation == "destroy" else ()
        state = self.state_option(configuration)
        variables = (f"-var={DESIRED_COUNT}={values.ingress_desired_count}",) if values else ()
        options = {"configuration": configuration} if configuration is not None else {}
        self.command(lock, "plan", "-input=false", "-lock-timeout=0s", "-no-color", *flags, *state, *variables,
                     f"-out={path}", failure="plan_failed", console=console, **options)
        data = json.loads(self.command(lock, "show", "-json", str(path), failure="plan_failed", **options))
        if (data.get("format_version", "").split(".")[0] != "1" or data.get("complete") is not True
                or data.get("errored") or data.get("action_invocations")):
            raise ExecutionError("plan_unsupported")
        return data

    def state_option(self, configuration: Path | None) -> tuple[str, ...]:
        return (f"-state={self.root / 'terraform.tfstate'}",) if configuration is not None else ()

    def inspect_plan(self, plan: dict, operation: Operation) -> list[str]:
        resources = []
        known = {"create", "update", "read", "no-op"} if operation == "apply" else {"delete", "read", "no-op"}
        for item in plan.get("resource_changes", ()):
            change = item["change"]
            actions = change["actions"]
            if not actions or set(actions) - known or item.get("previous_address") or change.get("importing"):
                raise ExecutionError("apply_destructive" if operation == "apply" else "plan_unsupported")
            if not self.target.aws_account_id and item["type"] != "terraform_data":
                raise ExecutionError("plan_unsupported")
            if "delete" in actions:
                address = item["address"]
                if len(address) > 512:
                    raise ExecutionError("plan_unsupported")
                resources.append(address)
        return sorted(resources)

    @staticmethod
    def destroy_digest(plan: dict) -> str:
        # Include refreshed attributes and drift without retaining or returning their values.
        evidence = {key: plan.get(key) for key in (
            "resource_changes", "resource_drift", "output_changes", "prior_state", "planned_values",
        )}
        if prior_state := evidence["prior_state"]:
            prior_state = evidence["prior_state"] = deepcopy(prior_state)
            root = prior_state.get("values", {}).get("root_module")
            modules = [root] if root else []
            while modules:
                module = modules.pop()
                modules.extend(module.get("child_modules", []))
                for resource in module.get("resources", []):
                    if resource.get("mode") != "data" or resource.get("type") != "http":
                        continue
                    values = resource.get("values", {})
                    if isinstance(headers := values.get("response_headers"), dict):
                        # A refreshed HTTP response can change its Date even when its content is identical.
                        values["response_headers"] = {
                            key: value for key, value in headers.items() if key.lower() != "date"
                        }
        return json_digest(evidence)

    def write_preview(self, preview: Preview, **private):
        write_runtime_json(self.preview_path, {**preview.model_dump(mode="json"), **private})

    def read_preview(self, plan_id: UUID) -> tuple[Preview, dict]:
        try:
            payload = json.loads(self.preview_path.read_bytes())
        except FileNotFoundError:
            raise ExecutionError("plan_not_found") from None
        preview = Preview.model_validate(payload)
        if preview.plan_id != plan_id:
            raise ExecutionError("plan_not_found")
        if preview.expires_at and preview.expires_at <= datetime.now(UTC):
            raise ExecutionError("plan_expired")
        return preview, payload

    def invalidate_preview(self):
        self.preview_path.unlink(missing_ok=True)
        self.plan_path.unlink(missing_ok=True)

    def prepare_destroy(self, lock: IO[bytes], plan_id: UUID):
        with lock:
            try:
                self.verify_account()
                state_digest = self.verify_configuration()
                active = self.applied_configuration()
                options = self.configuration_options(self.active_configuration_root(active))
                plan = self.plan(lock, self.plan_path, "destroy", **options)
                resources = self.inspect_plan(plan, "destroy")
                if self.verify_configuration() != state_digest:
                    raise ExecutionError("state_changed")
                self.write_preview(Preview(plan_id=plan_id, status="ready", resources=resources,
                                           expires_at=datetime.now(UTC) + PLAN_TTL),
                                   state_digest=state_digest, plan_digest=file_digest(self.plan_path),
                                   destroy_digest=self.destroy_digest(plan),
                                   configuration_plan_id=str(active.plan_id) if active else None)
                if not resources:
                    self.plan_path.unlink(missing_ok=True)
                    if console := dashboard_console(self.target.stack_id, str(plan_id)):
                        console.append("log", stream="stdout", text="삭제 대상 없음")
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                self.plan_path.unlink(missing_ok=True)
                self.write_preview(Preview(plan_id=plan_id, status="failed", error=error_code(exc)))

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
            "target": self.target.model_dump(mode="json", exclude={"source_git_ref"}),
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
        return SavedVariablePlan(preview=VariablePlanPreview(plan_id=plan_id, status="planning"), draft=draft,
                                 draft_digest=json_digest(draft.model_dump(mode="json")), state=state)

    def check_variable_draft(self, stored: SavedVariablePlan, state: StateFingerprint):
        if (stored.state != state or stored.draft.revision != self.variable_revision(state, self.applied_variables())
                or stored.draft_digest != json_digest(stored.draft.model_dump(mode="json"))):
            raise ExecutionError("stale_plan")

    def approval_artifact_digest(self, name: str) -> str:
        path = self.root / name
        try:
            resolved = path.resolve(strict=True)
            if not resolved.is_relative_to(self.root) or not resolved.is_file():
                raise ExecutionError("stale_plan")
            return file_digest(resolved)
        except OSError:
            raise ExecutionError("stale_plan") from None

    def approval_artifacts(self, plan: dict) -> dict[str, str]:
        # The registered Albatross root uses these file inputs outside the HCL digest.
        variables = plan.get("variables", {})
        names = []
        if (self.root / "az_priority.py").exists():
            names.append("az_priority.py")
        planned_resources = plan.get("planned_values", {}).get("root_module", {}).get("resources", ())
        if any(resource.get("type") == "archive_file" and resource.get("name") == "az_priority"
               for resource in (*planned_resources, *plan.get("resource_changes", ()))):
            names.append(".terraform/az-priority.zip")
        if certificate_dir := variables.get("lab_certificate_directory", {}).get("value"):
            roles = ("alb", "vpn") if variables.get("client_vpn", {}).get("value", True) else ("alb",)
            names.extend(str(Path(certificate_dir) / f"{role}{suffix}") for role in roles
                         for suffix in (".crt", ".key", "-ca.crt"))
        return {name: self.approval_artifact_digest(name) for name in names}

    def prepare_variable_plan(self, lock: IO[bytes], stored: SavedVariablePlan):
        with lock:
            plan_id = stored.preview.plan_id
            try:
                self.require_variable_editor()
                self.verify_account()
                self.check_variable_draft(stored, self.verified_state())
                console = dashboard_console(self.target.stack_id, str(plan_id))
                plan = self.plan(lock, self.variable_plan_path, "apply", console, values=stored.draft.values)
                self.inspect_plan(plan, "apply")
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
                stored.artifacts = self.approval_artifacts(plan)
                self.variable_plan_path.chmod(0o600)
                stored.plan_digest = file_digest(self.variable_plan_path)
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="ready", changes=changes,
                                                     expires_at=datetime.now(UTC) + PLAN_TTL)
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                self.variable_plan_path.unlink(missing_ok=True)
                stored.plan_digest = None
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="failed", error=error_code(exc))
            self.write_variable_plan(stored)

    def verify_variable_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedVariablePlan:
        stored = self.read_variable_plan(plan_id)
        if stored.preview.status != "ready" or not stored.preview.expires_at or not stored.plan_digest:
            raise ExecutionError("plan_not_ready")
        self.check_variable_draft(stored, state)
        if (self.variable_plan_path.is_symlink() or not self.variable_plan_path.is_file()
                or file_digest(self.variable_plan_path) != stored.plan_digest):
            raise ExecutionError("stale_plan")
        self.check_approval_artifacts(stored)
        return stored

    def check_approval_artifacts(self, stored: SavedVariablePlan | SavedConfigurationPlan):
        if any(self.approval_artifact_digest(name) != digest for name, digest in stored.artifacts.items()):
            raise ExecutionError("stale_plan")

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
        worktree = bool(os.getenv("MGMT_TERRAFORM_WORKTREE_DIR"))
        selected = active.configuration_id if active else WORKTREE if worktree else DEFAULT
        names = set(catalogue()) | ({selected} if selected != DEFAULT else set())
        choices = [ConfigurationChoice(id=DEFAULT, label="기본 구성")]
        if worktree:
            choices.insert(0, ConfigurationChoice(id=WORKTREE, label="Git 작업 트리"))
            names.discard(WORKTREE)
        return {"active_configuration_id": selected, "configurations": [
            *choices,
            *(ConfigurationChoice(id=name, label=name) for name in sorted(names)),
        ]}

    def resolve_configuration(self, name: str) -> Path | None:
        if name == DEFAULT:
            return None
        if name == WORKTREE and (directory := os.getenv("MGMT_TERRAFORM_WORKTREE_DIR")):
            source = Path(directory) / self.target.stack_id
            if not source.is_absolute() or source.resolve() != source or not source.is_dir() or not has_root_files(source):
                raise ExecutionError("configuration_unavailable")
            return source
        if path := catalogue().get(name):
            return path
        active = self.applied_configuration()
        if active and active.configuration_id == name:
            return self.active_configuration_root(active)
        raise ExecutionError("configuration_not_found")

    def checkout_inputs(self, destination: Path) -> dict[str, str]:
        files = {
            p.name for p in self.root.iterdir() if p.name.endswith((".tfvars", ".tfvars.json"))
        }
        # The team installer writes this registered input file. Keep local PEM inputs with the snapshot.
        inputs = self.root / "terraform.tfvars.json"
        values = json.loads(inputs.read_bytes()) if inputs.is_file() else {}
        if directory := values.get("lab_certificate_directory"):
            roles = ["alb", "vpn"] if values.get("client_vpn") else ["alb"]
            files.update(str(Path(directory) / f"{role}{suffix}") for role in roles
                         for suffix in (".crt", ".key", "-ca.crt"))
        artifacts = {}
        for name in sorted(files):
            relative = Path(name)
            if relative.is_absolute() or ".." in relative.parts:
                raise ExecutionError("configuration_unavailable")
            source = self.root / relative
            if source.resolve(strict=True) != source or not source.is_file():
                raise ExecutionError("configuration_unavailable")
            target = destination / relative
            if target.exists() or target.is_symlink():
                raise ExecutionError("configuration_unavailable")
            target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            data = source.read_bytes()
            target.write_bytes(data)
            target.chmod(0o600)
            artifacts[name] = hashlib.sha256(data).hexdigest()
        return artifacts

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
            preview=ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="planning"),
            state=state, revision=self.variable_revision(state, self.applied_variables()),
        )

    def check_configuration_draft(self, stored: SavedConfigurationPlan, state: StateFingerprint):
        if stored.state != state or stored.revision != self.variable_revision(state, self.applied_variables()):
            raise ExecutionError("stale_plan")
        try:
            source = self.resolve_configuration(stored.preview.configuration_id)
            worktree = (stored.preview.configuration_id == WORKTREE
                        and bool(os.getenv("MGMT_TERRAFORM_WORKTREE_DIR")))
            digest = source_digest(source, worktree=worktree) if source else None
        except (ExecutionError, OSError, ValueError):
            raise ExecutionError("stale_plan") from None
        if stored.source_digest != digest:
            raise ExecutionError("stale_plan")

    def prepare_configuration_plan(self, lock: IO[bytes], stored: SavedConfigurationPlan):
        with lock:
            plan_id = stored.preview.plan_id
            name = stored.preview.configuration_id
            console = dashboard_console(self.target.stack_id, str(plan_id))
            if console:
                console.append("run", status="running", exit_code=None)
            succeeded = False
            keep_snapshot = False
            try:
                self.verify_account()
                source = self.resolve_configuration(name)
                configuration = None
                applied = self.applied_variables()
                worktree = name == WORKTREE and bool(os.getenv("MGMT_TERRAFORM_WORKTREE_DIR"))
                values = applied.values if (source is None or worktree) and applied.plan_id else None
                if source is not None:
                    configuration = self.configuration_root(plan_id)
                    configuration.mkdir(mode=0o700)
                    try:
                        stored.source_digest = source_digest(source, configuration, worktree=worktree)
                        if worktree:
                            stored.artifacts = self.checkout_inputs(configuration)
                    except (OSError, ValueError):
                        raise ExecutionError("configuration_unavailable") from None
                    self.plugin_cache.mkdir(mode=0o700, exist_ok=True)
                    if self.plugin_cache.is_symlink():
                        raise ExecutionError("configuration_unavailable")
                    self.command(lock, "init", "-backend=false", "-input=false", "-no-color",
                                 failure="configuration_init_failed", configuration=configuration)
                self.check_configuration_draft(stored, self.verified_state())
                plan = self.plan(lock, self.configuration_plan, "apply", console, values=values,
                                 **self.configuration_options(configuration))
                self.inspect_plan(plan, "apply")
                self.check_configuration_draft(stored, self.verified_state())
                self.check_approval_artifacts(stored)
                if plan.get("applyable") is False:
                    if any(item["change"]["actions"] != ["no-op"] for item in plan.get("resource_changes", ())):
                        raise ExecutionError("plan_unsupported")
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="no_changes")
                    if console:
                        console.append("log", stream="stdout", text="변경 없음 · 추가 0 · 변경 0 · 삭제 0")
                elif plan.get("applyable") is True:
                    self.configuration_plan.chmod(0o600)
                    stored.plan_digest = file_digest(self.configuration_plan)
                    if configuration is None:
                        stored.artifacts = self.approval_artifacts(plan)
                    changes = [PlannedResourceChange(
                        address=re.sub(r'\["(?:[^"\\]|\\.)*"\]', "[*]", item["address"]),
                        actions=item["change"]["actions"],
                    ) for item in plan.get("resource_changes", ()) if item["change"]["actions"] != ["no-op"]]
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="ready",
                                                       changes=changes, expires_at=datetime.now(UTC) + PLAN_TTL)
                    keep_snapshot = True
                else:
                    raise ExecutionError("plan_unsupported")
                succeeded = True
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                failure = error_code(exc)
                stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="failed", error=failure)
                if console:
                    console.append("log", stream="stderr", text=f"Terraform Plan 실패 ({failure}).")
            finally:
                if not keep_snapshot:
                    self.configuration_plan.unlink(missing_ok=True)
                    self.discard_configuration_root(plan_id)
                self.write_configuration_plan(stored)
                if console:
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else 1)

    def verify_configuration_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedConfigurationPlan:
        stored = self.read_configuration_plan(plan_id)
        if stored.preview.status != "ready" or not stored.preview.expires_at or not stored.plan_digest:
            raise ExecutionError("plan_not_ready")
        self.check_configuration_draft(stored, state)
        if (self.configuration_plan.is_symlink() or not self.configuration_plan.is_file()
                or file_digest(self.configuration_plan) != stored.plan_digest):
            raise ExecutionError("stale_plan")
        self.check_approval_artifacts(stored)
        return stored

    @staticmethod
    def update(store: TerraformRunStore, run: TerraformRunDetail, step: str, status: str,
               evidence: str | None = None, aws_id: str | None = None) -> TerraformRunDetail:
        now = datetime.now(UTC)
        event = TerraformEvent(
            seq=len(run.events) + 1, source=SOURCE, step=step, status=status, observed_at=now, evidence=evidence,
            aws_id=aws_id,
        )
        next_run = TerraformRunDetail.model_validate({
            **run.model_dump(exclude={"events"}), "status": status, "updated_at": now,
            "started_at": run.started_at or (now if status == "running" else None),
            "finished_at": now if status not in ACTIVE else None, "events": [*run.events, event],
        })
        store.record(next_run)
        return next_run

    def reconcile(self, store: TerraformRunStore):
        # A restarted API may inherit unfinished history. Holding the state lock
        # also proves that no Terraform child from the old process still runs.
        for summary in store.list(self.target.stack_id, 100):
            if summary.source == SOURCE and summary.status in ACTIVE:
                run = store.detail(self.target.stack_id, summary.run_id)
                if run is not None:
                    recorded = (run.events[0].evidence == APPROVED_PLAN_EVIDENCE
                                and self.applied_variables().plan_id == run.run_id)
                    self.update(store, run, run.events[0].step, "succeeded" if recorded else "failed",
                                "approved_values_recorded" if recorded else "execution_interrupted")
        if self.preview_path.exists():
            payload = Preview.model_validate_json(self.preview_path.read_bytes())
            if payload.status == "planning":
                self.plan_path.unlink(missing_ok=True)
                self.write_preview(Preview(plan_id=payload.plan_id, status="failed", error="execution_interrupted"))
            elif payload.expires_at and payload.expires_at <= datetime.now(UTC):
                self.plan_path.unlink(missing_ok=True)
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
        try:
            preview = Preview.model_validate_json(self.preview_path.read_bytes())
        except FileNotFoundError:
            return False
        return preview.status == "planning"

    def execute(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail, operation: Operation,
                approval: str | None = None):
        with lock, tempfile.TemporaryDirectory(dir=self.runtime) as directory:
            path = Path(directory) / "current.tfplan"
            console = dashboard_console(self.target.stack_id, str(run.run_id))
            if console:
                console.append("run", status="running", exit_code=None)
            succeeded = False
            try:
                run = self.update(store, run, "preflight", "running")
                self.verify_account()
                state = self.verified_state()
                approved_draft = None
                approved_configuration = None
                active = self.applied_configuration()
                configuration = None
                destroy_plan = None
                if approval == CONFIGURATION_APPROVAL:
                    approved_configuration = self.verify_configuration_plan(run.run_id, state)
                    if approved_configuration.preview.configuration_id != DEFAULT:
                        configuration = self.configuration_root(run.run_id)
                    self.configuration_plan.rename(path)
                    self.invalidate_variable_plan()
                    self.invalidate_preview()
                    run = self.update(store, run, "verify_plan", "running")
                elif approval == APPROVED_PLAN_EVIDENCE:
                    approved_draft = self.verify_variable_plan(run.run_id, state)
                    self.variable_plan_path.rename(path)
                    self.invalidate_variable_plan()
                    self.invalidate_preview()
                    self.invalidate_configuration_plan()
                    run = self.update(store, run, "verify_plan", "running")
                elif operation == "apply":
                    if self.target.variable_editing_enabled or self.active_configuration_root(active) is not None:
                        raise ExecutionError("plan_approval_required")
                    self.invalidate_preview()
                    self.invalidate_configuration_plan()
                    run = self.update(store, run, "plan", "running")
                    plan = self.plan(lock, path, operation, console)
                    self.inspect_plan(plan, operation)
                else:
                    preview, approved = self.read_preview(run.run_id)
                    self.preview_path.unlink()
                    if (preview.status != "ready" or approved["state_digest"] != state.digest
                            or approved.get("configuration_plan_id") != (str(active.plan_id) if active else None)):
                        raise ExecutionError("stale_plan")
                    configuration = self.active_configuration_root(active)
                    self.plan_path.rename(Path(directory) / "approved.tfplan")
                    run = self.update(store, run, "verify_plan", "running")
                    fresh = self.plan(lock, path, operation, console, **self.configuration_options(configuration))
                    path = Path(directory) / "approved.tfplan"
                    if self.inspect_plan(fresh, operation) != preview.resources or (
                        approved["destroy_digest"] != self.destroy_digest(fresh)
                        or approved["plan_digest"] != file_digest(path)
                    ):
                        raise ExecutionError("stale_plan")
                    if preview.expires_at <= datetime.now(UTC):
                        raise ExecutionError("plan_expired")
                    destroy_plan = fresh
                    self.invalidate_variable_plan()
                    self.invalidate_configuration_plan()
                if self.verified_state() != state:
                    raise ExecutionError("state_changed")
                run = self.update(store, run, operation, "running")
                if approved_draft:
                    if approved_draft.plan_digest != file_digest(path):
                        raise ExecutionError("stale_plan")
                    self.check_approval_artifacts(approved_draft)
                    if approved_draft.preview.expires_at <= datetime.now(UTC):
                        raise ExecutionError("plan_expired")
                if approved_configuration:
                    self.check_configuration_draft(approved_configuration, self.verified_state())
                    if approved_configuration.plan_digest != file_digest(path):
                        raise ExecutionError("stale_plan")
                    self.check_approval_artifacts(approved_configuration)
                    if approved_configuration.preview.expires_at <= datetime.now(UTC):
                        raise ExecutionError("plan_expired")
                    if configuration is not None and (configuration.is_symlink() or not configuration.is_dir()):
                        raise ExecutionError("stale_plan")
                    # Retain the approved root even if apply writes only a partial state before failing.
                    selected = AppliedConfiguration(plan_id=run.run_id,
                                                    configuration_id=approved_configuration.preview.configuration_id)
                    write_runtime_json(self.applied_configuration_path, selected.model_dump(mode="json"))
                    self.configuration_preview.unlink(missing_ok=True)
                    if active:
                        self.discard_configuration_root(active.plan_id)
                cleanup_count = 0
                if destroy_plan is not None:
                    from .service_lifecycle import guard_terraform
                    from .terraform_ecs_cleanup import queue_task_definitions

                    guard_terraform(self, destroy=True)
                    cleanup_count = queue_task_definitions(self, run.run_id, destroy_plan)
                self.command(lock, "apply", "-input=false", "-lock-timeout=0s", "-no-color",
                             *self.state_option(configuration), str(path),
                             failure="apply_failed" if operation == "apply" else "destroy_failed", timeout=None,
                             console=console, **self.configuration_options(configuration))
                if cleanup_count and console:
                    console.append("log", stream="stdout",
                                   text=f"ECS cleanup: {cleanup_count} task definition revision(s) queued for separate cleanup.")
                if approved_draft:
                    applied = AppliedVariables(plan_id=run.run_id, values=approved_draft.draft.values)
                    write_runtime_json(self.applied_variables_path, applied.model_dump(mode="json"))
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                failure = error_code(exc)
                if console:
                    console.append("log", stream="stderr", text=f"Terraform run failed ({failure}).")
                self.update(store, run, operation, "failed", failure,
                            exc.aws_id if isinstance(exc, ExecutionError) else None)
            else:
                self.update(store, run, operation, "succeeded")
                succeeded = True
            finally:
                if console:
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else None)


def error_code(exc: Exception) -> str:
    if isinstance(exc, ExecutionError):
        return exc.code
    logger.warning("Terraform execution error (%s)", type(exc).__name__)
    return "runner_error"


def main():
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("check", "digest"))
    parser.add_argument("value")
    args = parser.parse_args()
    try:
        if args.command == "digest":
            print(configuration_digest(Path(args.value)))
        else:
            executor = load_runner(selected_stack(args.value))
            with executor.reserve() as lock:
                executor.verify_configuration()
                executor.verify_account()
                executor.command(lock, "validate", "-no-color", failure="validate_failed")
            print(f"{args.value}: configuration, state, credentials and Terraform validate passed")
    except (ExecutionError, OSError, ValueError) as exc:
        parser.exit(1, f"Terraform runner check: {error_code(exc)}\n")


if __name__ == "__main__":
    main()
