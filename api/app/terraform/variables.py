"""승인할 변수 변경안을 만들고 검토 당시 상태와 비교한다."""

from typing import IO
from uuid import UUID
from ..terraform_variables import (
    DESIRED_COUNT,
    AppliedVariables,
    EditableVariable,
    EditableVariables,
    PlannedResourceChange,
    SavedVariablePlan,
    StateFingerprint,
    VariablePlanPreview,
    VariablePlanRequest,
)
from .contracts import ExecutionError, json_digest, write_runtime_json, error_code


class VariablePlans:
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
        if stored.preview.expires_at and stored.preview.expires_at <= self.current_time():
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
                console = self.plan_console(plan_id)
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
                                                     expires_at=self.plan_expires_at())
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
