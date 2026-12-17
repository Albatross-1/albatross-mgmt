import hashlib  # Loki 로그에 필요한 hashlib 모듈을 불러온다
import json  # Loki 로그에 필요한 json 모듈을 불러온다
import re  # Loki 로그에 필요한 re 모듈을 불러온다
from dataclasses import dataclass  # dataclasses에서 dataclass을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from urllib.parse import urlencode  # urllib.parse에서 urlencode를 가져온다

from pydantic import BaseModel, Field  # pydantic에서 BaseModel, Field를 가져온다

from .az_monitoring import AzMonitoring, QUERY_ERRORS, query_error  # az_monitoring에서 AzMonitoring 등 3개 이름을 가져온다
from .observations.postgres_activity import (
    DB_ROLES, IDLE_FILTER, SAMPLE_TTL, STATE_FILTER, UNIT, DatabaseActivity, activity_line,
    patroni_idle, read_state,
)
from .inventory import Instance  # inventory에서 Instance를 가져온다
from .prometheus_ssm import MonitoringStatus, UnixQuery  # prometheus_ssm에서 MonitoringStatus, UnixQuery를 가져온다
from .service_logs import LogLine, LogSource  # service_logs에서 LogLine, LogSource를 가져온다

LOG_LIMIT = 200  # Loki 로그의 로그 한도를 정한다
LOOKBACK_SECONDS = 30 * 60  # Loki 로그의 LOOKBACK_SECONDS을 정한다
NANOSECONDS = 1_000_000_000  # Loki 로그의 NANOSECONDS을 정한다
LogStatus = Literal["observed", "preparing", "unavailable", "permission_denied", "not_monitored"]  # 지정한 위치에서 로그 상태를 읽는다

# Loki(RE2)와 API가 같은 요청 필드를 판별한다. 로그 본문은 그대로 둔다.
ACCESS_QUOTE = r'\\?"'  # 원본의 큰따옴표와 Telegraf가 역슬래시를 붙인 큰따옴표를 모두 읽는다.
ACCESS_PREFIX = r'^(message=")?(\S+ \S+ \S+ \[[^]]+\] |(INFO:\s+)?\S+ - )' + ACCESS_QUOTE  # Nginx와 Uvicorn의 요청 시작
ACCESS_STATUS_PREFIX = r'(\?[^"\s]*)? HTTP/[0-9]+(\.[0-9]+)?' + ACCESS_QUOTE + ' '  # 쿼리와 HTTP 버전 뒤에 상태 코드가 온다.
SUCCESSFUL_CHECK = re.compile(  # 최근 200줄을 고르기 전에 Loki에서 정상 응답만 제외한다.
    ACCESS_PREFIX + r'(GET|HEAD) /(healthz|nginx_status|api/v1/utils/(health-check|db-readiness))/?'  # 점검 경로 네 개만 허용한다.
    + ACCESS_STATUS_PREFIX + r'2[0-9]{2}(\s|$)'  # 리다이렉트와 실패 응답은 남긴다.
)


class NodeLogs(BaseModel):  # Loki 로그 요청이나 응답에서 NodeLogs을 검증할 기준을 정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    availability_zone: str | None  # 가용 영역 필드의 자료형을 지정한다
    source: Literal["loki"] = "loki"  # Loki 로그의 원본을 정한다
    status: LogStatus  # 상태 필드의 자료형을 지정한다
    reason: str | None = None  # 사유 값이 아직 없음을 나타낸다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    database: DatabaseActivity | None = None  # 선택한 DB의 최신 실측 역할과 복제 위치
    sources: list[LogSource] = Field(default_factory=list)  # sources 필드의 허용값과 기본 동작을 지정한다


