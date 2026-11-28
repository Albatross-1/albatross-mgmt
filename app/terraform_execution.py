import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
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
from .terraform_runs import ACTIVE, TerraformEvent, TerraformRunDetail, TerraformRunStore

if sys.platform == "linux":
    import fcntl

logger = logging.getLogger(__name__)
SOURCE = "dashboard"
PLAN_TTL = timedelta(minutes=5)
Operation = Literal["apply", "destroy"]


class ExecutionError(Exception):
    def __init__(self, code: str):
        self.code = code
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

    def verify_configuration(self) -> str:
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
            lineage = json.loads(state)["lineage"]
        except (ValueError, KeyError, TypeError):
            raise ExecutionError("state_changed") from None
        if lineage != str(self.target.lineage):
            raise ExecutionError("state_changed")
        return hashlib.sha256(state).hexdigest()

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

    def reserve(self) -> IO[bytes]:
        lock = (self.runtime / "execution.lock").open("a+b")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            raise ExecutionError("state_busy") from None
        return lock

    def command(self, lock: IO[bytes], *args: str, failure: str, timeout: int | None = 300,
                console: DashboardConsole | None = None) -> bytes:
        command = (self.executable, *args)
        options = {"cwd": self.root, "env": self.environment, "stdin": subprocess.DEVNULL,
                   "pass_fds": (lock.fileno(),), "timeout": timeout}
        try:
            if console and args[0] in {"plan", "apply"}:
                code = relay_command(command, console.publish, **options)
                if code:
                    raise ExecutionError(failure)
                return b""
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, **options)
        except (OSError, subprocess.SubprocessError):
            raise ExecutionError(failure) from None
        return result.stdout

    def plan(self, lock: IO[bytes], path: Path, operation: Operation, console: DashboardConsole | None = None) -> dict:
        flags = ("-destroy",) if operation == "destroy" else ()
        self.command(lock, "plan", "-input=false", "-lock-timeout=0s", "-no-color", *flags, f"-out={path}",
                     failure="plan_failed", console=console)
        data = json.loads(self.command(lock, "show", "-json", str(path), failure="plan_failed"))
        if (data.get("format_version", "").split(".")[0] != "1" or data.get("complete") is not True
                or data.get("errored") or data.get("action_invocations")):
            raise ExecutionError("plan_unsupported")
        return data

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
        return json_digest({key: plan.get(key) for key in (
            "resource_changes", "resource_drift", "output_changes", "prior_state", "planned_values",
        )})

    def write_preview(self, preview: Preview, **private):
        with tempfile.NamedTemporaryFile(dir=self.runtime, delete=False) as pending:
            path = Path(pending.name)
            try:
                pending.write(json.dumps({**preview.model_dump(mode="json"), **private}).encode())
                pending.flush()
                path.replace(self.preview_path)
            finally:
                path.unlink(missing_ok=True)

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
                plan = self.plan(lock, self.plan_path, "destroy")
                resources = self.inspect_plan(plan, "destroy")
                if self.verify_configuration() != state_digest:
                    raise ExecutionError("state_changed")
                self.write_preview(Preview(plan_id=plan_id, status="ready", resources=resources,
                                           expires_at=datetime.now(UTC) + PLAN_TTL),
                                   state_digest=state_digest, plan_digest=file_digest(self.plan_path),
                                   destroy_digest=self.destroy_digest(plan))
                if not resources:
                    self.plan_path.unlink(missing_ok=True)
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                self.plan_path.unlink(missing_ok=True)
                self.write_preview(Preview(plan_id=plan_id, status="failed", error=error_code(exc)))

    @staticmethod
    def update(store: TerraformRunStore, run: TerraformRunDetail, step: str, status: str,
               evidence: str | None = None) -> TerraformRunDetail:
        now = datetime.now(UTC)
        event = TerraformEvent(
            seq=len(run.events) + 1, source=SOURCE, step=step, status=status, observed_at=now, evidence=evidence,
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
                    self.update(store, run, run.events[0].step, "failed", "execution_interrupted")
        if self.preview_path.exists():
            payload = Preview.model_validate_json(self.preview_path.read_bytes())
            if payload.status == "planning":
                self.plan_path.unlink(missing_ok=True)
                self.write_preview(Preview(plan_id=payload.plan_id, status="failed", error="execution_interrupted"))
            elif payload.expires_at and payload.expires_at <= datetime.now(UTC):
                self.plan_path.unlink(missing_ok=True)

    def has_pending_work(self, store: TerraformRunStore) -> bool:
        if any(run.source == SOURCE and run.status in ACTIVE for run in store.list(self.target.stack_id, 100)):
            return True
        try:
            preview = Preview.model_validate_json(self.preview_path.read_bytes())
        except FileNotFoundError:
            return False
        return preview.status == "planning"

    def execute(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail, operation: Operation):
        with lock, tempfile.TemporaryDirectory(dir=self.runtime) as directory:
            path = Path(directory) / "current.tfplan"
            console = dashboard_console(self.target.stack_id, str(run.run_id))
            if console:
                console.append("run", status="running", exit_code=None)
            succeeded = False
            try:
                run = self.update(store, run, "preflight", "running")
                self.verify_account()
                state_digest = self.verify_configuration()
                if operation == "apply":
                    self.invalidate_preview()
                    run = self.update(store, run, "plan", "running")
                    plan = self.plan(lock, path, operation, console)
                    self.inspect_plan(plan, operation)
                else:
                    preview, approved = self.read_preview(run.run_id)
                    self.preview_path.unlink()
                    if preview.status != "ready" or approved["state_digest"] != state_digest:
                        raise ExecutionError("stale_plan")
                    self.plan_path.rename(Path(directory) / "approved.tfplan")
                    run = self.update(store, run, "verify_plan", "running")
                    fresh = self.plan(lock, path, operation, console)
                    path = Path(directory) / "approved.tfplan"
                    if self.inspect_plan(fresh, operation) != preview.resources or (
                        approved["destroy_digest"] != self.destroy_digest(fresh)
                        or approved["plan_digest"] != file_digest(path)
                    ):
                        raise ExecutionError("stale_plan")
                    if preview.expires_at <= datetime.now(UTC):
                        raise ExecutionError("plan_expired")
                if self.verify_configuration() != state_digest:
                    raise ExecutionError("state_changed")
                run = self.update(store, run, operation, "running")
                self.command(lock, "apply", "-input=false", "-lock-timeout=0s", "-no-color", str(path),
                             failure="apply_failed" if operation == "apply" else "destroy_failed", timeout=None,
                             console=console)
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:
                failure = error_code(exc)
                if console:
                    console.append("log", stream="stderr", text=f"Terraform run failed ({failure}).")
                self.update(store, run, operation, "failed", failure)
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
