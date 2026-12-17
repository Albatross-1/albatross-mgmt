"""Observe Nginx recovery through the existing Web health collector."""  # Nginx 재시작의 용도와 사용 조건을 설명한다

import json  # Nginx 재시작에 필요한 json 모듈을 불러온다
import re  # Nginx 재시작에 필요한 re 모듈을 불러온다
from datetime import UTC, datetime, timedelta  # datetime에서 UTC 등 3개 이름을 가져온다
from functools import lru_cache  # functools에서 lru_cache를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다
from typing import Literal  # typing에서 Literal을 가져온다
from uuid import UUID, uuid4  # uuid에서 UUID, uuid4를 가져온다

from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다
from pydantic import BaseModel  # pydantic에서 BaseModel을 가져온다

from .failover_demo_state import connect  # failover_demo_state에서 connect을 가져온다
from .metrics import fresh_metric, local_labels, matches_labels, query_prometheus  # metrics에서 fresh_metric 등 4개 이름을 가져온다
from .prometheus_ssm import UnixQuery  # prometheus_ssm에서 UnixQuery를 가져온다

STATES = ("inactive", "active", "activating", "deactivating", "reloading", "failed", "maintenance", "refreshing")  # Nginx 재시작의 STATES을 정한다
FIELDS = {"active_state", "restarts", "pid", "started", "started_at", "observed_at"}  # Nginx 재시작의 FIELDS을 정한다
HEALTH_WINDOW = timedelta(seconds=30)  # timedelta 호출 결과를 HEALTH_WINDOW 값으로 사용한다


class NginxSample(BaseModel):  # Nginx 재시작 요청이나 응답에서 NginxSample를 검증할 기준을 정한다
    boot_id: UUID  # boot_id 필드의 자료형을 지정한다
    observed_at: datetime  # 관측 시각 필드의 자료형을 지정한다
    active_state: str  # 활성 상태 필드의 자료형을 지정한다
    restarts: int  # restarts 필드의 자료형을 지정한다
    pid: int  # pid 필드의 자료형을 지정한다
    started: int  # 시작 필드의 자료형을 지정한다
    started_at: datetime | None  # 시작 시각 필드의 자료형을 지정한다
    healthy_at: datetime | None = None  # 정상 응답 시각 값이 아직 없음을 나타낸다
    last_restart_at: datetime | None = None  # 마지막 재시작 시각 값이 아직 없음을 나타낸다


class Observation(BaseModel):  # Nginx 재시작 요청이나 응답에서 Observation을 검증할 기준을 정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    node_name: str  # 노드 이름 필드의 자료형을 지정한다
    sample: NginxSample  # 측정값 필드의 자료형을 지정한다


class RecoveryEvent(BaseModel):  # Nginx 재시작 요청이나 응답에서 RecoveryEvent을 검증할 기준을 정한다
    id: UUID  # ID 필드의 자료형을 지정한다
    node_id: str  # 노드 ID 필드의 자료형을 지정한다
    node_name: str  # 노드 이름 필드의 자료형을 지정한다
    observed_at: datetime  # 관측 시각 필드의 자료형을 지정한다
    restarted_at: datetime | None  # restarted_at 필드의 자료형을 지정한다
    response_at: datetime | None  # 응답 시각 필드의 자료형을 지정한다
    restarts_before: int  # restarts_before 필드의 자료형을 지정한다
    restarts_after: int  # restarts_after 필드의 자료형을 지정한다
    started_before: int  # 시작 변경 전 필드의 자료형을 지정한다
    status: Literal["pending", "recovered", "failed"]  # 상태 필드의 자료형을 지정한다


class RecoveryHistory(BaseModel):  # Nginx 재시작 요청이나 응답에서 RecoveryHistory를 검증할 기준을 정한다
    nodes: dict[str, NginxSample]  # 노드 목록 필드의 자료형을 지정한다
    events: list[RecoveryEvent]  # 이벤트 목록 필드의 자료형을 지정한다


