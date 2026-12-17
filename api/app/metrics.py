import json  # 서버 지표에 필요한 json 모듈을 불러온다
import logging  # 서버 지표에 필요한 logging 모듈을 불러온다
import math  # 서버 지표에 필요한 math 모듈을 불러온다
import re  # 서버 지표에 필요한 re 모듈을 불러온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from urllib.parse import urlencode  # urllib.parse에서 urlencode를 가져온다
from urllib.request import urlopen  # urllib.request에서 urlopen을 가져온다

from pydantic import BaseModel, Field, TypeAdapter  # pydantic에서 BaseModel 등 3개 이름을 가져온다

from .prometheus_ssm import MonitoringStatus, NodeMonitoringStatus, UnixQuery  # prometheus_ssm에서 MonitoringStatus 등 3개 이름을 가져온다

HISTORY_SECONDS = 900  # 서버 지표의 이력 초를 정한다
STEP_SECONDS = 30  # 서버 지표의 단계 초를 정한다
MAX_SERIES = 200  # 서버 지표의 MAX_SERIES을 정한다
MAX_HEALTH_AGE_SECONDS = 45  # 서버 지표의 MAX_HEALTH_AGE_SECONDS을 정한다
MetricPanel = Literal["trend", "usage", "samples"]  # 지정한 위치에서 지표 패널을 읽는다
CheckKind = Literal["service", "collector"]  # 지정한 위치에서 검사 유형을 읽는다
OverviewKey = Literal["cpu", "memory", "rx", "tx"]  # 지정한 위치에서 OverviewKey를 읽는다
OVERVIEW_UNITS: dict[OverviewKey, str] = {"cpu": "%", "memory": "%", "rx": "B/s", "tx": "B/s"}  # 서버 지표의 OVERVIEW_UNITS을 정한다
OVERVIEW_NAMES = {"cpu": "CPU 사용률", "memory": "메모리 사용률", "rx": "네트워크 수신 속도", "tx": "네트워크 송신 속도"}  # 서버 지표의 OVERVIEW_NAMES을 정한다
PrometheusTarget = str | UnixQuery  # 서버 지표의 PrometheusTarget을 정한다
logger = logging.getLogger(__name__)  # 모듈 이름으로 서버 지표 로그를 구분한다


class MetricDisplay(BaseModel):  # 서버 지표 요청이나 응답에서 MetricDisplay를 검증할 기준을 정한다
    match: dict[str, str] = Field(min_length=1)  # 일치 결과 필드의 허용값과 기본 동작을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    unit: str | None = None  # unit 값이 아직 없음을 나타낸다
    panel: MetricPanel | None = None  # 패널 값이 아직 없음을 나타낸다


display_catalog = TypeAdapter(tuple[MetricDisplay, ...])  # TypeAdapter 호출 결과를 표시 카탈로그 값으로 사용한다


def read_metric_display(path: str) -> tuple[MetricDisplay, ...]:  # 서버 지표에서 지표 표시를 읽는다
    return display_catalog.validate_json(Path(path).read_bytes()) if path else ()  # validate_json 호출 결과를 반환한다


class Point(BaseModel):  # 서버 지표 요청이나 응답에서 Point을 검증할 기준을 정한다
    at: int  # 시각 필드의 자료형을 지정한다
    value: float | None  # 값 필드의 자료형을 지정한다


class MetricSeries(BaseModel):  # 서버 지표 요청이나 응답에서 MetricSeries을 검증할 기준을 정한다
    id: str  # ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    labels: dict[str, str]  # 라벨 목록 필드의 자료형을 지정한다
    unit: str | None  # unit 필드의 자료형을 지정한다
    latest: float | None  # 최근 필드의 자료형을 지정한다
    points: list[Point]  # 측정값 목록 필드의 자료형을 지정한다
    panel: MetricPanel | None = None  # 패널 값이 아직 없음을 나타낸다


