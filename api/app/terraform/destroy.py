"""백업 보존 여부를 확인한 뒤 삭제 범위를 제한한다."""

import json
import tempfile
from pathlib import Path
from typing import IO
from ..deployment_console import DashboardConsole
from ..terraform_backup_retention import RETAINED_BUCKET_VARIABLE, BackupRetention, backup_retention
from ..terraform_configurations import WORKTREE
from ..terraform_runs import TerraformRunDetail, TerraformRunStore
from ..terraform_source_policy import EXTERNAL_VPC_RESOURCES
from ..terraform_variables import DESIRED_COUNT, StateFingerprint
from .contracts import ExecutionError


class DestroyService:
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
        from ..service_lifecycle import guard_terraform, terraform_state
        from ..terraform_destroy_backup import STARTED, prepare_destroy
        from ..terraform_ecs_cleanup import queue_task_definitions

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