def nginx_samples(  # Nginx 재시작에서 nginx_samples 작업을 처리한다
    endpoint: UnixQuery, node_label: str, project_label: str, project: str, az: str, node_ids: set[str],  # 엔드포인트 필드의 자료형을 지정한다
) -> dict[str, NginxSample]:  # nginx_samples 호출부에서 받을 반환 형식을 지정한다
    if not node_ids:  # 노드 ID 목록 조건이 성립하지 않는 경우를 처리한다
        return {}  # Nginx 재시작 처리 결과를 호출부에 반환한다
    ids = json.dumps("|".join(re.escape(node_id) for node_id in sorted(node_ids)))  # ID 목록을 JSON 문자열로 직렬화한다
    selector = f'{{{node_label}=~{ids},{local_labels(project_label, project, az)}}}'  # 선택자를 현재 값에 맞춰 구성한다
    labels = ",".join(dict.fromkeys((node_label, "instance", "az", "job", project_label)))  # Nginx 재시작의 라벨 목록을 정한다
    runtime = fresh_metric("nginx_runtime" + selector)  # fresh_metric 호출 결과를 런타임 값으로 사용한다
    health_selector = 'service_health' + selector[:-1] + ',service="Nginx"}'  # Nginx 재시작의 상태 검사 선택자를 정한다
    healthy = f"({fresh_metric(health_selector)} == 1)"  # 정상 응답 값을 결정할 조건을 비교한다
    health_time = f'label_replace(timestamp({health_selector}) and {healthy}, "nginx_http_stamp", "1", "service", ".+")'  # 상태 검사 시각 값을 결정할 조건을 비교한다
    query = f"(({runtime} or {health_time}) and on({labels}) ({fresh_metric('up' + selector)} == 1))"  # 조회 값을 결정할 조건을 비교한다
    limit = 2 * len(node_ids) * (len(FIELDS) + 1)  # Nginx 재시작의 한도를 정한다
    rows = query_prometheus(endpoint, "query", "vector", {"query": query, "limit": limit + 1})  # query_prometheus 호출 결과를 조회한 행 값으로 사용한다
    if len(rows) > limit:  # Nginx 재시작에서 항목 수가 허용 범위에 있는지 확인한다
        raise ValueError("Too many Nginx runtime samples in this Availability Zone")  # Nginx 재시작에서 ValueError을 호출부에 전달한다
    nodes: dict[str, dict[str, list[tuple[dict, str]]]] = {}  # 노드 목록 항목을 모을 빈 공간을 준비한다
    health: dict[str, list[tuple[dict, str]]] = {}  # 상태 검사 항목을 모을 빈 공간을 준비한다
    for row in rows:  # Nginx 재시작에서 행을 하나씩 처리한다
        metric = row["metric"]  # 지정한 위치에서 지표를 읽는다
        node, field = metric.get(node_label), metric.get("field")  # 노드, field를 결과에서 나누어 받는다
        if node not in node_ids or not matches_labels(metric, project_label, project, az):  # 노드 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if metric.get("nginx_http_stamp") == "1" and metric.get("service") == "Nginx":  # nginx_http_stamp 값이 비교 기준과 일치하는지 확인한다
            health.setdefault(node, []).append((metric, row["value"][1]))  # Nginx 재시작에서 setdefault을 호출한다
        elif metric.get("__name__") == "nginx_runtime" and field in FIELDS:  # 이름 값이 비교 기준과 일치하는지 확인한다
            nodes.setdefault(node, {}).setdefault(field, []).append((metric, row["value"][1]))  # Nginx 재시작에서 setdefault을 호출한다

    samples = {}  # 측정값 목록 항목을 모을 빈 공간을 준비한다
    now = datetime.now(UTC)  # 현재 시점을 now 값으로 기록한다
    for node, fields in nodes.items():  # Nginx 재시작에서 node, fields을 하나씩 처리한다
        if fields.keys() != FIELDS or any(len(entries) != 1 for entries in fields.values()):  # fields.keys 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        metrics = [{label: label_value for label, label_value in entries[0][0].items() if label != "field"} for entries in fields.values()]  # 지표 목록 값을 결정할 조건을 비교한다
        if any(metric != metrics[0] for metric in metrics[1:]):  # Nginx 재시작에서 항목 중 하나라도 조건을 만족하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        try:  # Nginx 재시작 작업 중 발생할 예외를 이 범위에서 처리한다
            values = {field: float(entries[0][1]) for field, entries in fields.items()}  # 값 목록 값을 결정할 조건을 비교한다
            if any(not value.is_integer() or not 0 <= value < 2**53 for value in values.values()):  # Nginx 재시작에서 항목 중 하나라도 조건을 만족하는지 확인한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            observed = datetime.fromtimestamp(values["observed_at"] / 1e6, UTC)  # fromtimestamp 호출 결과를 관측 값으로 사용한다
            started_at = datetime.fromtimestamp(values["started_at"] / 1e6, UTC) if values["started_at"] else None  # 조건에 맞춰 시작 시각을 선택한다
            if not now - timedelta(seconds=45) <= observed <= now + timedelta(seconds=5):  # now 조건이 성립하지 않는 경우를 처리한다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            if started_at and started_at > observed:  # 시작 시각 조건에 따라 Nginx 재시작 처리를 나눈다
                continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
            identity = (node_label, "instance", "az", "job", project_label)  # Nginx 재시작의 식별 정보를 정한다
            checks = [(source, raw) for source, raw in health.get(node, [])  # 검사 목록 값을 결정할 조건을 비교한다
                      if all(source.get(key, "") == metrics[0].get(key, "") for key in identity)]  # Nginx 재시작에서 모든 항목이 조건을 만족하는지 확인한다
            healthy_at = datetime.fromtimestamp(float(checks[0][1]), UTC) if len(checks) == 1 else None  # 정상 응답 시각 값을 결정할 조건을 비교한다
            if healthy_at and not now - timedelta(seconds=45) <= healthy_at <= now + timedelta(seconds=5):  # 정상 응답 시각 조건이 성립하지 않는 경우를 처리한다
                healthy_at = None  # 정상 응답 시각 값이 아직 없음을 나타낸다
            samples[node] = NginxSample(  # 측정값 목록에 키별 값을 기록한다
                boot_id=UUID(metrics[0]["boot_id"]), observed_at=observed, started_at=started_at,  # UUID 호출 결과를 boot_id 값으로 사용한다
                active_state=STATES[int(values["active_state"])], restarts=int(values["restarts"]),  # Nginx 재시작의 활성 상태를 정한다
                pid=int(values["pid"]), started=int(values["started"]), healthy_at=healthy_at,  # Nginx 재시작의 pid를 정한다
            )  # nginx_samples의 인수 구성을 마친다
        except (ValueError, TypeError, LookupError, OSError, OverflowError):  # Nginx 재시작에서 ValueError, TypeError, LookupError을 받아 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
    return samples  # 측정값 목록을 호출부에 반환한다


