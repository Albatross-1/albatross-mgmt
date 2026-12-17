"""Finish deleting ECS revisions removed by Terraform destroy."""  # ECS 작업 정의 정리의 용도와 사용 조건을 설명한다

import asyncio  # ECS 작업 정의 정리에 필요한 asyncio 모듈을 불러온다
import hashlib  # ECS 작업 정의 정리에 필요한 hashlib 모듈을 불러온다
import json  # ECS 작업 정의 정리에 필요한 json 모듈을 불러온다
import logging  # ECS 작업 정의 정리에 필요한 logging 모듈을 불러온다
import re  # ECS 작업 정의 정리에 필요한 re 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from botocore.config import Config  # botocore.config에서 Config을 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from pydantic import BaseModel, TypeAdapter  # pydantic에서 BaseModel, TypeAdapter을 가져온다

from .deployment_console import dashboard_console  # deployment_console에서 dashboard_console를 가져온다
from .stacks import load_stack_registry  # stacks에서 load_stack_registry를 가져온다
from .terraform_execution import ExecutionError, TerraformExecutor, load_runner, write_runtime_json  # terraform_execution에서 ExecutionError 등 4개 이름을 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 ECS 작업 정의 정리 로그를 구분한다
JOURNAL = "ecs-task-cleanup.json"  # ECS 작업 정의 정리의 JOURNAL을 정한다
AWS_TIMEOUT = Config(connect_timeout=5, read_timeout=5, retries={"total_max_attempts": 2})  # Config 호출 결과를 AWS 제한 시간 값으로 사용한다


class CleanupReceipt(BaseModel):  # ECS 작업 정의 정리 요청이나 응답에서 CleanupReceipt을 검증할 기준을 정한다
    run_id: UUID  # 실행 ID 필드의 자료형을 지정한다
    phase: Literal["queued", "requested", "retry"] = "queued"  # ECS 작업 정의 정리의 단계를 정한다


receipts = TypeAdapter(dict[str, CleanupReceipt])  # TypeAdapter 호출 결과를 receipts 값으로 사용한다


def read_journal(path: Path) -> dict[str, CleanupReceipt]:  # ECS 작업 정의 정리에서 journal을 읽는다
    try:  # ECS 작업 정의 정리 작업 중 발생할 예외를 이 범위에서 처리한다
        return receipts.validate_json(path.read_bytes())  # validate_json 호출 결과를 반환한다
    except FileNotFoundError:  # ECS 작업 정의 정리에서 FileNotFoundError을 받아 처리한다
        return {}  # ECS 작업 정의 정리 처리 결과를 호출부에 반환한다


def write_journal(path: Path, journal: dict[str, CleanupReceipt]):  # ECS 작업 정의 정리에서 journal을 기록한다
    write_runtime_json(path, receipts.dump_python(journal, mode="json"))  # ECS 작업 정의 정리에서 write_runtime_json을 호출한다


def in_scope(runner: TerraformExecutor, arn: str) -> bool:  # ECS 작업 정의 정리에서 in_scope 조건을 판정한다
    target = runner.target  # ECS 작업 정의 정리의 대상을 정한다
    prefix = f"arn:aws:ecs:{target.region}:"  # 접두사를 현재 값에 맞춰 구성한다
    suffix = f":task-definition/{target.project}-ingress:"  # 접미사를 현재 값에 맞춰 구성한다
    return re.fullmatch(re.escape(prefix) + r"[0-9]{12}" + re.escape(suffix) + r"[1-9][0-9]*", arn) is not None  # fullmatch 호출 결과를 반환한다


