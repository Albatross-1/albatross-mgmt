import json  # 수집 상태에 필요한 json 모듈을 불러온다
import math  # 수집 상태에 필요한 math 모듈을 불러온다
import re  # 수집 상태에 필요한 re 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from ipaddress import IPv4Address  # ipaddress에서 IPv4Address을 가져온다

from .inventory import Instance  # inventory에서 Instance를 가져온다
from .metrics import (  # metrics 모듈에서 수집 상태에 필요한 이름을 가져온다
    HISTORY_SECONDS, MAX_HEALTH_AGE_SECONDS, STEP_SECONDS, MetricSeries,  # 이력 초를 관련 항목에 포함한다
    MetricsSnapshot, Point, ServiceObservation, fresh_metric, query_prometheus,  # 지표 목록 스냅샷을 관련 항목에 포함한다
)  # 수집 상태의 인수 구성을 마친다
from .prometheus_ssm import UnixQuery  # prometheus_ssm에서 UnixQuery를 가져온다

MONITOR_SERVICES = {  # 수집 상태의 MONITOR_SERVICES을 정한다
    "prometheus": ("Prometheus", 9090),  # prometheus 항목에 대응하는 값을 지정한다
    "grafana": ("Grafana", 3000),  # grafana 항목에 대응하는 값을 지정한다
    "loki": ("Loki", 3100),  # Loki 항목에 대응하는 값을 지정한다
}  # 수집 상태의 처리 범위를 닫는다
PROCESS_METRICS = {  # 수집 상태의 프로세스 지표 목록을 정한다
    "process_resident_memory_bytes": ("상주 메모리", "bytes"),  # process_resident_memory_bytes 항목에 대응하는 값을 지정한다
    "scrape_samples_scraped": ("수집 표본", "개"),  # scrape_samples_scraped 값에 표시할 문구를 연결한다
}  # 수집 상태의 처리 범위를 닫는다


def monitor_endpoints(node: Instance) -> dict[str, str]:  # 수집 상태의 monitor_endpoints 결과를 dict[str, str] 형식으로 반환한다
    address = IPv4Address(node.private_ip)  # IPv4Address 호출 결과를 주소 값으로 사용한다
    return {job: f"{address}:{port}" for job, (_, port) in MONITOR_SERVICES.items()}  # 수집 상태 처리 결과를 호출부에 반환한다


def monitor_selector(endpoints: dict[str, str]) -> str:  # 수집 상태의 monitor_selector 결과를 str 형식으로 반환한다
    jobs = json.dumps("|".join(endpoints))  # 작업 목록을 JSON 문자열로 직렬화한다
    addresses = json.dumps("|".join(re.escape(address) for address in endpoints.values()))  # 주소 목록을 JSON 문자열로 직렬화한다
    return f"job=~{jobs},instance=~{addresses}"  # 수집 상태 처리 결과를 호출부에 반환한다