def detect_recovery(  # Nginx 재시작에서 detect_recovery 작업을 처리한다
    before: NginxSample, observation: Observation, previous_event: RecoveryEvent | None = None,  # 변경 전 값이 아직 없음을 나타낸다
) -> RecoveryEvent | None:  # detect_recovery 호출부에서 받을 반환 형식을 지정한다
    sample = observation.sample  # Nginx 재시작의 측정값을 정한다
    if sample.observed_at <= before.observed_at:  # sample.observed_at 조건에 따라 Nginx 재시작 처리를 나눈다
        return None  # Nginx 재시작 결과가 없음을 반환한다
    same_boot = sample.boot_id == before.boot_id  # same_boot 값을 결정할 조건을 비교한다
    running = sample.active_state == "active" and sample.pid > 0  # 실행 중인 값을 결정할 조건을 비교한다
    increased = sample.restarts > before.restarts  # increased 값을 결정할 조건을 비교한다
    new_process = running and before.pid > 0 and sample.pid != before.pid and sample.started > before.started  # 신규 프로세스 값을 결정할 조건을 비교한다
    failed = sample.active_state == "failed" and before.active_state != "failed"  # 실패 값을 결정할 조건을 비교한다
    evidence = same_boot and (increased or new_process or failed)  # 판정 근거 값을 결정할 조건을 비교한다
    pending = previous_event if previous_event and previous_event.status == "pending" else None  # 대기 중인 값을 결정할 조건을 비교한다
    if not evidence and not pending:  # 판정 근거 조건이 성립하지 않는 경우를 처리한다
        return None  # Nginx 재시작 결과가 없음을 반환한다

    event = pending or RecoveryEvent(  # 이벤트 값을 결정할 조건을 비교한다
        id=uuid4(), node_id=observation.node_id, node_name=observation.node_name,  # uuid4 호출 결과를 ID 값으로 사용한다
        observed_at=sample.observed_at, restarted_at=None, response_at=None,  # Nginx 재시작의 관측 시각을 정한다
        restarts_before=before.restarts, restarts_after=sample.restarts, started_before=before.started, status="pending",  # Nginx 재시작의 restarts_before를 정한다
    )  # detect_recovery의 인수 구성을 마친다
    if not same_boot:  # same_boot 조건이 성립하지 않는 경우를 처리한다
        return event.model_copy(update={"status": "failed"})  # model_copy 호출 결과를 반환한다
    restarted_at = sample.started_at if running and sample.started > event.started_before else event.restarted_at  # restarted_at 값을 결정할 조건을 비교한다
    elapsed = sample.observed_at - event.observed_at  # Nginx 재시작의 경과 시간을 정한다
    health_deadline = event.observed_at + HEALTH_WINDOW  # Nginx 재시작의 상태 검사 마감 시각을 정한다
    if (running and restarted_at and sample.healthy_at  # 실행 중인 조건에 따라 Nginx 재시작 처리를 나눈다
            and max(restarted_at, sample.observed_at) <= sample.healthy_at <= health_deadline):  # 최대 조건도 함께 만족해야 한다
        status, response_at = "recovered", sample.healthy_at  # 상태, 응답 시각을 결과에서 나누어 받는다
    elif sample.active_state in {"inactive", "failed"} or elapsed >= HEALTH_WINDOW:  # sample.active_state 조건에 따라 Nginx 재시작 처리를 나눈다
        status, response_at = "failed", None  # 상태, 응답 시각을 결과에서 나누어 받는다
    else:  # Nginx 재시작에서 앞 조건에 해당하지 않는 경우를 처리한다
        status, response_at = "pending", None  # 상태, 응답 시각을 결과에서 나누어 받는다
    return event.model_copy(update={  # model_copy 호출 결과를 반환한다
        "restarted_at": restarted_at, "response_at": response_at, "status": status,  # restarted_at 항목에 대응하는 값을 지정한다
        "restarts_after": max(event.restarts_after, sample.restarts),  # restarts_after 항목에 대응하는 값을 지정한다
    })  # detect_recovery의 처리 범위를 닫는다


