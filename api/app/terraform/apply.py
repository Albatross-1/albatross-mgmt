"""검토한 계획을 적용하고 사용한 구성과 결과를 기록한다."""

from pathlib import Path
from typing import IO
from botocore.exceptions import BotoCoreError, ClientError
from .. import terraform_telegram
from ..deployment_console import DashboardConsole
from ..terraform_configurations import (
    APPROVAL as CONFIGURATION_APPROVAL,
    DEFAULT,
    AppliedConfiguration,
    ConfigurationApplyAttempt,
    catalog_source,
)
from ..terraform_runs import TerraformRunDetail, TerraformRunStore
from ..terraform_variables import APPROVED_PLAN_EVIDENCE, AppliedVariables, StateFingerprint
from .contracts import ExecutionError, write_runtime_json


class ApplyService:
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
