"""Durable independent incident log and replay cursor per account / stack / VPC."""  # 장애 이력의 용도와 사용 조건을 설명한다
import os  # 장애 이력에 필요한 os 모듈을 불러온다
import sqlite3  # 장애 이력에 필요한 sqlite3 모듈을 불러온다
from contextlib import closing  # contextlib에서 closing을 가져온다
from datetime import datetime, timedelta  # datetime에서 datetime, timedelta를 가져온다
from functools import lru_cache  # functools에서 lru_cache를 가져온다
from pathlib import Path  # pathlib에서 Path을 가져온다

from psycopg.rows import dict_row  # psycopg.rows에서 dict_row를 가져온다
from psycopg.types.json import Jsonb  # psycopg.types.json에서 Jsonb를 가져온다

from ..database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from ..failover_demo_state import connect, ensure_schema as ensure_demo_schema  # failover_demo_state에서 connect 등 2개 이름을 가져온다
from ..inventory import Instance  # inventory에서 Instance를 가져온다
from ..stacks import StackConfig  # stacks에서 StackConfig을 가져온다
from .incident_rules import Context, Reading, Sample, advance  # incident_rules에서 Context 등 4개 이름을 가져온다


@lru_cache(maxsize=4)  # 같은 인수로 호출하면 최근 결과를 재사용한다
def ensure_schema(dsn):  # dsn을 받아 장애 이력의 ensure_schema 작업을 처리한다
    ensure_demo_schema(dsn)  # 장애 이력에서 ensure_demo_schema를 호출한다
    with connect(dsn) as db:  # 장애 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
        db.execute("SELECT pg_advisory_xact_lock(42, 17)")  # 여러 프로세스의 장애 이력 초기화가 겹치지 않도록 직렬화한다
        db.execute(Path(__file__).with_name("incident_schema.sql").read_text(encoding="utf-8"))  # 장애 이력의 SQL과 인수를 DB에 전달한다


def service_demos(db, stack, at):  # DB, 스택을 받아 장애 이력의 service_demos 작업을 처리한다
    # Service stops are executed by the host worker, outside the EC2 demo store.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_drills'").fetchone():  # db.execute 조건이 성립하지 않는 경우를 처리한다
        return []  # 장애 이력 처리 결과를 호출부에 반환한다
    # 본문 1행 · 조회한 행, DB를 장애 이력 본문에 포함한다
    # 본문 2행 · 장애 이력에 필요한 열과 조회 대상을 정한다
    # 본문 3행 · 스택, VPC, 계정 조건에 맞는 행을 가려낸다
    # 본문 4행 · 상태, 상태, 수정 시각 조건에 맞는 행을 가려낸다
    rows = db.execute("""
        SELECT instance_id, incident_at, updated_at, status FROM recovery_drills
        WHERE stack=? AND vpc=? AND account=? AND kind='fault' AND incident_at IS NOT NULL
          AND (status='waiting' OR (status IN ('recovered','external') AND updated_at>=?))
    """, (stack.stack_id, stack.vpc_id, stack.vpc_owner, (at - timedelta(minutes=3)).isoformat()))  # 스택, 스택 ID, VPC ID를 장애 이력 본문에 포함한다
    return [(target, "service", datetime.fromisoformat(incident).timestamp(),  # 장애 이력 처리 결과를 호출부에 반환한다
             at.timestamp() if status == "waiting" else datetime.fromisoformat(updated).timestamp() + 15)  # 장애 이력에서 timestamp을 호출한다
            for target, incident, updated, status in rows]  # 장애 이력에서 target, incident, updated, status을 하나씩 처리한다