class OverviewSeries(BaseModel):  # 서버 지표 요청이나 응답에서 OverviewSeries을 검증할 기준을 정한다
    unit: str  # unit 필드의 자료형을 지정한다
    status: Literal["observed", "missing", "unavailable"]  # 상태 필드의 자료형을 지정한다
    latest: float | None  # 최근 필드의 자료형을 지정한다
    points: list[Point]  # 측정값 목록 필드의 자료형을 지정한다


class MetricsSnapshot(BaseModel):  # 서버 지표 요청이나 응답에서 MetricsSnapshot을 검증할 기준을 정한다
    source: str = "prometheus"  # 서버 지표의 원본을 정한다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    series: list[MetricSeries]  # series 필드의 자료형을 지정한다
    limited: bool = False  # limited를 거짓으로 설정한다
    stack_id: str | None = None  # 스택 ID 값이 아직 없음을 나타낸다
    overview: dict[OverviewKey, OverviewSeries] = Field(default_factory=dict)  # overview 필드의 허용값과 기본 동작을 지정한다
    monitoring: NodeMonitoringStatus | None = None  # 모니터링 값이 아직 없음을 나타낸다
    process_series: list[MetricSeries] | None = None  # process_series 값이 아직 없음을 나타낸다

    def for_stack(self, stack_id: str) -> "MetricsSnapshot":  # 서버 지표의 for_stack 결과를 "MetricsSnapshot" 형식으로 반환한다
        normalized = [MetricSeries(id=f"overview.{key}", name=OVERVIEW_NAMES[key], labels={}, unit=series.unit,  # 서버 지표의 normalized를 정한다
                                   latest=series.latest, points=series.points)  # 서버 지표의 최근을 정한다
                      for key, series in self.overview.items()]  # 서버 지표에서 key, series을 하나씩 처리한다
        return self.model_copy(update={"stack_id": stack_id, "series": [*self.series, *normalized]})  # model_copy 호출 결과를 반환한다


class ServiceObservation(BaseModel):  # 서버 지표 요청이나 응답에서 ServiceObservation을 검증할 기준을 정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    name: str  # 이름 필드의 자료형을 지정한다
    state: Literal["healthy", "unhealthy", "unknown"]  # 상태 필드의 자료형을 지정한다
    kind: CheckKind = "service"  # 서버 지표의 유형을 정한다
    # Internal only. A Prometheus instant vector carries the query time, not the scrape time.
    sample_at: float | None = Field(default=None, exclude=True)  # 측정값 시각 필드의 허용값과 기본 동작을 지정한다


class ServiceSnapshot(BaseModel):  # 서버 지표 요청이나 응답에서 ServiceSnapshot을 검증할 기준을 정한다
    source: Literal["prometheus"] = "prometheus"  # 서버 지표의 원본을 정한다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    services: list[ServiceObservation]  # 서비스 목록 필드의 자료형을 지정한다
    stack_id: str | None = None  # 스택 ID 값이 아직 없음을 나타낸다
    vpc_id: str | None = None  # VPC ID 값이 아직 없음을 나타낸다
    az_status: dict[str, MonitoringStatus] | None = None  # 가용 영역 상태 값이 아직 없음을 나타낸다
    node_status: dict[str, NodeMonitoringStatus] | None = None  # 노드 상태 값이 아직 없음을 나타낸다


