"""Check the lab's own recovery policy and read its evidence. No AWS mutations."""  # 자체 복구 관측의 용도와 사용 조건을 설명한다

import json  # 자체 복구 관측에 필요한 json 모듈을 불러온다
import math  # 자체 복구 관측에 필요한 math 모듈을 불러온다
import os  # 자체 복구 관측에 필요한 os 모듈을 불러온다
import re  # 자체 복구 관측에 필요한 re 모듈을 불러온다
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다

from .failover_demo_policy import DemoUnavailable  # failover_demo_policy에서 DemoUnavailable를 가져온다
from .failover_demo_state import DemoRun  # failover_demo_state에서 DemoRun을 가져온다
from .metrics import fresh_metric, query_prometheus  # metrics에서 fresh_metric, query_prometheus을 가져온다
from .prometheus_ssm import PrometheusRoutes, indexed_stacks  # prometheus_ssm에서 PrometheusRoutes, indexed_stacks을 가져온다


def monitor_ids(inventory) -> dict[str, str]:  # 자체 복구 관측의 monitor_ids 결과를 dict[str, str] 형식으로 반환한다
    nodes = [monitor for monitor in inventory.instances if monitor.role == "monitoring"]  # 노드 목록 값을 결정할 조건을 비교한다
    # A stopped partner must not turn a legacy pair into a single-monitor deployment.
    if any(monitor.state != "running" for monitor in nodes):  # 자체 복구 관측에서 항목 중 하나라도 조건을 만족하는지 확인한다
        return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    result = {monitor.availability_zone: monitor.id for monitor in nodes if monitor.availability_zone}  # 결과 값을 결정할 조건을 비교한다
    return result if len(nodes) == len(result) else {}  # 자체 복구 관측의 조건 충족 여부를 반환한다