@dataclass(frozen=True)  # 선언한 필드를 기준으로 데이터 객체의 생성자를 만든다
class LokiEntry:  # Loki 로그 관련 데이터와 동작을 LokiEntry 클래스에 모은다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    stream: str  # 스트림 필드의 자료형을 지정한다
    labels: dict  # 라벨 목록 필드의 자료형을 지정한다
    ns: int  # ns 필드의 자료형을 지정한다
    raw: str  # 원본 값 필드의 자료형을 지정한다

    @property  # 계산 결과를 속성으로 읽을 수 있게 한다
    def message(self) -> str:  # 메시지를 호출 시점의 속성값으로 계산한다
        # Telegraf wraps its field in literal delimiters. Keep embedded quotes, backslashes and newlines.
        if self.labels.get("collector") == "albatross-telegraf" and self.raw.startswith('message="') and self.raw.endswith('" '):  # 수집기 값이 비교 기준과 일치하는지 확인한다
            return self.raw[len('message="'):-2]  # Loki 로그 처리 결과를 호출부에 반환한다
        return self.raw  # self.raw를 호출부에 반환한다

    def log_line(self) -> LogLine:  # Loki 로그의 log_line 결과를 LogLine 형식으로 반환한다
        identity = json.dumps(self.labels, sort_keys=True, separators=(",", ":"))  # 식별 정보를 JSON 문자열로 직렬화한다
        line_id = hashlib.sha256(json.dumps([identity, self.ns, self.raw], ensure_ascii=False).encode()).hexdigest()  # 한 줄 ID를 JSON 문자열로 직렬화한다
        seconds, fraction = divmod(self.ns, NANOSECONDS)  # 초, fraction을 결과에서 나누어 받는다
        timestamp = f'{datetime.fromtimestamp(seconds, UTC):%Y-%m-%dT%H:%M:%S}.{fraction:09}Z'  # 기록 시각을 현재 값에 맞춰 구성한다
        return LogLine(id=line_id, timestamp=timestamp, message=self.message[:16384])  # LogLine 호출 결과를 반환한다


def query_entries(endpoint: UnixQuery, nodes: list[Instance], project: str, end: datetime, *,  # 엔드포인트, 노드 목록을 받아 Loki 로그의 query_entries 작업을 처리한다
                  pipeline: str, seconds: int, limit: int) -> tuple[list[LokiEntry], bool]:  # pipeline 필드의 자료형을 지정한다
    expected = {node.id: node for node in nodes}  # 예상 값을 결정할 조건을 비교한다
    if not expected or len({node.availability_zone for node in nodes}) != 1:  # 예상 값이 비교 기준과 일치하는지 확인한다
        raise ValueError("Expected nodes from one AZ")  # Loki 로그에서 ValueError을 호출부에 전달한다
    if len(expected) == 1:  # Loki 로그에서 항목 수가 허용 범위에 있는지 확인한다
        selector = '{instance_id=' + json.dumps(nodes[0].id) + '}'  # 선택자를 JSON 문자열로 직렬화한다
    else:  # Loki 로그에서 앞 조건에 해당하지 않는 경우를 처리한다
        ids = "|".join(re.escape(node_id) for node_id in sorted(expected))  # ID 목록 값을 결정할 조건을 비교한다
        selector = '{instance_id=~' + json.dumps(ids) + '}'  # 선택자를 JSON 문자열로 직렬화한다
    end_ns = int(end.timestamp()) * NANOSECONDS + end.microsecond * 1000  # Loki 로그의 end_ns을 정한다
    start_ns = end_ns - seconds * NANOSECONDS  # Loki 로그의 start_ns을 정한다
    query = urlencode({"query": selector + pipeline, "start": start_ns, "end": end_ns,  # urlencode 호출 결과를 조회 값으로 사용한다
                       "limit": limit, "direction": "backward"})  # 한도 항목에 대응하는 값을 지정한다
    response = endpoint.get_json(f"/loki/api/v1/query_range?{query}")  # get_json 호출 결과를 응답 값으로 사용한다
    data = response.get("data") if isinstance(response, dict) and response.get("status") == "success" else None  # 데이터를 읽고 키가 없을 때의 처리를 정한다
    if not isinstance(data, dict) or data.get("resultType") != "streams" or not isinstance(data.get("result"), list):  # Loki 로그에서 예상한 자료형과 다른지 확인한다
        raise ValueError("Expected Loki log streams")  # Loki 로그에서 ValueError을 호출부에 전달한다

    rows = []  # 조회한 행 항목을 모을 빈 공간을 준비한다
    received = 0  # Loki 로그의 received를 정한다
    for item in data["result"]:  # Loki 로그에서 항목을 하나씩 처리한다
        labels, entries = item["stream"], item["values"]  # 라벨 목록, entries을 결과에서 나누어 받는다
        received += len(entries)  # received를 query_entries 처리에 사용한다
        if received > limit:  # received 조건에 따라 Loki 로그 처리를 나눈다
            raise ValueError("Loki response exceeds the query limit")  # Loki 로그에서 ValueError을 호출부에 전달한다
        # Older shippers may omit AZ or project. Reject explicit mismatches, even on the correct socket.
        node = expected.get(labels.get("instance_id"))  # 인스턴스 ID 항목을 읽어 노드 값으로 사용한다
        if (node is None or labels.get("az") not in (None, "", node.availability_zone)  # 가용 영역 값이 있는지 확인한다
                or labels.get("project") not in (None, "", project)):  # 앞 조건이 거짓이면 이 조건도 검사한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        stream = next((labels[key] for key in ("unit", "service", "job") if labels.get(key)), "Loki")  # unit 항목을 읽어 스트림 값으로 사용한다
        if not isinstance(stream, str):  # Loki 로그에서 예상한 자료형과 다른지 확인한다
            raise ValueError("Unexpected Loki stream")  # Loki 로그에서 ValueError을 호출부에 전달한다
        stream = stream[:128]  # 지정한 위치에서 스트림을 읽는다
        for raw_ns, message in entries:  # Loki 로그에서 raw_ns, message를 하나씩 처리한다
            timestamp_ns = int(raw_ns)  # Loki 로그의 timestamp_ns을 정한다
            if not start_ns <= timestamp_ns <= end_ns:  # start_ns 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if not isinstance(message, str):  # Loki 로그에서 예상한 자료형과 다른지 확인한다
                raise ValueError("Unexpected Loki line")  # Loki 로그에서 ValueError을 호출부에 전달한다
            rows.append(LokiEntry(node.id, stream, labels, timestamp_ns, message))  # 조회한 행에 항목을 추가한다
    return rows, received == limit  # Loki 로그의 조건 충족 여부를 반환한다


