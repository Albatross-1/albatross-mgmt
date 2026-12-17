"""Shared interlocks for registered Terraform and Ansible operations."""  # 서비스 가동 상태의 용도와 사용 조건을 설명한다

from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from sqlite3 import Error as SQLiteError  # sqlite3에서 Error as SQLiteError을 가져온다

import psycopg  # 서비스 가동 상태에 필요한 psycopg 모듈을 불러온다

from .ansible_workflow import DeploymentStore  # ansible_workflow에서 DeploymentStore를 가져온다
from .failover_demo_state import demo_active  # failover_demo_state에서 demo_active를 가져온다
from .deployments.context import DeploymentUnavailable, interlock_store  # deployments.context에서 DeploymentUnavailable, interlock_store를 가져온다
from .terraform_execution import ExecutionError, TerraformExecutor  # terraform_execution에서 ExecutionError, TerraformExecutor을 가져온다

OBSERVATION_AGE = timedelta(minutes=3)  # timedelta 호출 결과를 OBSERVATION_AGE 값으로 사용한다
READY = {"not_deployed", "stopped", "running", "partial"}  # 서비스 가동 상태의 준비 여부를 정한다


def service_store(stack_id: str, *, web_managed: bool = False) -> DeploymentStore | None:  # 스택에서 서비스 실행 이력을 관리할 저장소를 찾는다
    try:  # 서비스 가동 상태 작업 중 발생할 예외를 이 범위에서 처리한다
        return interlock_store(stack_id, web_managed)  # interlock_store 호출 결과를 반환한다
    except DeploymentUnavailable:  # 서비스 가동 상태에서 DeploymentUnavailable를 받아 처리한다
        raise ExecutionError("service_state_unavailable") from None  # 서비스 가동 상태 처리를 중단하고 service_state_unavailable 오류를 알린다


def terraform_state(runner: TerraformExecutor):  # 실행기를 받아 서비스 가동 상태의 terraform_state 작업을 처리한다
    if (runner.root / ".terraform.tfstate.lock.info").exists():  # runner.root 조건에 따라 서비스 가동 상태 처리를 나눈다
        raise ExecutionError("state_busy")  # 서비스 가동 상태 처리를 중단하고 state_busy 오류를 알린다
    return runner.verified_state()  # verified_state 호출 결과를 반환한다


def current_observation(store: DeploymentStore, stack_id: str, state_digest: str, vpc_id: str | None = None):  # 저장소, 스택 ID를 받아 서비스 가동 상태의 current_observation 작업을 처리한다
    observed = store.observation(stack_id)  # observation 호출 결과를 관측 값으로 사용한다
    if observed and observed["state_digest"] == state_digest and (not vpc_id or observed["vpc"] == vpc_id):  # 서비스 가동 상태의 VPC 식별자 조건을 검사한다
        age = datetime.now(UTC) - datetime.fromisoformat(observed["observed_at"])  # 현재 시점을 age 값으로 기록한다
        if timedelta() <= age <= OBSERVATION_AGE:  # timedelta 조건에 따라 서비스 가동 상태 처리를 나눈다
            return observed  # 관측을 호출부에 반환한다
    return None  # 서비스 가동 상태 결과가 없음을 반환한다


def guard_terraform(runner: TerraformExecutor, *, destroy: bool = False):  # 실행기, destroy를 받아 서비스 가동 상태의 guard_terraform 작업을 처리한다
    """Call under execution.lock, including immediately before a destroy."""  # 서비스 가동 상태의 용도와 사용 조건을 설명한다
    if runner.target.terraform_only:  # runner.target.terraform_only 조건에 따라 서비스 가동 상태 처리를 나눈다
        # The per-stack Terraform lock and state checks are still mandatory.
        return  # 서비스 가동 상태 처리를 여기서 끝낸다
    stack_id = runner.target.stack_id  # 서비스 가동 상태의 스택 ID를 정한다
    store = service_store(stack_id, web_managed=runner.target.web_managed)  # service_store 호출 결과를 저장소 값으로 사용한다
    try:  # 서비스 가동 상태 작업 중 발생할 예외를 이 범위에서 처리한다
        if demo_active(stack_id):  # 서비스 가동 상태의 스택 식별자 조건을 검사한다
            raise ExecutionError("failover_demo_busy")  # 서비스 가동 상태 처리를 중단하고 failover_demo_busy 오류를 알린다
        if store is not None and (store.active(stack_id) or store.recovery_busy(stack_id)):  # 저장소 값이 있는지 확인한다
            raise ExecutionError("service_busy")  # 서비스 가동 상태 처리를 중단하고 service_busy 오류를 알린다
    except (OSError, SQLiteError, ValueError, psycopg.Error):  # 서비스 가동 상태에서 OSError, SQLiteError, ValueError을 받아 처리한다
        raise ExecutionError("service_state_unavailable") from None  # 서비스 가동 상태 처리를 중단하고 service_state_unavailable 오류를 알린다
    if destroy and runner.target.bound_vpc_id:  # destroy 조건에 따라 서비스 가동 상태 처리를 나눈다
        raise ExecutionError("connected_vpc_destroy_protected")  # 서비스 가동 상태 처리를 중단하고 connected_vpc_destroy_protected 오류를 알린다
