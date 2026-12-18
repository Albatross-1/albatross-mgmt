"""삭제 미리보기와 확정은 같은 잠금과 소유권 검사를 거친다."""
from hashlib import sha256
import json
import logging
from pathlib import Path
import shutil
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
import psycopg
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .database_settings import database_dsn
from .stack_registration import VISIBILITY_FILE, hidden_stack_ids, registration_error, registry_lock
from .stack_removal_checks import check_history, check_idle, check_references, deny, empty_state, owned_stack
from .stack_removal_s3 import inspect_backup
from .stacks import StackId
from .terraform.contracts import PERSISTENT_ERRORS
from .terraform.repository import TerraformRunStore
from .terraform_execution import ExecutionError, load_runner, write_runtime_json


class ReviewRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stack_id: StackId
    fingerprint: str = Field(pattern="^[0-9a-f]{64}$")
    bucket: str | None


class ConfirmRemoval(ReviewRemoval):
    plan: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    permanent: StrictBool


def unregister(registry: Path, web, runner, hidden):
    """S3 삭제 후 전용 경로와 등록을 함께 정리한다. 저장 실패 시 경로를 되돌린다."""
    stack_id = runner.target.stack_id
    web.stacks[:] = [s for s in web.stacks if s.stack_id != stack_id]
    web.display_names.pop(stack_id, None)
    staged = []
    visibility_changed = False
    try:
        for original in (runner.root, runner.runtime):
            dest = original.with_name(".remove-" + uuid4().hex)
            original.rename(dest)
            staged.append((original, dest))
        if stack_id in hidden:
            write_runtime_json(registry.with_name(VISIBILITY_FILE), {"hidden": sorted(hidden - {stack_id})})
            visibility_changed = True
        write_runtime_json(registry, web.model_dump(mode="json", exclude_none=True))
    except BaseException:
        for original, dest in reversed(staged):
            dest.rename(original)
        if visibility_changed:
            write_runtime_json(registry.with_name(VISIBILITY_FILE), {"hidden": sorted(hidden)})
        raise
    for _, dest in staged:
        try:
            shutil.rmtree(dest)
        except OSError:
            logging.getLogger(__name__).exception("Stack %s cleanup incomplete: %s", stack_id, dest)
            raise registration_error(500, "STACK_CLEANUP_INCOMPLETE",
                                     "등록은 해제됐지만 관리 VM의 파일 정리가 끝나지 않았습니다.") from None


def preview_or_remove(stack_id, confirmation=None, *, review=None):
    if confirmation and (not confirmation.permanent or confirmation.stack_id != stack_id):
        raise deny("삭제할 스택 ID와 영구 삭제 동의를 확인하세요.")
    try:
        _, requested = owned_stack(stack_id)
        runner = load_runner(requested, allow_pending=True)
        # 첫 구성 연결과 같은 잠금 순서로 이중 접수와 실행 도중 삭제를 막는다.
        with runner.reserve() as lock, registry_lock() as registry:
            web, stack = owned_stack(stack_id)
            if stack != requested:
                raise deny("스택 설정이 변경됐습니다. 다시 확인하세요.")
            check_references(registry, runner, stack)
            hidden = hidden_stack_ids(registry)
            state, files, previous = empty_state(runner)
            check_idle(runner)
            store = TerraformRunStore(database_dsn())
            run, bucket = check_history(store, runner, state, files, previous)
            vpc = previous.get("outputs", {}).get("vpc_id", {}).get("value")
            backup = inspect_backup(runner, run.run_id, bucket, vpc) if bucket else None
            proof = [stack.model_dump(mode="json"), files, str(run.run_id) if run else None,
                     backup.digest() if backup else None, stack_id in hidden]
            fingerprint = sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()
            request = confirmation or review
            if request is None:
                return {"stack_id": stack_id, "display_name": stack.display_name, "region": stack.region,
                        "status": "destroyed" if run else "unused", "fingerprint": fingerprint,
                        "backup": backup.summary() if backup else None}
            if request.stack_id != stack_id or request.fingerprint != fingerprint or request.bucket != bucket:
                raise deny("스택 또는 백업이 변경됐습니다. 삭제 대상을 다시 확인하세요.")
            check_idle(runner)
            if review:
                if not backup or backup.missing:
                    raise deny("가져올 전용 백업이 없습니다.")
                plan = backup.prepare_destroy(runner, lock, fingerprint)
                return {"stack_id": stack_id, "bucket": bucket, **plan}
            if backup:
                backup.destroy(runner, lock, fingerprint, confirmation.plan)
            elif confirmation.plan:
                raise deny("삭제 계획이 현재 스택과 일치하지 않습니다.")
            unregister(registry, web, runner, hidden)
            return {"stack_id": stack_id, "deleted": True}
    except (ClientError, BotoCoreError):
        raise registration_error(503, "STACK_BACKUP_UNAVAILABLE",
                                 "AWS에서 백업을 확인하거나 삭제하지 못했습니다. 로그인과 S3 권한을 확인하세요.") from None
    except ExecutionError as exc:
        if exc.code.startswith("persistent_"):
            raise registration_error(409, exc.code, {
                **PERSISTENT_ERRORS,
                "persistent_scope": "전용 백업과 Terraform 관리 대상이 일치하지 않습니다.",
                "persistent_import_conflict": "가져오기에 AWS 설정 변경이 포함돼 중단했습니다.",
                "persistent_init_failed": "백업 Terraform 공급자 초기화에 실패했습니다.",
                "persistent_plan_failed": "백업 계획을 만들 수 없습니다. AWS 인증과 백업 설정을 확인하세요.",
                "persistent_apply_failed": "Terraform 실행에 실패했습니다. S3와 별도 상태를 다시 확인하세요.",
            }.get(exc.code, "별도 Terraform 상태와 계획을 다시 확인하세요.")) from None
        if exc.code.endswith("_busy"):
            raise deny("스택에서 작업을 진행 중입니다. 완료 후 다시 확인하세요.") from None
        raise deny("실행기와 Terraform 상태를 확인할 수 없습니다.") from None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, psycopg.Error) as exc:
        logging.getLogger(__name__).warning("Stack removal check %s: %s", stack_id, type(exc).__name__)
        raise deny("스택 상태와 실행 기록을 확인할 수 없습니다. 관리 VM을 확인하세요.") from None
