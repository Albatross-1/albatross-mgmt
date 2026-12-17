"""Read one worker snapshot per lookup. A submission checks it again under the stack lock."""  # 배포 대상의 용도와 사용 조건을 설명한다

import json  # 배포 대상에 필요한 json 모듈을 불러온다
import math  # 배포 대상에 필요한 math 모듈을 불러온다
import os  # 배포 대상에 필요한 os 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from sqlite3 import Error as SQLiteError  # sqlite3에서 Error as SQLiteError을 가져온다
from time import time  # time에서 time를 가져온다

from ..ansible_workflow import REVISION, DeploymentStore  # ansible_workflow에서 REVISION, DeploymentStore를 가져온다
from ..stack_state import VPC, WORKER_INDEX  # stack_state에서 VPC, WORKER_INDEX을 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다


class DeploymentUnavailable(Exception):  # 배포 대상 관련 데이터와 동작을 DeploymentUnavailable 클래스에 모은다
    def __init__(self, reason: str):  # 배포 대상 객체의 초기 상태와 사용할 자원을 설정한다
        self.reason = reason  # 배포 대상의 사유를 정한다
        super().__init__(reason)  # 배포 대상에서 super을 호출한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class DeploymentSource:  # 배포 대상 관련 데이터와 동작을 DeploymentSource 클래스에 모은다
    revision: str  # 리비전 필드의 자료형을 지정한다
    directory: str | None  # 디렉터리 필드의 자료형을 지정한다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    can_start: bool = True  # can_start을 참으로 설정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class DeploymentContext:  # 배포 대상 관련 데이터와 동작을 DeploymentContext 클래스에 모은다
    store: DeploymentStore  # 저장소 필드의 자료형을 지정한다
    source: DeploymentSource  # 원본 필드의 자료형을 지정한다


def _worker_entry(directory: str, stack_id: str) -> dict:  # 배포 대상의 _worker_entry 결과를 dict 형식으로 반환한다
    try:  # 배포 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        document = json.loads((Path(directory) / WORKER_INDEX).read_bytes())  # JSON을 해석해 문서를 얻는다
        age = time() - document["observed_at"]  # time 호출 결과를 age 값으로 사용한다
        if document["version"] != 1 or not math.isfinite(age) or age < 0:  # 버전 값이 비교 기준과 일치하는지 확인한다
            raise DeploymentUnavailable("worker_index_invalid")  # 배포 대상 처리를 중단하고 worker_index_invalid 오류를 알린다
        if age > 60:  # age 조건에 따라 배포 대상 처리를 나눈다
            raise DeploymentUnavailable("worker_stale")  # 배포 대상 처리를 중단하고 worker_stale 오류를 알린다
        row = document["stacks"].get(stack_id)  # 스택 목록 항목을 읽어 행 값으로 사용한다
        if row is None:  # 행 값이 있는지 확인한다
            raise DeploymentUnavailable("worker_unregistered")  # 배포 대상 처리를 중단하고 worker_unregistered 오류를 알린다
        if (not isinstance(row, dict) or not REVISION.fullmatch(row.get("revision", ""))  # 배포 대상에서 예상한 자료형과 다른지 확인한다
                or not VPC.fullmatch(row.get("vpc_id", ""))):  # 앞 조건이 거짓이면 이 조건도 검사한다
            raise DeploymentUnavailable("worker_index_invalid")  # 배포 대상 처리를 중단하고 worker_index_invalid 오류를 알린다
        return row  # 행을 호출부에 반환한다
    except FileNotFoundError:  # 배포 대상에서 FileNotFoundError을 받아 처리한다
        raise DeploymentUnavailable("worker_index_missing") from None  # 배포 대상 처리를 중단하고 worker_index_missing 오류를 알린다
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):  # 배포 대상에서 OSError, ValueError, TypeError을 받아 처리한다
        raise DeploymentUnavailable("worker_index_invalid") from None  # 배포 대상 처리를 중단하고 worker_index_invalid 오류를 알린다


def _configured(stack_id: str) -> bool:  # 배포 대상에서 _configured 조건을 판정한다
    return stack_id in os.getenv("MGMT_ANSIBLE_WEB_STACKS", "").split(",")  # 배포 대상 처리 결과를 호출부에 반환한다


