"""승인할 변수 변경안을 만들고 검토 당시 상태와 비교한다."""  # 변수 변경 모듈의 책임을 문서화한다

from typing import IO  # typing에서 IO를 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다
from ..terraform_variables import (  # terraform_variables 모듈에서 변수 변경에 필요한 이름을 가져온다
    DESIRED_COUNT,  # DESIRED_COUNT을 관련 항목에 포함한다
    AppliedVariables,  # AppliedVariables을 관련 항목에 포함한다
    EditableVariable,  # EditableVariable를 관련 항목에 포함한다
    EditableVariables,  # EditableVariables을 관련 항목에 포함한다
    PlannedResourceChange,  # PlannedResourceChange를 관련 항목에 포함한다
    SavedVariablePlan,  # 저장된 변수 계획을 관련 항목에 포함한다
    StateFingerprint,  # 상태 지문을 관련 항목에 포함한다
    VariablePlanPreview,  # 변수 계획 미리보기를 관련 항목에 포함한다
    VariablePlanRequest,  # 변수 계획 요청을 관련 항목에 포함한다
)  # 변수 변경의 인수 구성을 마친다
from .contracts import ExecutionError, json_digest, write_runtime_json, error_code  # contracts에서 ExecutionError 등 4개 이름을 가져온다


