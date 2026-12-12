"""Collect bounded, read-only evidence from explicitly scoped failover targets."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from time import monotonic, sleep

from botocore.exceptions import ClientError

from .failover_demo_routes import API_PATH, DOCUMENTS, PROXY_DOCUMENT, AppRoute, DatabaseRoute, demo_node
from .failover_demo_state import DemoWrite
from .traffic import Probe, node_token


def diagnostic(ssm, node_id: str, document: str, action: str, **parameters) -> dict:
    command = ssm.send_command(
        InstanceIds=[node_id], DocumentName=document, DocumentVersion="1",
        Parameters={"Action": [action], **{key: [value] for key, value in parameters.items()}},
        Comment=f"Albatross demo check {action}", TimeoutSeconds=30, MaxConcurrency="1", MaxErrors="0",
    )["Command"]["CommandId"]
    deadline = monotonic() + 9
    while monotonic() < deadline:
        try:
            invocation = ssm.get_command_invocation(CommandId=command, InstanceId=node_id)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
        else:
            if invocation["Status"] == "Success":
                output = invocation.get("StandardOutputContent", "")
                if invocation.get("ResponseCode") == 0 and len(output) <= 2048:
                    try:
                        result = json.loads(output)
                        return result if isinstance(result, dict) else {}
                    except ValueError:
                        return {}
                return {}
            if invocation["Status"] not in {"Pending", "InProgress", "Delayed"}:
                return {}
        sleep(0.35)
    return {}


def app_responding(ssm, node) -> bool:
    result = diagnostic(ssm, node.id, DOCUMENTS["api"], "inspect")
    return result.get("http_status") == 200 and result.get("node_token") == node_token(node.id)


def observe_proxy(ssm, route: AppRoute) -> None:
    checked_at = datetime.now(UTC)
    result = diagnostic(ssm, route.proxy.id, PROXY_DOCUMENT, "inspect", Host=route.proxy_host)
    responders = {node_token(node_id): node_id for node_id in route.nodes}
    token = result.get("node_token")
    status = result.get("http_status")
    responder = responders.get(token) if isinstance(token, str) else None
    route.probes = [Probe(path=API_PATH, edge_arn=route.edge_arn, node_id=responder,
                          status_code=status if type(status) is int else None, started_at=checked_at,
                          outcome="observed" if responder else "unidentified")]


def proxy_ready(ssm, route: AppRoute) -> bool:
    alternatives = route.others()
    if not alternatives:
        return False
    checked_at = datetime.now(UTC)
    with ThreadPoolExecutor(max_workers=3) as pool:
        target = pool.submit(app_responding, ssm, route.node)
        other = pool.submit(app_responding, ssm, alternatives[0])
        proxy = pool.submit(observe_proxy, ssm, route)
        proxy.result()
        return bool(target.result() and other.result()
                    and (route.response(checked_at, original=True) or route.response(checked_at, original=False)))


def database_role(ssm, node, *, upstream=None) -> str | None:
    result = diagnostic(ssm, node.id, DOCUMENTS["db"], "inspect", Address=node.private_ip)
    if upstream and result.get("upstream_address") != upstream.private_ip:
        return None
    return result.get("role")


def writer_result(ssm, route: DatabaseRoute, writer) -> DemoWrite | None:
    result = diagnostic(ssm, route.writer_probe.id, DOCUMENTS["api"], "writer")
    if result.get("written_and_rolled_back") is True and result.get("server_address") == writer.private_ip:
        return DemoWrite(node=demo_node(writer), via=demo_node(route.writer_probe), observed_at=datetime.now(UTC))
    return None


def database_ready(ssm, route: DatabaseRoute) -> bool:
    peers = ",".join(node.private_ip for node in (route.node, route.standby, route.witness))
    with ThreadPoolExecutor(max_workers=4) as pool:
        primary = pool.submit(database_role, ssm, route.node)
        standby = pool.submit(database_role, ssm, route.standby, upstream=route.node)
        quorum = pool.submit(diagnostic, ssm, route.node.id, DOCUMENTS["db"], "quorum", Peers=peers)
        writer = pool.submit(writer_result, ssm, route, route.node)
        return (primary.result() == "primary" and standby.result() == "streaming"
                and quorum.result().get("healthy_voters") == 3 and writer.result() is not None)