def query_prometheus(  # 서버 지표에서 query_prometheus 작업을 처리한다
    url: PrometheusTarget, endpoint: str, result_type: str, params: dict[str, str | int],  # URL 필드의 자료형을 지정한다
) -> list[dict]:  # query_prometheus 호출부에서 받을 반환 형식을 지정한다
    query = urlencode({**params, "timeout": "5s"})  # urlencode 호출 결과를 조회 값으로 사용한다
    path = f"/api/v1/{endpoint}?{query}"  # 경로를 현재 값에 맞춰 구성한다
    if isinstance(url, UnixQuery):  # 서버 지표 값의 자료형을 검사한다
        payload = url.get_json(path)  # get_json 호출 결과를 전송 데이터 값으로 사용한다
    else:  # 서버 지표에서 앞 조건에 해당하지 않는 경우를 처리한다
        with urlopen(f"{url.rstrip('/')}{path}", timeout=8) as response:  # 서버 지표 처리 후 자원을 정리할 수 있게 범위를 정한다
            payload = json.load(response)  # load 호출 결과를 전송 데이터 값으로 사용한다
    data = payload.get("data") if isinstance(payload, dict) else None  # 데이터를 읽고 키가 없을 때의 처리를 정한다
    if not isinstance(data, dict) or payload.get("status") != "success" or data.get("resultType") != result_type:  # 서버 지표에서 예상한 자료형과 다른지 확인한다
        raise ValueError(f"Expected a Prometheus {result_type}")  # 서버 지표에서 ValueError을 호출부에 전달한다
    if not isinstance(data.get("result"), list):  # 서버 지표에서 예상한 자료형과 다른지 확인한다
        raise ValueError("Expected a Prometheus result list")  # 서버 지표에서 ValueError을 호출부에 전달한다
    return data["result"]  # 서버 지표 처리 결과를 호출부에 반환한다


def fresh_metric(metric: str) -> str:  # 서버 지표의 fresh_metric 결과를 str 형식으로 반환한다
    return f"({metric} and (time() - timestamp({metric}) <= {MAX_HEALTH_AGE_SECONDS}))"  # 서버 지표 처리 결과를 호출부에 반환한다


def local_labels(project_label: str, project: str, az: str) -> str:  # 서버 지표의 local_labels 결과를 str 형식으로 반환한다
    # Team HTTP SD does not add a project label; AWS VPC and SSM scope establish it.
    return f'job="telegraf",az={json.dumps(az)},{project_label}=~{json.dumps(re.escape(project) + "|")}'  # 서버 지표 처리 결과를 호출부에 반환한다


def matches_labels(labels: dict, project_label: str, project: str, az: str | None) -> bool:  # 서버 지표에서 labels 조건을 확인한다
    if az is None:  # 가용 영역 값이 있는지 확인한다
        return labels.get(project_label) == project  # get 호출 결과를 반환한다
    return labels.get("az") == az and labels.get("job") == "telegraf" and labels.get(project_label, "") in {"", project}  # get 호출 결과를 반환한다


