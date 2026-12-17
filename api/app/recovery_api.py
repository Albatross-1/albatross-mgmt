"""등록된 EC2의 수동 복구와 자동 재시작 정책을 처리한다."""  # 서비스 복구 모듈의 책임을 문서화한다

import json  # 서비스 복구에 필요한 json 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import Annotated  # typing에서 Annotated를 가져온다
from uuid import UUID  # uuid에서 UUID를 가져온다

from fastapi import APIRouter, Depends, Header, Query, Response  # fastapi에서 APIRouter 등 5개 이름을 가져온다

from .ansible_workflow import DB_ROLES, INSTANCE_ID, ROLE_ACTION, WorkflowError  # ansible_workflow에서 DB_ROLES 등 4개 이름을 가져온다
from .auth import require_same_origin, require_session  # auth에서 require_same_origin, require_session을 가져온다
from .recovery import service as recovery_service  # recovery에서 service as recovery_service를 가져온다
from .failover_demo import (MANUAL_WAIT, DemoSelection, DemoUnavailable, client, database_ready,  # failover_demo에서 MANUAL_WAIT 등 5개 이름을 가져온다
                            resolve_selection, verify_observation_documents)  # resolve_selection을 관련 항목에 포함한다
from .stacks import StackId  # stacks에서 StackId를 가져온다
from .terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다
from .recovery.service import (  # recovery.service 모듈에서 서비스 복구에 필요한 이름을 가져온다
    InstanceId, READ_ERRORS, RecoveryRequest, RecoveryPolicyRequest, ServerPolicyRequest, MANUAL_TAGS,  # 인스턴스 ID를 관련 항목에 포함한다
    server_target, manual_demo, db_pair, DrillRequest, public_drill, failure, public_run, visible_policy,  # 서버 대상을 관련 항목에 포함한다
    recovery_context, recovery_blocker, registered_target, candidate, observe_service_recovery,  # 복구 문맥을 관련 항목에 포함한다
)  # 서비스 복구의 인수 구성을 마친다