def queue_task_definitions(runner: TerraformExecutor, run_id: UUID, resources: list[dict]) -> int:  # ECS 작업 정의 정리에서 task_definitions을 대기열에 넣는다
    """Record exact revisions from the registered state while holding execution.lock."""  # ECS 작업 정의 정리의 용도와 사용 조건을 설명한다
    candidates = set()  # candidates 항목을 모을 빈 공간을 준비한다
    for resource in resources:  # ECS 작업 정의 정리에서 리소스를 하나씩 처리한다
        if resource["mode"] != "managed" or resource["type"] != "aws_ecs_task_definition":  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        for instance in resource["instances"]:  # ECS 작업 정의 정리에서 인스턴스를 하나씩 처리한다
            attributes = instance.get("attributes") or {}  # attributes을 읽고 키가 없을 때의 처리를 정한다
            arn = attributes.get("arn")  # ARN을 읽고 키가 없을 때의 처리를 정한다
            if attributes.get("family") == f"{runner.target.project}-ingress" and isinstance(arn, str) and in_scope(runner, arn):  # ECS 작업 정의 정리 값의 자료형을 검사한다
                candidates.add(arn)  # candidates에 항목을 추가한다
    if not candidates:  # candidates 조건이 성립하지 않는 경우를 처리한다
        return 0  # 0를 호출부에 반환한다
    path = runner.runtime / JOURNAL  # ECS 작업 정의 정리의 경로를 정한다
    journal = read_journal(path)  # read_journal 호출 결과를 journal 값으로 사용한다
    added = candidates - journal.keys()  # ECS 작업 정의 정리의 추가를 정한다
    if added:  # 추가 조건에 따라 ECS 작업 정의 정리 처리를 나눈다
        journal.update({arn: CleanupReceipt(run_id=run_id) for arn in sorted(added)})  # journal을 갱신한다
        write_journal(path, journal)  # ECS 작업 정의 정리에서 write_journal을 호출한다
    return len(added)  # len 호출 결과를 반환한다


def protected_revisions(state: dict) -> set[str]:  # ECS 작업 정의 정리의 protected_revisions 결과를 set[str] 형식으로 반환한다
    attribute_for = {"aws_ecs_task_definition": "arn", "aws_ecs_service": "task_definition"}  # ECS 작업 정의 정리의 attribute_for을 정한다
    protected = set()  # protected 항목을 모을 빈 공간을 준비한다
    for resource in state["resources"]:  # ECS 작업 정의 정리에서 리소스를 하나씩 처리한다
        if resource["mode"] != "managed" or resource["type"] not in attribute_for:  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        for instance in resource["instances"]:  # ECS 작업 정의 정리에서 인스턴스를 하나씩 처리한다
            attributes = instance.get("attributes") or {}  # attributes을 읽고 키가 없을 때의 처리를 정한다
            if arn := attributes.get(attribute_for[resource["type"]]):  # 자료형 조건에 따라 ECS 작업 정의 정리 처리를 나눈다
                protected.add(arn)  # protected에 항목을 추가한다
    return protected  # protected를 호출부에 반환한다


def definition_status(ecs, arn: str) -> str | None:  # ECS 작업 정의 정리의 definition_status 결과를 str | None 형식으로 반환한다
    try:  # ECS 작업 정의 정리 작업 중 발생할 예외를 이 범위에서 처리한다
        definition = ecs.describe_task_definition(taskDefinition=arn)["taskDefinition"]  # describe_task_definition 호출 결과를 definition 값으로 사용한다
    except ClientError as exc:  # ECS 작업 정의 정리에서 ClientError을 받아 처리한다
        error = exc.response["Error"]  # 지정한 위치에서 오류를 읽는다
        # ECS reports a missing exact revision as this ClientException. Other errors can be retried.
        if error.get("Code") == "ClientException" and error.get("Message") == "Unable to describe task definition.":  # 코드 값이 비교 기준과 일치하는지 확인한다
            return None  # ECS 작업 정의 정리 결과가 없음을 반환한다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    if definition["taskDefinitionArn"] != arn:  # taskDefinitionArn 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("ECS returned a different task definition")  # ECS 작업 정의 정리에서 ValueError을 호출부에 전달한다
    return definition["status"]  # ECS 작업 정의 정리 처리 결과를 호출부에 반환한다


