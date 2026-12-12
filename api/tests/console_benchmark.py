"""Run the production console routes against isolated, timed providers.

The runner needs a disposable PostgreSQL on an internal container network. It
uses the existing failover and monitoring test fixtures, not production state.
"""

import asyncio
from collections import deque
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import socketserver
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import boto3
from fastapi import Request
from fastapi.responses import JSONResponse
import uvicorn

from app import ansible_api, failover_demo, main
from app.ansible_workflow import DeploymentStore
from app.auth import require_management_access
from app.prometheus_ssm import UnixQuery
from app.terraform_runs import TerraformRunStore
from tests.test_az_monitoring import vector
from tests.test_failover_demo import DemoIntegrationTests, EAST, REGION, VPC, WEST

SECOND_VPC = "vpc-20000000000000002"
SECOND_NODE = "i-20000000000000002"
ZONES = (REGION + "a", REGION + "c")
AWS_DELAY = 0.12
PROMETHEUS_RANGE = 0.16
PROMETHEUS_RAW = 0.28
LOKI_DELAY = 0.13
MONITOR_RECOVERY_DELAY = float(os.getenv("BENCHMARK_RECOVERY_DELAY_S", "11.5"))
events = deque(maxlen=4000)
events_lock = Lock()


def timed(kind, name, call, *args, **kwargs):
    started = monotonic()
    try:
        return call(*args, **kwargs)
    finally:
        with events_lock:
            events.append({"kind": kind, "name": name, "ms": round(1000 * (monotonic() - started), 1)})


class FixtureEc2:
    meta = SimpleNamespace(region_name=REGION)

    @staticmethod
    def describe_vpcs(*, VpcIds):
        def vpcs():
            sleep(AWS_DELAY)
            return {"Vpcs": [{"VpcId": vpc, "State": "available", "CidrBlock": "10.30.0.0/16"} for vpc in VpcIds]}
        return timed("aws", "DescribeVpcs", vpcs)

    @staticmethod
    def describe_instance_status(InstanceIds, **_):
        def checks():
            sleep(AWS_DELAY)
            return {"InstanceStatuses": [
                {"InstanceId": node, "SystemStatus": {"Status": "ok"}, "InstanceStatus": {"Status": "ok"}}
                for node in InstanceIds
            ]}
        return timed("aws", "DescribeInstanceStatus", checks)

    def get_paginator(self, name):
        if name == "describe_instance_status":
            return SimpleNamespace(paginate=lambda **params: [self.describe_instance_status(**params)])
        return SimpleNamespace(paginate=lambda **params: [timed("aws", name, self.page, name, (params.get("Filters") or params["Filter"])[0]["Values"][0])])

    @staticmethod
    def page(name, vpc):
        sleep(AWS_DELAY)
        suffix = "a" if vpc == VPC else "b"
        node_ids = (WEST, EAST) if vpc == VPC else (SECOND_NODE,)
        key = {"describe_route_tables": "RouteTables", "describe_internet_gateways": "InternetGateways",
               "describe_nat_gateways": "NatGateways"}
        if name in key:
            return {key[name]: []}
        if name == "describe_subnets":
            return {"Subnets": [
                {"SubnetId": f"subnet-{suffix}-{index}", "AvailabilityZone": ZONES[index],
                 "State": "available", "CidrBlock": f"10.30.{index}.0/24"} for index in range(len(node_ids))
            ]}
        assert name == "describe_instances", name
        return {"Reservations": [{"Instances": [
            {"InstanceId": node_id, "SubnetId": f"subnet-{suffix}-{index}", "Placement": {"AvailabilityZone": ZONES[index]},
             "InstanceType": "fixture", "State": {"Name": "running"}, "PrivateIpAddress": f"10.30.{index}.10",
             "Tags": [{"Key": "Name", "Value": f"fixture-{suffix}-{index}"}, {"Key": "Role", "Value": "web"}]}
            for index, node_id in enumerate(node_ids)
        ] + [
            {"InstanceId": monitor_id(node), "SubnetId": f"subnet-{suffix}-{index}", "Placement": {"AvailabilityZone": ZONES[index]},
             "InstanceType": "fixture", "State": {"Name": "running"}, "PrivateIpAddress": f"10.30.{index}.11",
             "Tags": [{"Key": "Role", "Value": "monitoring"}]} for index, node in enumerate(node_ids)
        ]}]}


def monitor_id(node):
    return "i-eee" + node[-14:]


class SocketServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class MonitoringFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        values = parse_qs(url.query)
        query = values.get("query", [""])[0]
        az, node = self.server.az, self.server.node
        if url.path.startswith("/loki"):
            sleep(LOKI_DELAY)
            result_type, rows = "streams", []
            if self.server.with_logs:
                rows.append({"stream": {"instance_id": node, "az": az, "source": "fixture"},
                             "values": [[str(int(values["end"][0]) - 1), "fixture AZ log"]]})
        elif url.path.endswith("/query"):
            sleep(PROMETHEUS_RANGE)
            result_type, rows = "vector", [vector("up", node, az, 1), vector("service_health", node, az, 1, service="nginx")]
        else:
            overview = "albatross_overview" in query
            sleep(PROMETHEUS_RANGE if overview else PROMETHEUS_RAW)
            end = int(values["end"][0])
            result_type, rows = "matrix", [
                {"metric": {"instance_id": node, "job": "telegraf", "az": az,
                            **({"albatross_overview": "cpu"} if overview else {"__name__": f"fixture_{index}"})},
                 "values": [[end - offset * 30, "28"] for offset in reversed(range(31))]}
                for index in range(1 if overview else 180)
            ]
        body = json.dumps({"status": "success", "data": {"resultType": result_type, "result": rows}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def publish_monitoring(root, scopes):
    stacks = {}
    for stack, (vpc, nodes) in scopes.items():
        zones = {}
        for az, node in zip(ZONES, nodes):
            routes = {}
            for channel in ("prometheus", "loki"):
                suffix = "-loki" if channel == "loki" else ""
                name = f"{stack}-{az}{suffix}.sock"
                server = SocketServer(str(root / name), MonitoringFixture)
                server.az, server.node, server.with_logs = az, node, vpc == VPC
                Thread(target=server.serve_forever, daemon=True).start()
                routes[channel] = {"state": "ready", "socket": name, "instance_id": monitor_id(node)}
            zones[az] = {**routes["prometheus"], "loki": routes["loki"]}
        stacks[stack] = {"vpc_id": vpc, "region": REGION, "zones": zones}

    def refresh():
        while True:
            for stack in stacks.values():
                for zone in stack["zones"].values():
                    zone["checked_at"] = zone["loki"]["checked_at"] = datetime.now(UTC).isoformat()
            staged = root / "status.next"
            staged.write_text(json.dumps({"version": 1, "stacks": stacks}), encoding="utf-8")
            staged.replace(root / "status.json")
            sleep(1)

    Thread(target=refresh, daemon=True).start()


def simulate_ansible(store, stack):
    store.observe(stack, "fixture-state", VPC, "not_deployed", "services_observed")
    while True:
        if run := store.claim_deployment(stack):
            stopping = run["action"] == "stop"
            steps = ("nginx_stop", "fastapi_stop", "postgresql_stop") if stopping else ("postgresql", "fastapi", "nginx")
            for index, step in enumerate(steps):
                sleep((0.45, 1.2, 1.25)[index])
                store.record(run["run_id"], step, "succeeded", "service_check", vpc=VPC)
            sleep(1)
            store.observe(stack, "fixture-state", VPC, "stopped" if stopping else "running", "services_observed")
            store.record(run["run_id"], "deployment", "succeeded", "deployment_succeeded", finished="succeeded")
        sleep(0.20)


def configure_failover(fixture):
    dispatched = []

    def submit(**_):
        started = monotonic()
        dispatched.append(started)
        return {"experiment": {"id": "fixture-experiment"}}

    def elapsed():
        return monotonic() - dispatched[-1] if dispatched else -1

    def recovered():
        return elapsed() >= MONITOR_RECOVERY_DELAY

    def stopped():
        return elapsed() >= 0.7 and not recovered()

    def observed_inventory(stack):
        fixture.west_state = "stopped" if stopped() else "running"
        fixture.west_health = "unhealthy" if fixture.west_state == "stopped" else "healthy"
        sleep(AWS_DELAY)
        return fixture.catalog_data(stack)

    def probes(*_, **__):
        return [fixture.probe(EAST if stopped() else WEST)]

    fixture.catalog.side_effect = observed_inventory
    fixture.probes.side_effect = probes
    fixture.fis.start_experiment.side_effect = submit
    fixture.fis.get_experiment.side_effect = lambda **_: {"experiment": {"state": {"status": "completed" if stopped() or recovered() else "running"}}}
    fixture.ec2.start_instances.side_effect = AssertionError("No console-driven restore")


def run():
    assert boto3.Session().get_credentials() is None, "The operation benchmark must have no AWS credentials"
    with TemporaryDirectory(prefix="console-benchmark-") as location:
        root = Path(location)
        fixture = DemoIntegrationTests()
        fixture.setUp()
        TerraformRunStore(os.environ["ALBATROSS_FAILOVER_TEST_DSN"]).initialize()
        configure_failover(fixture)
        stack, second = fixture.stack_id, "fixture-second"
        registry = root / "stacks.json"
        registry.write_text(json.dumps({"default_stack_id": stack, "stacks": [
            {"stack_id": stack, "display_name": "Fixture A", "project": "fixture", "region": REGION, "vpc_id": VPC},
            {"stack_id": second, "display_name": "Fixture B", "project": "fixture-b", "region": REGION, "vpc_id": SECOND_VPC},
        ]}), encoding="utf-8")
        os.environ.update(MGMT_STACKS_FILE=str(registry), MGMT_PROMETHEUS_SSM_DIR=str(root),
                          MGMT_PROMETHEUS_NODE_LABEL="instance_id", MGMT_PROMETHEUS_PROJECT_LABEL="project",
                          MGMT_ANSIBLE_WEB_STATE_DIR=str(root), MGMT_ANSIBLE_WEB_STACKS=stack,
                          MGMT_ANSIBLE_DEPLOY_REVISION="e" * 64, MGMT_AUTH_ORIGIN=os.environ["BENCHMARK_ORIGIN"],
                          MGMT_TERRAFORM_ORIGIN=os.environ["BENCHMARK_ORIGIN"])
        publish_monitoring(root, {stack: (VPC, (WEST, EAST)), second: (SECOND_VPC, (SECOND_NODE,))})
        store = DeploymentStore(root)
        Thread(target=simulate_ansible, args=(store, stack), daemon=True).start()
        reserve = Lock()
        runner = SimpleNamespace(reserve=lambda: reserve, target=SimpleNamespace(bound_vpc_id=VPC))
        app = main.app
        app.router.routes[:] = [
            route for route in app.router.routes
            if "/failover-demo" not in (getattr(route, "path", "") or getattr(getattr(route, "original_router", None), "prefix", ""))
        ]
        app.include_router(failover_demo.make_router(fixture.catalog, fixture.catalog, lambda _: fixture.ec2, lambda _: fixture.elb))
        app.dependency_overrides.update(fixture.app.dependency_overrides)
        app.dependency_overrides[require_management_access] = lambda: None

        @asynccontextmanager
        async def lifespan(_):
            worker = asyncio.create_task(failover_demo.observe_failover_demos(fixture.catalog, lambda _: fixture.elb, lambda _: fixture.ec2))
            try:
                yield
            finally:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

        app.router.lifespan_context = lifespan
        @app.middleware("http")
        async def benchmark(request: Request, call_next):
            path = request.url.path
            if path == "/api/auth/session":
                return JSONResponse({"username": "benchmark"})
            if path == "/api/team-setup/aws":
                return JSONResponse({"connected": True, "account": "fixture"})
            if path == "/api/_benchmark":
                with events_lock:
                    trace = list(events)
                    events.clear()
                process = Path("/proc/self/status").read_text().splitlines()
                memory = {line.split(":")[0]: int(line.split()[1]) for line in process if line.startswith(("VmRSS:", "VmHWM:"))}
                return JSONResponse({"stack": stack, "first": WEST, "second": SECOND_NODE, "trace": trace, "memoryKiB": memory})
            start = monotonic()
            response = await call_next(request)
            duration = round(1000 * (monotonic() - start), 1)
            response.headers["Server-Timing"] = f"app;dur={duration}"
            with events_lock:
                events.append({"kind": "api", "name": request.method + " " + path, "ms": duration, "status": response.status_code})
            return response

        ec2 = FixtureEc2()
        original_query = UnixQuery.get_json

        def measured_query(query, path):
            kind = "loki" if path.startswith("/loki") else "prometheus"
            return timed(kind, urlsplit(path).path, original_query, query, path)

        with (patch.object(main, "ec2_client", return_value=ec2),
              patch("app.observations.az_scope.aws_client", return_value=ec2),
              patch.object(main, "discover_edges", return_value=[]),
              patch.object(main, "elb_client"),
              patch.object(ansible_api, "load_runner", return_value=runner),
              patch.object(ansible_api, "terraform_state", return_value=SimpleNamespace(digest="fixture-state")),
              patch.object(UnixQuery, "get_json", measured_query)):
            uvicorn.run(app, host="0.0.0.0", port=8001, access_log=False)


if __name__ == "__main__":
    run()
