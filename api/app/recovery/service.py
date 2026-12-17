"""복구 대상을 검증하고 관측 이력에 따라 작업을 접수한다."""  # 자동 복구 모듈의 책임을 문서화한다

import asyncio  # 자동 복구에 필요한 asyncio 모듈을 불러온다
import hashlib  # 자동 복구에 필요한 hashlib 모듈을 불러온다
import json  # 자동 복구에 필요한 json 모듈을 불러온다
import logging  # 자동 복구에 필요한 logging 모듈을 불러온다
import os  # 자동 복구에 필요한 os 모듈을 불러온다
import sqlite3  # 자동 복구에 필요한 sqlite3 모듈을 불러온다
import psycopg  # 자동 복구에 필요한 psycopg 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from functools import cache  # functools에서 cache를 가져온다
from itertools import groupby  # itertools에서 groupby를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from time import monotonic  # time에서 monotonic를 가져온다
from typing import Annotated, Literal  # typing에서 Annotated, Literal을 가져온다
from uuid import UUID, uuid4  # uuid에서 UUID, uuid4를 가져온다
from botocore.exceptions import BotoCoreError, ClientError  # botocore.exceptions에서 BotoCoreError, ClientError을 가져온다
from fastapi import HTTPException  # fastapi에서 HTTPException을 가져온다
from pydantic import BaseModel, ConfigDict, Field  # pydantic에서 BaseModel 등 3개 이름을 가져온다
from ..ansible_workflow import (  # ansible_workflow 모듈에서 자동 복구에 필요한 이름을 가져온다
    DB_ROLES,  # DB 역할 목록을 관련 항목에 포함한다
    INSTANCE_ID,  # 인스턴스 ID를 관련 항목에 포함한다
    ROLE_ACTION,  # 역할 작업을 관련 항목에 포함한다
    SERVICE_LABEL,  # 서비스 라벨을 관련 항목에 포함한다
    DeploymentStore,  # 배포 저장소를 관련 항목에 포함한다
    WorkflowError,  # 작업 절차 오류를 관련 항목에 포함한다
    ec2_checks_ok,  # ec2_checks_ok을 관련 항목에 포함한다
    now,  # now를 관련 항목에 포함한다
    operation_for,  # operation_for을 관련 항목에 포함한다
    scoped_instance,  # scoped_instance를 관련 항목에 포함한다
)  # 자동 복구의 인수 구성을 마친다
from ..failover_demo_state import DemoStore, demo_active  # failover_demo_state에서 DemoStore, demo_active를 가져온다
from ..failover.contracts import MANUAL_WAIT  # failover.contracts에서 MANUAL_WAIT을 가져온다
from ..service_lifecycle import service_store, terraform_state  # service_lifecycle에서 service_store, terraform_state를 가져온다
from ..stack_state import api_roots, web_state_scope  # stack_state에서 api_roots, web_state_scope를 가져온다
from ..stacks import VpcId, selected_stack, web_registry_path  # stacks에서 VpcId 등 3개 이름을 가져온다
from ..terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다