def latest_database(entries: list[LokiEntry], end: datetime) -> DatabaseActivity | None:
    # 구버전의 Patroni 문장은 역할만 보여준다. 새 수집기의 실패를 과거 리더 기록으로 덮지 않는다.
    fallback = None
    for entry in reversed(entries):
        observed = datetime.fromtimestamp(entry.ns / NANOSECONDS, UTC)
        if end - observed > SAMPLE_TTL:
            break
        if entry.stream == UNIT:
            state = read_state(entry.message, observed)
            if state:
                return state
        elif fallback is None and (role := patroni_idle(entry.stream, entry.message)):
            fallback = DatabaseActivity(role=role, observed_at=observed)
    return fallback


def database_log_entries(endpoint: UnixQuery, node: Instance, project: str, end: datetime, *,
                         include_health: bool) -> tuple[list[LokiEntry], DatabaseActivity | None]:
    entries, full = query_entries(endpoint, [node], project, end, pipeline="", seconds=LOOKBACK_SECONDS, limit=LOG_LIMIT)
    entries.sort(key=lambda item: item.ns)
    database = latest_database(entries, end) if node.state == "running" else None
    if not full:
        return entries, database

    if node.state == "running" and (database is None or database.sql_logging is None):
        # SQL이 많아 상태 표본이 밀렸을 때만 같은 서버의 최신 상태를 따로 읽는다.
        try:
            states, _ = query_entries(endpoint, [node], project, end, pipeline=' |= "ALBPG_STATE "',
                                      seconds=int(SAMPLE_TTL.total_seconds()), limit=8)
            database = latest_database(sorted(states, key=lambda item: item.ns), end) or database
        except QUERY_ERRORS:
            pass  # 역할 조회가 실패해도 이미 읽은 SQL은 표시한다.

    # 숨겨지는 표본이 200행을 차지했다면 같은 시간 범위에서 먼저 걸러낸 뒤 본문을 다시 읽는다.
    def hidden(item: LokiEntry) -> bool:
        if item.stream == UNIT:
            return item.message.startswith("ALBPG_STATE ")
        return not include_health and patroni_idle(item.stream, item.message) is not None

    if any(map(hidden, entries)):
        pipeline = " !~ " + json.dumps(STATE_FILTER)
        if not include_health:
            pipeline += " !~ " + json.dumps(IDLE_FILTER)
        try:
            rows, _ = query_entries(endpoint, [node], project, end, pipeline=pipeline,
                                    seconds=LOOKBACK_SECONDS, limit=LOG_LIMIT)
        except QUERY_ERRORS:
            # 첫 응답에 실제 기록이 있다면 보존한다. 전부 숨김 대상일 때는 빈 조회로 오인하지 않는다.
            if all(map(hidden, entries)):
                raise
        else:
            entries = sorted(rows, key=lambda item: item.ns)
    return entries, database


