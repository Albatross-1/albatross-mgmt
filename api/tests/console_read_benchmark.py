"""Serve only the console GETs under test, with read-only AWS and SSM access."""

from collections import deque
import json
import os
from pathlib import Path
import re
import sys
from threading import Lock
from time import monotonic
from unittest.mock import patch
from urllib.parse import urlsplit

from botocore.client import BaseClient
from fastapi import Request
from fastapi.responses import JSONResponse
import uvicorn

from app.auth import require_management_access
from app.main import app
from app.prometheus_ssm import UnixQuery


BASIC_READS = {
    "/api/stacks", "/api/health", "/api/inventory/aws", "/api/inventory/vmware",
    "/api/metrics/service-health", "/api/traffic/alb",
}
SCOPED_READ = re.compile(r"/api/(?:metrics/nodes/[^/]+|stacks/[^/]+/nodes/[^/]+/logs)")


def run():
    credentials = json.loads(sys.stdin.readline())
    for field, variable in (("AccessKeyId", "AWS_ACCESS_KEY_ID"), ("SecretAccessKey", "AWS_SECRET_ACCESS_KEY"),
                            ("SessionToken", "AWS_SESSION_TOKEN")):
        if value := credentials.get(field):
            os.environ[variable] = value
    os.environ["AWS_EC2_METADATA_DISABLED"] = "true"
    app.dependency_overrides[require_management_access] = lambda: None
    events = deque(maxlen=4000)
    lock = Lock()
    original_aws = BaseClient._make_api_call
    original_unix = UnixQuery.get_json

    def add(kind, name, started, **details):
        with lock:
            events.append({"kind": kind, "name": name, "ms": round((monotonic() - started) * 1000, 1), **details})

    def allowed_aws(client, name, params):
        service = client.meta.service_model.service_name
        if service not in {"ec2", "elbv2"} or not name.startswith("Describe"):
            raise RuntimeError("The benchmark only permits EC2 and ELB Describe operations")
        started = monotonic()
        try:
            return original_aws(client, name, params)
        finally:
            add("aws", name, started)

    def measured_unix(client, path):
        started = monotonic()
        try:
            return original_unix(client, path)
        finally:
            add("loki" if path.startswith("/loki") else "prometheus", urlsplit(path).path, started)

    @app.middleware("http")
    async def benchmark(request: Request, call_next):
        path = request.url.path
        if request.method != "GET":
            return JSONResponse({"detail": "read-only benchmark"}, status_code=405)
        if path == "/api/auth/session":
            return JSONResponse({"username": "read-only-benchmark"})
        if path == "/api/team-setup/aws":
            return JSONResponse({"connected": True, "account": "benchmark"})
        if path == "/api/_benchmark":
            with lock:
                trace = list(events)
                events.clear()
            process = Path("/proc/self/status").read_text().splitlines()
            memory = {line.split(":")[0]: int(line.split()[1]) for line in process if line.startswith(("VmRSS:", "VmHWM:"))}
            return JSONResponse({"stack": os.environ["BENCHMARK_STACK"], "first": os.environ["BENCHMARK_NODE_A"],
                                 "alternateAz": os.environ["BENCHMARK_NODE_C"], "trace": trace, "memoryKiB": memory})
        if path not in BASIC_READS and not SCOPED_READ.fullmatch(path):
            return JSONResponse({"detail": "not a benchmark route"}, status_code=404)
        started = monotonic()
        response = await call_next(request)
        add("api", request.method + " " + path, started, status=response.status_code)
        response.headers["Server-Timing"] = f"app;dur={(monotonic() - started) * 1000:.1f}"
        return response

    with patch.object(BaseClient, "_make_api_call", allowed_aws), patch.object(UnixQuery, "get_json", measured_unix):
        uvicorn.run(app, host="0.0.0.0", port=8001, lifespan="off", access_log=False)


if __name__ == "__main__":
    run()