InstanceId = Annotated[str, Field(pattern=f"^{INSTANCE_ID.pattern}$")]  # 자동 복구에서 허용하는 입력 형식을 정규식으로 제한한다
Action = Literal["start_ec2", "restart_nginx", "restart_fastapi", "start_patroni"]  # 지정한 위치에서 작업을 읽는다
MESSAGES = {  # 자동 복구의 MESSAGES을 정한다
    "db_not_ready": "DB 두 대의 복제, Writer 쓰기, etcd 3대와 DB·API 시연용 SSM 문서를 확인하세요.",  # DB 미확인 준비 여부 항목에 대응하는 값을 지정한다
    "server_tags_changed": "서버 복구 태그가 바뀌었거나 별도 운영 정책이 있습니다. 다시 확인하세요.",  # 서버 태그 목록 변경된 값에 표시할 문구를 연결한다
    "server_tags_failed": "태그 변경을 확인하지 못했습니다. AWS 권한과 실제 태그를 다시 확인하세요.",  # 서버 태그 목록 실패 값에 표시할 문구를 연결한다
    "drill_busy": "진행 중인 점검이나 복구 대기 중인 시연을 먼저 확인하세요.",  # 훈련 작업 진행 여부 값에 표시할 문구를 연결한다
    "drill_worker_missing": "시연과 부하 점검을 지원하는 호스트 워커가 필요합니다.",  # 훈련 워커 누락된 값에 표시할 문구를 연결한다
    "drill_not_ready": "대상 서비스와 ALB가 정상이고 같은 그룹에 정상인 예비 서버가 있어야 합니다.",  # 훈련 미확인 준비 여부 값에 표시할 문구를 연결한다
    "auto_cooldown": "자동 재시작 대기 시간 또는 시간당 한도를 확인하세요.",  # auto_cooldown 값에 표시할 문구를 연결한다
    "recovery_unavailable": "복구를 지원하는 등록 스택과 호스트 워커가 필요합니다.",  # recovery_unavailable 값에 표시할 문구를 연결한다
    "observation_failed": "AWS 또는 작업 상태를 확인하지 못했습니다.",  # 관측 실패 항목에 대응하는 값을 지정한다
    "state_busy": "Terraform 작업이 진행 중입니다.",  # 상태 작업 진행 여부 항목에 대응하는 값을 지정한다
    "deployment_busy": "서비스 가동·중지 또는 복구 작업이 진행 중입니다.",  # 배포 작업 진행 여부 값에 표시할 문구를 연결한다
    "failover_demo_busy": "장애 시연이 진행 중입니다.",  # 장애 전환 모의 장애 작업 진행 여부 값에 표시할 문구를 연결한다
    "intent_stopped": "서비스 중지가 요청된 스택입니다.",  # intent_stopped 값에 표시할 문구를 연결한다
    "intent_unknown": "이 VPC의 서비스 가동 기록을 확인하지 못했습니다.",  # intent_unknown 값에 표시할 문구를 연결한다
    "target_unregistered": "복구 대상에 등록된 인스턴스를 확인하세요.",  # target_unregistered 값에 표시할 문구를 연결한다
    "manual_start_disabled": "자동 복구 대상이거나 수동 시작이 등록되지 않은 EC2입니다.",  # 수동 시작 비활성 상태 값에 표시할 문구를 연결한다
    "ec2_state_changing": "EC2가 전환 중이거나 현재 상태에서 조치할 수 없습니다.",  # ec2_state_changing 항목에 대응하는 값을 지정한다
    "ec2_already_running": "이미 실행 중인 EC2입니다.",  # ec2_already_running 값에 표시할 문구를 연결한다
    "target_health_unavailable": "해당 노드의 ALB 대상 상태를 확인하지 못했습니다.",  # target_health_unavailable 값에 표시할 문구를 연결한다
    "ec2_checks_unhealthy": "EC2 상태 검사를 먼저 확인하세요.",  # EC2 검사 목록 비정상 항목에 대응하는 값을 지정한다
    "already_healthy": "서비스 장애가 관측되지 않았습니다.",  # already_healthy 값에 표시할 문구를 연결한다
    "monitoring_unavailable": "최신 장애 근거를 확인하지 못했습니다.",  # monitoring_unavailable 값에 표시할 문구를 연결한다
    "action_changed": "대상 상태가 바뀌었습니다. 새로고침한 뒤 다시 확인하세요.",  # 작업 변경된 값에 표시할 문구를 연결한다
    "idempotency_conflict": "동일한 요청 키에 다른 대상 또는 작업이 등록되어 있습니다.",  # idempotency_conflict 값에 표시할 문구를 연결한다
    "recovery_not_found": "이 스택에서 복구 작업을 찾을 수 없습니다.",  # recovery_not_found 값에 표시할 문구를 연결한다
    "auto_policy_changed": "자동 재시작 설정이 변경됐습니다. 다시 확인하세요.",  # 자동 정책 변경된 값에 표시할 문구를 연결한다
}  # 자동 복구의 처리 범위를 닫는다
READ_ERRORS = (BotoCoreError, ClientError, OSError, ValueError, TypeError, KeyError, sqlite3.Error, psycopg.Error)  # 자동 복구의 READ_ERRORS을 정한다
AUTO_POLL_SECONDS = 15  # 자동 복구의 AUTO_POLL_SECONDS을 정한다
logger = logging.getLogger(__name__)  # 모듈 이름으로 자동 복구 로그를 구분한다


class RecoveryRequest(BaseModel):  # 자동 복구 요청이나 응답에서 RecoveryRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid")  # 모델에 정의하지 않은 필드를 거부한다
    instance_id: InstanceId  # 인스턴스 ID 필드의 자료형을 지정한다
    action: Action  # 작업 필드의 자료형을 지정한다
    demo_id: UUID | None = None  # 모의 장애 ID 값이 아직 없음을 나타낸다


class RecoveryPolicyRequest(BaseModel):  # 자동 복구 요청이나 응답에서 RecoveryPolicyRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    vpc: VpcId  # VPC 필드의 자료형을 지정한다
    revision: int = Field(ge=0)  # 리비전 필드의 허용값과 기본 동작을 지정한다
    auto_restart: bool  # 자동 재시작 필드의 자료형을 지정한다
    maintenance: bool  # maintenance 필드의 자료형을 지정한다


class ServerPolicyRequest(BaseModel):  # 자동 복구 요청이나 응답에서 ServerPolicyRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    vpc: VpcId  # VPC 필드의 자료형을 지정한다
    automatic: bool  # 자동 필드의 자료형을 지정한다
    expected: Literal["automatic", "manual"]  # 예상 필드의 자료형을 지정한다