def log_cleanup(runner: TerraformExecutor, item: CleanupReceipt, arn: str, message: str, *, failed=False):  # 실행기, 항목을 받아 ECS 작업 정의 정리의 log_cleanup 작업을 처리한다
    if console := dashboard_console(runner.target.stack_id, str(item.run_id)):  # ECS 작업 정의 정리의 스택 식별자 조건을 검사한다
        console.append("log", stream="stderr" if failed else "stdout",  # console에 항목을 추가한다
                       text=f"ECS cleanup {arn.rsplit('/', 1)[-1]}: {message}")  # 문자열을 현재 값에 맞춰 구성한다


def sweep_task_definitions(runner: TerraformExecutor):  # 실행기를 받아 ECS 작업 정의 정리의 sweep_task_definitions 작업을 처리한다
    path = runner.runtime / JOURNAL  # ECS 작업 정의 정리의 경로를 정한다
    if not path.is_file():  # path.is_file 조건이 성립하지 않는 경우를 처리한다
        return  # ECS 작업 정의 정리 처리를 여기서 끝낸다
    with runner.reserve():  # ECS 작업 정의 정리 처리 후 자원을 정리할 수 있게 범위를 정한다
        journal = read_journal(path)  # read_journal 호출 결과를 journal 값으로 사용한다
        if not journal:  # journal 조건이 성립하지 않는 경우를 처리한다
            return  # ECS 작업 정의 정리 처리를 여기서 끝낸다
        state = runner.verified_state()  # verified_state 호출 결과를 상태 값으로 사용한다
        payload = (runner.root / "terraform.tfstate").read_bytes()  # ECS 작업 정의 정리의 전송 데이터를 정한다
        if hashlib.sha256(payload).hexdigest() != state.digest:  # hashlib.sha256 값이 비교 기준과 일치하는지 확인한다
            return  # ECS 작업 정의 정리 처리를 여기서 끝낸다
        protected = protected_revisions(json.loads(payload))  # JSON을 해석해 protected를 얻는다
        candidates = [arn for arn in journal if in_scope(runner, arn) and arn not in protected]  # candidates 값을 결정할 조건을 비교한다
        if not candidates:  # candidates 조건이 성립하지 않는 경우를 처리한다
            return  # ECS 작업 정의 정리 처리를 여기서 끝낸다
        session = runner.aws_session()  # aws_session 호출 결과를 세션 값으로 사용한다
        ecs = session.client("ecs", region_name=runner.target.region, config=AWS_TIMEOUT)  # client 호출 결과를 ecs 값으로 사용한다
        for arn in candidates:  # ECS 작업 정의 정리에서 ARN을 하나씩 처리한다
            item = journal[arn]  # 지정한 위치에서 항목을 읽는다
            try:  # ECS 작업 정의 정리 작업 중 발생할 예외를 이 범위에서 처리한다
                status = definition_status(ecs, arn)  # definition_status 호출 결과를 상태 값으로 사용한다
                if status is None:  # 상태 값이 있는지 확인한다
                    del journal[arn]  # del을 sweep_task_definitions 처리에 사용한다
                    write_journal(path, journal)  # ECS 작업 정의 정리에서 write_journal을 호출한다
                    log_cleanup(runner, item, arn, "deletion verified in AWS.")  # ECS 작업 정의 정리에서 log_cleanup을 호출한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if status == "INACTIVE" and item.phase != "requested":  # 상태 값이 비교 기준과 일치하는지 확인한다
                    if runner.verified_state() != state or (runner.root / ".terraform.tfstate.lock.info").exists():  # runner.verified_state 값이 비교 기준과 일치하는지 확인한다
                        return  # ECS 작업 정의 정리 처리를 여기서 끝낸다
                    response = ecs.delete_task_definitions(taskDefinitions=[arn])  # delete_task_definitions 호출 결과를 응답 값으로 사용한다
                    if response.get("failures") or not any(  # failures 조건이 성립하지 않는 경우를 처리한다
                        definition.get("taskDefinitionArn") == arn and definition.get("status") == "DELETE_IN_PROGRESS"  # ECS 작업 정의 정리에서 get을 호출한다
                        for definition in response.get("taskDefinitions", [])  # ECS 작업 정의 정리에서 definition을 하나씩 처리한다
                    ):  # sweep_task_definitions의 인수 구성을 마친다
                        raise ValueError("ECS did not accept the deletion")  # ECS 작업 정의 정리에서 ValueError을 호출부에 전달한다
                    status = "DELETE_IN_PROGRESS"  # ECS 작업 정의 정리의 상태를 정한다
                if status == "DELETE_IN_PROGRESS" and item.phase != "requested":  # 상태 값이 비교 기준과 일치하는지 확인한다
                    item.phase = "requested"  # ECS 작업 정의 정리의 item.phase를 정한다
                    write_journal(path, journal)  # ECS 작업 정의 정리에서 write_journal을 호출한다
                    log_cleanup(runner, item, arn, "AWS accepted deletion. Waiting for final removal.")  # ECS 작업 정의 정리에서 log_cleanup을 호출한다
            except (BotoCoreError, ClientError, ValueError, KeyError) as exc:  # ECS 작업 정의 정리에서 BotoCoreError, ClientError, ValueError을 받아 처리한다
                logger.warning("ECS cleanup for %s will retry (%s)", runner.target.stack_id, type(exc).__name__)  # ECS 작업 정의 정리 처리 중 확인한 내용을 로그에 남긴다
                if item.phase == "queued":  # item.phase 값이 비교 기준과 일치하는지 확인한다
                    item.phase = "retry"  # ECS 작업 정의 정리의 item.phase를 정한다
                    write_journal(path, journal)  # ECS 작업 정의 정리에서 write_journal을 호출한다
                    log_cleanup(runner, item, arn, "AWS check or deletion failed. Will retry.", failed=True)  # ECS 작업 정의 정리에서 log_cleanup을 호출한다


