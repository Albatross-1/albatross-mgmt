"""Read recent page/API requests without returning URLs, identities, or request payloads."""  # 사용자 요청 집계의 용도와 사용 조건을 설명한다
import json  # 사용자 요청 집계에 필요한 json 모듈을 불러온다
import re  # 사용자 요청 집계에 필요한 re 모듈을 불러온다
from concurrent.futures import ThreadPoolExecutor  # concurrent.futures에서 ThreadPoolExecutor을 가져온다
from datetime import UTC, datetime  # datetime에서 UTC, datetime를 가져온다

from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

from .az_monitoring import AzMonitoring, QUERY_ERRORS, query_error  # az_monitoring에서 AzMonitoring 등 3개 이름을 가져온다
from .inventory import Instance  # inventory에서 Instance를 가져온다
from .loki_logs import (  # 필터와 요청 집계가 같은 접속 로그 형식을 사용한다.
    ACCESS_PREFIX, ACCESS_QUOTE, ACCESS_STATUS_PREFIX, NANOSECONDS, LogStatus, loki_route, query_entries,
)

WINDOW_SECONDS = 300  # 사용자 요청 집계의 WINDOW_SECONDS을 정한다
ZONE_LIMIT = 1000  # 사용자 요청 집계의 영역 한도를 정한다

# Only the example application's page and business routes. An HTTP request is not a unique user action.
PAGE = r'GET /((login|items|admin|signup|settings|recover-password|reset-password)/?)?'  # 사용자 요청 집계의 페이지를 정한다
ITEM_ID = r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'  # 사용자 요청 집계의 항목 ID를 정한다
BUSINESS = (r'(POST /api/v1/(login/access-token|users/signup|items)|GET /api/v1/items'  # 사용자 요청 집계의 BUSINESS을 정한다
            r'|(GET|PUT|DELETE) /api/v1/items/' + ITEM_ID + r')/?')  # GET을 사용자 요청 집계 처리에 사용한다
RESULT = ACCESS_STATUS_PREFIX + r'(?P<status>[1-5][0-9]{2})(\s|$)'  # 성공과 실패를 모두 집계한다.
REQUESTS = {  # 사용자 요청 집계의 요청 목록을 정한다
    ("web", "nginx.access"): re.compile(ACCESS_PREFIX + PAGE + RESULT),  # Web를 사용자 요청 집계 처리에 사용한다
    ("api", "fastapi.service"): re.compile(ACCESS_PREFIX + BUSINESS + RESULT),  # API를 사용자 요청 집계 처리에 사용한다
}  # 사용자 요청 집계의 처리 범위를 닫는다
# Filter before the Loki limit so frequent checks and static assets cannot crowd out business requests.
# An ALB can also probe a page such as "/" if its health path has been customized.
PROBE_AGENT = re.compile(  # 검사 경로가 첫 페이지여도 모니터링 요청은 집계에서 뺀다.
    ' ' + ACCESS_QUOTE + r'(ELB-HealthChecker|Amazon-Route53-Health-Check-Service|kube-probe)/[^"]*'  # 마지막 User-Agent 필드
    + ACCESS_QUOTE + r'(" )?$'  # Telegraf의 바깥쪽 따옴표까지 고려한다.
)
ACTIVITY_FILTER = (" |~ " + json.dumps(ACCESS_PREFIX + "(" + PAGE + "|" + BUSINESS + ")" + RESULT)  # ACTIVITY_FILTER을 JSON 문자열로 직렬화한다
                   + " !~ " + json.dumps(PROBE_AGENT.pattern))  # json을 사용자 요청 집계 처리에 사용한다


class NodeActivity(BaseModel):  # 사용자 요청 집계 요청이나 응답에서 NodeActivity를 검증할 기준을 정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    availability_zone: str | None  # 가용 영역 필드의 자료형을 지정한다
    status: LogStatus  # 상태 필드의 자료형을 지정한다
    total: int | None = None  # 합계 값이 아직 없음을 나타낸다
    succeeded: int | None = None  # succeeded 값이 아직 없음을 나타낸다
    last_request_at: datetime | None = None  # 마지막 요청 시각 값이 아직 없음을 나타낸다
    last_status: int | None = None  # 마지막 상태 값이 아직 없음을 나타낸다
    truncated: bool = False  # truncated를 거짓으로 설정한다


class RequestActivity(BaseModel):  # 사용자 요청 집계 요청이나 응답에서 RequestActivity를 검증할 기준을 정한다
    stack_id: str  # 스택 ID 필드의 자료형을 지정한다
    vpc_id: str | None  # VPC ID 필드의 자료형을 지정한다
    collected_at: datetime  # 수집 시각 필드의 자료형을 지정한다
    window_seconds: int = WINDOW_SECONDS  # 사용자 요청 집계의 window_seconds을 정한다
    nodes: list[NodeActivity]  # 노드 목록 필드의 자료형을 지정한다


def no_data(node: Instance, status: LogStatus) -> NodeActivity:  # 사용자 요청 집계의 no_data 결과를 NodeActivity 형식으로 반환한다
    return NodeActivity(node_id=node.id, availability_zone=node.availability_zone, status=status)  # NodeActivity 호출 결과를 반환한다