MANUAL_TAGS = {"AutoRecover": "false", "AlbatrossManualRecovery": "true"}  # 자동 복구의 수동 태그 목록을 정한다


def server_mode(tags):  # 태그 목록을 받아 자동 복구의 server_mode 작업을 처리한다
    # Only modify the default pair or the exact manual pair. Preserve team overrides.
    actual = {tag_key: tags[tag_key] for tag_key in MANUAL_TAGS if tag_key in tags}  # 실제 값을 결정할 조건을 비교한다
    if not actual:  # 실제 조건이 성립하지 않는 경우를 처리한다
        return "automatic"  # 자동 복구 처리 결과를 호출부에 반환한다
    return "manual" if actual == MANUAL_TAGS else "custom"  # 자동 복구의 조건 충족 여부를 반환한다


def server_target(stack, runner, instance, ec2):  # 스택, 실행기를 받아 자동 복구의 server_target 작업을 처리한다
    state, role, tags, account, _ = registered_target(stack, runner, instance, ec2)  # 상태, 역할, 태그 목록을 결과에서 나누어 받는다
    if role in DB_ROLES and not db_pair(stack, runner, instance):  # 역할 조건이 성립하지 않는 경우를 처리한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    raw = ec2.describe_instances(InstanceIds=[instance])  # describe_instances 호출 결과를 원본 값 값으로 사용한다
    if scoped_instance(raw, instance, account, stack.vpc_id, stack.project) != (state, role, tags):  # 자동 복구의 VPC 식별자 조건을 검사한다
        raise failure("action_changed")  # 자동 복구 처리를 중단하고 action_changed 오류를 알린다
    node = raw["Reservations"][0]["Instances"][0]  # 자동 복구의 노드를 정한다
    if (node.get("InstanceId") != instance or node.get("RootDeviceType") != "ebs"  # 인스턴스 ID 값이 비교 기준과 일치하는지 확인한다
            or "aws:autoscaling:groupName" in tags):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise failure("target_unregistered")  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    return state, server_mode(tags)  # 자동 복구 처리 결과를 호출부에 반환한다


def manual_demo(stack, instance):  # 스택, 인스턴스를 받아 자동 복구의 manual_demo 작업을 처리한다
    try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        run = DemoStore().active_for(stack.stack_id, stack.vpc_id)  # DemoStore 호출 결과를 실행 값으로 사용한다
    except (*READ_ERRORS, RuntimeError, HTTPException):  # 자동 복구에서 RuntimeError, HTTPException을 받아 처리한다
        return None  # 자동 복구 결과가 없음을 반환한다
    if (run and run.manual_start and run.stack_id == stack.stack_id and run.vpc_id == stack.vpc_id  # 자동 복구의 VPC 식별자 조건을 검사한다
            and run.kind == "ec2" and run.target.id == instance and run.outage_at and run.provider_id  # run.kind 조건도 함께 만족해야 한다
            and run.outage_at <= datetime.now(UTC) < run.outage_at + MANUAL_WAIT):  # run.outage_at 조건도 함께 만족해야 한다
        return run  # 실행을 호출부에 반환한다
    return None  # 자동 복구 결과가 없음을 반환한다


def db_pair(stack, runner, instance):  # 스택, 실행기를 받아 자동 복구의 db_pair 작업을 처리한다
    digest, groups = bound_state(runner, stack)  # 해시 값, 그룹 목록을 결과에서 나누어 받는다
    data = (runner.root / "terraform.tfstate").read_bytes()  # 자동 복구의 데이터를 정한다
    if (hashlib.sha256(data).hexdigest() != digest or  # hashlib.sha256 값이 비교 기준과 일치하는지 확인한다
            not json.loads(data)["outputs"].get("target_architecture", {}).get("value", {}).get("etcd_witness_id")):  # 미확인을 db_pair 처리에 사용한다
        return None  # 자동 복구 결과가 없음을 반환한다
    ids = [node for role in DB_ROLES for node in groups.get(role, {}).get("hosts", {})]  # 호스트 목록 항목을 읽어 ID 목록 값으로 사용한다
    if (len(set(ids)) != 2 or instance not in ids or  # 자동 복구에서 항목 수가 허용 범위에 있는지 확인한다
            any(len(groups.get(role, {}).get("hosts", {})) != 1 for role in DB_ROLES)):  # 자동 복구에서 any를 호출한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    return next(node for node in ids if node != instance)  # next 호출 결과를 반환한다


