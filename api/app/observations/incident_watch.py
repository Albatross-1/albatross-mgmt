"""Read-only AWS observer. It has no dependency on a browser or a successful recovery."""  # 장애 관측의 용도와 사용 조건을 설명한다
import asyncio  # 장애 관측에 필요한 asyncio 모듈을 불러온다
import json  # 장애 관측에 필요한 json 모듈을 불러온다
import logging  # 장애 관측에 필요한 logging 모듈을 불러온다
import math  # 장애 관측에 필요한 math 모듈을 불러온다
from collections import defaultdict  # collections에서 defaultdict을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다

from fastapi import APIRouter, Response  # fastapi에서 APIRouter, Response를 가져온다

from ..aws_clients import aws_client  # aws_clients에서 aws_client을 가져온다
from ..core.http import error, mode, no_cache  # core.http에서 error 등 3개 이름을 가져온다
from ..inventory import Instance, collect_instance_status, describe_vpc, find_vpc, tag  # inventory에서 Instance 등 5개 이름을 가져온다
from ..metrics import MAX_HEALTH_AGE_SECONDS, local_labels, matches_labels, query_prometheus  # metrics에서 MAX_HEALTH_AGE_SECONDS 등 4개 이름을 가져온다
from ..monitoring_metrics import MONITOR_SERVICES, monitor_endpoints, monitor_selector  # monitoring_metrics에서 MONITOR_SERVICES 등 3개 이름을 가져온다
from ..stack_registration import hidden_stack_ids  # stack_registration에서 hidden_stack_ids을 가져온다
from ..stack_state import api_roots, web_state_scope  # stack_state에서 api_roots, web_state_scope를 가져온다
from ..stacks import StackId, VpcId, load_stack_registry, selected_stack, web_registry_path  # stacks에서 StackId 등 5개 이름을 가져온다
from .az_scope import bind_monitoring  # az_scope에서 bind_monitoring을 가져온다
from .incident_rules import SERVICES, Reading, Sample, ec2_reading  # incident_rules에서 SERVICES 등 4개 이름을 가져온다
from .incident_store import IncidentLog  # incident_store에서 IncidentLog을 가져온다
from .settings import monitoring_directory, prometheus_labels  # settings에서 monitoring_directory, prometheus_labels을 가져온다

router = APIRouter()  # 장애 관측 요청을 묶을 라우터를 만든다
logger = logging.getLogger(__name__)  # 모듈 이름으로 장애 관측 로그를 구분한다
POLL_SECONDS = 15  # 장애 관측의 POLL_SECONDS을 정한다


@router.get("/api/stacks/{stack_id}/observed-incidents")  # 장애 관측의 GET 요청을 아래 함수에 연결한다
def history(stack_id: StackId, response: Response, vpc_id: VpcId | None = None):  # 장애 관측에서 observed-incidents 경로의 GET 요청을 처리한다
    no_cache(response)  # 장애 관측에서 no_cache를 호출한다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if mode() != "prod" or not stack or stack.legacy:  # 실행 모드 값이 비교 기준과 일치하는지 확인한다
        raise error(404, "OBSERVATIONS_UNAVAILABLE", "등록된 운영 스택에서 조회하세요.")  # 장애 관측 처리를 중단하고 OBSERVATIONS_UNAVAILABLE 오류를 알린다
    return IncidentLog().history(stack, vpc_id)  # IncidentLog 호출 결과를 반환한다


