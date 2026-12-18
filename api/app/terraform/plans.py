"""검토용 계획을 격리하고 승인 시점에 다시 검증한다."""  # 구성 계획 모듈의 책임을 문서화한다

import json  # 구성 계획에 필요한 json 모듈을 불러온다
import shutil  # 구성 계획에 필요한 shutil 모듈을 불러온다
import psycopg  # 구성 계획에 필요한 psycopg 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import IO  # typing에서 IO를 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from lark.exceptions import LarkError  # lark.exceptions에서 LarkError을 가져온다
from .. import terraform_telegram  # 구성 계획에 필요한 같은 패키지의 모듈을 불러온다
from ..deployment_console import DashboardConsole  # deployment_console에서 DashboardConsole를 가져온다
from ..terraform_backup_retention import (  # terraform_backup_retention 모듈에서 구성 계획에 필요한 이름을 가져온다
    BUCKET_NAME,  # 버킷 이름을 관련 항목에 포함한다
    RETAINED_BUCKET_VARIABLE,  # RETAINED_BUCKET_VARIABLE를 관련 항목에 포함한다
    registered_backup_bucket,  # 등록된 백업 버킷을 관련 항목에 포함한다
    retained_bucket_exists,  # retained_bucket_exists을 관련 항목에 포함한다
)  # 구성 계획의 인수 구성을 마친다
from ..terraform_configurations import (  # terraform_configurations 모듈에서 구성 계획에 필요한 이름을 가져온다
    DEFAULT,  # 기본을 관련 항목에 포함한다
    WORKTREE,  # WORKTREE를 관련 항목에 포함한다
    ConfigurationPlan,  # 구성 계획을 관련 항목에 포함한다
    ExternalBackend,  # ExternalBackend를 관련 항목에 포함한다
    SavedConfigurationPlan,  # 저장된 구성 계획을 관련 항목에 포함한다
    parse_configuration,  # parse_configuration을 관련 항목에 포함한다
    snapshot_source,  # 스냅샷 원본을 관련 항목에 포함한다
    validate_sandbox_root,  # validate_sandbox_root을 관련 항목에 포함한다
)  # 구성 계획의 인수 구성을 마친다
from ..terraform_runs import TerraformRunStore  # terraform_runs에서 TerraformRunStore를 가져온다
from ..terraform_source_policy import hcl_blocks  # terraform_source_policy에서 hcl_blocks을 가져온다
from ..terraform_variables import PlannedResourceChange, StateFingerprint  # terraform_variables에서 PlannedResourceChange, StateFingerprint을 가져온다
from .persistent_plan import backups_enabled, plan_backup, selected_backup_profile
from .contracts import (  # contracts 모듈에서 구성 계획에 필요한 이름을 가져온다
    BACKUP_REUSE_PLAN_ERRORS,  # BACKUP_REUSE_PLAN_ERRORS을 관련 항목에 포함한다
    plan_address,  # 계획 주소를 관련 항목에 포함한다
    public_blocked_changes,  # public_blocked_changes을 관련 항목에 포함한다
    ExecutionError,  # ExecutionError을 관련 항목에 포함한다
    write_runtime_json,  # write_runtime_json을 관련 항목에 포함한다
    error_code,  # 오류 코드를 관련 항목에 포함한다
)  # 구성 계획의 인수 구성을 마친다


