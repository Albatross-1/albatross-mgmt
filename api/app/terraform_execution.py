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
from typing import IO
from uuid import UUID

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from . import terraform_telegram
from .deployment_console import DashboardConsole, dashboard_console, relay_command
from .stack_state import api_roots, matches_vpc, owned_scope, state_root
from .core.origin import OriginConfigurationError, operation_origin
from .stacks import StackConfig, selected_stack, web_registry_path
from .terraform_backup_retention import RETAINED_BUCKET_VARIABLE
from .terraform_configurations import ROOT_FILES, has_root_files, validate_backend, without_legacy_account_guard
from .terraform_runs import ACTIVE, RunStatus, TerraformEvent, TerraformRunDetail, TerraformRunStore
from .terraform_sandbox import sandbox_socket
from .terraform_source_policy import EXTERNAL_VPC_RESOURCES
from .terraform_variables import APPROVED_PLAN_EVIDENCE, DESIRED_COUNT, StateFingerprint, VariablePlanPreview, VariableValues

if sys.platform == "linux":
    import fcntl

logger = logging.getLogger(__name__)
from .terraform.contracts import (
    SOURCE,
    Operation,
    BACKUP_REUSE_PLAN_ERRORS,
    NONEMPTY_BUCKET,
    SAFE_RESOURCE_ADDRESS,
    plan_address,
    blocking_resource_action,
    public_blocked_changes,
    ExecutionError,
    TerraformTarget,
    json_digest,
    write_runtime_json,
    error_code,
)
from .terraform.variables import VariablePlans
from .terraform.configuration import ConfigurationSources
from .terraform.plans import ConfigurationPlans
from .terraform.destroy import DestroyService
from .terraform.apply import ApplyService

PLAN_TTL = timedelta(minutes=5)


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


class TerraformExecutor(VariablePlans, ConfigurationSources, ConfigurationPlans, DestroyService, ApplyService):
    """실행 잠금과 프로세스 수명은 이 객체가 관리한다."""

    @staticmethod
    def current_time() -> datetime:
        return datetime.now(UTC)

    def plan_expires_at(self) -> datetime:
        return self.current_time() + PLAN_TTL

    def plan_console(self, plan_id: UUID):
        return dashboard_console(self.target.stack_id, str(plan_id))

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