def node_overview(url: PrometheusTarget, node_label: str, node_id: str, project_label: str, project: str,  # URL, 노드 라벨을 받아 서버 지표의 node_overview 작업을 처리한다
                  selector: str, interface_pattern: str, end: int,  # 선택자 필드의 자료형을 지정한다
                  availability_zone: str | None = None) -> dict[OverviewKey, OverviewSeries]:  # 가용 영역 값을 결정할 조건을 비교한다
    cpu_labels = f'{selector[:-1]},cpu="cpu-total"}}'  # CPU 라벨 목록을 현재 값에 맞춰 구성한다
    active = f"cpu_usage_active{cpu_labels}"  # 활성을 현재 값에 맞춰 구성한다
    idle = f"cpu_usage_idle{cpu_labels}"  # idle를 현재 값에 맞춰 구성한다
    # Arithmetic drops the metric name so history stays on one series if the input changes.
    cpu = f"(0 + {fresh_metric(active)}) or (100 - {fresh_metric(idle)})"  # CPU 값을 결정할 조건을 비교한다
    memory = f"mem_used_percent{selector}"  # 메모리를 현재 값에 맞춰 구성한다
    network = f'{selector[:-1]},interface=~{json.dumps(interface_pattern)},interface!="lo",interface!=""}}'  # 네트워크를 JSON 문자열로 직렬화한다

    def fresh(metric: str) -> str:  # 서버 지표의 fresh 결과를 str 형식으로 반환한다
        return f"(time() - timestamp({metric}) <= {MAX_HEALTH_AGE_SECONDS})"  # 서버 지표 처리 결과를 호출부에 반환한다

    def network_rate(metric: str) -> str:  # 서버 지표의 network_rate 결과를 str 형식으로 반환한다
        counter = f"{metric}{network}"  # 집계기를 현재 값에 맞춰 구성한다
        labels = f"{node_label},{project_label}"  # 라벨 목록을 현재 값에 맞춰 구성한다
        if availability_zone:  # 가용 영역 조건에 따라 서버 지표 처리를 나눈다
            labels += ",az,job"  # 라벨 목록을 network_rate 처리에 사용한다
        by_interface = f"max by ({labels},interface) (rate({counter}[1m]) and {fresh(counter)})"  # by_interface 값을 결정할 조건을 비교한다
        return f"sum by ({labels}) ({by_interface})"  # 서버 지표 처리 결과를 호출부에 반환한다

    expressions = {"cpu": cpu, "memory": f"{memory} and {fresh(memory)}",  # expressions 값을 결정할 조건을 비교한다
                   "rx": network_rate("net_bytes_recv"), "tx": network_rate("net_bytes_sent")}  # rx 항목에 대응하는 값을 지정한다
    query = " or ".join(f'label_replace(({expr}), "albatross_overview", "{key}", "__name__", ".*")'  # 조회 값을 결정할 조건을 비교한다
                        for key, expr in expressions.items())  # 서버 지표에서 key, expr을 하나씩 처리한다
    start = end - HISTORY_SECONDS  # 서버 지표의 시작을 정한다
    by_key: dict[str, list[dict]] = {key: [] for key in expressions}  # by_key 값을 결정할 조건을 비교한다
    unavailable = False  # unavailable를 거짓으로 설정한다
    try:  # 서버 지표 작업 중 발생할 예외를 이 범위에서 처리한다
        results = query_prometheus(url, "query_range", "matrix", {  # query_prometheus 호출 결과를 결과 목록 값으로 사용한다
            "query": query, "start": start, "end": end, "step": STEP_SECONDS, "limit": MAX_SERIES + 1,  # 조회 항목에 대응하는 값을 지정한다
        })  # node_overview의 처리 범위를 닫는다
        for entry in results:  # 서버 지표에서 항목을 하나씩 처리한다
            labels = entry["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
            key = labels.get("albatross_overview")  # albatross_overview 항목을 읽어 키 값으로 사용한다
            if key in by_key and labels.get(node_label) == node_id and matches_labels(labels, project_label, project, availability_zone):  # 키 값이 비교 기준과 일치하는지 확인한다
                by_key[key].append(entry)  # by_key를 node_overview 처리에 사용한다
    except (OSError, ValueError, TypeError, LookupError) as exc:  # 서버 지표에서 OSError, ValueError, TypeError을 받아 처리한다
        if availability_zone:  # 가용 영역 조건에 따라 서버 지표 처리를 나눈다
            raise  # 현재 예외의 원인을 그대로 상위 호출부에 전달한다
        logger.warning("Prometheus overview query failed with %s", type(exc).__name__)  # 서버 지표 처리 중 확인한 내용을 로그에 남긴다
        unavailable = True  # unavailable를 참으로 설정한다

    overview = {}  # overview 항목을 모을 빈 공간을 준비한다
    for key, unit in OVERVIEW_UNITS.items():  # 서버 지표에서 key, unit을 하나씩 처리한다
        candidates = by_key[key]  # 지정한 위치에서 candidates을 읽는다
        values = {}  # 값 목록 항목을 모을 빈 공간을 준비한다
        if not unavailable and len(candidates) == 1:  # unavailable 값이 비교 기준과 일치하는지 확인한다
            for sample_seconds, raw in candidates[0].get("values", []):  # 서버 지표에서 sample_seconds, raw를 하나씩 처리한다
                value = float(raw)  # 서버 지표의 값을 정한다
                if math.isfinite(value) and value >= 0 and (unit != "%" or value <= 100):  # math.isfinite 값이 비교 기준과 일치하는지 확인한다
                    values[round(float(sample_seconds) * 1000)] = value  # 서버 지표에서 열 순서에 맞춰 저장할 값을 바인딩한다
        points = [Point(at=sample_seconds * 1000, value=values.get(sample_seconds * 1000)) for sample_seconds in range(start, end + 1, STEP_SECONDS)]  # 측정값 목록 값을 결정할 조건을 비교한다
        latest = points[-1].value  # 서버 지표의 최근을 정한다
        state = "unavailable" if unavailable or len(candidates) > 1 else "missing" if latest is None else "observed"  # 상태 값을 결정할 조건을 비교한다
        overview[key] = OverviewSeries(unit=unit, status=state, latest=latest, points=points)  # overview에 키별 값을 기록한다
    return overview  # overview를 호출부에 반환한다


def node_metrics(  # 서버 지표에서 node_metrics 작업을 처리한다
    url: PrometheusTarget, node_label: str, node_id: str, project_label: str, project: str,  # URL 필드의 자료형을 지정한다
    display: tuple[MetricDisplay, ...] = (), *, interface_pattern: str = "eth.*|en.*", availability_zone: str | None = None,  # 서버 지표의 표시를 정한다
    overview_only: bool = False,  # overview_only를 거짓으로 설정한다
) -> MetricsSnapshot:  # node_metrics 호출부에서 받을 반환 형식을 지정한다
    # Quote values as PromQL string literals. Label keys come from validated server configuration.
    node_value = json.dumps(node_id, ensure_ascii=False)  # 노드 값을 JSON 문자열로 직렬화한다
    scope = (local_labels(project_label, project, availability_zone) if availability_zone  # 조건에 맞춰 범위를 선택한다
             else f"{project_label}={json.dumps(project, ensure_ascii=False)}")  # 앞의 조건이 맞지 않을 때 적용할 값을 선택한다
    selector = f"{{{node_label}={node_value},{scope}}}"  # 선택자를 현재 값에 맞춰 구성한다
    end = int(datetime.now(UTC).timestamp())  # 현재 시점을 종료 값으로 기록한다
    if overview_only:  # overview_only 조건에 따라 서버 지표 처리를 나눈다
        overview = node_overview(url, node_label, node_id, project_label, project, selector, interface_pattern, end,  # node_overview 호출 결과를 overview 값으로 사용한다
                                 availability_zone)  # 가용 영역을 node_metrics 처리에 사용한다
        return MetricsSnapshot(collected_at=datetime.fromtimestamp(end, UTC), series=[], overview=overview)  # MetricsSnapshot 호출 결과를 반환한다
    # A range function keeps metric names distinct when raw metrics share labels.
    query = f"last_over_time({selector}[{MAX_HEALTH_AGE_SECONDS}s])" if availability_zone else selector  # 조건에 맞춰 조회를 선택한다
    results = query_prometheus(url, "query_range", "matrix", {  # query_prometheus 호출 결과를 결과 목록 값으로 사용한다
        "query": query, "start": end - HISTORY_SECONDS, "end": end,  # 조회 항목에 대응하는 값을 지정한다
        "step": STEP_SECONDS, "limit": MAX_SERIES + 1,  # 단계 항목에 대응하는 값을 지정한다
    })  # node_metrics의 처리 범위를 닫는다
    snapshots: list[MetricSeries] = []  # snapshots 항목을 모을 빈 공간을 준비한다
    for entry in results[:MAX_SERIES]:  # 서버 지표에서 항목을 하나씩 처리한다
        labels = entry["metric"]  # 지정한 위치에서 라벨 목록을 읽는다
        if labels.get(node_label) != node_id or not matches_labels(labels, project_label, project, availability_zone) or not entry.get("values"):  # labels.get 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        name = labels.get("__name__")  # 이름을 읽고 키가 없을 때의 처리를 정한다
        if not name:  # 이름 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        description = next((item for item in display if all(labels.get(key) == value for key, value in item.match.items())), None)  # 설명 값을 결정할 조건을 비교한다

        points = []  # 측정값 목록 항목을 모을 빈 공간을 준비한다
        for seconds, reading in entry["values"]:  # 서버 지표에서 seconds, reading을 하나씩 처리한다
            timestamp_ms = round(float(seconds) * 1000)  # round 호출 결과를 timestamp_ms 값으로 사용한다
            if points and timestamp_ms - points[-1].at > STEP_SECONDS * 1000:  # 측정값 목록 조건에 따라 서버 지표 처리를 나눈다
                points.append(Point(at=points[-1].at + STEP_SECONDS * 1000, value=None))  # 측정값 목록에 항목을 추가한다
            value = float(reading)  # 서버 지표의 값을 정한다
            points.append(Point(at=timestamp_ms, value=value if math.isfinite(value) else None))  # 측정값 목록에 항목을 추가한다
        last = points[-1]  # 지정한 위치에서 마지막을 읽는다
        latest_max_age = 0 if availability_zone else 2 * STEP_SECONDS  # 조건에 맞춰 latest_max_age를 선택한다
        snapshots.append(MetricSeries(  # snapshots에 항목을 추가한다
            id=json.dumps(labels, sort_keys=True, separators=(",", ":")),  # ID를 JSON 문자열로 직렬화한다
            name=labels.get("display_name") or (description.name if description else name),  # 표시 이름 항목을 읽어 이름 값으로 사용한다
            labels={key: value for key, value in labels.items() if key not in {node_label, project_label, "display_name", "unit"}},  # 라벨 목록 값을 결정할 조건을 비교한다
            unit=labels.get("unit") or (description.unit if description else None),  # unit을 읽고 키가 없을 때의 처리를 정한다
            latest=last.value if 0 <= end - last.at / 1000 <= latest_max_age else None,  # 최근 값을 결정할 조건을 비교한다
            points=points,  # 서버 지표의 측정값 목록을 정한다
            panel=description.panel if description else None,  # 조건에 맞춰 패널을 선택한다
        ))  # node_metrics의 인수 구성을 마친다

    return MetricsSnapshot(  # MetricsSnapshot 호출 결과를 반환한다
        collected_at=datetime.fromtimestamp(end, UTC),  # fromtimestamp 호출 결과를 수집 시각 값으로 사용한다
        series=sorted(snapshots, key=lambda item: (item.name, item.id)),  # sorted 호출 결과를 series 값으로 사용한다
        limited=len(results) > MAX_SERIES,  # limited 값을 결정할 조건을 비교한다
        overview=node_overview(url, node_label, node_id, project_label, project, selector, interface_pattern, end,  # node_overview 호출 결과를 overview 값으로 사용한다
                               availability_zone),  # 가용 영역을 node_metrics 처리에 사용한다
    )  # node_metrics의 인수 구성을 마친다


def _service_samples(url, selector, vector_query, with_sample_time, **params):  # URL, 선택자를 받아 서버 지표의 _service_samples 작업을 처리한다
    # A short range selector returns raw samples in the same round trip.
    # Keep the ordinary dashboard on its smaller instant-vector response.
    query = f"{selector}[{MAX_HEALTH_AGE_SECONDS}s]" if with_sample_time else vector_query  # 조건에 맞춰 조회를 선택한다
    result_type = "matrix" if with_sample_time else "vector"  # 조건에 맞춰 결과 자료형을 선택한다
    rows = query_prometheus(url, "query", result_type, {"query": query, "limit": MAX_SERIES + 1, **params})  # query_prometheus 호출 결과를 조회한 행 값으로 사용한다
    if len(rows) > MAX_SERIES:  # 서버 지표에서 항목 수가 허용 범위에 있는지 확인한다
        raise ValueError("Too many service checks")  # 서버 지표에서 ValueError을 호출부에 전달한다
    for row in rows:  # 서버 지표에서 행을 하나씩 처리한다
        if with_sample_time:  # with_sample_time 조건에 따라 서버 지표 처리를 나눈다
            if not row.get("values"):  # 값 목록 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            stamp, value = row["values"][-1]  # stamp, 값을 결과에서 나누어 받는다
            if not math.isfinite(stamp) or stamp <= 0:  # math.isfinite 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        else:  # 서버 지표에서 앞 조건에 해당하지 않는 경우를 처리한다
            stamp, value = None, row["value"][1]  # stamp, 값을 결과에서 나누어 받는다
        yield row["metric"], float(value), stamp  # 서버 지표 결과를 하나씩 넘기고 다음 호출을 기다린다


def service_observations(  # 서버 지표에서 service_observations 작업을 처리한다
    url: str, node_label: str, project_label: str, project: str, metric: str, service_label: str,  # URL 필드의 자료형을 지정한다
    *, with_sample_time: bool = False,  # with_sample_time를 service_observations 처리에 사용한다
) -> ServiceSnapshot:  # service_observations 호출부에서 받을 반환 형식을 지정한다
    collected_at = datetime.now(UTC)  # 현재 시점을 수집 시각 값으로 기록한다
    project_value = json.dumps(project, ensure_ascii=False)  # 프로젝트 값을 JSON 문자열로 직렬화한다
    selector = f'{metric}{{{project_label}={project_value},{node_label}!="",{service_label}!=""}}'  # 선택자를 현재 값에 맞춰 구성한다
    query = f"{selector} and (time() - timestamp({selector}) <= {MAX_HEALTH_AGE_SECONDS})"  # 조회 값을 결정할 조건을 비교한다
    readings: dict[tuple[str, str, CheckKind], set[float]] = {}  # readings 항목을 모을 빈 공간을 준비한다
    stamps = {}  # stamps 항목을 모을 빈 공간을 준비한다
    for labels, value, stamp in _service_samples(url, selector, query, with_sample_time,  # 서버 지표에서 labels, value, stamp을 하나씩 처리한다
                                                  time=int(collected_at.timestamp())):  # 서버 지표의 시각을 정한다
        node_id, name = labels.get(node_label), labels.get(service_label)  # 노드 ID, 이름을 결과에서 나누어 받는다
        if labels.get(project_label) != project or labels.get("__name__") != metric or not node_id or not name:  # 이름 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        kind: CheckKind = "collector" if labels.get("check_kind") == "collector" else "service"  # 수집기 항목을 읽어 유형 값으로 사용한다
        key = (node_id, name, kind)  # 서버 지표의 키를 정한다
        if with_sample_time:  # with_sample_time 조건에 따라 서버 지표 처리를 나눈다
            # Ambiguous series must not qualify as two consecutive scrapes.
            stamps[key] = stamp if key not in readings else None  # 서버 지표 값의 목록 포함 여부를 검사한다
        readings.setdefault(key, set()).add(value)  # 서버 지표에서 setdefault을 호출한다

    services = [  # 서버 지표의 서비스 목록을 정한다
        ServiceObservation(  # 서버 지표에서 ServiceObservation을 호출한다
            node_id=node_id, name=name,  # 서버 지표의 노드 ID를 정한다
            state="unhealthy" if 0 in values else "healthy" if values == {1} else "unknown",  # 상태 값을 결정할 조건을 비교한다
            kind=kind, sample_at=stamps.get((node_id, name, kind)),  # 서버 지표의 유형을 정한다
        )  # service_observations의 인수 구성을 마친다
        for (node_id, name, kind), values in sorted(readings.items())  # 서버 지표에서 (node_id, name, kind), values을 하나씩 처리한다
    ]  # service_observations의 값 구성을 마친다
    return ServiceSnapshot(collected_at=collected_at, services=services)  # ServiceSnapshot 호출 결과를 반환한다


def local_service_observations(  # 서버 지표에서 local_service_observations 작업을 처리한다
    endpoint: UnixQuery, node_label: str, project_label: str, project: str, az: str, node_ids: set[str],  # 엔드포인트 필드의 자료형을 지정한다
    *, with_sample_time: bool = False,  # with_sample_time를 local_service_observations 처리에 사용한다
) -> list[ServiceObservation]:  # local_service_observations 호출부에서 받을 반환 형식을 지정한다
    nodes = "|".join(re.escape(node_id) for node_id in sorted(node_ids))  # 노드 목록 값을 결정할 조건을 비교한다
    selector = f'{{{node_label}=~{json.dumps(nodes)},{local_labels(project_label, project, az)}}}'  # 선택자를 JSON 문자열로 직렬화한다
    query = f"{fresh_metric('up' + selector)} or {fresh_metric('service_health' + selector)}"  # 조회 값을 결정할 조건을 비교한다
    raw = '{__name__=~"up|service_health",' + selector[1:]  # 서버 지표의 원본 값을 정한다
    readings: dict[tuple[str, str, CheckKind], set[float]] = {}  # readings 항목을 모을 빈 공간을 준비한다
    stamps = {}  # stamps 항목을 모을 빈 공간을 준비한다
    for labels, value, stamp in _service_samples(endpoint, raw, query, with_sample_time):  # 서버 지표에서 labels, value, stamp을 하나씩 처리한다
        node_id = labels.get(node_label)  # get 호출 결과를 노드 ID 값으로 사용한다
        if node_id not in node_ids or not matches_labels(labels, project_label, project, az):  # 노드 ID 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        metric_name = labels.get("__name__")  # 이름 항목을 읽어 지표 이름 값으로 사용한다
        if metric_name == "up":  # 지표 이름 값이 비교 기준과 일치하는지 확인한다
            name, kind = "Telegraf", "collector"  # 이름, 유형을 결과에서 나누어 받는다
        elif metric_name == "service_health" and labels.get("service"):  # 서비스 상태 검사 값이 비교 기준과 일치하는지 확인한다
            name, kind = labels["service"], "service"  # 이름, 유형을 결과에서 나누어 받는다
        else:  # 서버 지표에서 앞 조건에 해당하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        key = (node_id, name, kind)  # 서버 지표의 키를 정한다
        if with_sample_time:  # with_sample_time 조건에 따라 서버 지표 처리를 나눈다
            # Ambiguous series must not qualify as two consecutive scrapes.
            stamps[key] = stamp if key not in readings else None  # 서버 지표 값의 목록 포함 여부를 검사한다
        readings.setdefault(key, set()).add(value)  # 서버 지표에서 setdefault을 호출한다

    services = [  # 서버 지표의 서비스 목록을 정한다
        ServiceObservation(node_id=node, name=name, kind=kind, sample_at=stamps.get((node, name, kind)),  # 서버 지표에서 ServiceObservation을 호출한다
                           state="healthy" if readings == {1} else "unhealthy" if readings == {0} else "unknown")  # 상태 값을 결정할 조건을 비교한다
        for (node, name, kind), readings in sorted(readings.items())  # 서버 지표에서 (node, name, kind), readings을 하나씩 처리한다
    ]  # local_service_observations의 값 구성을 마친다
    healthy_collectors = {row.node_id for row in services if row.kind == "collector" and row.state == "healthy"}  # healthy_collectors 값을 결정할 조건을 비교한다
    return [row for row in services if row.kind == "collector" or row.node_id in healthy_collectors]  # 서버 지표의 조건 충족 여부를 반환한다