def resolve_scope(stack):  # 장애 관측에서 범위를 확인한다
    # A new web stack has no fixed VPC ID. Re-read the actual state on each poll.
    if not stack.vpc_id and stack.terraform_lineage:  # 장애 관측의 VPC 식별자 조건을 검사한다
        registry = web_registry_path()  # web_registry_path 호출 결과를 등록 정보 값으로 사용한다
        if registry is None:  # 등록 정보 값이 있는지 확인한다
            return None  # 장애 관측 결과가 없음을 반환한다
        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            binding = web_state_scope(stack.model_dump(mode="json"), api_roots(registry))  # web_state_scope 호출 결과를 binding 값으로 사용한다
        except (KeyError, OSError, TypeError, ValueError):  # 장애 관측에서 KeyError, OSError, TypeError을 받아 처리한다
            return None  # Empty or unbound state is not evidence of an outage.  # 장애 관측 처리 결과를 호출부에 반환한다
        stack = stack.model_copy(update={"vpc_id": binding.vpc_id, "vpc_owner": binding.account})  # model_copy 호출 결과를 스택 값으로 사용한다
    client = aws_client("ec2", stack.region)  # aws_client 호출 결과를 클라이언트 값으로 사용한다
    vpc_id = stack.vpc_id  # 장애 관측의 VPC ID를 정한다
    if not vpc_id:  # 장애 관측의 VPC 식별자 조건을 검사한다
        vpc = find_vpc(client, stack.project)  # find_vpc 호출 결과를 VPC 값으로 사용한다
        if not vpc:  # VPC 조건이 성립하지 않는 경우를 처리한다
            return None  # 장애 관측 결과가 없음을 반환한다
        vpc_id = vpc.id  # 장애 관측의 VPC ID를 정한다
    vpc = describe_vpc(client, vpc_id)  # describe_vpc 호출 결과를 VPC 값으로 사용한다
    if not vpc or not vpc.get("OwnerId") or (stack.vpc_owner and vpc["OwnerId"] != stack.vpc_owner):  # 소유자 ID 값이 비교 기준과 일치하는지 확인한다
        return None  # 장애 관측 결과가 없음을 반환한다
    return client, stack.model_copy(update={"vpc_id": vpc_id, "vpc_owner": vpc["OwnerId"]})  # 장애 관측 처리 결과를 호출부에 반환한다


def instances(client, stack, known):  # 클라이언트, 스택을 받아 장애 관측의 instances 작업을 처리한다
    def fetch(filters):  # filters을 받아 장애 관측의 fetch 작업을 처리한다
        for page in client.get_paginator("describe_instances").paginate(Filters=filters):  # 장애 관측에서 페이지를 하나씩 처리한다
            for reservation in page["Reservations"]:  # 장애 관측에서 reservation을 하나씩 처리한다
                if reservation["OwnerId"] != stack.vpc_owner:  # 소유자 ID 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                for raw in reservation["Instances"]:  # 장애 관측에서 원본 값을 하나씩 처리한다
                    ident = raw["InstanceId"]  # 지정한 위치에서 ident을 읽는다
                    if raw.get("VpcId") != stack.vpc_id:  # 장애 관측의 VPC 식별자 조건을 검사한다
                        # EC2 can drop networking metadata during termination.
                        if (raw.get("VpcId") or ident not in known  # VPC ID 조건이 성립하지 않는 경우를 처리한다
                                or raw["State"]["Name"] not in {"shutting-down", "terminated"}):  # 앞 조건이 거짓이면 이 조건도 검사한다
                            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                    old = known.get(ident)  # get 호출 결과를 이전 값으로 사용한다
                    yield Instance(id=ident, name=tag(raw, "Name") or (old and old.name),  # 장애 관측 결과를 하나씩 넘기고 다음 호출을 기다린다
                                   role=tag(raw, "Role") or (old and old.role),  # 역할 값을 결정할 조건을 비교한다
                                   availability_zone=raw.get("Placement", {}).get("AvailabilityZone") or  # Placement 항목을 읽어 가용 영역 값으로 사용한다
                                   (old and old.availability_zone), instance_type=raw.get("InstanceType", ""),  # 이전을 fetch 처리에 사용한다
                                   private_ip=raw.get("PrivateIpAddress"), subnet_id=raw.get("SubnetId"),  # 사설 IP 주소 항목을 읽어 사설 IP 값으로 사용한다
                                   state=raw["State"]["Name"])  # 장애 관측의 상태를 정한다

    found = {instance.id: instance for instance in fetch([{"Name": "vpc-id", "Values": [stack.vpc_id]}])}  # found 값을 결정할 조건을 비교한다
    missing = sorted(known.keys() - found.keys())  # sorted 호출 결과를 누락된 값으로 사용한다
    for offset in range(0, len(missing), 100):  # 장애 관측에서 시작 위치를 하나씩 처리한다
        ids = missing[offset:offset+100]  # 지정한 위치에서 ID 목록을 읽는다
        for node in fetch([{"Name": "instance-id", "Values": ids}]):  # 장애 관측에서 노드를 하나씩 처리한다
            if node.id in ids:  # node.id 조건에 따라 장애 관측 처리를 나눈다
                found[node.id] = node  # found에 키별 값을 기록한다
        for ident in ids:  # 장애 관측에서 ident을 하나씩 처리한다
            found.setdefault(ident, known[ident].model_copy(update={"state": "missing", "aws_status_checks": None}))  # 장애 관측에서 setdefault을 호출한다
    return list(found.values())  # list 호출 결과를 반환한다