class DrillRequest(BaseModel):  # 자동 복구 요청이나 응답에서 DrillRequest을 검증할 기준을 정한다
    model_config = ConfigDict(extra="forbid", strict=True)  # 모델에 정의하지 않은 필드를 거부한다
    instance_id: InstanceId  # 인스턴스 ID 필드의 자료형을 지정한다
    vpc: VpcId  # VPC 필드의 자료형을 지정한다
    revision: int = Field(ge=0)  # 리비전 필드의 허용값과 기본 동작을 지정한다
    role: Literal["web", "api", "db", "db_standby"]  # 역할 필드의 자료형을 지정한다
    kind: Literal["fault", "cpu", "memory", "combined"]  # 유형 필드의 자료형을 지정한다
    cpu: int = Field(default=0, ge=0, le=70)  # CPU 필드의 허용값과 기본 동작을 지정한다
    memory: int = Field(default=0, ge=0, le=65)  # 메모리 필드의 허용값과 기본 동작을 지정한다
    seconds: int = Field(default=0, ge=0, le=180)  # 초 필드의 허용값과 기본 동작을 지정한다

    def settings(self):  # 자동 복구에서 settings 작업을 처리한다
        if ((self.cpu >= 10 if self.kind in ("cpu", "combined") else self.cpu == 0)  # self.cpu 값이 비교 기준과 일치하는지 확인한다
                and (self.memory >= 10 if self.kind in ("memory", "combined") else self.memory == 0)  # self.memory 조건도 함께 만족해야 한다
                and (self.seconds == 0 if self.kind == "fault" else self.seconds >= 30)):  # self.seconds 조건도 함께 만족해야 한다
            return self.model_dump(exclude={"instance_id", "vpc"})  # model_dump 호출 결과를 반환한다
        raise HTTPException(422, "점검 유형과 목표값, 시간을 확인하세요.")  # 자동 복구에서 HTTPException을 호출부에 전달한다


def public_drill(row):  # 행을 받아 자동 복구의 public_drill 작업을 처리한다
    keys = ("run_id", "instance_id", "vpc", "role", "name", "kind", "created_at", "updated_at",  # 자동 복구의 keys을 정한다
            "incident_at", "recovery_id", "status", "stop", "code")  # 사고 시각을 public_drill 처리에 사용한다
    return {**{key: row[key] for key in keys}, "settings": json.loads(row["settings"]),  # 자동 복구 처리 결과를 호출부에 반환한다
            "samples": json.loads(row["samples"])}  # 측정값 목록 항목에 대응하는 값을 지정한다


def failure(code, status=409):  # 코드, 상태를 받아 자동 복구의 failure 작업을 처리한다
    return HTTPException(status, detail={"code": code, "message": MESSAGES.get(code, MESSAGES["observation_failed"])})  # HTTPException 호출 결과를 반환한다


def public_run(run):  # 실행을 받아 자동 복구의 public_run 작업을 처리한다
    fields = ("run_id", "instance_id", "role", "vpc", "action", "code", "created_at", "updated_at", "trigger_kind")  # 자동 복구의 fields을 정한다
    status = "queued" if run["status"] == "auto_queued" else run["status"]  # 상태 값을 결정할 조건을 비교한다
    return {**{field: run[field] for field in fields}, "status": status, "evidence": json.loads(run["evidence"])}  # 자동 복구 처리 결과를 호출부에 반환한다


def visible_policy(store, stack, instance_id):  # 저장소, 스택을 받아 자동 복구의 visible_policy 작업을 처리한다
    policy = store.recovery_policy(stack.stack_id, stack.vpc_id, instance_id)  # recovery_policy 호출 결과를 정책 값으로 사용한다
    return {"auto_restart": bool(policy["auto_restart"]), "maintenance": bool(policy["maintenance"]),  # 자동 복구 처리 결과를 호출부에 반환한다
            "revision": policy["revision"], "automatic_available": store.recovery_available(stack.stack_id, automatic=True)}  # 리비전 항목에 대응하는 값을 지정한다


def bound_state(runner, stack):  # 실행기, 스택을 받아 자동 복구의 bound_state 작업을 처리한다
    fingerprint = terraform_state(runner)  # terraform_state 호출 결과를 지문 값으로 사용한다
    raw = (runner.root / "terraform.tfstate").read_bytes()  # 자동 복구의 원본 값을 정한다
    if hashlib.sha256(raw).hexdigest() != fingerprint.digest:  # hashlib.sha256 값이 비교 기준과 일치하는지 확인한다
        raise ExecutionError("state_changed")  # 자동 복구 처리를 중단하고 state_changed 오류를 알린다
    outputs = json.loads(raw)["outputs"]  # JSON을 해석해 출력값을 얻는다
    if outputs["vpc_id"]["value"] != stack.vpc_id:  # 자동 복구의 VPC 식별자 조건을 검사한다
        raise ExecutionError("configuration_scope")  # 자동 복구 처리를 중단하고 configuration_scope 오류를 알린다
    groups = outputs["deployment_inventory"]["value"]["all"]["children"]  # 자동 복구의 그룹 목록을 정한다
    return fingerprint.digest, groups  # 자동 복구 처리 결과를 호출부에 반환한다


