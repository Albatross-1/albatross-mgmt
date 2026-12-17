"""검토한 계획을 적용하고 사용한 구성과 결과를 기록한다."""  # 계획 적용 모듈의 책임을 문서화한다

from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import IO  # typing에서 IO를 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from .. import terraform_telegram  # 계획 적용에 필요한 같은 패키지의 모듈을 불러온다
from ..deployment_console import DashboardConsole  # deployment_console에서 DashboardConsole를 가져온다
from ..terraform_configurations import (  # terraform_configurations 모듈에서 계획 적용에 필요한 이름을 가져온다
    APPROVAL as CONFIGURATION_APPROVAL,  # APPROVAL을 계획 적용 처리에 사용한다
    DEFAULT,  # 기본을 관련 항목에 포함한다
    AppliedConfiguration,  # AppliedConfiguration을 관련 항목에 포함한다
    ConfigurationApplyAttempt,  # ConfigurationApplyAttempt을 관련 항목에 포함한다
    catalog_source,  # 카탈로그 원본을 관련 항목에 포함한다
)  # 계획 적용의 인수 구성을 마친다
from ..terraform_runs import TerraformRunDetail, TerraformRunStore  # terraform_runs에서 TerraformRunDetail, TerraformRunStore를 가져온다
from ..terraform_variables import APPROVED_PLAN_EVIDENCE, AppliedVariables, StateFingerprint  # terraform_variables에서 APPROVED_PLAN_EVIDENCE 등 3개 이름을 가져온다
from .persistent_plan import apply_backup
from .contracts import ExecutionError, write_runtime_json  # contracts에서 ExecutionError, write_runtime_json을 가져온다


