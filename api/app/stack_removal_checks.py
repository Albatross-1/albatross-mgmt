"""삭제 대상은 웹에서 독립적인 state로 만든 스택으로 제한한다."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import re

from .ansible_workflow import registered_backup_bucket
from .service_lifecycle import guard_terraform, terraform_state
from .stack_registration import current_stacks, registration_error
from .stacks import load_web_stack_registry
from .terraform.contracts import TerraformTarget

STATE = re.compile(r"terraform\.tfstate(?:\.\d+)?\.backup")
SNAPSHOT = re.compile(r"configuration-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
RUN_FILES = {"execution.lock", "configuration-preview.json", "configuration.tfplan",
             "variable-preview.json", "variable.tfplan", "applied-configuration.json",
             "applied-variables.json", "stack-removal.json"}


def deny(message="스택 전용 상태와 파일을 확인할 수 없습니다."):
    return registration_error(409, "STACK_REMOVAL_BLOCKED", message)


def owned_stack(stack_id):
    web = load_web_stack_registry()
    stack = next((s for s in web.stacks if s.stack_id == stack_id), None)
    if (not stack or not re.fullmatch(r"stack-[0-9a-f]{12}", stack_id)
            or stack.vpc_mode not in {"pending", "new", "terraform"}
            or stack.project != stack_id or not stack.terraform_lineage
            or stack.state_source or stack.vpc_id or stack.vpc_owner or stack.vpc_project):
        raise deny("웹에서 만든 독립 스택만 삭제할 수 있습니다. 기존 VPC와 외부 상태는 보호됩니다.")
    return web, stack


def check_references(registry, runner, stack):
    target = runner.target
    root, runtime = runner.root, runner.runtime
    if (not target.web_managed or root != registry.parent / stack.stack_id
            or target.lineage != stack.terraform_lineage or registry.is_symlink()
            or runtime.name != str(stack.terraform_lineage)
            or any(p.resolve(strict=True) != p or not p.is_dir() or p.is_mount() for p in (root, runtime))
            or root.is_relative_to(runtime) or runtime.is_relative_to(root)):
        raise deny()
    for other in current_stacks():
        if other.stack_id == stack.stack_id:
            continue
        if (other.project == stack.project or other.terraform_lineage == stack.terraform_lineage
                or other.state_source == "workspace:" + stack.stack_id):
            raise deny("다른 스택에서 이 프로젝트나 상태를 사용하고 있습니다.")
    targets = os.getenv("MGMT_TERRAFORM_TARGETS_FILE")
    if targets:
        for row in json.loads(Path(targets).read_bytes()):
            other = TerraformTarget.model_validate(row)
            if (other.lineage == target.lineage or other.project == target.project
                    or other.root.resolve() == root or other.stack_id == stack.stack_id):
                raise deny("외부 Terraform 대상과 설정을 공유합니다.")


def check_idle(runner):
    for entry in runner.runtime.iterdir():
        if entry.is_symlink() or entry.is_mount():
            raise deny()
        if entry.name in {"sandbox-plugin-cache", "persistent"} or SNAPSHOT.fullmatch(entry.name):
            if not entry.is_dir():
                raise deny()
        elif entry.name not in RUN_FILES or not entry.is_file() or entry.stat().st_nlink != 1:
            raise deny("실행 폴더에 작업 파일이 남아 있습니다. 작업이 끝난 뒤 다시 확인하세요.")
    for plan in (runner.stored_configuration_plan(), runner.stored_variable_plan()):
        if plan and plan.preview.status == "planning":
            raise deny("계획 작성 중입니다. 작업이 끝난 뒤 다시 확인하세요.")
    guard_terraform(runner, destroy=True)


def empty_state(runner):
    state = terraform_state(runner)
    last_state = {}
    files = {}
    for path in runner.root.iterdir():
        if (path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
                or (path.name != "terraform.tfstate" and not STATE.fullmatch(path.name))):
            raise deny()
        raw = path.read_bytes()
        payload = json.loads(raw)
        if payload.get("version") != 4 or payload.get("lineage") != str(runner.target.lineage):
            raise deny()
        files[path.name] = sha256(raw).hexdigest()
        if path.name == "terraform.tfstate":
            if payload.get("resources") != [] or payload.get("outputs") != {}:
                raise deny("인프라가 남아 있습니다. 먼저 인프라 삭제를 완료하세요.")
        elif path.name == "terraform.tfstate.backup":
            last_state = payload
    if files.get("terraform.tfstate") != state.digest:
        raise deny()
    return state, files, last_state


def check_consumers(store, runner, previous, bucket):
    # 이전 VPC의 CCE 작업 및 다른 스택이 실제로 참조하는 백업을 보호한다.
    nodes = [instance["attributes"]["id"] for resource in previous.get("resources", [])
             if resource.get("type") == "aws_instance" and resource.get("mode") == "managed"
             for instance in resource["instances"]]
    with store.connect() as connection:
        if nodes and connection.execute("""
            SELECT 1 FROM albatross_audit_run WHERE node_id = ANY(%s) AND state IN ('queued','running')
            UNION ALL SELECT 1 FROM albatross_audit_fix WHERE node_id = ANY(%s) AND state IN ('queued','running')
            UNION ALL SELECT 1 FROM albatross_web16_plan p JOIN albatross_audit_run r ON r.id = p.source_id
               WHERE r.node_id = ANY(%s) AND p.state IN ('queued','running') LIMIT 1
        """, (nodes, nodes, nodes)).fetchone():
            raise deny("이 스택의 CCE 작업이 끝난 뒤 다시 확인하세요.")
        if bucket and connection.execute("""
            SELECT 1 FROM albatross_terraform_run_event e
            JOIN albatross_terraform_run r ON r.run_id = e.run_id
            WHERE r.stack_id <> %s AND e.aws_id = %s LIMIT 1
        """, (runner.target.stack_id, bucket)).fetchone():
            raise deny("다른 스택이 참조하는 백업 버킷입니다.")
    if not bucket:
        return
    for other in current_stacks():
        if other.stack_id == runner.target.stack_id or not other.terraform_lineage:
            continue
        runtime = runner.runtime.parent / str(other.terraform_lineage)
        for path in (runner.root.parent / other.stack_id / "terraform.tfstate",
                     runtime / "applied-configuration.json", runtime / "persistent/terraform.tfstate",
                     runtime / "persistent/terraform.tfvars.json"):
            if runtime.is_symlink() or path.is_symlink() or path.parent.is_symlink():
                raise deny()
            if path.is_file() and bucket.encode() in path.read_bytes():
                raise deny("다른 스택이 참조하는 백업 버킷입니다.")


def check_history(store, runner, state, files, previous):
    target = runner.target
    rows = store.list(target.stack_id, 1)
    applied = runner.applied_configuration_path
    if not rows:
        if (runner.runtime / "persistent/terraform.tfstate").exists():
            raise deny("별도 Terraform 상태가 있습니다. 스택을 유지합니다.")
        if state.serial or len(files) != 1 or applied.exists() or runner.applied_variables_path.exists():
            raise deny("빈 스택 생성 이후의 실행 기록을 확인할 수 없습니다.")
        return None, None
    run = store.detail(target.stack_id, rows[0].run_id)
    if (not run or run.stack_id != target.stack_id or run.source != "dashboard"
            or run.status != "succeeded" or not run.finished_at or not run.events
            or run.events[0].step != "destroy" or run.events[-1].step != "destroy"
            or run.events[-1].status != "succeeded"):
        raise deny("최근 인프라 삭제 성공 기록을 확인하세요. 작업 중이거나 실패한 스택은 삭제할 수 없습니다.")
    if target.terraform_only:
        if (runner.runtime / "persistent").exists() or any(e.step == "retain_backup" for e in run.events):
            raise deny("일반 Terraform 스택에 별도 보존 기록이 있습니다.")
        return run, None
    retained = {event.aws_id for event in run.events if event.source == "dashboard"
                and event.step == "retain_backup" and event.evidence == "backup_bucket_retained"
                and event.status == "succeeded"}
    names = set(store.retained_backup_buckets(target.stack_id))
    names.update(filter(None, [
        registered_backup_bucket(previous, target.project, target.region),
        previous.get("outputs", {}).get("retained_database_backup_bucket", {}).get("value"),
        json.loads(applied.read_bytes()).get("retained_backup_bucket") if applied.exists() else None,
    ]))
    if len(names) > 1 or names != retained or None in names:
        raise deny("삭제 기록과 백업 버킷이 일치하지 않습니다.")
    bucket = next(iter(names), None)
    if (runner.runtime / "persistent/terraform.tfstate").exists() and not bucket:
        raise deny("인프라 삭제 기록과 별도 Terraform 상태를 대조할 수 없습니다.")
    check_consumers(store, runner, previous, bucket)
    return run, bucket