def recent_percentage_samples(row, now):  # 최근 120초의 유효한 백분율 표본만 반환한다
    for stamp, raw in row["values"]:  # 장애 관측에서 stamp, raw를 하나씩 처리한다
        value = float(raw)  # 장애 관측의 값을 정한다
        if math.isfinite(value) and now - 120 <= stamp <= now and 0 <= value <= 100:  # math.isfinite 조건에 따라 장애 관측 처리를 나눈다
            yield stamp, value  # 장애 관측 결과를 하나씩 넘기고 다음 호출을 기다린다


def add_workload_data(monitor, az, samples, rows, now):  # 장애 관측에서 워크로드 데이터를 추가한다
    # The whole AZ comes from one range selector. Deduplicate actual scrape times,
    # not the timestamps at which the management console happened to read them.
    series = defaultdict(lambda: defaultdict(set))  # defaultdict 호출 결과를 series 값으로 사용한다
    for row in rows:  # 장애 관측에서 행을 하나씩 처리한다
        labels = row["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
        ident = labels.get(monitor.node_label)  # get 호출 결과를 ident 값으로 사용한다
        if ident not in samples or not matches_labels(labels, monitor.project_label, monitor.project, az):  # ident 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        sample = samples[ident]  # 지정한 위치에서 측정값을 읽는다
        if sample.node.availability_zone != az:  # sample.node.availability_zone 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        metric = labels.get("__name__")  # 이름 항목을 읽어 지표 값으로 사용한다
        if metric in {"cpu_usage_active", "cpu_usage_idle"} and labels.get("cpu") != "cpu-total":  # CPU 사용량 활성 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if metric == "service_health" and labels.get("service") != SERVICES.get(sample.node.role):  # 서비스 상태 검사 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        for stamp, value in recent_percentage_samples(row, now):  # 장애 관측에서 stamp, value를 하나씩 처리한다
            series[ident, metric][stamp].add(value)  # series을 add_workload_data 처리에 사용한다

    for ident, sample in samples.items():  # 장애 관측에서 ident, sample를 하나씩 처리한다
        for metric, key in (("cpu_usage_active", "cpu"), ("cpu_usage_idle", "cpu"), ("mem_used_percent", "memory")):  # 장애 관측에서 metric, key를 하나씩 처리한다
            if sample.load.get(key):  # sample.load.get 조건에 따라 장애 관측 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            sample.load[key] = [(stamp, 100 - next(iter(readings)) if metric == "cpu_usage_idle" else next(iter(readings)))  # 장애 관측 값과 기대값을 비교한다
                                for stamp, readings in series[ident, metric].items() if len(readings) == 1]  # 장애 관측에서 stamp, readings을 하나씩 처리한다
        for metric, signal in (("up", "Telegraf"), ("service_health", SERVICES.get(sample.node.role))):  # 장애 관측에서 metric, signal을 하나씩 처리한다
            if not signal:  # 신호 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            for stamp, values in series[ident, metric].items():  # 장애 관측에서 stamp, values을 하나씩 처리한다
                if values not in ({1}, {0}) or now - stamp > MAX_HEALTH_AGE_SECONDS:  # 값 목록 조건이 성립하지 않는 경우를 처리한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if metric != "up" and series[ident, "up"].get(stamp) != {1}:  # up 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                healthy = values == {1}  # 정상 응답 값을 결정할 조건을 비교한다
                code = ("up" if healthy else "down") if metric == "service_health" else (  # 코드 값을 결정할 조건을 비교한다
                    "scrape_ok" if healthy else "scrape_failed")  # scrape_ok을 add_workload_data 처리에 사용한다
                sample.readings.setdefault(signal, []).append(Reading(stamp, code, "Telegraf", healthy))  # 장애 관측에서 setdefault을 호출한다


