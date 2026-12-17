"""검토용 계획을 격리하고 승인 시점에 다시 검증한다."""

import json
import shutil
import psycopg
from pathlib import Path
from typing import IO
from uuid import UUID
from botocore.exceptions import BotoCoreError, ClientError
from lark.exceptions import LarkError
from .. import terraform_telegram
from ..deployment_console import DashboardConsole
from ..terraform_backup_retention import (
    BUCKET_NAME,
    RETAINED_BUCKET_VARIABLE,
    registered_backup_bucket,
    retained_bucket_exists,
)
from ..terraform_configurations import (
    DEFAULT,
    WORKTREE,
    ConfigurationPlan,
    ExternalBackend,
    SavedConfigurationPlan,
    parse_configuration,
    snapshot_source,
    validate_sandbox_root,
)
from ..terraform_runs import TerraformRunStore
from ..terraform_source_policy import hcl_blocks
from ..terraform_variables import PlannedResourceChange, StateFingerprint
from .contracts import (
    BACKUP_REUSE_PLAN_ERRORS,
    plan_address,
    public_blocked_changes,
    ExecutionError,
    write_runtime_json,
    error_code,
)


class ConfigurationPlans:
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
        if stored.preview.expires_at and stored.preview.expires_at <= self.current_time():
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
            RETAINED_BUCKET_VARIABLE in group for group in hcl_blocks(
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
            console = self.plan_console(plan_id)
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
                                                       changes=changes, expires_at=self.plan_expires_at())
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
