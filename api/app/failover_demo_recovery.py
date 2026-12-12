"""Check the lab's own recovery policy and read its evidence. No AWS mutations."""

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .failover_demo_policy import DemoUnavailable
from .failover_demo_state import DemoRun
from .metrics import fresh_metric, query_prometheus
from .prometheus_ssm import PrometheusRoutes, indexed_stacks


def monitor_ids(inventory) -> dict[str, str]:
    nodes = [n for n in inventory.instances if n.role == "monitoring" and n.state == "running"]
    result = {n.availability_zone: n.id for n in nodes if n.availability_zone}
    return result if len(nodes) == len(result) else {}


def recovery_samples(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str],
                     *, before_stop: bool) -> dict[str, float]:
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
    if not directory:
        return {}
    root = Path(directory)
    routes = PrometheusRoutes(root, stack_id, region, vpc_id, indexed_stacks(root))
    metric = "albatross_recovery_ready" if before_stop else "albatross_recovery_start_seconds"
    selector = f'{metric}{{job="recovery",instance_id={json.dumps(target)}}}'
    query = (fresh_metric(selector) + ' and on(job,instance) (up{job="recovery"} == 1)'
             ' and on(job,instance) (albatross_collect_success{job="recovery"} == 1)'
             ' and on(job,instance) (time() - albatross_collect_timestamp_seconds{job="recovery"} < 60)')

    def sample(az):
        try:
            _, endpoint = routes.zone(az, monitor_ids={monitors[az]})
            if endpoint is None:
                return None
            (row,) = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": 2})
            labels = row["metric"]
            if labels.get("instance_id") != target or labels.get("job") != "recovery":
                return None
            value = float(row["value"][1])
            return value if math.isfinite(value) else None
        except (OSError, TypeError, ValueError, LookupError, AttributeError):
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        return {az: value for az, value in zip(monitors, pool.map(sample, monitors)) if value is not None}


def require_monitors(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str]):
    if len(monitors) != 2 or len(set(monitors.values())) != 2 or target in monitors.values():
        raise DemoUnavailable("선택한 VPC의 서로 다른 두 AZ에 실행 중인 모니터링 서버가 각각 한 대씩 필요합니다.")
    samples = recovery_samples(stack_id, region, vpc_id, target, monitors, before_stop=True)
    if samples.keys() != monitors.keys():
        raise DemoUnavailable("두 AZ에서 최신 복구 지표를 확인할 수 없습니다. 모니터링 서버의 recovery.py 버전과 Prometheus 연결을 확인하세요.")
    if not all(value == 1 for value in samples.values()):
        raise DemoUnavailable("EC2 자동 복구가 준비되지 않았습니다. Grafana의 InstanceStopped 규칙과 복구 대기 시간·시간당 횟수 제한을 확인하세요.")


def monitor_start(run: DemoRun, region: str, now: datetime) -> dict:
    if run.kind != "ec2" or not run.outage_at or not run.monitors or run.monitor_start_at:
        return {}
    samples = recovery_samples(run.stack_id, region, run.vpc_id, run.target.id, run.monitors, before_stop=False)
    for az, ts in sorted(samples.items(), key=lambda item: item[1]):
        if run.outage_at.timestamp() < ts <= (run.ec2_running_at or now).timestamp() and ts <= now.timestamp():
            return {"monitor_start_at": datetime.fromtimestamp(ts, UTC), "monitor_zone": az}
    return {}


def service_result(invocation: dict, run: DemoRun, now: datetime) -> dict:
    """SSM success alone is not evidence of a process exiting or systemd restarting it."""
    if invocation.get("Status") != "Success" or invocation.get("ResponseCode") != 0:
        return {}
    try:
        body = json.loads(invocation.get("StandardOutputContent", ""))
        down = body["terminated_at"]
        if type(down) not in (int, float) or not run.started_at.timestamp() <= down <= now.timestamp():
            return {}
        evidence = {"outage_at": datetime.fromtimestamp(down, UTC)}
        up = body.get("systemd_restart_at")
        if run.workload != "db" and type(up) in (int, float) and down < up <= now.timestamp():
            evidence["systemd_restart_at"] = datetime.fromtimestamp(up, UTC)
        return evidence
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return {}
