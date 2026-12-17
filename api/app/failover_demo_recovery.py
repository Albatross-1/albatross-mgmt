"""Check the lab's own recovery policy and read its evidence. No AWS mutations."""

import json
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from .failover_demo_policy import DemoUnavailable
from .failover_demo_state import DemoRun
from .metrics import fresh_metric, query_prometheus
from .prometheus_ssm import PrometheusRoutes, indexed_stacks


def monitor_ids(inventory) -> dict[str, str]:
    nodes = [monitor for monitor in inventory.instances if monitor.role == "monitoring"]
    # A stopped partner must not turn a legacy pair into a single-monitor deployment.
    if any(monitor.state != "running" for monitor in nodes):
        return {}
    result = {monitor.availability_zone: monitor.id for monitor in nodes if monitor.availability_zone}
    return result if len(nodes) == len(result) else {}


def recovery_samples(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str],
                     *, before_stop: bool, auto_flag: bool = False) -> dict[str, float]:
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()
    if not directory:
        return {}
    root = Path(directory)
    stacks = indexed_stacks(root)
    routes = PrometheusRoutes(root, stack_id, region, vpc_id, stacks)
    # Do not silently fall back to one side if EC2 discovery loses a monitor.
    if before_stop and len(monitors) == 1:
        stack = (stacks or {}).get(stack_id)
        if isinstance(stack, dict) and isinstance(stack.get("zones"), dict) and len(stack["zones"]) > 1:
            return {}
    metric = "albatross_recovery_ready" if before_stop else "albatross_recovery_start_seconds"
    if auto_flag:
        metric = "albatross_instance_auto_recover"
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


def _require_monitor_layout(region: str, target: str, monitors: dict[str, str]):
    if not monitors:
        raise DemoUnavailable("모니터링 서버가 모두 실행 중인지, 가용 영역이 서로 다른지 확인하세요.")
    if target in monitors.values():
        raise DemoUnavailable("모니터링 서버는 중지 시연 대상이 될 수 없습니다.")
    if len(monitors) == 1:
        return
    if (monitors.keys() != {region + "a", region + "c"} or len(set(monitors.values())) != 2
            or not all(re.fullmatch(r"i-[0-9a-f]{8}(?:[0-9a-f]{9})?", node) for node in monitors.values())):
        raise DemoUnavailable("모니터링 서버 한 대 또는 A·C 가용 영역에 각각 한 대씩 있는 구성에서 시연할 수 있습니다.")


def require_monitors(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str]):
    _require_monitor_layout(region, target, monitors)
    samples = recovery_samples(stack_id, region, vpc_id, target, monitors, before_stop=True)
    if samples.keys() != monitors.keys():
        raise DemoUnavailable("모니터링 서버에서 최신 복구 지표를 확인할 수 없습니다. 모니터링 서버의 recovery.py 버전과 Prometheus 연결을 확인하세요.")
    if not all(value == 1 for value in samples.values()):
        raise DemoUnavailable("EC2 자동 복구가 준비되지 않았습니다. Grafana의 InstanceStopped 규칙과 복구 대기 시간·시간당 횟수 제한을 확인하세요.")


def require_manual_monitors(stack_id, region, vpc_id, target, monitors):
    _require_monitor_layout(region, target, monitors)
    samples = recovery_samples(stack_id, region, vpc_id, target, monitors, before_stop=True, auto_flag=True)
    if samples.keys() != monitors.keys() or any(value != 0 for value in samples.values()):
        raise DemoUnavailable("모니터링 서버에서 수동 모드 반영을 기다리는 중입니다. 잠시 후 다시 확인하세요.")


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
        terminated_at = body["terminated_at"]
        if type(terminated_at) not in (int, float) or not run.started_at.timestamp() <= terminated_at <= now.timestamp():
            return {}
        evidence = {"outage_at": datetime.fromtimestamp(terminated_at, UTC)}
        restarted_at = body.get("systemd_restart_at")
        if run.workload != "db" and type(restarted_at) in (int, float) and terminated_at < restarted_at <= now.timestamp():
            evidence["systemd_restart_at"] = datetime.fromtimestamp(restarted_at, UTC)
        return evidence
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        return {}