def evidence_for(stack, instance_id, role, read_health, read_traffic):  # 스택, 인스턴스 ID를 받아 자동 복구의 evidence_for 작업을 처리한다
    service, sample_at = "unknown", None  # 서비스, 측정값 시각을 결과에서 나누어 받는다
    try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        health = read_health(stack)  # read_health 호출 결과를 상태 검사 값으로 사용한다
    except HTTPException:  # 자동 복구에서 HTTPException을 받아 처리한다
        pass  # 이 분기에서는 추가 처리 없이 진행한다
    else:  # 자동 복구에서 앞 조건에 해당하지 않는 경우를 처리한다
        if getattr(health, "vpc_id", None) not in (None, stack.vpc_id):  # 자동 복구의 VPC 식별자 조건을 검사한다
            return service, [], None  # 자동 복구 처리 결과를 호출부에 반환한다
        readings = [row for row in health.services if row.node_id == instance_id and row.kind == "service"  # readings 값을 결정할 조건을 비교한다
                    and row.name.strip().lower() == SERVICE_LABEL[role]]  # row.name.strip 조건도 함께 만족해야 한다
        if len(readings) == 1:  # 자동 복구에서 항목 수가 허용 범위에 있는지 확인한다
            service = readings[0].state  # 자동 복구의 서비스를 정한다
            sample_at = getattr(readings[0], "sample_at", None)  # getattr 호출 결과를 측정값 시각 값으로 사용한다
    if role in DB_ROLES:  # 역할 조건에 따라 자동 복구 처리를 나눈다
        # A replica is intentionally unhealthy on the Writer NLB. Never use that as a failure.
        return service, [], sample_at  # 자동 복구 처리 결과를 호출부에 반환한다
    try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        traffic = read_traffic(stack)  # read_traffic 호출 결과를 traffic 값으로 사용한다
    except (*READ_ERRORS, HTTPException):  # 자동 복구에서 HTTPException을 받아 처리한다
        return service, [], None  # 자동 복구 처리 결과를 호출부에 반환한다
    if traffic.vpc_id != stack.vpc_id:  # 자동 복구의 VPC 식별자 조건을 검사한다
        return service, [], None  # 자동 복구 처리 결과를 호출부에 반환한다
    expected_port = 80 if role == "web" else 8000  # 예상 포트 값을 결정할 조건을 비교한다
    groups = {group.arn for edge in traffic.edges for group in edge.groups}  # 그룹 목록 값을 결정할 조건을 비교한다
    targets = [  # 자동 복구의 대상 목록을 정한다
        {"arn": group.group_arn, "id": item.id, "port": item.port, "state": item.state}  # ARN을 evidence_for 처리에 사용한다
        for group in traffic.health if group.group_arn in groups  # 자동 복구에서 그룹을 하나씩 처리한다
        for item in group.targets if item.node_id == instance_id and item.port == expected_port  # 자동 복구에서 항목을 하나씩 처리한다
    ]  # evidence_for의 값 구성을 마친다
    return service, targets, sample_at  # 자동 복구 처리 결과를 호출부에 반환한다


def recovery_context(stack_id):  # 등록한 스택과 복구 작업 저장소가 같은 범위인지 확인한다
    registered = selected_stack(stack_id)  # selected_stack 호출 결과를 등록된 값으로 사용한다
    if os.getenv("MGMT_ENV") != "prod" or not registered or registered.legacy:  # os.getenv 값이 비교 기준과 일치하는지 확인한다
        raise failure("recovery_unavailable")  # 자동 복구 처리를 중단하고 recovery_unavailable 오류를 알린다
    stack = registered  # 자동 복구의 스택을 정한다
    if not stack.vpc_id:  # 자동 복구의 VPC 식별자 조건을 검사한다
        registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
        if stack.vpc_mode != "new" or not stack.terraform_lineage or registry is None:  # stack.vpc_mode 값이 있는지 확인한다
            raise failure("recovery_unavailable")  # 자동 복구 처리를 중단하고 recovery_unavailable 오류를 알린다
        try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            scope = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))  # web_state_scope 호출 결과를 범위 값으로 사용한다
        except (OSError, ValueError, TypeError, KeyError, AttributeError):  # 자동 복구에서 OSError, ValueError, TypeError을 받아 처리한다
            raise failure("recovery_unavailable") from None  # 자동 복구 처리를 중단하고 recovery_unavailable 오류를 알린다
        stack = stack.model_copy(update={"vpc_id": scope.vpc_id, "vpc_owner": scope.account})  # model_copy 호출 결과를 스택 값으로 사용한다
    store = service_store(stack_id, web_managed=bool(stack.terraform_lineage))  # service_store 호출 결과를 저장소 값으로 사용한다
    if store is None:  # 저장소 값이 있는지 확인한다
        raise failure("recovery_unavailable")  # 자동 복구 처리를 중단하고 recovery_unavailable 오류를 알린다
    return stack, store, registered  # 자동 복구 처리 결과를 호출부에 반환한다


