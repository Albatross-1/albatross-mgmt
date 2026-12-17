"""Collect bounded, read-only evidence from explicitly scoped failover targets."""  # 모의 장애 준비 상태의 용도와 사용 조건을 설명한다

import json  # 모의 장애 준비 상태에 필요한 json 모듈을 불러온다
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from time import monotonic, sleep  # time에서 monotonic, sleep을 가져온다

from botocore.exceptions import ClientError  # botocore.exceptions에서 ClientError을 가져온다

from .failover_demo_routes import API_PATH, DOCUMENTS, PROXY_DOCUMENT, AppRoute, DatabaseRoute, demo_node  # failover_demo_routes에서 API_PATH 등 6개 이름을 가져온다
from .failover_demo_state import DemoWrite  # failover_demo_state에서 DemoWrite를 가져온다
from .traffic import Probe, node_token  # traffic에서 Probe, node_token을 가져온다


def diagnostic(ssm, node_id: str, document: str, action: str, **parameters) -> dict:  # 모의 장애 준비 상태의 diagnostic 결과를 dict 형식으로 반환한다
    command = ssm.send_command(  # send_command 호출 결과를 명령 값으로 사용한다
        InstanceIds=[node_id], DocumentName=document, DocumentVersion="1",  # 모의 장애 준비 상태의 인스턴스 ID 목록을 정한다
        Parameters={"Action": [action], **{key: [value] for key, value in parameters.items()}},  # Parameters 값을 결정할 조건을 비교한다
        Comment=f"Albatross demo check {action}", TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",  # Comment을 현재 값에 맞춰 구성한다
    )["Command"]["CommandId"]  # 명령을 diagnostic 처리에 사용한다
    deadline = monotonic() + 9  # 현재 시점을 마감 시각 값으로 기록한다
    while monotonic() < deadline:  # 모의 장애 준비 상태의 반복을 계속할 조건을 확인한다
        try:  # 모의 장애 준비 상태 작업 중 발생할 예외를 이 범위에서 처리한다
            invocation = ssm.get_command_invocation(CommandId=command, InstanceId=node_id)  # get_command_invocation 호출 결과를 invocation 값으로 사용한다
        except ClientError as exc:  # 모의 장애 준비 상태에서 ClientError을 받아 처리한다
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":  # 오류 값이 비교 기준과 일치하는지 확인한다
                raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        else:  # 모의 장애 준비 상태에서 앞 조건에 해당하지 않는 경우를 처리한다
            if invocation["Status"] == "Success":  # 상태 값이 비교 기준과 일치하는지 확인한다
                output = invocation.get("StandardOutputContent", "")  # StandardOutputContent 항목을 읽어 출력 값으로 사용한다
                if invocation.get("ResponseCode") == 0 and len(output) <= 2048:  # 응답 코드 값이 비교 기준과 일치하는지 확인한다
                    try:  # 모의 장애 준비 상태 작업 중 발생할 예외를 이 범위에서 처리한다
                        result = json.loads(output)  # JSON을 해석해 결과를 얻는다
                        return result if isinstance(result, dict) else {}  # 모의 장애 준비 상태 처리 결과를 호출부에 반환한다
                    except ValueError:  # 모의 장애 준비 상태에서 ValueError을 받아 처리한다
                        return {}  # 모의 장애 준비 상태 처리 결과를 호출부에 반환한다
                return {}  # 모의 장애 준비 상태 처리 결과를 호출부에 반환한다
            if invocation["Status"] not in {"Pending", "InProgress", "Delayed"}:  # 상태 조건이 성립하지 않는 경우를 처리한다
                return {}  # 모의 장애 준비 상태 처리 결과를 호출부에 반환한다
        sleep(0.35)  # 모의 장애 준비 상태에서 sleep을 호출한다
    return {}  # 모의 장애 준비 상태 처리 결과를 호출부에 반환한다


def app_responding(ssm, node) -> bool:  # 모의 장애 준비 상태에서 app_responding 조건을 판정한다
    result = diagnostic(ssm, node.id, DOCUMENTS["api"], "inspect")  # diagnostic 호출 결과를 결과 값으로 사용한다
    return result.get("http_status") == 200 and result.get("node_token") == node_token(node.id)  # get 호출 결과를 반환한다