def monitor_service_health(endpoint: UnixQuery, node: Instance) -> list[ServiceObservation]:  # 수집 상태의 monitor_service_health 결과를 list[ServiceObservation] 형식으로 반환한다
    endpoints = monitor_endpoints(node)  # monitor_endpoints 호출 결과를 endpoints 값으로 사용한다
    query = fresh_metric(f"up{{{monitor_selector(endpoints)}}}")  # fresh_metric 호출 결과를 조회 값으로 사용한다
    results = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": 20})  # query_prometheus 호출 결과를 결과 목록 값으로 사용한다
    states: dict[str, set[float]] = {}  # states 항목을 모을 빈 공간을 준비한다
    for entry in results:  # 수집 상태에서 항목을 하나씩 처리한다
        labels = entry["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
        job = labels.get("job")  # 작업을 읽고 키가 없을 때의 처리를 정한다
        if job in endpoints and endpoints[job] == labels.get("instance"):  # 인스턴스 값이 비교 기준과 일치하는지 확인한다
            states.setdefault(job, set()).add(float(entry["value"][1]))  # 수집 상태에서 setdefault을 호출한다
    if not states:  # states 조건이 성립하지 않는 경우를 처리한다
        return []  # 수집 상태 처리 결과를 호출부에 반환한다
    return [  # 수집 상태 처리 결과를 호출부에 반환한다
        ServiceObservation(node_id=node.id, name=name,  # 수집 상태에서 ServiceObservation을 호출한다
                           state="healthy" if states.get(job) == {1} else "unhealthy" if states.get(job) == {0} else "unknown")  # 정상 응답 항목을 읽어 상태 값으로 사용한다
        for job, (name, _) in MONITOR_SERVICES.items()  # 수집 상태에서 job, (name, _)를 하나씩 처리한다
    ]  # monitor_service_health의 값 구성을 마친다


def monitor_process_metrics(endpoint: UnixQuery, node: Instance) -> MetricsSnapshot:  # 수집 상태의 monitor_process_metrics 결과를 MetricsSnapshot 형식으로 반환한다
    endpoints = monitor_endpoints(node)  # monitor_endpoints 호출 결과를 endpoints 값으로 사용한다
    end = int(datetime.now(UTC).timestamp())  # 현재 시점을 종료 값으로 기록한다
    start = end - HISTORY_SECONDS  # 수집 상태의 시작을 정한다
    names = json.dumps("|".join(PROCESS_METRICS))  # 이름 목록을 JSON 문자열로 직렬화한다
    query = f'last_over_time({{__name__=~{names},{monitor_selector(endpoints)}}}[{MAX_HEALTH_AGE_SECONDS}s])'  # 조회를 현재 값에 맞춰 구성한다
    results = query_prometheus(endpoint, "query_range", "matrix", {  # query_prometheus 호출 결과를 결과 목록 값으로 사용한다
        "query": query, "start": start, "end": end, "step": STEP_SECONDS, "limit": 20,  # 조회 항목에 대응하는 값을 지정한다
    })  # monitor_process_metrics의 처리 범위를 닫는다
    readings: dict[tuple[str, str], list[dict]] = {}  # readings 항목을 모을 빈 공간을 준비한다
    for entry in results:  # 수집 상태에서 항목을 하나씩 처리한다
        labels = entry["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
        job, metric = labels.get("job"), labels.get("__name__")  # 작업, 지표를 결과에서 나누어 받는다
        if job in endpoints and endpoints[job] == labels.get("instance") and metric in PROCESS_METRICS:  # 인스턴스 값이 비교 기준과 일치하는지 확인한다
            readings.setdefault((job, metric), []).append(entry)  # 수집 상태에서 setdefault을 호출한다
    series = []  # series 항목을 모을 빈 공간을 준비한다
    for (job, metric), entries in sorted(readings.items()):  # 수집 상태에서 (job, metric), entries을 하나씩 처리한다
        if len(entries) != 1:  # 수집 상태에서 항목 수가 허용 범위에 있는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        values = {}  # 값 목록 항목을 모을 빈 공간을 준비한다
        for seconds, raw in entries[0]["values"]:  # 수집 상태에서 seconds, raw를 하나씩 처리한다
            value = float(raw)  # 수집 상태의 값을 정한다
            if math.isfinite(value) and value >= 0:  # math.isfinite 조건에 따라 수집 상태 처리를 나눈다
                values[round(float(seconds) * 1000)] = value  # 수집 상태에서 열 순서에 맞춰 저장할 값을 바인딩한다
        points = [Point(at=step * 1000, value=values.get(step * 1000)) for step in range(start, end + 1, STEP_SECONDS)]  # 측정값 목록 값을 결정할 조건을 비교한다
        label, unit = PROCESS_METRICS[metric]  # 라벨, unit을 결과에서 나누어 받는다
        series.append(MetricSeries(id=f"{job}.{metric}", name=f"{MONITOR_SERVICES[job][0]} · {label}",  # series에 항목을 추가한다
                                   labels={"job": job, "__name__": metric}, unit=unit,  # 수집 상태의 라벨 목록을 정한다
                                   latest=points[-1].value, points=points, panel="samples"))  # 수집 상태의 최근을 정한다
    return MetricsSnapshot(collected_at=datetime.fromtimestamp(end, UTC), series=[], process_series=series)  # MetricsSnapshot 호출 결과를 반환한다