def recovery_blocker(stack, store, *, allow_manual=False):  # 정상 작업이나 진행 중인 장애와 겹치는 복구를 막는다
    if not store.recovery_available(stack.stack_id):  # 자동 복구의 스택 식별자 조건을 검사한다
        return "recovery_unavailable"  # 자동 복구 처리 결과를 호출부에 반환한다
    if store.active(stack.stack_id) or store.recovery_busy(stack.stack_id):  # 자동 복구의 스택 식별자 조건을 검사한다
        return "deployment_busy"  # 자동 복구 처리 결과를 호출부에 반환한다
    if not allow_manual and demo_active(stack.stack_id):  # 자동 복구의 스택 식별자 조건을 검사한다
        return "failover_demo_busy"  # 자동 복구 처리 결과를 호출부에 반환한다
    intent = store.recovery_intent(stack.stack_id, stack.vpc_id)  # recovery_intent 호출 결과를 intent 값으로 사용한다
    return None if intent == "running" else f"intent_{intent}"  # 자동 복구의 조건 충족 여부를 반환한다


def registered_target(stack, runner, instance_id, ec2):  # 스택, 실행기를 받아 자동 복구의 registered_target 작업을 처리한다
    state_digest, groups = bound_state(runner, stack)  # 상태 파일 해시, 그룹 목록을 결과에서 나누어 받는다
    vpcs = ec2.describe_vpcs(VpcIds=[stack.vpc_id]).get("Vpcs", [])  # VPC 목록을 읽고 키가 없을 때의 처리를 정한다
    if len(vpcs) != 1 or vpcs[0]["VpcId"] != stack.vpc_id:  # 자동 복구에서 항목 수가 허용 범위에 있는지 확인한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    account = vpcs[0]["OwnerId"]  # 자동 복구의 계정을 정한다
    configured_account = runner.target.workload_aws_account_id or stack.vpc_owner  # 설정 여부 계정 값을 결정할 조건을 비교한다
    if configured_account and account != configured_account:  # 설정 여부 계정 값이 비교 기준과 일치하는지 확인한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
        raw = ec2.describe_instances(InstanceIds=[instance_id])  # describe_instances 호출 결과를 원본 값 값으로 사용한다
    except ClientError as exc:  # 자동 복구에서 ClientError을 받아 처리한다
        if exc.response.get("Error", {}).get("Code") == "InvalidInstanceID.NotFound":  # 오류 값이 비교 기준과 일치하는지 확인한다
            raise failure("target_unregistered", 404) from None  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
    scoped = scoped_instance(raw, instance_id, account, stack.vpc_id, stack.project)  # scoped_instance 호출 결과를 scoped 값으로 사용한다
    if not scoped:  # scoped 조건이 성립하지 않는 경우를 처리한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    state, role, tags = scoped  # 상태, 역할, 태그 목록을 결과에서 나누어 받는다
    host = groups.get(role, {}).get("hosts", {}).get(instance_id)  # 호스트 목록 항목을 읽어 호스트 값으로 사용한다
    if not host:  # 호스트 조건이 성립하지 않는 경우를 처리한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    if not scoped_instance(raw, instance_id, account, stack.vpc_id, stack.project, private_ip=host["ansible_host"]):  # 자동 복구의 VPC 식별자 조건을 검사한다
        raise failure("target_unregistered", 404)  # 자동 복구 처리를 중단하고 target_unregistered 오류를 알린다
    return state, role, tags, account, state_digest  # 자동 복구 처리 결과를 호출부에 반환한다