def resolve_source(stack: StackConfig | None) -> DeploymentSource:  # 배포 대상에서 원본을 확인한다
    if not stack or stack.legacy or stack.vpc_mode in ("pending", "terraform") or os.getenv("MGMT_ENV") != "prod":  # 서비스 배포는 VPC 구성에 연결된 스택에서만 준비한다
        raise DeploymentUnavailable("workflow_disabled")  # 배포 대상 처리를 중단하고 workflow_disabled 오류를 알린다
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        raise DeploymentUnavailable("worker_disabled")  # 배포 대상 처리를 중단하고 worker_disabled 오류를 알린다
    worktree = os.getenv("MGMT_ANSIBLE_WORKTREE_DIR")  # worktree를 MGMT_ANSIBLE_WORKTREE_DIR에서 읽는다
    manual = _configured(stack.stack_id)  # _configured 호출 결과를 수동 값으로 사용한다
    if stack.terraform_lineage:  # stack.terraform_lineage 조건에 따라 배포 대상 처리를 나눈다
        try:  # 배포 대상 작업 중 발생할 예외를 이 범위에서 처리한다
            entry = _worker_entry(directory, stack.stack_id)  # _worker_entry 호출 결과를 항목 값으로 사용한다
        except DeploymentUnavailable as exc:  # 배포 대상에서 DeploymentUnavailable를 받아 처리한다
            # A manually configured stack is omitted from the worker's web index.
            # Never fall back for a web stack or when there is conflicting evidence.
            if (not manual or stack.vpc_mode  # 수동 조건이 성립하지 않는 경우를 처리한다
                    or exc.reason not in {"worker_index_missing", "worker_unregistered"}):  # 앞 조건이 거짓이면 이 조건도 검사한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        else:  # 배포 대상에서 앞 조건에 해당하지 않는 경우를 처리한다
            if (entry.get("lineage") != str(stack.terraform_lineage)  # lineage 값이 비교 기준과 일치하는지 확인한다
                    or (stack.vpc_id and entry["vpc_id"] != stack.vpc_id)):  # 앞 조건이 거짓이면 이 조건도 검사한다
                raise DeploymentUnavailable("worker_scope_changed")  # 배포 대상 처리를 중단하고 worker_scope_changed 오류를 알린다
            source = (worktree or "/opt/albatross/team-ansible-source") if entry.get("worktree") else None  # worktree 항목을 읽어 원본 값으로 사용한다
            return DeploymentSource(entry["revision"], source, entry["vpc_id"], entry.get("can_start") is True)  # DeploymentSource 호출 결과를 반환한다
    elif not manual:  # 수동 조건이 성립하지 않는 경우를 처리한다
        _worker_entry(directory, stack.stack_id)  # 배포 대상에서 _worker_entry를 호출한다

    # Old manually registered stacks use a pinned revision or checkout.
    revision = os.getenv("MGMT_ANSIBLE_DEPLOY_REVISION", "")  # 리비전을 MGMT_ANSIBLE_DEPLOY_REVISION에서 읽는다
    if not worktree and not REVISION.fullmatch(revision):  # worktree 조건이 성립하지 않는 경우를 처리한다
        raise DeploymentUnavailable("source_unavailable")  # 배포 대상 처리를 중단하고 source_unavailable 오류를 알린다
    return DeploymentSource(revision, worktree)  # DeploymentSource 호출 결과를 반환한다


def _open_store(directory: str | None) -> DeploymentStore:  # 배포 대상에서 저장소를 연다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        raise DeploymentUnavailable("worker_disabled")  # 배포 대상 처리를 중단하고 worker_disabled 오류를 알린다
    try:  # 배포 대상 작업 중 발생할 예외를 이 범위에서 처리한다
        return DeploymentStore(directory)  # DeploymentStore 호출 결과를 반환한다
    except (OSError, SQLiteError):  # 배포 대상에서 OSError, SQLiteError을 받아 처리한다
        raise DeploymentUnavailable("service_state_unavailable") from None  # 배포 대상 처리를 중단하고 service_state_unavailable 오류를 알린다


def deployment_context(stack: StackConfig | None) -> DeploymentContext:  # 배포 대상의 deployment_context 결과를 DeploymentContext 형식으로 반환한다
    source = resolve_source(stack)  # resolve_source 호출 결과를 원본 값으로 사용한다
    return DeploymentContext(_open_store(os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")), source)  # DeploymentContext 호출 결과를 반환한다


def interlock_store(stack_id: str, web_managed: bool) -> DeploymentStore | None:  # 배포 대상의 interlock_store 결과를 DeploymentStore | None 형식으로 반환한다
    """The shared queue must still block concurrent work if a worker stops publishing."""  # 배포 대상의 용도와 사용 조건을 설명한다
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
    if directory == "":  # 디렉터리 값이 비교 기준과 일치하는지 확인한다
        return None  # 배포 대상 결과가 없음을 반환한다
    if not _configured(stack_id) and not (web_managed and directory):  # 배포 대상의 스택 식별자 조건을 검사한다
        if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
            return None  # 배포 대상 결과가 없음을 반환한다
        try:  # 배포 대상 작업 중 발생할 예외를 이 범위에서 처리한다
            _worker_entry(directory, stack_id)  # 배포 대상에서 _worker_entry를 호출한다
        except DeploymentUnavailable:  # 배포 대상에서 DeploymentUnavailable를 받아 처리한다
            return None  # 배포 대상 결과가 없음을 반환한다
    return _open_store(directory)  # _open_store 호출 결과를 반환한다