def recovery_samples(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str],  # 스택 ID, 리전을 받아 자체 복구 관측의 recovery_samples 작업을 처리한다
                     *, before_stop: bool, auto_flag: bool = False) -> dict[str, float]:  # before_stop을 recovery_samples 처리에 사용한다
    directory = os.getenv("MGMT_PROMETHEUS_SSM_DIR", "").strip()  # 디렉터리를 MGMT_PROMETHEUS_SSM_DIR에서 읽는다
    if not directory:  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    root = Path(directory)  # Path 호출 결과를 루트 값으로 사용한다
    stacks = indexed_stacks(root)  # indexed_stacks 호출 결과를 스택 목록 값으로 사용한다
    routes = PrometheusRoutes(root, stack_id, region, vpc_id, stacks)  # PrometheusRoutes 호출 결과를 경로 목록 값으로 사용한다
    # Do not silently fall back to one side if EC2 discovery loses a monitor.
    if before_stop and len(monitors) == 1:  # before_stop 값이 비교 기준과 일치하는지 확인한다
        stack = (stacks or {}).get(stack_id)  # 스택 값을 결정할 조건을 비교한다
        if isinstance(stack, dict) and isinstance(stack.get("zones"), dict) and len(stack["zones"]) > 1:  # 자체 복구 관측 값의 자료형을 검사한다
            return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    metric = "albatross_recovery_ready" if before_stop else "albatross_recovery_start_seconds"  # 조건에 맞춰 지표를 선택한다
    if auto_flag:  # auto_flag 조건에 따라 자체 복구 관측 처리를 나눈다
        metric = "albatross_instance_auto_recover"  # 자체 복구 관측의 지표를 정한다
    selector = f'{metric}{{job="recovery",instance_id={json.dumps(target)}}}'  # 선택자를 JSON 문자열로 직렬화한다
    query = (fresh_metric(selector) + ' and on(job,instance) (up{job="recovery"} == 1)'  # 조회 값을 결정할 조건을 비교한다
             ' and on(job,instance) (albatross_collect_success{job="recovery"} == 1)'  # 자체 복구 관측 값과 기대값을 비교한다
             ' and on(job,instance) (time() - albatross_collect_timestamp_seconds{job="recovery"} < 60)')  # 작업 조건에 맞는 행을 가려낸다

    def sample(az):  # 가용 영역을 받아 자체 복구 관측의 sample 작업을 처리한다
        try:  # 자체 복구 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            _, endpoint = routes.zone(az, monitor_ids={monitors[az]})  # _, 엔드포인트를 결과에서 나누어 받는다
            if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
                return None  # 자체 복구 관측 결과가 없음을 반환한다
            (row,) = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": 2})  # 행을 sample 처리에 사용한다
            labels = row["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
            if labels.get("instance_id") != target or labels.get("job") != "recovery":  # 인스턴스 ID 값이 비교 기준과 일치하는지 확인한다
                return None  # 자체 복구 관측 결과가 없음을 반환한다
            value = float(row["value"][1])  # 자체 복구 관측의 값을 정한다
            return value if math.isfinite(value) else None  # 자체 복구 관측 처리 결과를 호출부에 반환한다
        except (OSError, TypeError, ValueError, LookupError, AttributeError):  # 자체 복구 관측에서 OSError, TypeError, ValueError을 받아 처리한다
            return None  # 자체 복구 관측 결과가 없음을 반환한다

    with ThreadPoolExecutor(max_workers=2) as pool:  # 자체 복구 관측 처리 후 자원을 정리할 수 있게 범위를 정한다
        return {az: value for az, value in zip(monitors, pool.map(sample, monitors)) if value is not None}  # 자체 복구 관측 처리 결과를 호출부에 반환한다


def _require_monitor_layout(region: str, target: str, monitors: dict[str, str]):  # 리전, 대상을 받아 자체 복구 관측의 _require_monitor_layout 작업을 처리한다
    if not monitors:  # monitors 조건이 성립하지 않는 경우를 처리한다
        raise DemoUnavailable("모니터링 서버가 모두 실행 중인지, 가용 영역이 서로 다른지 확인하세요.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다
    if target in monitors.values():  # 대상 조건에 따라 자체 복구 관측 처리를 나눈다
        raise DemoUnavailable("모니터링 서버는 중지 시연 대상이 될 수 없습니다.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다
    if len(monitors) == 1:  # 자체 복구 관측에서 항목 수가 허용 범위에 있는지 확인한다
        return  # 자체 복구 관측 처리를 여기서 끝낸다
    if (monitors.keys() != {region + "a", region + "c"} or len(set(monitors.values())) != 2  # monitors.keys 값이 비교 기준과 일치하는지 확인한다
            or not all(re.fullmatch(r"i-[0-9a-f]{8}(?:[0-9a-f]{9})?", node) for node in monitors.values())):  # 앞 조건이 거짓이면 이 조건도 검사한다
        raise DemoUnavailable("모니터링 서버 한 대 또는 A·C 가용 영역에 각각 한 대씩 있는 구성에서 시연할 수 있습니다.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다


def require_monitors(stack_id: str, region: str, vpc_id: str, target: str, monitors: dict[str, str]):  # 스택 ID, 리전을 받아 자체 복구 관측의 require_monitors 작업을 처리한다
    _require_monitor_layout(region, target, monitors)  # 자체 복구 관측에서 _require_monitor_layout을 호출한다
    samples = recovery_samples(stack_id, region, vpc_id, target, monitors, before_stop=True)  # recovery_samples 호출 결과를 측정값 목록 값으로 사용한다
    if samples.keys() != monitors.keys():  # samples.keys 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("모니터링 서버에서 최신 복구 지표를 확인할 수 없습니다. 모니터링 서버의 recovery.py 버전과 Prometheus 연결을 확인하세요.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다
    if not all(value == 1 for value in samples.values()):  # 자체 복구 관측에서 조건을 어긴 항목이 있는지 확인한다
        raise DemoUnavailable("EC2 자동 복구가 준비되지 않았습니다. Grafana의 InstanceStopped 규칙과 복구 대기 시간·시간당 횟수 제한을 확인하세요.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다


def require_manual_monitors(stack_id, region, vpc_id, target, monitors):  # 스택 ID, 리전을 받아 자체 복구 관측의 require_manual_monitors 작업을 처리한다
    _require_monitor_layout(region, target, monitors)  # 자체 복구 관측에서 _require_monitor_layout을 호출한다
    samples = recovery_samples(stack_id, region, vpc_id, target, monitors, before_stop=True, auto_flag=True)  # recovery_samples 호출 결과를 측정값 목록 값으로 사용한다
    if samples.keys() != monitors.keys() or any(value != 0 for value in samples.values()):  # samples.keys 값이 비교 기준과 일치하는지 확인한다
        raise DemoUnavailable("모니터링 서버에서 수동 모드 반영을 기다리는 중입니다. 잠시 후 다시 확인하세요.")  # 자체 복구 관측에서 DemoUnavailable를 호출부에 전달한다


def monitor_start(run: DemoRun, region: str, now: datetime) -> dict:  # 자체 복구 관측의 monitor_start 결과를 dict 형식으로 반환한다
    if run.kind != "ec2" or not run.outage_at or not run.monitors or run.monitor_start_at:  # run.kind 값이 비교 기준과 일치하는지 확인한다
        return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    samples = recovery_samples(run.stack_id, region, run.vpc_id, run.target.id, run.monitors, before_stop=False)  # recovery_samples 호출 결과를 측정값 목록 값으로 사용한다
    for az, ts in sorted(samples.items(), key=lambda item: item[1]):  # 자체 복구 관측에서 az, ts을 하나씩 처리한다
        if run.outage_at.timestamp() < ts <= (run.ec2_running_at or now).timestamp() and ts <= now.timestamp():  # run.outage_at.timestamp 조건에 따라 자체 복구 관측 처리를 나눈다
            return {"monitor_start_at": datetime.fromtimestamp(ts, UTC), "monitor_zone": az}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다


def service_result(invocation: dict, run: DemoRun, now: datetime) -> dict:  # 자체 복구 관측의 service_result 결과를 dict 형식으로 반환한다
    """SSM success alone is not evidence of a process exiting or systemd restarting it."""  # 자체 복구 관측의 용도와 사용 조건을 설명한다
    if invocation.get("Status") != "Success" or invocation.get("ResponseCode") != 0:  # 상태 값이 비교 기준과 일치하는지 확인한다
        return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
    try:  # 자체 복구 관측 작업 중 발생할 예외를 이 범위에서 처리한다
        body = json.loads(invocation.get("StandardOutputContent", ""))  # JSON을 해석해 본문을 얻는다
        terminated_at = body["terminated_at"]  # 지정한 위치에서 terminated_at을 읽는다
        if type(terminated_at) not in (int, float) or not run.started_at.timestamp() <= terminated_at <= now.timestamp():  # 자료형 조건이 성립하지 않는 경우를 처리한다
            return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
        evidence = {"outage_at": datetime.fromtimestamp(terminated_at, UTC)}  # 자체 복구 관측의 판정 근거를 정한다
        restarted_at = body.get("systemd_restart_at")  # systemd_restart_at 항목을 읽어 restarted_at 값으로 사용한다
        if run.workload != "db" and type(restarted_at) in (int, float) and terminated_at < restarted_at <= now.timestamp():  # run.workload 값이 비교 기준과 일치하는지 확인한다
            evidence["systemd_restart_at"] = datetime.fromtimestamp(restarted_at, UTC)  # 판정 근거에 키별 값을 기록한다
        return evidence  # 판정 근거를 호출부에 반환한다
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):  # 자체 복구 관측에서 TypeError, ValueError, KeyError을 받아 처리한다
        return {}  # 자체 복구 관측 처리 결과를 호출부에 반환한다