def candidate(stack, runner, instance_id, ec2, read_health, read_traffic):  # 스택, 실행기를 받아 자동 복구의 candidate 작업을 처리한다
    state, role, tags, account, state_digest = registered_target(stack, runner, instance_id, ec2)  # 상태, 역할, 태그 목록을 결과에서 나누어 받는다
    service, targets, sample_at = "unknown", [], None  # 서비스, 대상 목록, 측정값 시각을 결과에서 나누어 받는다
    peer = db_pair(stack, runner, instance_id) if role in DB_ROLES and state == "running" else None  # peer 값을 결정할 조건을 비교한다
    if state == "running" and role in DB_ROLES and not peer:  # 상태 값이 비교 기준과 일치하는지 확인한다
        return None, "ec2_already_running", account, role, state_digest, [], {"server_mode": server_mode(tags)}  # 자동 복구 처리 결과를 호출부에 반환한다
    if state == "running" and role in ROLE_ACTION:  # 상태 값이 비교 기준과 일치하는지 확인한다
        if not ec2_checks_ok(ec2.describe_instance_status(InstanceIds=[instance_id]), instance_id):  # ec2_checks_ok 조건이 성립하지 않는 경우를 처리한다
            return None, "ec2_checks_unhealthy", account, role, state_digest, [], {}  # 자동 복구 처리 결과를 호출부에 반환한다
        service, targets, sample_at = evidence_for(stack, instance_id, role, read_health, read_traffic)  # 서비스, 대상 목록, 측정값 시각을 결과에서 나누어 받는다
        if role in DB_ROLES:  # 역할 조건에 따라 자동 복구 처리를 나눈다
            targets = [{"id": peer, "arn": "patroni", "port": 8008, "state": service}]  # 자동 복구의 대상 목록을 정한다
    action, reason = operation_for(state, role, tags, service_state=service,  # 작업, 사유를 결과에서 나누어 받는다
                                   target_states=[item["state"] for item in targets])  # target_states 값을 결정할 조건을 비교한다
    # Only persist the display name. Never serialize unrelated AWS tags.
    evidence = {"ec2_state": state, "service_state": service, "target_states": [item["state"] for item in targets],  # 판정 근거 값을 결정할 조건을 비교한다
                "server_name": tags.get("Name", "").strip()[:128], "observed_at": now()}  # 서버 이름 항목에 대응하는 값을 지정한다
    if role in DB_ROLES:  # 역할 조건에 따라 자동 복구 처리를 나눈다
        evidence["target_states"] = []  # 판정 근거에 키별 값을 기록한다
    if sample_at is not None:  # 측정값 시각 값이 있는지 확인한다
        evidence["service_sample_at"] = sample_at  # 판정 근거에 키별 값을 기록한다
    evidence["server_mode"] = server_mode(tags)  # 판정 근거에 키별 값을 기록한다
    return action, reason, account, role, state_digest, targets, evidence  # 자동 복구 처리 결과를 호출부에 반환한다


def repeated_failures(previous, samples, scope, targets, evidence):  # 이전, 측정값 목록을 받아 자동 복구의 repeated_failures 작업을 처리한다
    """Require a newer scrape and the same ALB registration or Patroni peer."""  # 자동 복구의 용도와 사용 조건을 설명한다
    stamp = evidence.get("service_sample_at")  # 서비스 측정값 시각 항목을 읽어 stamp 값으로 사용한다
    if stamp is None:  # stamp 값이 있는지 확인한다
        return []  # 자동 복구 처리 결과를 호출부에 반환한다
    tick = monotonic()  # 현재 시점을 tick 값으로 기록한다
    confirmed = []  # confirmed 항목을 모을 빈 공간을 준비한다
    for target in targets:  # 자동 복구에서 대상을 하나씩 처리한다
        if target["state"] != "unhealthy":  # 상태 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        key = (*scope, target["arn"], target["id"], target["port"])  # 자동 복구의 키를 정한다
        prior = previous.get(key)  # get 호출 결과를 prior 값으로 사용한다
        if prior and stamp < prior[1]:  # prior 조건에 따라 자동 복구 처리를 나눈다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if prior and stamp == prior[1]:  # prior 값이 비교 기준과 일치하는지 확인한다
            samples[key] = prior  # 측정값 목록에 키별 값을 기록한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        samples[key] = (tick, stamp)  # 측정값 목록에 키별 값을 기록한다
        if prior and tick - prior[0] <= 4 * AUTO_POLL_SECONDS:  # prior 조건에 따라 자동 복구 처리를 나눈다
            confirmed.append(target)  # confirmed에 항목을 추가한다
            evidence["first_observed_at"] = datetime.fromtimestamp(prior[1], UTC).isoformat()  # 판정 근거에 키별 값을 기록한다
            evidence["observed_at"] = datetime.fromtimestamp(stamp, UTC).isoformat()  # 판정 근거에 키별 값을 기록한다
    return confirmed  # confirmed를 호출부에 반환한다