def make_router(ec2_client, read_health, read_traffic, fresh_catalog=None, elb=None):  # EC2 클라이언트, read_health을 받아 서비스 복구의 make_router 작업을 처리한다
    router = APIRouter(prefix="/api/stacks/{stack_id}/recovery", dependencies=[Depends(require_session)])  # 서비스 복구 요청을 묶을 라우터를 만든다

    @router.get("/targets")  # 서비스 복구의 GET 요청을 아래 함수에 연결한다
    def target(stack_id: StackId, instance_id: Annotated[str, Query(pattern=f"^{INSTANCE_ID.pattern}$")],  # 서비스 복구에서 targets 경로의 GET 요청을 처리한다
               response: Response):  # 응답 필드의 자료형을 지정한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            runs = [public_run(row) for row in store.recent_recovery(stack_id, instance_id, vpc=stack.vpc_id)]  # 실행 목록 값을 결정할 조건을 비교한다
            reason = recovery_blocker(stack, store)  # recovery_blocker 호출 결과를 사유 값으로 사용한다
            active = manual_demo(stack, instance_id) if reason == "failover_demo_busy" else None  # 활성 값을 결정할 조건을 비교한다
            if active:  # 활성 조건에 따라 서비스 복구 처리를 나눈다
                reason = recovery_blocker(stack, store, allow_manual=True)  # recovery_blocker 호출 결과를 사유 값으로 사용한다
            action = None  # 작업 값이 아직 없음을 나타낸다
            mode = None  # 실행 모드 값이 아직 없음을 나타낸다
            if reason is None:  # 사유 값이 있는지 확인한다
                runner, ec2 = load_runner(registered), ec2_client(stack.region)  # 실행기, EC2를 결과에서 나누어 받는다
                action, reason, *_, evidence = candidate(  # 작업을 관련 항목에 포함한다
                    stack, runner, instance_id, ec2, read_health, read_traffic)  # 스택을 관련 항목에 포함한다
                mode = evidence.get("server_mode")  # 서버 실행 모드 항목을 읽어 실행 모드 값으로 사용한다
                if active and action != "start_ec2":  # 활성 값이 비교 기준과 일치하는지 확인한다
                    action, reason = None, "failover_demo_busy"  # 작업, 사유를 결과에서 나누어 받는다
            waiting = active if active and action == "start_ec2" and mode == "manual" else None  # waiting 값을 결정할 조건을 비교한다
            return {"server_mode": mode, "instance_id": instance_id, "vpc": stack.vpc_id,  # 서비스 복구 처리 결과를 호출부에 반환한다
                    "manual_demo_id": str(waiting.run_id) if waiting else None,  # 수동 모의 장애 ID 항목에 대응하는 값을 지정한다
                    "manual_until": (waiting.outage_at + MANUAL_WAIT).isoformat() if waiting else None,  # manual_until 항목에 대응하는 값을 지정한다
                    "action": action, "reason": reason, "runs": runs,  # 작업 항목에 대응하는 값을 지정한다
                    "server_counts": store.server_counts(stack_id, stack.vpc_id, instance_id),  # 서버 집계 항목에 대응하는 값을 지정한다
                    "counts": store.restart_counts(stack_id, stack.vpc_id, instance_id),  # 집계 항목에 대응하는 값을 지정한다
                    "policy": visible_policy(store, stack, instance_id)}  # 정책 항목에 대응하는 값을 지정한다
        except ExecutionError as exc:  # 서비스 복구에서 ExecutionError을 받아 처리한다
            raise failure(exc.code) from None  # 서비스 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    @router.put("/targets/{instance_id}/server-policy", dependencies=[Depends(require_same_origin)])  # 서비스 복구의 PUT 요청을 아래 함수에 연결한다
    def server_policy(stack_id: StackId, instance_id: InstanceId, body: ServerPolicyRequest):  # 서비스 복구에서 server-policy 경로의 PUT 요청을 처리한다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            if stack.vpc_id != body.vpc:  # 서비스 복구의 VPC 식별자 조건을 검사한다
                raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
            runner, ec2 = load_runner(registered), ec2_client(stack.region)  # 실행기, EC2를 결과에서 나누어 받는다
            with runner.reserve():  # 서비스 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                state, mode = server_target(stack, runner, instance_id, ec2)  # 상태, 실행 모드를 결과에서 나누어 받는다
                if state != "running" or recovery_blocker(stack, store) or store.recovery_busy(stack_id, waiting_vpc=body.vpc):  # 서비스 복구의 스택 식별자 조건을 검사한다
                    raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                if mode != body.expected or body.automatic == (mode == "automatic"):  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
                    raise failure("server_tags_changed")  # 서비스 복구 처리를 중단하고 server_tags_changed 오류를 알린다
                mutate = ec2.delete_tags if body.automatic else ec2.create_tags  # 조건에 맞춰 mutate를 선택한다
                mutate(Resources=[instance_id], Tags=[{"Key": tag_key, "Value": tag_value} for tag_key, tag_value in MANUAL_TAGS.items()])  # 서비스 복구에서 mutate를 호출한다
                _, mode = server_target(stack, runner, instance_id, ec2)  # _, 실행 모드를 결과에서 나누어 받는다
                if mode != ("automatic" if body.automatic else "manual"):  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
                    raise failure("server_tags_failed")  # 서비스 복구 처리를 중단하고 server_tags_failed 오류를 알린다
                return {"server_mode": mode}  # 서비스 복구 처리 결과를 호출부에 반환한다
        except (ExecutionError, WorkflowError) as exc:  # 서비스 복구에서 ExecutionError, WorkflowError을 받아 처리한다
            raise failure(exc.code) from None  # 서비스 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("server_tags_failed", 503) from None  # 서비스 복구 처리를 중단하고 server_tags_failed 오류를 알린다

    @router.put("/targets/{instance_id}/policy", dependencies=[Depends(require_same_origin)])  # 서비스 복구의 PUT 요청을 아래 함수에 연결한다
    def set_policy(stack_id: StackId, instance_id: InstanceId, body: RecoveryPolicyRequest):  # 서비스 복구에서 policy 경로의 PUT 요청을 처리한다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            if body.vpc != stack.vpc_id:  # 서비스 복구의 VPC 식별자 조건을 검사한다
                raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
            runner = load_runner(registered)  # load_runner 호출 결과를 실행기 값으로 사용한다
            with runner.reserve():  # 서비스 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                _, role, *_ = registered_target(stack, runner, instance_id, ec2_client(stack.region))  # _를 관련 항목에 포함한다
                if role in DB_ROLES and not db_pair(stack, runner, instance_id):  # 역할 조건이 성립하지 않는 경우를 처리한다
                    raise failure("target_unregistered", 404)  # 서비스 복구 처리를 중단하고 target_unregistered 오류를 알린다
                if role not in ROLE_ACTION:  # 역할 조건이 성립하지 않는 경우를 처리한다
                    raise failure("target_unregistered", 404)  # 서비스 복구 처리를 중단하고 target_unregistered 오류를 알린다
                policy = store.recovery_policy(stack_id, body.vpc, instance_id)  # recovery_policy 호출 결과를 정책 값으로 사용한다
                if policy["revision"] != body.revision:  # 리비전 값이 비교 기준과 일치하는지 확인한다
                    raise failure("auto_policy_changed")  # 서비스 복구 처리를 중단하고 auto_policy_changed 오류를 알린다
                store.set_recovery_policy(stack_id, body.vpc, instance_id, auto_restart=body.auto_restart,  # 서비스 복구에서 set_recovery_policy를 호출한다
                                          maintenance=body.maintenance)  # 서비스 복구의 maintenance를 정한다
                return visible_policy(store, stack, instance_id)  # visible_policy 호출 결과를 반환한다
        except (ExecutionError, WorkflowError) as exc:  # 서비스 복구에서 ExecutionError, WorkflowError을 받아 처리한다
            raise failure(exc.code) from None  # 서비스 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    @router.get("/drills")  # 서비스 복구의 GET 요청을 아래 함수에 연결한다
    def drills(stack_id: StackId, response: Response, instance_id: str | None = None):  # 서비스 복구에서 drills 경로의 GET 요청을 처리한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, _ = recovery_context(stack_id)  # 스택, 저장소, _를 결과에서 나누어 받는다
            rows, count = store.drill_history(stack_id, stack.vpc_id, instance_id)  # 조회한 행, 개수를 결과에서 나누어 받는다
            return {"vpc": stack.vpc_id, "items": [public_drill(row) for row in rows], "count": count}  # 서비스 복구 처리 결과를 호출부에 반환한다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    @router.post("/drills/{rid}/stop", dependencies=[Depends(require_same_origin)])  # 서비스 복구의 POST 요청을 아래 함수에 연결한다
    def stop_drill(stack_id: StackId, rid: UUID):  # 서비스 복구에서 stop 경로의 POST 요청을 처리한다
        stack, store, _ = recovery_context(stack_id)  # 스택, 저장소, _를 결과에서 나누어 받는다
        if not store.cancel_drill(stack_id, stack.vpc_id, str(rid)):  # 서비스 복구의 VPC 식별자 조건을 검사한다
            raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
        return {"requested": True}  # 서비스 복구 처리 결과를 호출부에 반환한다

    @router.post("/drills", status_code=202, dependencies=[Depends(require_same_origin)])  # 서비스 복구의 POST 요청을 아래 함수에 연결한다
    def drill(stack_id: StackId, body: DrillRequest, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):  # 서비스 복구에서 drills 경로의 POST 요청을 처리한다
        settings = body.settings()  # settings 호출 결과를 설정 값으로 사용한다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            if body.vpc != stack.vpc_id:  # 서비스 복구의 VPC 식별자 조건을 검사한다
                raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
            key = (stack_id, str(request_id), body.vpc, body.instance_id, settings)  # 서비스 복구의 키를 정한다
            if prior := store.drill_replay(*key):  # prior 조건에 따라 서비스 복구 처리를 나눈다
                return public_drill(prior)  # public_drill 호출 결과를 반환한다
            runner = load_runner(registered)  # load_runner 호출 결과를 실행기 값으로 사용한다
            with runner.reserve():  # 서비스 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                if prior := store.drill_replay(*key):  # prior 조건에 따라 서비스 복구 처리를 나눈다
                    return public_drill(prior)  # public_drill 호출 결과를 반환한다
                if blocked := recovery_blocker(stack, store):  # blocked 조건에 따라 서비스 복구 처리를 나눈다
                    raise failure(blocked)  # 서비스 복구에서 failure를 호출부에 전달한다
                if body.role in DB_ROLES and not db_pair(stack, runner, body.instance_id):  # body.role 조건이 성립하지 않는 경우를 처리한다
                    raise failure("target_unregistered", 422)  # 서비스 복구 처리를 중단하고 target_unregistered 오류를 알린다
                traffic = read_traffic(stack) if body.role not in DB_ROLES else None  # traffic 값을 결정할 조건을 비교한다
                _, reason, account, role, digest, targets, evidence = candidate(  # _, 사유, 계정을 결과에서 나누어 받는다
                    stack, runner, body.instance_id, ec2_client(stack.region), read_health, lambda _: traffic or read_traffic(stack))  # 스택을 관련 항목에 포함한다
                if role in DB_ROLES and role == body.role:  # 역할 값이 비교 기준과 일치하는지 확인한다
                    if (not fresh_catalog or reason != "already_healthy" or evidence.get("service_state") != "healthy"):  # already_healthy 값이 비교 기준과 일치하는지 확인한다
                        raise failure("db_not_ready")  # 서비스 복구 처리를 중단하고 db_not_ready 오류를 알린다
                    try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
                        selection = DemoSelection(vpc_id=body.vpc, node_id=body.instance_id, workload="db")  # DemoSelection 호출 결과를 선택 정보 값으로 사용한다
                        route = resolve_selection(registered, None, selection, fresh_catalog, ec2_client, elb).route  # resolve_selection 호출 결과를 경로 값으로 사용한다
                        ssm = client("ssm", stack.region)  # client 호출 결과를 SSM 값으로 사용한다
                        verify_observation_documents(ssm, route)  # 서비스 복구에서 verify_observation_documents을 호출한다
                        if (not route.ready() or {route.node.id, route.standby.id} != {body.instance_id, targets[0]["id"]}  # route.ready 값이 비교 기준과 일치하는지 확인한다
                                or not database_ready(ssm, route)):  # 앞 조건이 거짓이면 이 조건도 검사한다
                            raise failure("db_not_ready")  # 서비스 복구 처리를 중단하고 db_not_ready 오류를 알린다
                        targets = [{"id": route.node.id, "arn": route.group_arn, "peer": route.standby.id}]  # 서비스 복구의 대상 목록을 정한다
                        return public_drill(store.submit_drill(*key, account, role, digest, targets, evidence["server_name"]))  # public_drill 호출 결과를 반환한다
                    except DemoUnavailable:  # 서비스 복구에서 DemoUnavailable를 받아 처리한다
                        raise failure("db_not_ready") from None  # 서비스 복구 처리를 중단하고 db_not_ready 오류를 알린다
                if (role != body.role or reason != "already_healthy" or evidence.get("service_state") != "healthy"  # already_healthy 값이 비교 기준과 일치하는지 확인한다
                        or not targets or not all(item["state"] == "healthy" for item in targets)):  # 앞 조건이 거짓이면 이 조건도 검사한다
                    raise failure("drill_not_ready")  # 서비스 복구 처리를 중단하고 drill_not_ready 오류를 알린다
                for target in targets:  # 서비스 복구에서 대상을 하나씩 처리한다
                    if not any(peer.node_id and peer.node_id != body.instance_id and peer.port == target["port"]  # 서비스 복구에서 조건을 만족하는 항목이 없는지 확인한다
                               and peer.state == "healthy" for group in traffic.health if group.group_arn == target["arn"]  # 정상 응답 조건도 함께 만족해야 한다
                               for peer in group.targets):  # 서비스 복구에서 peer을 하나씩 처리한다
                        raise failure("drill_not_ready")  # 서비스 복구 처리를 중단하고 drill_not_ready 오류를 알린다
                return public_drill(store.submit_drill(*key, account, role, digest, targets, evidence["server_name"]))  # public_drill 호출 결과를 반환한다
        except (ExecutionError, WorkflowError) as exc:  # 서비스 복구에서 ExecutionError, WorkflowError을 받아 처리한다
            raise failure(exc.code) from None  # 서비스 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    @router.get("/runs")  # 서비스 복구의 GET 요청을 아래 함수에 연결한다
    def recent(stack_id: StackId, response: Response):  # 서비스 복구에서 runs 경로의 GET 요청을 처리한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, _ = recovery_context(stack_id)  # 스택, 저장소, _를 결과에서 나누어 받는다
            rows = store.recent_recovery(stack_id, vpc=stack.vpc_id)  # recent_recovery 호출 결과를 조회한 행 값으로 사용한다
            return {"vpc": stack.vpc_id, "summary": store.recovery_summary(stack_id, stack.vpc_id),  # 서비스 복구 처리 결과를 호출부에 반환한다
                    "runs": [public_run(row) for row in rows],  # 실행 목록 항목에 대응하는 값을 지정한다
                    "events": {row["run_id"]: store.recovery_events(row["run_id"]) for row in rows}}  # 이벤트 목록 항목에 대응하는 값을 지정한다
        except (ExecutionError, *READ_ERRORS):  # 서비스 복구에서 ExecutionError을 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    @router.get("/runs/{run_id}")  # 서비스 복구의 GET 요청을 아래 함수에 연결한다
    def read(stack_id: StackId, run_id: UUID, response: Response):  # 서비스 복구에서 run_id 경로의 GET 요청을 처리한다
        response.headers["Cache-Control"] = "no-store"  # 사용자별 응답을 브라우저와 프록시 캐시에 남기지 않는다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, _ = recovery_context(stack_id)  # 스택, 저장소, _를 결과에서 나누어 받는다
            run = store.recovery_run(stack_id, str(run_id))  # recovery_run 호출 결과를 실행 값으로 사용한다
        except (ExecutionError, *READ_ERRORS):  # 서비스 복구에서 ExecutionError을 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다
        if not run or run["vpc"] != stack.vpc_id:  # 서비스 복구의 VPC 식별자 조건을 검사한다
            raise failure("recovery_not_found", 404)  # 서비스 복구 처리를 중단하고 recovery_not_found 오류를 알린다
        return public_run(run)  # public_run 호출 결과를 반환한다

    @router.post("/runs", status_code=202, dependencies=[Depends(require_same_origin)])  # 서비스 복구의 POST 요청을 아래 함수에 연결한다
    def submit(stack_id: StackId, body: RecoveryRequest, request_id: Annotated[UUID, Header(alias="Idempotency-Key")]):  # 서비스 복구에서 runs 경로의 POST 요청을 처리한다
        try:  # 서비스 복구 작업 중 발생할 예외를 이 범위에서 처리한다
            stack, store, registered = recovery_context(stack_id)  # 스택, 저장소, 등록된을 결과에서 나누어 받는다
            def replay():  # 서비스 복구에서 같은 요청의 기존 실행 결과를 찾는다
                prior = store.recovery_replay(stack_id, str(request_id), body.instance_id, body.action)  # recovery_replay 호출 결과를 prior 값으로 사용한다
                if prior and body.demo_id and json.loads(prior["evidence"]).get("drill_id") != str(body.demo_id):  # 판정 근거 값이 비교 기준과 일치하는지 확인한다
                    raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                if prior and prior["vpc"] != stack.vpc_id:  # 서비스 복구의 VPC 식별자 조건을 검사한다
                    raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                return public_run(prior) if prior else None  # public_run 호출 결과를 반환한다

            if prior := replay():  # prior 조건에 따라 서비스 복구 처리를 나눈다
                return prior  # prior을 호출부에 반환한다
            runner = load_runner(registered)  # load_runner 호출 결과를 실행기 값으로 사용한다
            with runner.reserve():  # 서비스 복구 처리 후 자원을 정리할 수 있게 범위를 정한다
                if prior := replay():  # prior 조건에 따라 서비스 복구 처리를 나눈다
                    return prior  # prior을 호출부에 반환한다
                active = (manual_demo(stack, body.instance_id)  # 서비스 복구의 활성을 정한다
                          if body.action == "start_ec2" and recovery_service.demo_active(stack_id) else None)  # 서비스 복구의 스택 식별자 조건을 검사한다
                if body.demo_id and (not active or active.run_id != body.demo_id):  # body.demo_id 값이 비교 기준과 일치하는지 확인한다
                    raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                if reason := recovery_blocker(stack, store, allow_manual=bool(active)):  # 사유 조건에 따라 서비스 복구 처리를 나눈다
                    raise failure(reason)  # 서비스 복구에서 failure를 호출부에 전달한다
                action, reason, account, role, state_digest, targets, evidence = candidate(  # 작업, 사유, 계정을 결과에서 나누어 받는다
                    stack, runner, body.instance_id, ec2_client(stack.region), read_health, read_traffic)  # 스택을 관련 항목에 포함한다
                if action != body.action:  # 작업 값이 비교 기준과 일치하는지 확인한다
                    raise failure(reason or "action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                if active:  # 활성 조건에 따라 서비스 복구 처리를 나눈다
                    if evidence.get("server_mode") != "manual" or datetime.now(UTC) >= active.outage_at + MANUAL_WAIT:  # 서버 실행 모드 값이 비교 기준과 일치하는지 확인한다
                        raise failure("action_changed")  # 서비스 복구 처리를 중단하고 action_changed 오류를 알린다
                    evidence.update(origin="simulation", drill_id=str(active.run_id), incident_at=active.outage_at.isoformat())  # 판정 근거를 갱신한다
                return public_run(store.submit_recovery(  # public_run 호출 결과를 반환한다
                    stack_id, str(request_id), body.instance_id, action, account=account, vpc=stack.vpc_id,  # 스택 ID를 관련 항목에 포함한다
                    role=role, state_digest=state_digest, targets=targets, evidence=evidence,  # 서비스 복구의 역할을 정한다
                ))  # submit의 인수 구성을 마친다
        except (ExecutionError, WorkflowError) as exc:  # 서비스 복구에서 ExecutionError, WorkflowError을 받아 처리한다
            raise failure(exc.code) from None  # 서비스 복구의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
        except READ_ERRORS:  # 서비스 복구에서 처리 중 발생한 오류를 받아 처리한다
            raise failure("observation_failed", 503) from None  # 서비스 복구 처리를 중단하고 observation_failed 오류를 알린다

    return router  # router을 호출부에 반환한다