@lru_cache(maxsize=4)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def ensure_schema(dsn: str):  # dsn을 받아 Nginx 재시작의 ensure_schema 작업을 처리한다
    with connect(dsn) as connection:  # Nginx 재시작 처리 후 자원을 정리할 수 있게 범위를 정한다
        connection.execute("SELECT pg_advisory_xact_lock(42, 6)")  # 여러 프로세스의 Nginx 재시작 초기화가 겹치지 않도록 직렬화한다
        connection.execute(Path(__file__).with_name("nginx_recovery_schema.sql").read_text(encoding="utf-8"))  # Nginx 재시작의 SQL과 인수를 DB에 전달한다


class RecoveryStore:  # Nginx 재시작 관련 데이터와 동작을 RecoveryStore 클래스에 모은다
    def __init__(self, dsn: str):  # Nginx 재시작 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = dsn  # Nginx 재시작의 dsn을 정한다

    def record(self, stack_id: str, vpc_id: str, observations: list[Observation]):  # 스택 ID, VPC ID를 받아 Nginx 재시작의 record 작업을 처리한다
        if not observations:  # 관측 목록 조건이 성립하지 않는 경우를 처리한다
            return  # Nginx 재시작 처리를 여기서 끝낸다
        ensure_schema(self.dsn)  # Nginx 재시작에서 ensure_schema를 호출한다
        with connect(self.dsn) as connection:  # Nginx 재시작 처리 후 자원을 정리할 수 있게 범위를 정한다
            connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 42))",  # 여러 프로세스의 Nginx 재시작 초기화가 겹치지 않도록 직렬화한다
                               (f"nginx-recovery:{stack_id}:{vpc_id}",))  # Nginx을 record 처리에 사용한다
            for observation in observations:  # Nginx 재시작에서 관측을 하나씩 처리한다
                self.record_node(connection, stack_id, vpc_id, observation)  # Nginx 재시작에서 record_node를 호출한다

    def record_node(self, connection, stack_id: str, vpc_id: str, observation: Observation):  # Nginx 재시작에서 노드를 기록한다
        scope = (stack_id, vpc_id, observation.node_id)  # Nginx 재시작의 범위를 정한다
        sample = observation.sample  # Nginx 재시작의 측정값을 정한다
        previous = connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · Nginx 재시작 조회 결과에 포함할 열을 선택한다
            """SELECT sample, event_id FROM public.albatross_nginx_recovery_sample
               WHERE stack_id = %s AND vpc_id = %s AND node_id = %s""", scope,  # 스택 ID, VPC ID, 노드 ID 조건에 맞는 행을 가려낸다
        ).fetchone()  # fetchone를 record_node 처리에 사용한다
        event_id = None  # 이벤트 ID 값이 아직 없음을 나타낸다
        last_restart_at = sample.started_at if sample.restarts > 0 and sample.active_state == "active" else None  # 마지막 재시작 시각 값을 결정할 조건을 비교한다
        if previous:  # 이전 조건에 따라 Nginx 재시작 처리를 나눈다
            before = NginxSample.model_validate(previous[0])  # model_validate 호출 결과를 변경 전 값으로 사용한다
            if sample.observed_at <= before.observed_at:  # sample.observed_at 조건에 따라 Nginx 재시작 처리를 나눈다
                return  # Nginx 재시작 처리를 여기서 끝낸다
            event_id = previous[1]  # 지정한 위치에서 이벤트 ID를 읽는다
            row = connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
                "SELECT record FROM public.albatross_nginx_recovery_event WHERE id = %s", (event_id,),  # Nginx 재시작 조회 결과에 포함할 열을 선택한다
            ).fetchone() if event_id else None  # fetchone를 record_node 처리에 사용한다
            event = detect_recovery(before, observation, RecoveryEvent.model_validate(row[0]) if row else None)  # 조건에 맞춰 이벤트를 선택한다
            if event:  # 이벤트 조건에 따라 Nginx 재시작 처리를 나눈다
                event_id = event.id  # Nginx 재시작의 이벤트 ID를 정한다
                connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
                    # 본문 1행 · public.albatross_nginx_recovery_event 기록을 추가한다
                    """INSERT INTO public.albatross_nginx_recovery_event (id, stack_id, vpc_id, observed_at, record)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT (id) DO UPDATE SET record = EXCLUDED.record""",  # Nginx 재시작에서 열 순서에 맞춰 저장할 값을 바인딩한다
                    (event_id, stack_id, vpc_id, event.observed_at, Jsonb(event.model_dump(mode="json"))),  # 이벤트 ID를 record_node 처리에 사용한다
                )  # record_node의 인수 구성을 마친다
            last_restart_at = (event.restarted_at if event else None) or before.last_restart_at or last_restart_at  # 마지막 재시작 시각 값을 결정할 조건을 비교한다
        sample = sample.model_copy(update={"last_restart_at": last_restart_at})  # model_copy 호출 결과를 측정값 값으로 사용한다
        connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
            # 본문 1행 · public.albatross_nginx_recovery_sample 기록을 추가한다
            # 본문 2행 · Nginx 재시작에서 열 순서에 맞춰 저장할 값을 바인딩한다
            # 본문 3행 · Nginx 재시작에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            """INSERT INTO public.albatross_nginx_recovery_sample (stack_id, vpc_id, node_id, sample, event_id)
               VALUES (%s, %s, %s, %s, %s)
               ON CONFLICT (stack_id, vpc_id, node_id)
               DO UPDATE SET sample = EXCLUDED.sample, event_id = EXCLUDED.event_id""",  # 측정값, 이벤트 ID를 Nginx 재시작 본문에 포함한다
            (*scope, Jsonb(sample.model_dump(mode="json")), event_id),  # 범위를 record_node 처리에 사용한다
        )  # record_node의 인수 구성을 마친다

    def history(self, stack_id: str, vpc_id: str) -> RecoveryHistory:  # Nginx 재시작의 history 결과를 RecoveryHistory 형식으로 반환한다
        with connect(self.dsn) as connection:  # Nginx 재시작 처리 후 자원을 정리할 수 있게 범위를 정한다
            if not connection.execute("SELECT to_regclass('public.albatross_nginx_recovery_sample')").fetchone()[0]:  # connection.execute 조건이 성립하지 않는 경우를 처리한다
                return RecoveryHistory(nodes={}, events=[])  # RecoveryHistory 호출 결과를 반환한다
            nodes = connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · Nginx 재시작 조회 결과에 포함할 열을 선택한다
                """SELECT node_id, sample FROM public.albatross_nginx_recovery_sample
                   WHERE stack_id = %s AND vpc_id = %s""", (stack_id, vpc_id),  # 스택 ID, VPC ID 조건에 맞는 행을 가려낸다
            ).fetchall()  # fetchall을 history 처리에 사용한다
            events = connection.execute(  # Nginx 재시작의 SQL과 인수를 DB에 전달한다
                # 본문 1행 · Nginx 재시작 조회 결과에 포함할 열을 선택한다
                """SELECT record FROM public.albatross_nginx_recovery_event
                   WHERE stack_id = %s AND vpc_id = %s ORDER BY observed_at DESC, id LIMIT 50""",  # 스택 ID, VPC ID 조건에 맞는 행을 가려낸다
                (stack_id, vpc_id),  # 스택 ID를 history 처리에 사용한다
            ).fetchall()  # fetchall을 history 처리에 사용한다
        return RecoveryHistory(nodes=dict(nodes), events=[entry[0] for entry in events])  # RecoveryHistory 호출 결과를 반환한다