def poll_automatic_recovery(previous, ec2_client, read_health, read_traffic):  # 자동 복구에서 자동 복구를 주기적으로 확인한다
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
    if not directory or not (Path(directory) / "workspace.sqlite3").is_file():  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return {}  # 자동 복구 처리 결과를 호출부에 반환한다
    samples = {}  # 측정값 목록 항목을 모을 빈 공간을 준비한다
    workspace = DeploymentStore(directory)  # DeploymentStore 호출 결과를 workspace 값으로 사용한다
    # An operator may restore the unit independently. Never attach a later incident to it.
    for item in workspace.waiting_drills():  # 자동 복구에서 항목을 하나씩 처리한다
        try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(item["stack"])  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            if stack.vpc_id != item["vpc"] or store.recovery_busy(item["stack"]):  # 자동 복구의 VPC 식별자 조건을 검사한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            service, targets, stamp = evidence_for(stack, item["instance_id"], item["role"], read_health, read_traffic)  # 서비스, 대상 목록, stamp을 결과에서 나누어 받는다
            if (service == "healthy" and (item["role"] in DB_ROLES or  # 정상 응답 값이 비교 기준과 일치하는지 확인한다
                    (targets and all(target["state"] == "healthy" for target in targets)))  # 자동 복구 값과 기대값을 비교한다
                    and stamp and stamp > datetime.fromisoformat(item["incident_at"]).timestamp() + 10):  # 사고 시각 조건도 함께 만족해야 한다
                store.close_external_drill(item["run_id"])  # 자동 복구에서 close_external_drill을 호출한다
        except (*READ_ERRORS, WorkflowError, ExecutionError, HTTPException):  # 자동 복구에서 WorkflowError, ExecutionError, HTTPException을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
    configured = workspace.automatic_recovery_targets()  # automatic_recovery_targets 호출 결과를 설정 여부 값으로 사용한다
    for (stack_id, vpc), policies in groupby(configured, key=lambda row: (row["stack"], row["vpc"])):  # 자동 복구에서 (stack_id, vpc), policies을 하나씩 처리한다
        try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            if stack.vpc_id != vpc or not store.recovery_available(stack_id, automatic=True) or recovery_blocker(stack, store):  # 자동 복구의 VPC 식별자 조건을 검사한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            runner = load_runner(registered)  # load_runner 호출 결과를 실행기 값으로 사용한다
            ec2 = ec2_client(stack.region)  # ec2_client 호출 결과를 EC2 값으로 사용한다
            health = cache(lambda: read_health(stack))  # cache 호출 결과를 상태 검사 값으로 사용한다
            traffic = cache(lambda: read_traffic(stack))  # cache 호출 결과를 traffic 값으로 사용한다
            for policy in policies:  # 자동 복구에서 정책을 하나씩 처리한다
                instance_id, revision = policy["instance_id"], policy["revision"]  # 인스턴스 ID, 리비전을 결과에서 나누어 받는다
                try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                    action, _, account, role, digest, targets, evidence = candidate(  # 작업, _, 계정을 결과에서 나누어 받는다
                        stack, runner, instance_id, ec2, lambda _: health(), lambda _: traffic())  # 스택을 관련 항목에 포함한다
                except (*READ_ERRORS, ExecutionError, HTTPException):  # 자동 복구에서 ExecutionError, HTTPException을 받아 처리한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if (action is None or action != ROLE_ACTION.get(role) or evidence["service_state"] != "unhealthy"  # 서비스 상태 값이 있는지 확인한다
                        or (role not in DB_ROLES and "unhealthy" not in evidence["target_states"])):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                scope = (stack_id, vpc, instance_id, revision, account, digest, action)  # 자동 복구의 범위를 정한다
                targets = repeated_failures(previous, samples, scope, targets, evidence)  # repeated_failures 호출 결과를 대상 목록 값으로 사용한다
                if not targets:  # 대상 목록 조건이 성립하지 않는 경우를 처리한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                with runner.reserve():  # 자동 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                    if recovery_blocker(stack, store) or not store.recovery_available(stack_id, automatic=True):  # 자동 복구의 스택 식별자 조건을 검사한다
                        break  # 자동 복구의 현재 반복을 끝낸다
                    try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                        store.submit_recovery(stack_id, str(uuid4()), instance_id, action, account=account, vpc=vpc,  # 자동 복구에서 submit_recovery를 호출한다
                                              role=role, state_digest=digest, targets=targets, evidence=evidence,  # 자동 복구의 역할을 정한다
                                              policy_revision=revision)  # 자동 복구의 정책 리비전을 정한다
                    except WorkflowError as exc:  # 자동 복구에서 WorkflowError을 받아 처리한다
                        if exc.code in {"auto_cooldown", "auto_policy_changed"}:  # exc.code 조건에 따라 자동 복구 처리를 나눈다
                            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                        raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
                    break  # 자동 복구의 현재 반복을 끝낸다
        except (*READ_ERRORS, WorkflowError, ExecutionError, HTTPException):  # 자동 복구에서 WorkflowError, ExecutionError, HTTPException을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
    return samples  # 측정값 목록을 호출부에 반환한다


async def observe_service_recovery(ec2_client, read_health, read_traffic):  # 자동 복구에서 서비스 복구를 관측한다
    previous = {}  # 이전 항목을 모을 빈 공간을 준비한다
    while True:  # 자동 복구의 반복을 계속할 조건을 확인한다
        try:  # 자동 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            previous = await asyncio.to_thread(poll_automatic_recovery, previous, ec2_client, read_health, read_traffic)  # 비동기 작업을 마친 뒤 이전을 받는다
        except Exception as exc:  # 자동 복구에서 Exception을 받아 처리한다
            # A transient provider or invalid stack must not end the background task.
            previous = {}  # 이전 항목을 모을 빈 공간을 준비한다
            logger.warning("Service recovery observation unavailable (%s)", type(exc).__name__)  # 자동 복구 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(AUTO_POLL_SECONDS)  # 자동 복구에서 sleep을 호출한다