def observe_monitor(monitor, sample, now):  # 장애 관측에서 monitor을 관측한다
    node = sample.node  # 장애 관측의 노드를 정한다
    _, endpoint = monitor.routes.zone(node.availability_zone, monitor_ids={node.id})  # _, 엔드포인트를 결과에서 나누어 받는다
    rows = []  # 조회한 행 항목을 모을 빈 공간을 준비한다
    if endpoint and node.private_ip:  # 엔드포인트 조건에 따라 장애 관측 처리를 나눈다
        targets = monitor_endpoints(node)  # monitor_endpoints 호출 결과를 대상 목록 값으로 사용한다
        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            rows = query_prometheus(endpoint, "query", "matrix",  # query_prometheus 호출 결과를 조회한 행 값으로 사용한다
                                    {"query": "up{" + monitor_selector(targets) + "}[45s]", "limit": 20})  # 조회를 observe_monitor 처리에 사용한다
        except (TypeError, ValueError, LookupError, OSError):  # 장애 관측에서 TypeError, ValueError, LookupError을 받아 처리한다
            rows = []  # 조회한 행 항목을 모을 빈 공간을 준비한다
        for row in rows:  # 장애 관측에서 행을 하나씩 처리한다
            labels = row["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
            job = labels.get("job")  # 작업을 읽고 키가 없을 때의 처리를 정한다
            if job not in targets or labels.get("instance") != targets[job]:  # 인스턴스 값이 비교 기준과 일치하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            signal = MONITOR_SERVICES[job][0]  # 장애 관측의 신호를 정한다
            for stamp, value in recent_percentage_samples(row, now):  # 장애 관측에서 stamp, value를 하나씩 처리한다
                if value in (0, 1):  # 값 조건에 따라 장애 관측 처리를 나눈다
                    sample.readings.setdefault(signal, []).append(  # 장애 관측에서 setdefault을 호출한다
                        Reading(stamp, "scrape_ok" if value else "scrape_failed", "Prometheus", value == 1))  # 장애 관측에서 Reading을 호출한다
    reachable = bool(sample.readings.keys() & {name for name, _ in MONITOR_SERVICES.values()})  # reachable 값을 결정할 조건을 비교한다
    sample.readings["monitor_link"] = [Reading(now, "link_ok" if reachable else "link_down", "SSM", reachable)]  # sample.readings에 키별 값을 기록한다


def telemetry(directory, stack, samples, now):  # 디렉터리, 스택을 받아 장애 관측의 telemetry 작업을 처리한다
    monitor = bind_monitoring(directory, stack, stack.vpc_id, [sample.node for sample in samples.values()],  # monitor 값을 결정할 조건을 비교한다
                              *prometheus_labels(stack))  # prometheus_labels을 telemetry 처리에 사용한다
    zones = defaultdict(dict)  # defaultdict 호출 결과를 영역 목록 값으로 사용한다
    for sample in samples.values():  # 장애 관측에서 측정값을 하나씩 처리한다
        node = sample.node  # 장애 관측의 노드를 정한다
        if node.role == "monitoring" and node.availability_zone and node.state == "running":  # node.role 값이 비교 기준과 일치하는지 확인한다
            observe_monitor(monitor, sample, now)  # 장애 관측에서 observe_monitor을 호출한다
        elif node.role in SERVICES and monitor.outside_scope(node) is None:  # node.role 값이 있는지 확인한다
            zones[node.availability_zone][node.id] = sample  # 영역 목록에 키별 값을 기록한다
    for az, group in zones.items():  # 장애 관측에서 az, group을 하나씩 처리한다
        _, endpoint = monitor.routes.zone(az, monitor_ids=monitor.monitor_ids(az))  # _, 엔드포인트를 결과에서 나누어 받는다
        if not endpoint:  # 엔드포인트 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        names = "up|service_health|cpu_usage_active|cpu_usage_idle|mem_used_percent"  # 장애 관측의 이름 목록을 정한다
        selector = (f'{{__name__=~"{names}",cpu=~"cpu-total|",{monitor.node_label}=~{json.dumps("|".join(group))},'  # 선택자를 JSON 문자열로 직렬화한다
                    f'{local_labels(monitor.project_label, monitor.project, az)}}}[120s]')  # 로컬 라벨 목록을 telemetry 처리에 사용한다
        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            rows = query_prometheus(endpoint, "query", "matrix", {"query": selector, "limit": 501})  # query_prometheus 호출 결과를 조회한 행 값으로 사용한다
            if len(rows) <= 500:  # 장애 관측에서 항목 수가 허용 범위에 있는지 확인한다
                add_workload_data(monitor, az, group, rows, now)  # 장애 관측에서 add_workload_data를 호출한다
        except (TypeError, ValueError, LookupError, OSError) as exc:  # 장애 관측에서 TypeError, ValueError, LookupError을 받아 처리한다
            logger.warning("Incident telemetry unavailable in %s (%s)", az, type(exc).__name__)  # 장애 관측 처리 중 확인한 내용을 로그에 남긴다


def poll_stack(registered, store):  # 장애 관측에서 스택을 주기적으로 확인한다
    resolved = resolve_scope(registered)  # resolve_scope 호출 결과를 resolved 값으로 사용한다
    if not resolved:  # resolved 조건이 성립하지 않는 경우를 처리한다
        return  # 장애 관측 처리를 여기서 끝낸다
    client, stack = resolved  # 클라이언트, 스택을 결과에서 나누어 받는다
    nodes = instances(client, stack, store.previous_nodes(stack))  # instances 호출 결과를 노드 목록 값으로 사용한다
    # The state read still proves a stop/termination when checks are unavailable.
    collect_instance_status(client, nodes)  # 장애 관측에서 collect_instance_status을 호출한다
    at = datetime.now(UTC)  # 현재 시점을 시각 값으로 기록한다
    samples = {node.id: Sample(node) for node in nodes}  # 측정값 목록 값을 결정할 조건을 비교한다
    for sample in samples.values():  # 장애 관측에서 측정값을 하나씩 처리한다
        if reading := ec2_reading(sample.node, at.timestamp()):  # reading 조건에 따라 장애 관측 처리를 나눈다
            sample.readings["ec2"] = [reading]  # sample.readings에 키별 값을 기록한다
    directory = monitoring_directory()  # monitoring_directory 호출 결과를 디렉터리 값으로 사용한다
    if directory and samples:  # 디렉터리 조건에 따라 장애 관측 처리를 나눈다
        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            telemetry(directory, stack, samples, at.timestamp())  # 장애 관측에서 telemetry를 호출한다
        except Exception as exc:  # 장애 관측에서 Exception을 받아 처리한다
            logger.warning("Incident metrics unavailable for %s (%s)", stack.stack_id, type(exc).__name__)  # 장애 관측 처리 중 확인한 내용을 로그에 남긴다
    store.save(stack, list(samples.values()), at)  # 장애 관측에서 save를 호출한다


async def observe_incidents():  # 장애 관측에서 사고 목록을 관측한다
    while True:  # 장애 관측의 반복을 계속할 조건을 확인한다
        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
            registry = await asyncio.to_thread(load_stack_registry)  # 비동기 작업을 마친 뒤 등록 정보를 받는다
            if registry and registry.stacks:  # 등록 정보 조건에 따라 장애 관측 처리를 나눈다
                store = await asyncio.to_thread(IncidentLog)  # 비동기 작업을 마친 뒤 저장소를 받는다
                hidden = await asyncio.to_thread(hidden_stack_ids, web_registry_path())  # 비동기 작업을 마친 뒤 hidden을 받는다
                # One slow or unavailable SSM route should not hold up all VPCs.
                capacity = asyncio.Semaphore(4)  # Semaphore 호출 결과를 용량 값으로 사용한다

                async def observe(stack):  # 스택을 받아 장애 관측의 observe 작업을 처리한다
                    async with capacity:  # 장애 관측 처리 후 자원을 정리할 수 있게 범위를 정한다
                        try:  # 장애 관측 작업 중 발생할 예외를 이 범위에서 처리한다
                            await asyncio.to_thread(poll_stack, stack, store)  # 장애 관측에서 to_thread를 호출한다
                        except Exception as exc:  # 장애 관측에서 Exception을 받아 처리한다
                            logger.warning("Incident poll unavailable for %s (%s)", stack.stack_id, type(exc).__name__)  # 장애 관측 처리 중 확인한 내용을 로그에 남긴다

                await asyncio.gather(*(observe(registered_stack) for registered_stack in registry.stacks  # 장애 관측에서 gather을 호출한다
                                       if registered_stack.vpc_mode not in ("pending", "terraform") and registered_stack.stack_id not in hidden))  # VPC 관측 대상 스택만 장애를 추적한다
        except Exception as exc:  # 장애 관측에서 Exception을 받아 처리한다
            logger.warning("Incident observer unavailable (%s)", type(exc).__name__)  # 장애 관측 처리 중 확인한 내용을 로그에 남긴다
        await asyncio.sleep(POLL_SECONDS)  # 장애 관측에서 sleep을 호출한다