def sweep_registered_stacks():  # ECS 작업 정의 정리에서 sweep_registered_stacks 작업을 처리한다
    if registry := load_stack_registry():  # 등록 정보 조건에 따라 ECS 작업 정의 정리 처리를 나눈다
        for stack in registry.stacks:  # ECS 작업 정의 정리에서 스택을 하나씩 처리한다
            if stack.vpc_mode in ("pending", "terraform"):  # 팀 VPC를 구성하지 않은 스택의 ECS 리소스는 정리 대상에서 제외한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            try:  # ECS 작업 정의 정리 작업 중 발생할 예외를 이 범위에서 처리한다
                sweep_task_definitions(load_runner(stack))  # ECS 작업 정의 정리에서 sweep_task_definitions을 호출한다
            except ExecutionError as exc:  # ECS 작업 정의 정리에서 ExecutionError을 받아 처리한다
                if exc.code not in {"state_busy", "runner_disabled", "target_unregistered"}:  # exc.code 조건이 성립하지 않는 경우를 처리한다
                    logger.warning("ECS cleanup for %s is waiting (%s)", stack.stack_id, exc.code)  # ECS 작업 정의 정리 처리 중 확인한 내용을 로그에 남긴다
            except (OSError, ValueError, KeyError, BotoCoreError, ClientError) as exc:  # ECS 작업 정의 정리에서 OSError, ValueError, KeyError을 받아 처리한다
                logger.warning("ECS cleanup for %s will retry (%s)", stack.stack_id, type(exc).__name__)  # ECS 작업 정의 정리 처리 중 확인한 내용을 로그에 남긴다


async def observe_ecs_cleanup():  # ECS 작업 정의 정리에서 ecs_cleanup을 관측한다
    while True:  # ECS 작업 정의 정리의 반복을 계속할 조건을 확인한다
        try:  # ECS 작업 정의 정리 작업 중 발생할 예외를 이 범위에서 처리한다
            await asyncio.to_thread(sweep_registered_stacks)  # ECS 작업 정의 정리에서 to_thread를 호출한다
        except (OSError, ValueError) as exc:  # ECS 작업 정의 정리에서 OSError, ValueError을 받아 처리한다
            logger.warning("Could not read the Terraform cleanup configuration (%s)", type(exc).__name__)  # ECS 작업 정의 정리 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(60)  # ECS 작업 정의 정리에서 sleep을 호출한다