def query_node_logs(endpoint: UnixQuery, node: Instance, project: str, end: datetime, *,
                    include_health: bool = True) -> tuple[list[LogSource], DatabaseActivity | None]:
    hide = not include_health and node.role in {"web", "api"}
    is_db = node.role in DB_ROLES
    database = None
    if is_db:
        entries, database = database_log_entries(endpoint, node, project, end, include_health=include_health)
    else:
        pipeline = " !~ " + json.dumps(SUCCESSFUL_CHECK.pattern) if hide else ""
        entries, _ = query_entries(endpoint, [node], project, end, pipeline=pipeline, seconds=LOOKBACK_SECONDS, limit=LOG_LIMIT)
        entries.sort(key=lambda item: item.ns)
    grouped: dict[str, list[LogLine]] = {}
    for entry in entries:
        if hide and SUCCESSFUL_CHECK.match(entry.message):
            continue
        if is_db and not include_health and patroni_idle(entry.stream, entry.message):
            continue
        line = entry.log_line()
        if is_db and entry.stream == UNIT:
            line = activity_line(line, end, LOOKBACK_SECONDS)
            if line is None:
                continue
        grouped.setdefault(entry.stream, []).append(line)
    sources = [
        LogSource(node=node.name or node.id, node_id=node.id, stream=stream, status="ok", lines=lines)
        for stream, lines in sorted(grouped.items())
    ]
    return sources, database


def loki_route(monitoring: AzMonitoring, az: str, nodes: list[Instance]) -> tuple[MonitoringStatus, UnixQuery | None]:  # Loki 로그의 loki_route 결과를 tuple[MonitoringStatus, UnixQuer 형식으로 반환한다
    monitor_ids = monitoring.monitor_ids(az)  # monitor_ids 호출 결과를 monitor_ids 값으로 사용한다
    if monitor_ids is None:  # monitor_ids 값이 있는지 확인한다
        monitor_az = monitoring.routes.route_az(az)  # route_az 호출 결과를 monitor_az 값으로 사용한다
        monitor_ids = {item.id for item in nodes if item.availability_zone == monitor_az  # monitor_ids 값을 결정할 조건을 비교한다
                       and item.role == "monitoring" and item.state == "running"}  # item.role 조건도 함께 만족해야 한다
    return monitoring.routes.zone(az, channel="loki", monitor_ids=monitor_ids)  # zone 호출 결과를 반환한다


def read_node_logs(monitoring: AzMonitoring, node: Instance, nodes: list[Instance], *,  # Loki 로그에서 노드 로그를 읽는다
                   include_health: bool = True) -> NodeLogs:  # include_health 값을 결정할 조건을 비교한다
    az = node.availability_zone  # Loki 로그의 가용 영역을 정한다
    now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
    fields = dict(stack_id=monitoring.routes.stack_id, node_id=node.id, availability_zone=az, collected_at=now)  # Loki 로그의 fields을 정한다
    outside = monitoring.outside_scope(node, require_running=False)  # outside_scope 호출 결과를 outside 값으로 사용한다
    if outside is not None:  # outside 값이 있는지 확인한다
        return NodeLogs(**fields, status=outside.status, reason=outside.reason)  # NodeLogs 호출 결과를 반환한다
    state, endpoint = loki_route(monitoring, az, nodes)  # 상태, 엔드포인트를 결과에서 나누어 받는다
    if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
        return NodeLogs(**fields, status=state.status, reason=state.reason)  # NodeLogs 호출 결과를 반환한다
    try:  # Loki 로그 작업 중 발생할 예외를 이 범위에서 처리한다
        sources, database = query_node_logs(endpoint, node, monitoring.project, now, include_health=include_health)  # query_node_logs 호출 결과를 sources 값으로 사용한다
    except QUERY_ERRORS as exc:  # Loki 로그에서 처리 중 발생한 오류를 받아 처리한다
        error = query_error(exc)  # query_error 호출 결과를 오류 값으로 사용한다
        return NodeLogs(**fields, status=error.status, reason=error.reason)  # NodeLogs 호출 결과를 반환한다
    return NodeLogs(**fields, status="observed", sources=sources, database=database)  # NodeLogs 호출 결과를 반환한다