def observe_proxy(ssm, route: AppRoute) -> None:  # 모의 장애 준비 상태에서 프록시를 관측한다
    checked_at = datetime.now(UTC)  # 현재 시점을 확인 시각 값으로 기록한다
    result = diagnostic(ssm, route.proxy.id, PROXY_DOCUMENT, "inspect", Host=route.proxy_host)  # diagnostic 호출 결과를 결과 값으로 사용한다
    responders = {node_token(node_id): node_id for node_id in route.nodes}  # responders 값을 결정할 조건을 비교한다
    token = result.get("node_token")  # 노드 토큰 항목을 읽어 토큰 값으로 사용한다
    status = result.get("http_status")  # HTTP 상태 항목을 읽어 상태 값으로 사용한다
    responder = responders.get(token) if isinstance(token, str) else None  # 조건에 맞춰 responder을 선택한다
    route.probes = [Probe(path=API_PATH, edge_arn=route.edge_arn, node_id=responder,  # 모의 장애 준비 상태의 route.probes을 정한다
                          status_code=status if type(status) is int else None, started_at=checked_at,  # 상태 코드 값을 결정할 조건을 비교한다
                          outcome="observed" if responder else "unidentified")]  # 조건에 맞춰 outcome를 선택한다


def proxy_ready(ssm, route: AppRoute) -> bool:  # 모의 장애 준비 상태에서 proxy_ready 조건을 판정한다
    alternatives = route.others()  # others 호출 결과를 alternatives 값으로 사용한다
    if not alternatives:  # alternatives 조건이 성립하지 않는 경우를 처리한다
        return False  # 모의 장애 준비 상태 조건의 판정 결과를 거짓으로 반환한다
    checked_at = datetime.now(UTC)  # 현재 시점을 확인 시각 값으로 기록한다
    with ThreadPoolExecutor(max_workers=3) as pool:  # 모의 장애 준비 상태 처리 후 자원을 정리할 수 있게 범위를 정한다
        target = pool.submit(app_responding, ssm, route.node)  # submit 호출 결과를 대상 값으로 사용한다
        other = pool.submit(app_responding, ssm, alternatives[0])  # submit 호출 결과를 other 값으로 사용한다
        proxy = pool.submit(observe_proxy, ssm, route)  # submit 호출 결과를 프록시 값으로 사용한다
        proxy.result()  # 모의 장애 준비 상태에서 result을 호출한다
        return bool(target.result() and other.result()  # bool 호출 결과를 반환한다
                    and (route.response(checked_at, original=True) or route.response(checked_at, original=False)))  # route.response 조건도 함께 만족해야 한다


def database_role(ssm, node, *, upstream=None) -> str | None:  # 모의 장애 준비 상태의 database_role 결과를 str | None 형식으로 반환한다
    result = diagnostic(ssm, node.id, DOCUMENTS["db"], "inspect", Address=node.private_ip)  # diagnostic 호출 결과를 결과 값으로 사용한다
    if upstream and result.get("upstream_address") != upstream.private_ip:  # upstream_address 값이 비교 기준과 일치하는지 확인한다
        return None  # 모의 장애 준비 상태 결과가 없음을 반환한다
    return result.get("role")  # get 호출 결과를 반환한다


def writer_result(ssm, route: DatabaseRoute, writer) -> DemoWrite | None:  # 모의 장애 준비 상태의 writer_result 결과를 DemoWrite | None 형식으로 반환한다
    result = diagnostic(ssm, route.writer_probe.id, DOCUMENTS["api"], "writer")  # diagnostic 호출 결과를 결과 값으로 사용한다
    if result.get("written_and_rolled_back") is True and result.get("server_address") == writer.private_ip:  # written_and_rolled_back 값이 비교 기준과 일치하는지 확인한다
        return DemoWrite(node=demo_node(writer), via=demo_node(route.writer_probe), observed_at=datetime.now(UTC))  # DemoWrite 호출 결과를 반환한다
    return None  # 모의 장애 준비 상태 결과가 없음을 반환한다


def database_ready(ssm, route: DatabaseRoute) -> bool:  # 모의 장애 준비 상태에서 database_ready 조건을 판정한다
    peers = ",".join(node.private_ip for node in (route.node, route.standby, route.witness))  # peers 값을 결정할 조건을 비교한다
    with ThreadPoolExecutor(max_workers=4) as pool:  # 모의 장애 준비 상태 처리 후 자원을 정리할 수 있게 범위를 정한다
        primary = pool.submit(database_role, ssm, route.node)  # submit 호출 결과를 Primary 값으로 사용한다
        standby = pool.submit(database_role, ssm, route.standby, upstream=route.node)  # submit 호출 결과를 Standby 값으로 사용한다
        quorum = pool.submit(diagnostic, ssm, route.node.id, DOCUMENTS["db"], "quorum", Peers=peers)  # submit 호출 결과를 quorum 값으로 사용한다
        writer = pool.submit(writer_result, ssm, route, route.node)  # submit 호출 결과를 Writer 값으로 사용한다
        return (primary.result() == "primary" and standby.result() == "streaming"  # 모의 장애 준비 상태의 조건 충족 여부를 반환한다
                and quorum.result().get("healthy_voters") == 3 and writer.result() is not None)  # healthy_voters 값이 있는지 확인한다