class ConfigurationPlans:  # 구성 계획 관련 데이터와 동작을 ConfigurationPlans 클래스에 모은다
    def stored_configuration_plan(self) -> SavedConfigurationPlan | None:  # 구성 계획의 stored_configuration_plan 결과를 SavedConfigurationPlan | None 형식으로 반환한다
        try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
            return SavedConfigurationPlan.model_validate_json(self.configuration_preview.read_bytes())  # model_validate_json 호출 결과를 반환한다
        except FileNotFoundError:  # 구성 계획에서 FileNotFoundError을 받아 처리한다
            return None  # 구성 계획 결과가 없음을 반환한다

    def write_configuration_plan(self, stored: SavedConfigurationPlan):  # 구성 계획에서 구성 계획을 기록한다
        write_runtime_json(self.configuration_preview, stored.model_dump(mode="json"))  # 구성 계획에서 write_runtime_json을 호출한다

    def read_configuration_plan(self, plan_id: UUID) -> SavedConfigurationPlan:  # 구성 계획에서 구성 계획을 읽는다
        stored = self.stored_configuration_plan()  # stored_configuration_plan 호출 결과를 저장된 값으로 사용한다
        if stored is None or stored.preview.plan_id != plan_id:  # 저장된 값이 있는지 확인한다
            raise ExecutionError("plan_not_found")  # 구성 계획 처리를 중단하고 plan_not_found 오류를 알린다
        if stored.preview.expires_at and stored.preview.expires_at <= self.current_time():  # stored.preview.expires_at 조건에 따라 구성 계획 처리를 나눈다
            raise ExecutionError("plan_expired")  # 구성 계획 처리를 중단하고 plan_expired 오류를 알린다
        return stored  # 저장된을 호출부에 반환한다

    def discard_configuration_root(self, plan_id: UUID):  # 계획 ID를 받아 구성 계획의 discard_configuration_root 작업을 처리한다
        path = self.configuration_root(plan_id)  # configuration_root 호출 결과를 경로 값으로 사용한다
        if path.is_dir() and not path.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            shutil.rmtree(path)  # 구성 계획에서 rmtree를 호출한다

    def invalidate_configuration_plan(self):  # 구성 계획에서 invalidate_configuration_plan 작업을 처리한다
        stored = self.stored_configuration_plan()  # stored_configuration_plan 호출 결과를 저장된 값으로 사용한다
        self.configuration_preview.unlink(missing_ok=True)  # 처리에 사용한 구성 미리보기 파일을 삭제한다
        self.configuration_plan.unlink(missing_ok=True)  # 처리에 사용한 구성 계획 파일을 삭제한다
        active = self.applied_configuration()  # applied_configuration 호출 결과를 활성 값으로 사용한다
        if stored and (not active or stored.preview.plan_id != active.plan_id):  # 저장된 값이 비교 기준과 일치하는지 확인한다
            self.discard_configuration_root(stored.preview.plan_id)  # 구성 계획에서 discard_configuration_root을 호출한다

    def open_configuration_draft(self, name: str, plan_id: UUID) -> SavedConfigurationPlan:  # 구성 계획에서 configuration_draft을 연다
        self.resolve_configuration(name)  # 구성 계획에서 resolve_configuration을 호출한다
        state = self.verified_state()  # verified_state 호출 결과를 상태 값으로 사용한다
        return SavedConfigurationPlan(  # SavedConfigurationPlan 호출 결과를 반환한다
            preview=ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="planning"), state=state,  # ConfigurationPlan 호출 결과를 미리보기 값으로 사용한다
        )  # open_configuration_draft의 인수 구성을 마친다

    @staticmethod  # 객체 상태를 참조하지 않고 호출할 수 있게 한다
    def check_configuration_state(stored: SavedConfigurationPlan, state: StateFingerprint):  # 구성 계획에서 구성 상태를 점검한다
        if stored.state != state:  # stored.state 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("stale_plan")  # 구성 계획 처리를 중단하고 stale_plan 오류를 알린다

    def find_retained_backup(self, configuration: Path, store: TerraformRunStore) -> str | None:  # 구성 계획에서 retained_backup을 찾는다
        source = configuration / "database-backup.tf"  # 구성 계획의 원본을 정한다
        if not source.is_file() or not any(  # source.is_file 조건이 성립하지 않는 경우를 처리한다
            RETAINED_BUCKET_VARIABLE in group for group in hcl_blocks(  # 구성 계획의 각 항목을 조건에 맞춰 변환한다
                parse_configuration(source.read_bytes(), json_format=False), "variable",  # 구성 계획에서 parse_configuration을 호출한다
            )  # find_retained_backup의 인수 구성을 마친다
        ):  # find_retained_backup의 인수 구성을 마친다
            return None  # 구성 계획 결과가 없음을 반환한다
        state = json.loads((self.root / "terraform.tfstate").read_bytes())  # JSON을 해석해 상태를 얻는다
        if any(  # 구성 계획에서 항목 중 하나라도 조건을 만족하는지 확인한다
            resource["mode"] == "managed" and resource["type"] == "aws_s3_bucket"  # 구성 계획 값과 기대값을 비교한다
            and resource["name"] == "database" and resource["instances"]  # 이름 조건도 함께 만족해야 한다
            for resource in state["resources"]  # 구성 계획에서 리소스를 하나씩 처리한다
        ):  # find_retained_backup의 인수 구성을 마친다
            return None  # 구성 계획 결과가 없음을 반환한다
        attached_bucket = registered_backup_bucket(state, self.target.project, self.target.region)  # registered_backup_bucket 호출 결과를 attached_bucket 값으로 사용한다
        if attached_bucket:  # attached_bucket 조건에 따라 구성 계획 처리를 나눈다
            buckets = [attached_bucket]  # 구성 계획의 buckets을 정한다
        else:  # 구성 계획에서 앞 조건에 해당하지 않는 경우를 처리한다
            try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
                buckets = store.retained_backup_buckets(self.target.stack_id)  # retained_backup_buckets 호출 결과를 buckets 값으로 사용한다
            except psycopg.Error:  # 구성 계획에서 Error을 받아 처리한다
                raise ExecutionError("backup_reuse_history_unavailable") from None  # 구성 계획 처리를 중단하고 backup_reuse_history_unavailable 오류를 알린다
        if not buckets:  # buckets 조건이 성립하지 않는 경우를 처리한다
            return None  # 구성 계획 결과가 없음을 반환한다
        if len(buckets) != 1 or not BUCKET_NAME.fullmatch(buckets[0]):  # 구성 계획에서 항목 수가 허용 범위에 있는지 확인한다
            raise ExecutionError("backup_reuse_ambiguous")  # 구성 계획 처리를 중단하고 backup_reuse_ambiguous 오류를 알린다
        bucket = buckets[0]  # 지정한 위치에서 버킷을 읽는다
        try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
            return bucket if retained_bucket_exists(self.aws_session(), bucket, self.target.region) else None  # 구성 계획 처리 결과를 호출부에 반환한다
        except (BotoCoreError, ClientError, ValueError, KeyError):  # 구성 계획에서 BotoCoreError, ClientError, ValueError을 받아 처리한다
            raise ExecutionError("backup_reuse_unavailable") from None  # 구성 계획 처리를 중단하고 backup_reuse_unavailable 오류를 알린다

    def prepare_configuration_plan(self, lock: IO[bytes], stored: SavedConfigurationPlan, store: TerraformRunStore):  # 구성 계획에서 구성 계획을 준비한다
        with lock:  # 같은 구성 계획 작업이 겹치지 않도록 잠금을 유지한다
            plan_id = stored.preview.plan_id  # 구성 계획의 계획 ID를 정한다
            name = stored.preview.configuration_id  # 구성 계획의 이름을 정한다
            console = self.plan_console(plan_id)  # plan_console 호출 결과를 console 값으로 사용한다
            if console:  # console 조건에 따라 구성 계획 처리를 나눈다
                console.append("run", status="running", exit_code=None)  # console에 항목을 추가한다
            succeeded = False  # succeeded를 거짓으로 설정한다
            keep_snapshot = False  # keep_snapshot을 거짓으로 설정한다
            plan = None  # 계획 값이 아직 없음을 나타낸다
            try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
                self.check_bound_vpc()  # 구성 계획에서 check_bound_vpc를 호출한다
                source = self.resolve_configuration(name)  # resolve_configuration 호출 결과를 원본 값으로 사용한다
                configuration = None  # 구성 값이 아직 없음을 나타낸다
                applied = self.applied_variables()  # applied_variables 호출 결과를 applied 값으로 사용한다
                worktree = name == WORKTREE  # worktree 값을 결정할 조건을 비교한다
                values = applied.values if (source is None or worktree) and applied.plan_id else None  # 값 목록 값을 결정할 조건을 비교한다
                if source is not None:  # 원본 값이 있는지 확인한다
                    configuration = self.configuration_root(plan_id)  # configuration_root 호출 결과를 구성 값으로 사용한다
                    configuration.mkdir(mode=0o700)  # 구성 계획에서 mkdir을 호출한다
                    try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
                        snapshot_source(source, configuration, worktree=worktree)  # 구성 계획에서 snapshot_source를 호출한다
                        if worktree:  # worktree 조건에 따라 구성 계획 처리를 나눈다
                            self.checkout_inputs(configuration)  # 구성 계획에서 checkout_inputs을 호출한다
                    except ExternalBackend:  # 구성 계획에서 처리 중 발생한 오류를 받아 처리한다
                        raise ExecutionError("external_backend_unsupported" if self.target.terraform_only  # 구성 계획 처리를 중단하고 external_backend_unsupported 오류를 알린다
                                             else "configuration_unavailable") from None  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
                    except (OSError, ValueError):  # 구성 계획에서 OSError, ValueError을 받아 처리한다
                        raise ExecutionError("configuration_unavailable") from None  # 구성 계획 처리를 중단하고 configuration_unavailable 오류를 알린다
                    self.prepare_isolated_root(lock, configuration, console=console)  # 구성 계획에서 prepare_isolated_root을 호출한다
                    stored.isolated = True  # stored.isolated를 참으로 설정한다
                else:  # 구성 계획에서 앞 조건에 해당하지 않는 경우를 처리한다
                    self.validate_registered_root()  # 구성 계획에서 validate_registered_root을 호출한다
                self.check_configuration_state(stored, self.verified_state())  # 구성 계획에서 check_configuration_state를 호출한다
                if not self.target.terraform_only:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
                    stored.retained_backup_bucket = self.find_retained_backup(configuration or self.root, store)  # stored.retained_backup_bucket 값을 결정할 조건을 비교한다
                backup_changes = []
                backup_profile = selected_backup_profile(self, configuration)
                if backup_profile and backups_enabled(configuration):
                    backup_changes = plan_backup(self, lock, configuration, stored, console,
                                                 profile=backup_profile)
                if console and stored.retained_backup_bucket:  # console 조건에 따라 구성 계획 처리를 나눈다
                    console.append("log", stream="stdout",  # console에 항목을 추가한다
                                   text=f"DB 백업 S3 · {stored.retained_backup_bucket}")  # 문자열을 현재 값에 맞춰 구성한다
                plan = self.plan(lock, self.configuration_plan, console, values=values,  # plan 호출 결과를 계획 값으로 사용한다
                                 retained_backup_bucket=stored.retained_backup_bucket,  # 구성 계획의 retained_backup_bucket을 정한다
                                 **self.configuration_options(configuration))  # self을 prepare_configuration_plan 처리에 사용한다
                # 개인 변수나 원본 변경으로 전용 버킷이 VPC 쪽에 새로 잡히면 승인을 막는다.
                if backup_profile and any(
                    change.get("type") == "aws_s3_bucket" and change.get("name") == "database"
                    and "create" in change["change"]["actions"] for change in plan.get("resource_changes", [])
                ):
                    raise ExecutionError("persistent_scope")
                if stored.persistent_digest:
                    if plan.get("variables", {}).get("enable_db_backups", {}).get("value") is False:
                        stored.persistent_digest = stored.persistent_kind = stored.persistent_account = None
                        stored.retained_backup_bucket = None
                        backup_changes = []
                    elif (plan.get("planned_values", {}).get("outputs", {})
                          .get("retained_database_backup_bucket", {}).get("value") != stored.retained_backup_bucket
                          or any(c.get("type") == "aws_s3_bucket" and c["name"] == "database"
                                 for c in plan.get("resource_changes", []))):
                        raise ExecutionError("persistent_scope")
                self.inspect_plan(plan, configuration=configuration)  # 구성 계획에서 inspect_plan을 호출한다
                self.check_configuration_state(stored, self.verified_state())  # 구성 계획에서 check_configuration_state를 호출한다
                if plan.get("applyable") is False and not backup_changes:  # applyable 조건에 따라 구성 계획 처리를 나눈다
                    if any(item["change"]["actions"] != ["no-op"] for item in plan.get("resource_changes", ())):  # 구성 계획에서 항목 중 하나라도 조건을 만족하는지 확인한다
                        raise ExecutionError("plan_unsupported")  # 구성 계획 처리를 중단하고 plan_unsupported 오류를 알린다
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="no_changes")  # ConfigurationPlan 호출 결과를 stored.preview 값으로 사용한다
                    if console:  # console 조건에 따라 구성 계획 처리를 나눈다
                        console.append("log", stream="stdout", text="변경 없음 · 추가 0 · 변경 0 · 삭제 0")  # console에 항목을 추가한다
                elif plan.get("applyable") is True or backup_changes:  # applyable 조건에 따라 구성 계획 처리를 나눈다
                    self.configuration_plan.chmod(0o600)  # 구성 계획에서 chmod를 호출한다
                    changes = backup_changes + [PlannedResourceChange(  # 구성 계획의 변경 목록을 정한다
                        address=plan_address(item["address"]),  # plan_address 호출 결과를 주소 값으로 사용한다
                        actions=item["change"]["actions"],  # 구성 계획의 작업 목록을 정한다
                    ) for item in plan.get("resource_changes", ()) if item["change"]["actions"] != ["no-op"]]  # 구성 계획 값과 기대값을 비교한다
                    try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
                        if not self.target.terraform_only:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
                            stored.telegram_generation = terraform_telegram.planned_generation(name, plan)  # planned_generation 호출 결과를 stored.telegram_generation 값으로 사용한다
                    except terraform_telegram.TelegramError as exc:  # 구성 계획에서 TelegramError을 받아 처리한다
                        raise ExecutionError(str(exc)) from None  # 구성 계획의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
                    output_count = sum(  # sum 호출 결과를 출력 개수 값으로 사용한다
                        change.get("actions") != ["no-op"] for change in plan.get("output_changes", {}).values()  # 구성 계획에서 get을 호출한다
                    ) if self.target.terraform_only else 0  # self을 prepare_configuration_plan 처리에 사용한다
                    stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="ready",  # ConfigurationPlan 호출 결과를 stored.preview 값으로 사용한다
                                                       output_change_count=output_count,  # 구성 계획의 출력 변경 개수를 정한다
                                                       persistent_bucket=stored.retained_backup_bucket if stored.persistent_digest else None,
                                                       persistent_import=stored.persistent_kind == "import",
                                                       telegram_sync=stored.telegram_generation is not None,  # telegram_sync 값을 결정할 조건을 비교한다
                                                       changes=changes, expires_at=self.plan_expires_at())  # 구성 계획의 변경 목록을 정한다
                    keep_snapshot = True  # keep_snapshot을 참으로 설정한다
                else:  # 구성 계획에서 앞 조건에 해당하지 않는 경우를 처리한다
                    raise ExecutionError("plan_unsupported")  # 구성 계획 처리를 중단하고 plan_unsupported 오류를 알린다
                succeeded = True  # succeeded를 참으로 설정한다
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:  # 구성 계획에서 ExecutionError, OSError, ValueError을 받아 처리한다
                failure = error_code(exc)  # error_code 호출 결과를 실패 값으로 사용한다
                blocked = public_blocked_changes(plan) if failure == "apply_destructive" and plan is not None else []  # blocked 값을 결정할 조건을 비교한다
                stored.preview = ConfigurationPlan(plan_id=plan_id, configuration_id=name, status="failed",  # ConfigurationPlan 호출 결과를 stored.preview 값으로 사용한다
                                                   error=failure, blocked_changes=blocked)  # 구성 계획의 오류를 정한다
                if console:  # console 조건에 따라 구성 계획 처리를 나눈다
                    message = (terraform_telegram.MESSAGES.get(failure)  # 구성 계획의 메시지를 정한다
                               or BACKUP_REUSE_PLAN_ERRORS.get(failure, f"Terraform Plan 실패 ({failure})."))  # 앞 조건이 거짓이면 이 조건도 검사한다
                    console.append("log", stream="stderr", text=message)  # console에 항목을 추가한다
            finally:  # 구성 계획 성공 여부와 관계없이 마무리한다
                if not keep_snapshot:  # keep_snapshot 조건이 성립하지 않는 경우를 처리한다
                    self.configuration_plan.unlink(missing_ok=True)  # 처리에 사용한 구성 계획 파일을 삭제한다
                    self.discard_configuration_root(plan_id)  # 구성 계획에서 discard_configuration_root을 호출한다
                self.write_configuration_plan(stored)  # 구성 계획에서 write_configuration_plan을 호출한다
                if console:  # console 조건에 따라 구성 계획 처리를 나눈다
                    console.append("run", status="succeeded" if succeeded else "failed", exit_code=0 if succeeded else 1)  # console에 항목을 추가한다

    def verify_configuration_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedConfigurationPlan:  # 검토한 계획이 현재 구성과 일치하는지 적용 직전에 검증한다
        stored = self.read_configuration_plan(plan_id)  # read_configuration_plan 호출 결과를 저장된 값으로 사용한다
        if self.target.terraform_only and stored.preview.configuration_id != self.target.configuration_id:  # self.target.terraform_only 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("configuration_scope")  # 구성 계획 처리를 중단하고 configuration_scope 오류를 알린다
        if (stored.preview.status != "ready" or not stored.preview.expires_at  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
                or (stored.preview.configuration_id != DEFAULT and not stored.isolated)  # 앞 조건이 거짓이면 이 조건도 검사한다
                or self.configuration_plan.is_symlink() or not self.configuration_plan.is_file()):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise ExecutionError("plan_not_ready")  # 구성 계획 처리를 중단하고 plan_not_ready 오류를 알린다
        self.check_configuration_state(stored, state)  # 구성 계획에서 check_configuration_state를 호출한다
        return stored  # 저장된을 호출부에 반환한다

    def prepare_isolated_root(self, lock: IO[bytes], configuration: Path, *, console: DashboardConsole | None = None):  # 구성 계획에서 isolated_root을 준비한다
        if not self.target.terraform_only:  # self.target.terraform_only 조건이 성립하지 않는 경우를 처리한다
            self.remove_legacy_account_guard(configuration)  # 구성 계획에서 remove_legacy_account_guard를 호출한다
        try:  # 구성 계획 작업 중 발생할 예외를 이 범위에서 처리한다
            validate_sandbox_root(configuration, protect_vpc=bool(self.target.vpc_id),  # 구성 계획에서 validate_sandbox_root을 호출한다
                                  terraform_only=self.target.terraform_only)  # 구성 계획의 terraform_only를 정한다
        except (OSError, ValueError, AttributeError, TypeError, RecursionError, LarkError):  # 구성 계획에서 OSError, ValueError, AttributeError을 받아 처리한다
            raise ExecutionError("folder_source_unsupported" if self.target.terraform_only else "configuration_unsafe") from None  # 구성 계획 처리를 중단하고 folder_source_unsupported 오류를 알린다
        self.plugin_cache.mkdir(mode=0o700, exist_ok=True)  # 구성 계획에서 mkdir을 호출한다
        (configuration / ".terraform").mkdir(mode=0o700, exist_ok=True)  # 구성을 prepare_isolated_root 처리에 사용한다
        if self.plugin_cache.is_symlink() or (configuration / ".terraform").is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            raise ExecutionError("configuration_unavailable")  # 구성 계획 처리를 중단하고 configuration_unavailable 오류를 알린다
        prepared = configuration / ".albatross-terraform" / "albatross-initialized"  # 구성 계획의 prepared를 정한다
        if prepared.is_file() and not prepared.is_symlink():  # 심볼릭 링크를 통한 경로 변경을 검사한다
            return  # 구성 계획 처리를 여기서 끝낸다
        self.command(lock, "init", "-backend=false", "-input=false", "-no-color",  # 구성 계획에서 command를 호출한다
                     failure="configuration_init_failed", configuration=configuration, console=console)  # 구성 계획의 실패를 정한다
        prepared.parent.mkdir(mode=0o700, exist_ok=True)  # 구성 계획에서 mkdir을 호출한다
        prepared.touch(mode=0o600)  # 구성 계획에서 touch을 호출한다