class VariablePlans:  # 변수 변경 관련 데이터와 동작을 VariablePlans 클래스에 모은다
    def require_variable_editor(self):  # 변수 변경에서 require_variable_editor 작업을 처리한다
        if not self.target.variable_editing_enabled or self.active_configuration_root() is not None:  # self.target.variable_editing_enabled 값이 있는지 확인한다
            raise ExecutionError("variable_editing_disabled")  # 변수 변경 처리를 중단하고 variable_editing_disabled 오류를 알린다

    def applied_variables(self) -> AppliedVariables:  # 변수 변경의 applied_variables 결과를 AppliedVariables 형식으로 반환한다
        try:  # 변수 변경 작업 중 발생할 예외를 이 범위에서 처리한다
            return AppliedVariables.model_validate_json(self.applied_variables_path.read_bytes())  # model_validate_json 호출 결과를 반환한다
        except FileNotFoundError:  # 변수 변경에서 FileNotFoundError을 받아 처리한다
            return AppliedVariables()  # AppliedVariables 호출 결과를 반환한다

    def variable_revision(self, state: StateFingerprint, applied: AppliedVariables) -> str:  # 변수 변경의 variable_revision 결과를 str 형식으로 반환한다
        return json_digest({  # json_digest 호출 결과를 반환한다
            "target": self.target.model_dump(mode="json", exclude={"workload_aws_account_id"}),  # 대상 항목에 대응하는 값을 지정한다
            "state": state.model_dump(mode="json"),  # 상태 항목에 대응하는 값을 지정한다
            "applied": applied.model_dump(mode="json"),  # applied 항목에 대응하는 값을 지정한다
        })  # variable_revision의 처리 범위를 닫는다

    def editable_variables(self) -> EditableVariables:  # 변수 변경의 editable_variables 결과를 EditableVariables 형식으로 반환한다
        self.require_variable_editor()  # 변수 변경에서 require_variable_editor을 호출한다
        applied = self.applied_variables()  # applied_variables 호출 결과를 applied 값으로 사용한다
        return EditableVariables(revision=self.variable_revision(self.verified_state(), applied), variables=[  # EditableVariables 호출 결과를 반환한다
            EditableVariable(value=applied.values.ingress_desired_count),  # 변수 변경에서 EditableVariable를 호출한다
        ])  # editable_variables의 값 구성을 마친다

    def stored_variable_plan(self) -> SavedVariablePlan | None:  # 변수 변경의 stored_variable_plan 결과를 SavedVariablePlan | None 형식으로 반환한다
        try:  # 변수 변경 작업 중 발생할 예외를 이 범위에서 처리한다
            return SavedVariablePlan.model_validate_json(self.variable_preview_path.read_bytes())  # model_validate_json 호출 결과를 반환한다
        except FileNotFoundError:  # 변수 변경에서 FileNotFoundError을 받아 처리한다
            return None  # 변수 변경 결과가 없음을 반환한다

    def write_variable_plan(self, stored: SavedVariablePlan):  # 변수 변경에서 변수 계획을 기록한다
        write_runtime_json(self.variable_preview_path, stored.model_dump(mode="json"))  # 변수 변경에서 write_runtime_json을 호출한다

    def read_variable_plan(self, plan_id: UUID) -> SavedVariablePlan:  # 변수 변경에서 변수 계획을 읽는다
        self.require_variable_editor()  # 변수 변경에서 require_variable_editor을 호출한다
        stored = self.stored_variable_plan()  # stored_variable_plan 호출 결과를 저장된 값으로 사용한다
        if stored is None or stored.preview.plan_id != plan_id:  # 저장된 값이 있는지 확인한다
            raise ExecutionError("plan_not_found")  # 변수 변경 처리를 중단하고 plan_not_found 오류를 알린다
        if stored.preview.expires_at and stored.preview.expires_at <= self.current_time():  # stored.preview.expires_at 조건에 따라 변수 변경 처리를 나눈다
            raise ExecutionError("plan_expired")  # 변수 변경 처리를 중단하고 plan_expired 오류를 알린다
        return stored  # 저장된을 호출부에 반환한다

    def invalidate_variable_plan(self):  # 변수 변경에서 invalidate_variable_plan 작업을 처리한다
        self.variable_preview_path.unlink(missing_ok=True)  # 처리에 사용한 변수 미리보기 경로 파일을 삭제한다
        self.variable_plan_path.unlink(missing_ok=True)  # 처리에 사용한 변수 계획 경로 파일을 삭제한다

    def open_variable_draft(self, draft: VariablePlanRequest, plan_id: UUID) -> SavedVariablePlan:  # 변수 변경에서 variable_draft을 연다
        self.require_variable_editor()  # 변수 변경에서 require_variable_editor을 호출한다
        state = self.verified_state()  # verified_state 호출 결과를 상태 값으로 사용한다
        if draft.revision != self.variable_revision(state, self.applied_variables()):  # draft.revision 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("revision_conflict")  # 변수 변경 처리를 중단하고 revision_conflict 오류를 알린다
        return SavedVariablePlan(preview=VariablePlanPreview(plan_id=plan_id, status="planning"), draft=draft, state=state)  # SavedVariablePlan 호출 결과를 반환한다

    def check_variable_draft(self, stored: SavedVariablePlan, state: StateFingerprint):  # 변수 변경에서 check_variable_draft을 호출할 때 필요한 입력과 처리 순서를 정의한다
        if stored.state != state:  # stored.state 값이 비교 기준과 일치하는지 확인한다
            raise ExecutionError("stale_plan")  # 변수 변경 처리를 중단하고 stale_plan 오류를 알린다

    def prepare_variable_plan(self, lock: IO[bytes], stored: SavedVariablePlan):  # 변수 변경에서 변수 계획을 준비한다
        with lock:  # 같은 변수 변경 작업이 겹치지 않도록 잠금을 유지한다
            plan_id = stored.preview.plan_id  # 변수 변경의 계획 ID를 정한다
            try:  # 변수 변경 작업 중 발생할 예외를 이 범위에서 처리한다
                self.require_variable_editor()  # 변수 변경에서 require_variable_editor을 호출한다
                self.validate_registered_root()  # 변수 변경에서 validate_registered_root을 호출한다
                self.check_variable_draft(stored, self.verified_state())  # 변수 변경에서 check_variable_draft을 호출한다
                console = self.plan_console(plan_id)  # plan_console 호출 결과를 console 값으로 사용한다
                plan = self.plan(lock, self.variable_plan_path, console, values=stored.draft.values)  # plan 호출 결과를 계획 값으로 사용한다
                self.inspect_plan(plan)  # 변수 변경에서 inspect_plan을 호출한다
                planned = plan.get("variables", {}).get(DESIRED_COUNT, {}).get("value")  # 변수 목록 항목을 읽어 planned 값으로 사용한다
                requested = stored.draft.values.ingress_desired_count  # 변수 변경의 요청을 정한다
                # Terraform's saved JSON may represent -var input as its original CLI string.
                if type(planned) not in (int, str) or planned not in (requested, str(requested)):  # 자료형 조건이 성립하지 않는 경우를 처리한다
                    raise ExecutionError("plan_unsupported")  # 변수 변경 처리를 중단하고 plan_unsupported 오류를 알린다
                changes = [  # 변수 변경의 변경 목록을 정한다
                    PlannedResourceChange(address=item["address"], actions=item["change"]["actions"])  # 변수 변경에서 PlannedResourceChange를 호출한다
                    for item in plan.get("resource_changes", ()) if item["change"]["actions"] != ["no-op"]  # 변수 변경에서 항목을 하나씩 처리한다
                ]  # prepare_variable_plan의 값 구성을 마친다
                self.check_variable_draft(stored, self.verified_state())  # 변수 변경에서 check_variable_draft을 호출한다
                self.variable_plan_path.chmod(0o600)  # 변수 변경에서 chmod를 호출한다
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="ready", changes=changes,  # VariablePlanPreview 호출 결과를 stored.preview 값으로 사용한다
                                                     expires_at=self.plan_expires_at())  # plan_expires_at 호출 결과를 만료 시각 값으로 사용한다
            except (ExecutionError, OSError, ValueError, KeyError, TypeError) as exc:  # 변수 변경에서 ExecutionError, OSError, ValueError을 받아 처리한다
                self.variable_plan_path.unlink(missing_ok=True)  # 처리에 사용한 변수 계획 경로 파일을 삭제한다
                stored.preview = VariablePlanPreview(plan_id=plan_id, status="failed", error=error_code(exc))  # VariablePlanPreview 호출 결과를 stored.preview 값으로 사용한다
            self.write_variable_plan(stored)  # 변수 변경에서 write_variable_plan을 호출한다

    def verify_variable_plan(self, plan_id: UUID, state: StateFingerprint) -> SavedVariablePlan:  # 변수 변경에서 변수 계획을 검증한다
        stored = self.read_variable_plan(plan_id)  # read_variable_plan 호출 결과를 저장된 값으로 사용한다
        if (stored.preview.status != "ready" or not stored.preview.expires_at  # stored.preview.status 값이 비교 기준과 일치하는지 확인한다
                or self.variable_plan_path.is_symlink() or not self.variable_plan_path.is_file()):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise ExecutionError("plan_not_ready")  # 변수 변경 처리를 중단하고 plan_not_ready 오류를 알린다
        self.check_variable_draft(stored, state)  # 변수 변경에서 check_variable_draft을 호출한다
        return stored  # 저장된을 호출부에 반환한다