def read_activity(monitoring: AzMonitoring, nodes: list[Instance]) -> RequestActivity:  # 사용자 요청 집계에서 activity를 읽는다
    now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
    by_id = {node.id: node for node in nodes if node.role in ("web", "api")}  # by_id 값을 결정할 조건을 비교한다
    groups: dict[str, list[Instance]] = {}  # 그룹 목록 항목을 모을 빈 공간을 준비한다
    result: dict[str, NodeActivity] = {}  # 결과 항목을 모을 빈 공간을 준비한다
    for node in by_id.values():  # 사용자 요청 집계에서 노드를 하나씩 처리한다
        # A stopped instance can still have traffic earlier in the observation window.
        outside = monitoring.outside_scope(node, require_running=False)  # outside_scope 호출 결과를 outside 값으로 사용한다
        if outside:  # outside 조건에 따라 사용자 요청 집계 처리를 나눈다
            result[node.id] = no_data(node, outside.status)  # 결과에 키별 값을 기록한다
        else:  # 사용자 요청 집계에서 앞 조건에 해당하지 않는 경우를 처리한다
            groups.setdefault(node.availability_zone, []).append(node)  # 사용자 요청 집계에서 setdefault을 호출한다

    def read_zone(az: str) -> list[NodeActivity]:  # 사용자 요청 집계에서 영역을 읽는다
        group = groups[az]  # 지정한 위치에서 그룹을 읽는다
        try:  # 사용자 요청 집계 작업 중 발생할 예외를 이 범위에서 처리한다
            state, endpoint = loki_route(monitoring, az, nodes)  # 상태, 엔드포인트를 결과에서 나누어 받는다
            if endpoint is None:  # 엔드포인트 값이 있는지 확인한다
                return [no_data(node, state.status) for node in group]  # 사용자 요청 집계 처리 결과를 호출부에 반환한다
            rows, limited = query_entries(endpoint, group, monitoring.project, now, pipeline=ACTIVITY_FILTER,  # 조회한 행, limited를 결과에서 나누어 받는다
                                          seconds=WINDOW_SECONDS, limit=ZONE_LIMIT)  # 사용자 요청 집계의 초를 정한다
            # A single truncated zone query can omit earlier events for any node in this AZ.
            counts = {instance.id: NodeActivity(node_id=instance.id, availability_zone=az, status="observed", total=0,  # 사용자 요청 집계의 집계를 정한다
                                         succeeded=0, truncated=limited) for instance in group}  # succeeded 값을 결정할 조건을 비교한다
            newest: dict[str, int] = {}  # newest 항목을 모을 빈 공간을 준비한다
            for row in rows:  # 사용자 요청 집계에서 행을 하나씩 처리한다
                pattern = REQUESTS.get((by_id[row.node_id].role, row.stream))  # get 호출 결과를 패턴 값으로 사용한다
                if pattern is None or not (match := pattern.match(row.message)) or PROBE_AGENT.search(row.raw):  # 패턴 값이 있는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                status = int(match["status"])  # 사용자 요청 집계의 상태를 정한다
                item = counts[row.node_id]  # 지정한 위치에서 항목을 읽는다
                item.total += 1  # 항목을 read_zone 처리에 사용한다
                if 200 <= status < 300 or status == 304:  # 200 값이 비교 기준과 일치하는지 확인한다
                    item.succeeded += 1  # 항목을 read_zone 처리에 사용한다
                if row.ns > newest.get(row.node_id, 0):  # row.ns 조건에 따라 사용자 요청 집계 처리를 나눈다
                    newest[row.node_id] = row.ns  # newest에 키별 값을 기록한다
                    seconds, nanos = divmod(row.ns, NANOSECONDS)  # 초, nanos을 결과에서 나누어 받는다
                    item.last_request_at = datetime.fromtimestamp(seconds, UTC).replace(microsecond=nanos // 1000)  # fromtimestamp 호출 결과를 item.last_request_at 값으로 사용한다
                    item.last_status = status  # 사용자 요청 집계의 item.last_status을 정한다
            return list(counts.values())  # list 호출 결과를 반환한다
        except QUERY_ERRORS as exc:  # 사용자 요청 집계에서 처리 중 발생한 오류를 받아 처리한다
            error = query_error(exc)  # query_error 호출 결과를 오류 값으로 사용한다
            return [no_data(node, error.status) for node in group]  # 사용자 요청 집계 처리 결과를 호출부에 반환한다

    if groups:  # 그룹 목록 조건에 따라 사용자 요청 집계 처리를 나눈다
        with ThreadPoolExecutor(max_workers=min(len(groups), 4)) as pool:  # 사용자 요청 집계 처리 후 자원을 정리할 수 있게 범위를 정한다
            for rows in pool.map(read_zone, groups):  # 사용자 요청 집계에서 조회한 행을 하나씩 처리한다
                result.update((item.node_id, item) for item in rows)  # 결과를 갱신한다
    return RequestActivity(stack_id=monitoring.routes.stack_id, vpc_id=monitoring.routes.vpc_id,  # RequestActivity 호출 결과를 반환한다
                           collected_at=now, nodes=[result[node_id] for node_id in by_id])  # 수집 시각 값을 결정할 조건을 비교한다