def deployment_context(stack, at):  # 스택, 시각을 받아 장애 이력의 deployment_context 작업을 처리한다
    stack_id, vpc_id = stack.stack_id, stack.vpc_id  # 스택 ID, VPC ID를 결과에서 나누어 받는다
    directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR", "")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
    path = Path(directory) / "workspace.sqlite3"  # Path 호출 결과를 경로 값으로 사용한다
    if not directory or not path.is_file():  # 디렉터리 조건이 성립하지 않는 경우를 처리한다
        return False, [], set(), []  # 장애 이력 처리 결과를 호출부에 반환한다
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:  # 장애 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
        # 본문 1행 · 조회한 행, DB를 장애 이력 본문에 포함한다
        # 본문 2행 · 장애 이력에 필요한 열과 조회 대상을 정한다
        # 본문 3행 · 스택, VPC, VPC 조건에 맞는 행을 가려낸다
        # 본문 4행 · 장애 이력에서 조회 결과의 정렬 순서를 정한다
        rows = db.execute("""
            SELECT action, started, updated, status FROM deployments
            WHERE stack=? AND (vpc=? OR (vpc IS NULL AND status='running'))
            ORDER BY rowid DESC LIMIT 20
        """, (stack_id, vpc_id)).fetchall()  # 스택 ID, VPC ID를 장애 이력 본문에 포함한다
        # 본문 1행 · 마지막, DB를 장애 이력 본문에 포함한다
        # 본문 2행 · 장애 이력에 필요한 열과 조회 대상을 정한다
        # 본문 3행 · 상태 조건에 맞는 행을 가려낸다
        last = db.execute("""
            SELECT action FROM deployments WHERE stack=? AND vpc=? AND action IN ('start','stop')
            AND status='succeeded' ORDER BY rowid DESC LIMIT 1
        """, (stack_id, vpc_id)).fetchone()  # 스택 ID, VPC ID를 장애 이력 본문에 포함한다
        # 본문 1행 · 행, DB를 장애 이력 본문에 포함한다
        # 본문 2행 · 장애 이력에 필요한 열과 조회 대상을 정한다
        maintenance = {row[0] for row in db.execute("""
            SELECT instance_id FROM recovery_policies WHERE stack=? AND vpc=? AND maintenance=1
        """, (stack_id, vpc_id))} if db.execute(  # 스택 ID, VPC ID, DB를 장애 이력 본문에 포함한다
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='recovery_policies'").fetchone() else set()  # 장애 이력 조회 결과에 포함할 열을 선택한다
        drills = service_demos(db, stack, at)  # service_demos 호출 결과를 훈련 목록 값으로 사용한다
    windows = []  # windows 항목을 모을 빈 공간을 준비한다
    for action, started, updated, status in rows:  # 장애 이력에서 action, started, updated, status을 하나씩 처리한다
        if status == "queued":  # 상태 값이 비교 기준과 일치하는지 확인한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        end = datetime.fromisoformat(updated).timestamp() + 30  # fromisoformat 호출 결과를 종료 값으로 사용한다
        if status == "running" or (action == "stop" and status == "succeeded" and not windows):  # 상태 값이 비교 기준과 일치하는지 확인한다
            end = at.timestamp()  # timestamp 호출 결과를 종료 값으로 사용한다
        windows.append((action, datetime.fromisoformat(started).timestamp(), end))  # windows에 항목을 추가한다
    return last == ("start",), windows, maintenance, drills  # 장애 이력의 조건 충족 여부를 반환한다


def context_for(db, stack, at):  # DB, 스택을 받아 장애 이력의 context_for 작업을 처리한다
    cutoff = at - timedelta(minutes=3)  # 장애 이력의 cutoff을 정한다
    demos = []  # demos 항목을 모을 빈 공간을 준비한다
    # 본문 1행 · 조회한 행, DB를 장애 이력 본문에 포함한다
    # 본문 2행 · 장애 이력 조회 결과에 포함할 열을 선택한다
    # 본문 3행 · 기록, 종료 시각, 활성을 장애 이력 본문에 포함한다
    # 본문 4행 · public.albatross_failover_demo_run 테이블에서 조회한다
    # 본문 5행 · timestamptz 조건에 맞는 행을 가려낸다
    # 본문 6행 · 장애 이력 조건에 맞는 행을 가려낸다
    rows = db.execute("""
        SELECT record->'target'->>'id', record->>'kind', started_at,
            (record->>'finished_at')::timestamptz, active
        FROM public.albatross_failover_demo_run WHERE stack_id=%s AND vpc_id=%s
        AND (active OR (record->>'finished_at')::timestamptz >= %s)
        AND (record->>'accepted_at' IS NOT NULL OR record->>'outage_at' IS NOT NULL OR active)
    """, (stack.stack_id, stack.vpc_id, cutoff))  # 스택, 스택 ID, VPC ID를 장애 이력 본문에 포함한다
    for target, kind, started, finished, active in rows:  # 장애 이력에서 target, kind, started, finished, active를 하나씩 처리한다
        demos.append((target, kind, started.timestamp(),  # demos에 항목을 추가한다
                      at.timestamp() if active else finished.timestamp() + 15))  # 장애 이력에서 timestamp을 호출한다
    destroying = False  # destroying을 거짓으로 설정한다
    if db.execute("SELECT to_regclass('public.albatross_terraform_run_event')").fetchone()[0]:  # public.albatross_terraform_run_event 조건에 따라 장애 이력 처리를 나눈다
        # 본문 1행 · DB를 장애 이력 본문에 포함한다
        # 본문 2행 · 장애 이력에 필요한 열과 조회 대상을 정한다
        # 본문 3행 · public.albatross_terraform_run_event 관계가 있는 행을 연결한다
        # 본문 4행 · 스택 ID, 원본, 단계 조건에 맞는 행을 가려낸다
        # 본문 5행 · 상태, 관측 시각 조건에 맞는 행을 가려낸다
        # 본문 6행 · 상태, 종료 시각 조건에 맞는 행을 가려낸다
        # 본문 7행 · 장애 이력 조건에 맞는 행을 가려낸다
        # 본문 8행 · 스택 ID, 시작 시각 조건에 맞는 행을 가려낸다
        # 본문 9행 · 장애 이력에서 조회할 행 수를 제한한다
        destroying = bool(db.execute("""
            SELECT 1 FROM public.albatross_terraform_run r
            JOIN public.albatross_terraform_run_event e USING (run_id)
            WHERE r.stack_id=%s AND r.source='dashboard' AND e.step='destroy'
              AND e.status IN ('running','succeeded') AND e.observed_at<=%s
              AND (r.status='running' OR r.finished_at >= %s)
              AND NOT EXISTS (SELECT 1 FROM public.albatross_terraform_run newer
                  WHERE newer.stack_id=r.stack_id AND newer.started_at>r.started_at)
            LIMIT 1
        """, (stack.stack_id, at, at - timedelta(seconds=45))).fetchone())  # 스택, 스택 ID, 시각을 장애 이력 본문에 포함한다
    deployed, jobs, maintenance, drills = deployment_context(stack, at)  # 배포된, 작업 목록, maintenance를 결과에서 나누어 받는다
    demos.extend(drills)  # demos에 항목을 추가한다
    return Context(destroying=destroying, deployed=deployed, jobs=jobs, maintenance=maintenance, demos=demos)  # Context 호출 결과를 반환한다


def incident_scope_key(stack):  # 스택과 리전과 소유 계정과 VPC로 사고 기록을 구분한다
    return stack.stack_id, stack.region, stack.vpc_owner, stack.vpc_id  # 장애 이력 처리 결과를 호출부에 반환한다


class IncidentLog:  # 장애 이력 관련 데이터와 동작을 IncidentLog 클래스에 모은다
    def __init__(self, dsn=None):  # 장애 이력 객체의 초기 상태와 사용할 자원을 설정한다
        self.dsn = dsn or database_dsn()  # dsn 값을 결정할 조건을 비교한다
        ensure_schema(self.dsn)  # 장애 이력에서 ensure_schema를 호출한다

    def previous_nodes(self, stack):  # 스택을 받아 장애 이력의 previous_nodes 작업을 처리한다
        with connect(self.dsn) as db:  # 장애 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 행, DB, 스냅샷을 장애 이력 본문에 포함한다
            row = db.execute("""SELECT snapshot FROM public.albatross_watch_state
                WHERE (stack_id, region, account, vpc_id)=(%s,%s,%s,%s)""", incident_scope_key(stack)).fetchone()  # 장애 이력 조건에 맞는 행을 가려낸다
            return {key: Instance.model_validate(value["node"]) for key, value in row[0].items()  # 장애 이력 처리 결과를 호출부에 반환한다
                    if not value.get("terminal")} if row else {}  # terminal 조건이 성립하지 않는 경우를 처리한다

    def save(self, stack: StackConfig, samples: list[Sample], at: datetime):  # 스택, 측정값 목록을 받아 장애 이력의 save 작업을 처리한다
        key = incident_scope_key(stack)  # incident_scope_key 호출 결과를 키 값으로 사용한다
        with connect(self.dsn) as db:  # 장애 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · DB, 공개, albatross_watch_state를 장애 이력 본문에 포함한다
            db.execute("""INSERT INTO public.albatross_watch_state VALUES (%s,%s,%s,%s,'epoch','{}')
                          ON CONFLICT DO NOTHING""", key)  # 장애 이력에서 같은 키가 이미 있을 때의 처리 방법을 정한다
            # 본문 1행 · 마지막, 스냅샷을 결과에서 나누어 받는다
            last, snapshot = db.execute("""SELECT sampled_at, snapshot FROM public.albatross_watch_state
                WHERE (stack_id, region, account, vpc_id)=(%s,%s,%s,%s) FOR UPDATE""", key).fetchone()  # 장애 이력 조건에 맞는 행을 가려낸다
            if at <= last:  # 시각 조건에 따라 장애 이력 처리를 나눈다
                return  # 장애 이력 처리를 여기서 끝낸다
            context = context_for(db, stack, at)  # context_for 호출 결과를 문맥 값으로 사용한다
            for sample in samples:  # 장애 이력에서 측정값을 하나씩 처리한다
                node = sample.node  # 장애 이력의 노드를 정한다
                terminal = node.state in {"shutting-down", "terminated"}  # terminal 값을 결정할 조건을 비교한다
                # AWS also returns old terminations on the first poll of an existing VPC.
                if terminal and node.id not in snapshot and node.state == "terminated":  # terminal 값이 비교 기준과 일치하는지 확인한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                previous = snapshot.setdefault(node.id, {})  # setdefault 호출 결과를 이전 값으로 사용한다
                if previous.get("terminal"):  # terminal 조건에 따라 장애 이력 처리를 나눈다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                if node.state == "missing":  # node.state 값이 비교 기준과 일치하는지 확인한다
                    previous["misses"] = previous.get("misses", 0) + 1  # 이전에 키별 값을 기록한다
                    if previous["misses"] >= 2:  # misses 조건에 따라 장애 이력 처리를 나눈다
                        sample.readings["ec2"] = [Reading(at.timestamp(), "missing", "EC2")]  # sample.readings에 키별 값을 기록한다
                else:  # 장애 이력에서 앞 조건에 해당하지 않는 경우를 처리한다
                    previous["misses"] = 0  # 이전에 키별 값을 기록한다
                    previous["node"] = node.model_dump(mode="json")  # 이전에 키별 값을 기록한다
                if not previous.get("node"):  # 노드 조건이 성립하지 않는 경우를 처리한다
                    snapshot.pop(node.id, None)  # 장애 이력에서 pop을 호출한다
                    continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
                for record in advance(previous, sample, context, at.timestamp()):  # 장애 이력에서 기록을 하나씩 처리한다
                    # 본문 1행 · DB, 공개, albatross_observed_incident을 장애 이력 본문에 포함한다
                    # 본문 2행 · 스택 ID, 리전, 계정을 장애 이력 본문에 포함한다
                    # 본문 3행 · 감지 시각, 수정 시각, recovered_at을 장애 이력 본문에 포함한다
                    # 본문 4행 · 장애 이력에서 열 순서에 맞춰 저장할 값을 바인딩한다
                    # 본문 5행 · 장애 이력에서 같은 키가 이미 있을 때의 처리 방법을 정한다
                    db.execute("""INSERT INTO public.albatross_observed_incident
                        (stack_id,region,account,vpc_id,id,instance_id,name,role,az,signal,category,
                         detected_at,updated_at,recovered_at,phase,pressure,events)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (id) DO UPDATE SET updated_at=excluded.updated_at,
                            recovered_at=excluded.recovered_at, phase=excluded.phase, events=excluded.events""",  # recovered_at, 단계, 이벤트 목록을 장애 이력 본문에 포함한다
                        (*key, record["id"], node.id, record["name"], record["role"], record["az"],  # 키를 save 처리에 사용한다
                         record["signal"], record["category"], record["detected_at"], record["updated_at"],  # 기록을 save 처리에 사용한다
                         record["recovered_at"], record["phase"], Jsonb(record["pressure"]), Jsonb(record["events"])))  # 기록을 save 처리에 사용한다
                if terminal:  # terminal 조건에 따라 장애 이력 처리를 나눈다
                    snapshot[node.id] = {"terminal": True}  # 스냅샷에 키별 값을 기록한다
            # Keep a tombstone while AWS still reports shutting-down. The final
            # terminated row can reappear for a while, even with a new VM boot.
            shutting_down = {sample.node.id for sample in samples if sample.node.state == "shutting-down"}  # shutting_down 값을 결정할 조건을 비교한다
            for ident in list(snapshot):  # 장애 이력에서 ident을 하나씩 처리한다
                if snapshot[ident].get("terminal") and ident not in shutting_down:  # terminal 조건이 성립하지 않는 경우를 처리한다
                    del snapshot[ident]  # del을 save 처리에 사용한다
            # 본문 1행 · DB, 공개, albatross_watch_state를 장애 이력 본문에 포함한다
            db.execute("""UPDATE public.albatross_watch_state SET sampled_at=%s, snapshot=%s
                WHERE (stack_id,region,account,vpc_id)=(%s,%s,%s,%s)""", (at, Jsonb(snapshot), *key))  # 장애 이력 조건에 맞는 행을 가려낸다

    def history(self, stack, vpc_id=None):  # 스택, VPC ID를 받아 장애 이력의 history 작업을 처리한다
        where = "stack_id=%s AND region=%s"  # 장애 이력의 where를 정한다
        args = [stack.stack_id, stack.region]  # 장애 이력의 인수를 정한다
        if stack.vpc_owner:  # stack.vpc_owner 조건에 따라 장애 이력 처리를 나눈다
            where += " AND account=%s"  # 계정 조건에 맞는 행을 가려낸다
            args.append(stack.vpc_owner)  # 인수에 항목을 추가한다
        if vpc_id:  # 장애 이력의 VPC 식별자 조건을 검사한다
            where += " AND vpc_id=%s"  # VPC ID 조건에 맞는 행을 가려낸다
            args.append(vpc_id)  # 인수에 항목을 추가한다
        with connect(self.dsn) as db, db.cursor(row_factory=dict_row) as cur:  # 장애 이력 처리 후 자원을 정리할 수 있게 범위를 정한다
            # 본문 1행 · 장애 이력 조회 결과에 포함할 열을 선택한다
            # 본문 2행 · 감지 시각, 수정 시각, recovered_at을 장애 이력 본문에 포함한다
            # 본문 3행 · public.albatross_observed_incident 테이블에서 조회한다
            cur.execute(f"""SELECT id, stack_id, region, vpc_id, instance_id, name, role, az, signal,
                category, detected_at, updated_at, recovered_at, phase, pressure, events
                FROM public.albatross_observed_incident WHERE {where}
                ORDER BY updated_at DESC, id DESC LIMIT 201""", args)  # 장애 이력에서 조회 결과의 정렬 순서를 정한다
            records = cur.fetchall()  # 장애 이력 조회 결과를 기록 목록 값으로 받는다
            # 본문 1행 · 장애 이력 조회 결과에 포함할 열을 선택한다
            cur.execute(f"""SELECT max(sampled_at) AS last_poll
                        FROM public.albatross_watch_state WHERE {where}""", args)  # public.albatross_watch_state 테이블에서 조회한다
            return {"stack_id": stack.stack_id, "vpc_id": vpc_id, "records": records[:200],  # 장애 이력 처리 결과를 호출부에 반환한다
                    "limited": len(records) > 200, "last_poll": cur.fetchone()["last_poll"]}  # limited 항목에 대응하는 값을 지정한다