class ApplyService:  # 계획 적용 관련 데이터와 동작을 ApplyService 클래스에 모은다
    def finish_configuration_apply(self, *, succeeded: bool = False):  # 계획 적용에서 configuration_apply를 마무리한다
        try:  # 계획 적용 작업 중 발생할 예외를 이 범위에서 처리한다
            attempt = ConfigurationApplyAttempt.model_validate_json(self.configuration_apply_path.read_bytes())  # model_validate_json 호출 결과를 attempt 값으로 사용한다
        except FileNotFoundError:  # 계획 적용에서 FileNotFoundError을 받아 처리한다
            return  # 계획 적용 처리를 여기서 끝낸다
        candidate = attempt.configuration  # 계획 적용의 후보를 정한다
        active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
        # A partial apply can leave resources that require the attempted configuration for destroy.
        if succeeded or active == candidate or self.verified_state() != attempt.before:  # succeeded 값이 비교 기준과 일치하는지 확인한다
            if active != candidate:  # 활성 값이 비교 기준과 일치하는지 확인한다
                write_runtime_json(self.applied_configuration_path, candidate.model_dump(mode="json"))  # 계획 적용에서 write_runtime_json을 호출한다
            if active is not None and active != candidate:  # 활성 값이 있는지 확인한다
                self.discard_configuration_root(active.plan_id)  # 계획 적용에서 discard_configuration_root을 호출한다
        else:  # 계획 적용에서 앞 조건에 해당하지 않는 경우를 처리한다
            self.discard_configuration_root(candidate.plan_id)  # 계획 적용에서 discard_configuration_root을 호출한다
        self.configuration_apply_path.unlink()  # 처리에 사용한 configuration_apply_path 파일을 삭제한다

    def apply_plan(self, lock: IO[bytes], store: TerraformRunStore, run: TerraformRunDetail,  # 계획 적용에서 계획을 적용한다
                   approval: str | None, state: StateFingerprint, path: Path,  # approval 필드의 자료형을 지정한다
                   console: DashboardConsole | None) -> TerraformRunDetail:  # console 필드의 자료형을 지정한다
        self.check_bound_vpc()  # 계획 적용에서 check_bound_vpc를 호출한다
        configuration = None  # 구성 값이 아직 없음을 나타낸다
        approved_values = None  # approved_values 값이 아직 없음을 나타낸다
        candidate = None  # 후보 값이 아직 없음을 나타낸다
        telegram_generation = None  # telegram_generation 값이 아직 없음을 나타낸다
        if approval == CONFIGURATION_APPROVAL:  # approval 값이 비교 기준과 일치하는지 확인한다
            stored = self.verify_configuration_plan(run.run_id, state)  # verify_configuration_plan 호출 결과를 저장된 값으로 사용한다
            name = stored.preview.configuration_id  # 계획 적용의 이름을 정한다
            telegram_generation = stored.telegram_generation  # 계획 적용의 telegram_generation을 정한다
            if name != DEFAULT:  # 이름 값이 비교 기준과 일치하는지 확인한다
                configuration = self.configuration_root(run.run_id)  # configuration_root 호출 결과를 구성 값으로 사용한다
                if configuration.is_symlink() or not configuration.is_dir():  # 심볼릭 링크를 통한 경로 변경을 검사한다
                    raise ExecutionError("plan_not_ready")  # 계획 적용 처리를 중단하고 plan_not_ready 오류를 알린다
            self.configuration_plan.rename(path)  # 계획 적용에서 rename를 호출한다
            self.invalidate_variable_plan()  # 계획 적용에서 invalidate_variable_plan을 호출한다
            run = self.update(store, run, "verify_plan", "running")  # update 호출 결과를 실행 값으로 사용한다
            candidate = AppliedConfiguration(plan_id=run.run_id, configuration_id=name,  # AppliedConfiguration 호출 결과를 후보 값으로 사용한다
                                             retained_backup_bucket=stored.retained_backup_bucket)  # 계획 적용의 retained_backup_bucket을 정한다
        elif approval == APPROVED_PLAN_EVIDENCE:  # approval 값이 비교 기준과 일치하는지 확인한다
            stored = self.verify_variable_plan(run.run_id, state)  # verify_variable_plan 호출 결과를 저장된 값으로 사용한다
            approved_values = stored.draft.values  # 계획 적용의 approved_values을 정한다
            self.variable_plan_path.rename(path)  # 계획 적용에서 rename를 호출한다
            self.invalidate_variable_plan()  # 계획 적용에서 invalidate_variable_plan을 호출한다
            self.invalidate_configuration_plan()  # 계획 적용에서 invalidate_configuration_plan을 호출한다
            run = self.update(store, run, "verify_plan", "running")  # update 호출 결과를 실행 값으로 사용한다
        else:  # 계획 적용에서 앞 조건에 해당하지 않는 경우를 처리한다
            if (self.target.terraform_only or self.target.variable_editing_enabled  # self.target.terraform_only 조건에 따라 계획 적용 처리를 나눈다
                    or self.active_configuration_root() is not None or catalog_source()):  # 앞 조건이 거짓이면 이 조건도 검사한다
                raise ExecutionError("plan_approval_required")  # 계획 적용 처리를 중단하고 plan_approval_required 오류를 알린다
            self.validate_registered_root()  # 계획 적용에서 validate_registered_root을 호출한다
            self.invalidate_configuration_plan()  # 계획 적용에서 invalidate_configuration_plan을 호출한다
            run = self.update(store, run, "plan", "running")  # update 호출 결과를 실행 값으로 사용한다
            self.inspect_plan(self.plan(lock, path, console))  # 계획 적용에서 inspect_plan을 호출한다
        if self.verified_state() != state:  # self.verified_state 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("state_changed")  # 계획 적용 처리를 중단하고 state_changed 오류를 알린다
        if telegram_generation is not None:  # telegram_generation 값이 있는지 확인한다
            try:  # 계획 적용 작업 중 발생할 예외를 이 범위에서 처리한다
                changed = terraform_telegram.sync_parameters(self.aws_session(), self.target.region, telegram_generation)  # sync_parameters 호출 결과를 변경된 값으로 사용한다
            except (terraform_telegram.TelegramError, BotoCoreError, ClientError) as exc:  # 계획 적용에서 TelegramError, BotoCoreError, ClientError을 받아 처리한다
                # The consumed plan has no apply attempt. Keep the prior active snapshot intact.
                self.invalidate_configuration_plan()  # 계획 적용에서 invalidate_configuration_plan을 호출한다
                code = str(exc) if isinstance(exc, terraform_telegram.TelegramError) else "telegram_sync_failed"  # 조건에 맞춰 코드를 선택한다
                raise ExecutionError(code) from None  # 계획 적용의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
            if console:  # console 조건에 따라 계획 적용 처리를 나눈다
                console.append("log", stream="stdout", text="Telegram 설정 SSM 저장 완료" if changed  # console에 항목을 추가한다
                               else "기존 Telegram 설정 유지")  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
        run = self.update(store, run, "apply", "running")  # update 호출 결과를 실행 값으로 사용한다
        if candidate is not None:  # 후보 값이 있는지 확인한다
            attempt = ConfigurationApplyAttempt(configuration=candidate, before=state)  # ConfigurationApplyAttempt 호출 결과를 attempt 값으로 사용한다
            write_runtime_json(self.configuration_apply_path, attempt.model_dump(mode="json"))  # 계획 적용에서 write_runtime_json을 호출한다
            self.configuration_preview.unlink(missing_ok=True)  # 처리에 사용한 구성 미리보기 파일을 삭제한다
        try:  # 계획 적용 작업 중 발생할 예외를 이 범위에서 처리한다
            if approval == CONFIGURATION_APPROVAL:
                apply_backup(self, lock, stored, console)
            self.command(lock, "apply", "-input=false", "-lock-timeout=0s", "-no-color",  # 계획 적용에서 command를 호출한다
                         *self.state_option(configuration), str(path), failure="apply_failed", timeout=None,  # self을 apply_plan 처리에 사용한다
                         console=console, **self.configuration_options(configuration))  # 계획 적용의 console를 정한다
        except ExecutionError:  # 계획 적용에서 ExecutionError을 받아 처리한다
            self.finish_configuration_apply()  # 계획 적용에서 finish_configuration_apply를 호출한다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        self.finish_configuration_apply(succeeded=True)  # 계획 적용에서 finish_configuration_apply를 호출한다
        if approved_values:  # approved_values 조건에 따라 계획 적용 처리를 나눈다
            applied = AppliedVariables(plan_id=run.run_id, values=approved_values)  # AppliedVariables 호출 결과를 applied 값으로 사용한다
            write_runtime_json(self.applied_variables_path, applied.model_dump(mode="json"))  # 계획 적용에서 write_runtime_json을 호출한다
        return run  # 실행을 호출부에 반환한다
