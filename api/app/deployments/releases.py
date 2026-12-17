"""Each VM follows verified application builds for its running VPCs unless disabled."""  # 앱 자동 배포의 용도와 사용 조건을 설명한다

import asyncio  # 앱 자동 배포에 필요한 asyncio 모듈을 불러온다
import logging  # 앱 자동 배포에 필요한 logging 모듈을 불러온다
import os  # 앱 자동 배포에 필요한 os 모듈을 불러온다
import re  # 앱 자동 배포에 필요한 re 모듈을 불러온다
import sqlite3  # 앱 자동 배포에 필요한 sqlite3 모듈을 불러온다
import subprocess  # 앱 자동 배포에 필요한 subprocess 모듈을 불러온다
import time  # 앱 자동 배포에 필요한 time 모듈을 불러온다
from uuid import uuid4  # uuid에서 uuid4를 가져온다

import psycopg  # 앱 자동 배포에 필요한 psycopg 모듈을 불러온다
from fastapi import HTTPException  # fastapi에서 HTTPException을 가져온다

from ..ansible_workflow import DeploymentStore, WorkflowError, now  # ansible_workflow에서 DeploymentStore 등 3개 이름을 가져온다
from ..failover_demo_state import demo_active  # failover_demo_state에서 demo_active를 가져온다
from ..service_lifecycle import current_observation, terraform_state  # service_lifecycle에서 current_observation, terraform_state를 가져온다
from ..stacks import selected_stack  # stacks에서 selected_stack을 가져온다
from ..terraform_execution import ExecutionError, load_runner  # terraform_execution에서 ExecutionError, load_runner을 가져온다
from .context import DeploymentUnavailable, resolve_source  # context에서 DeploymentUnavailable, resolve_source를 가져온다

REPOS = {"web": "example-fe", "api": "example-be"}  # 앱 자동 배포의 REPOS을 정한다
COMMIT = re.compile("[a-f0-9]{40}")  # 커밋 검사에 쓸 정규식을 미리 컴파일한다
LOG = logging.getLogger(__name__)  # 모듈 이름으로 앱 자동 배포 로그를 구분한다


def published_revision(role):  # 역할을 받아 앱 자동 배포의 published_revision 작업을 처리한다
    # One public Git advertisement per repo per VM. Avoid consuming GitHub API
    # quotas for every dashboard poll or every VPC behind a shared NAT.
    result = subprocess.run(  # run 호출 결과를 결과 값으로 사용한다
        ["git", "ls-remote", "--refs", "https://github.com/Albatross-1/" + REPOS[role] + ".git",  # Git을 published_revision 처리에 사용한다
         "refs/heads/main", "refs/tags/albatross-build-*"],  # refs을 published_revision 처리에 사용한다
        check=True, timeout=14, capture_output=True, text=True,  # 앱 자동 배포의 검사를 정한다
        env={"PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"},  # 앱 자동 배포의 환경변수를 정한다
    )  # published_revision의 인수 구성을 마친다
    refs = {ref: sha for sha, ref in (line.split() for line in result.stdout.splitlines())}  # refs 값을 결정할 조건을 비교한다
    main = refs.get("refs/heads/main", "")  # get 호출 결과를 main 값으로 사용한다
    if not COMMIT.fullmatch(main):  # COMMIT.fullmatch 조건이 성립하지 않는 경우를 처리한다
        raise ValueError("unknown branch")  # 앱 자동 배포에서 ValueError을 호출부에 전달한다
    # While CI is building, keep the last known working version.
    return main if refs.get("refs/tags/albatross-build-" + main) == main else None  # 앱 자동 배포의 조건 충족 여부를 반환한다


def release_view(store, stack, vpc):  # 앱 자동 배포에서 화면을 해제한다
    with store.transaction() as db:  # 앱 자동 배포 변경을 트랜잭션 단위로 처리한다
        # 본문 1행 · 조회한 행, DB, 역할을 앱 자동 배포 본문에 포함한다
        rows = db.execute("""SELECT role,enabled,version,current,previous,latest,checked,reason
            FROM app_releases WHERE stack=? AND vpc=?""", (stack, vpc))  # app_releases 테이블에서 조회한다
        apps = {row["role"]: {**dict(row), "enabled": bool(row["enabled"])} for row in rows}  # apps 값을 결정할 조건을 비교한다
        # 본문 1행 · 이력, DB, ID를 앱 자동 배포 본문에 포함한다
        history = db.execute("""SELECT id, action, revision, status, started, updated
            FROM deployments WHERE stack=? AND vpc=? AND source_kind='app' ORDER BY rowid DESC LIMIT 10""",  # deployments 테이블에서 조회한다
                             (stack, vpc)).fetchall()  # 스택을 release_view 처리에 사용한다
    return {"vpc_id": vpc, "apps": [apps.get(role, {"role": role, "enabled": True, "version": 0})  # 앱 자동 배포 처리 결과를 호출부에 반환한다
                                     for role in REPOS],  # 앱 자동 배포에서 역할을 하나씩 처리한다
            "history": [{"id": row["id"], "role": row["action"].removeprefix("update_"),  # 이력 항목에 대응하는 값을 지정한다
                         "revision": row["revision"], "status": row["status"], "updated": row["updated"]}  # 리비전 항목에 대응하는 값을 지정한다
                        for row in history]}  # 앱 자동 배포에서 행을 하나씩 처리한다


def require_idle(db, stack):  # DB, 스택을 받아 앱 자동 배포의 require_idle 작업을 처리한다
    DeploymentStore._expire_recovery(db)  # 앱 자동 배포에서 _expire_recovery를 호출한다
    if DeploymentStore._recovery_busy(db, stack) or db.execute(  # DeploymentStore._recovery_busy 조건에 따라 앱 자동 배포 처리를 나눈다
        "SELECT 1 FROM deployments WHERE stack=? AND status IN ('queued','running')", (stack,)  # 앱 자동 배포 조회 결과에 포함할 열을 선택한다
    ).fetchone():  # fetchone를 require_idle 처리에 사용한다
        raise WorkflowError("deployment_busy")  # 앱 자동 배포 처리를 중단하고 deployment_busy 오류를 알린다


def enqueue(db, stack, vpc, role, revision, state_digest):  # 앱 자동 배포에서 검증한 요청을 작업 대기열에 추가한다
    if role not in REPOS or not COMMIT.fullmatch(revision):  # 역할 조건이 성립하지 않는 경우를 처리한다
        raise WorkflowError("invalid_request")  # 앱 자동 배포 처리를 중단하고 invalid_request 오류를 알린다
    require_idle(db, stack)  # 앱 자동 배포에서 require_idle를 호출한다
    stamp = now()  # now 호출 결과를 stamp 값으로 사용한다
    # Share the same claim, recovery, Terraform, update and interruption locks.
    # 본문 1행 · DB, 배포 목록을 앱 자동 배포 본문에 포함한다
    # 본문 2행 · ID, 스택, 요청을 앱 자동 배포 본문에 포함한다
    db.execute("""INSERT INTO deployments
        (id, stack, request, revision, status, started, updated, source_kind, action, state_digest, vpc)
        VALUES (?,?,?,?,'queued',?,?,'app',?,?,?)""",  # 앱 자동 배포에서 열 순서에 맞춰 저장할 값을 바인딩한다
        (str(uuid4()), stack, str(uuid4()), revision, stamp, stamp, "update_" + role, state_digest, vpc))  # str을 enqueue 처리에 사용한다
    # 본문 1행 · DB, app_releases, 사유를 앱 자동 배포 본문에 포함한다
    db.execute("""UPDATE app_releases SET attempted=?, reason=NULL
        WHERE stack=? AND vpc=? AND role=?""", (revision, stack, vpc, role))  # 스택, VPC, 역할 조건에 맞는 행을 가려낸다


def set_policy(store, stack, vpc, role, version, operation, state_digest=None):  # 앱 자동 배포에서 정책을 설정한다
    with store.transaction(write=True) as db:  # 앱 자동 배포 변경을 트랜잭션 단위로 처리한다
        require_idle(db, stack)  # 앱 자동 배포에서 require_idle를 호출한다
        key = (stack, vpc, role)  # 앱 자동 배포의 키를 정한다
        db.execute("INSERT OR IGNORE INTO app_releases(stack,vpc,role) VALUES(?,?,?)", key)  # 앱 자동 배포의 SQL과 인수를 DB에 전달한다
        prior = db.execute("SELECT * FROM app_releases WHERE stack=? AND vpc=? AND role=?", key).fetchone()  # 앱 자동 배포 조회 결과에 포함할 열을 선택한다
        if version != prior["version"]:  # 버전 값이 비교 기준과 일치하는지 확인한다
            raise WorkflowError("release_changed")  # 앱 자동 배포 처리를 중단하고 release_changed 오류를 알린다
        # 본문 1행 · DB, app_releases, 사용 여부를 앱 자동 배포 본문에 포함한다
        db.execute("""UPDATE app_releases SET enabled=?,version=version+1,reason=NULL,attempted=NULL
            WHERE stack=? AND vpc=? AND role=?""", (int(operation == "enable"), *key))  # 스택, VPC, 역할 조건에 맞는 행을 가려낸다
        if operation == "rollback":  # operation 값이 비교 기준과 일치하는지 확인한다
            if not prior["previous"] or not state_digest:  # 이전 조건이 성립하지 않는 경우를 처리한다
                raise WorkflowError("release_changed")  # 앱 자동 배포 처리를 중단하고 release_changed 오류를 알린다
            # Pause follow mode so the next poll cannot undo the rollback.
            enqueue(db, *key, prior["previous"], state_digest)  # 앱 자동 배포에서 enqueue를 호출한다


def running_state(store, stack, vpc, runner):  # 저장소, 스택을 받아 앱 자동 배포의 running_state 작업을 처리한다
    if not stack or resolve_source(stack).vpc_id != vpc:  # 앱 자동 배포의 VPC 식별자 조건을 검사한다
        raise WorkflowError("release_changed")  # 앱 자동 배포 처리를 중단하고 release_changed 오류를 알린다
    if demo_active(stack.stack_id):  # 앱 자동 배포의 스택 식별자 조건을 검사한다
        raise WorkflowError("failover_demo_busy")  # 앱 자동 배포 처리를 중단하고 failover_demo_busy 오류를 알린다
    state = terraform_state(runner)  # terraform_state 호출 결과를 상태 값으로 사용한다
    observation = current_observation(store, stack.stack_id, state.digest, vpc)  # current_observation 호출 결과를 관측 값으로 사용한다
    if not observation or observation["state"] != "running":  # 상태 값이 비교 기준과 일치하는지 확인한다
        raise WorkflowError("release_waiting")  # 앱 자동 배포 처리를 중단하고 release_waiting 오류를 알린다
    return state.digest  # state.digest을 호출부에 반환한다


def record_release_check(store, row, reason, latest=None):  # 확인한 배포 버전이 그대로일 때만 조회 결과를 저장한다
    with store.transaction(write=True) as db:  # 앱 자동 배포 변경을 트랜잭션 단위로 처리한다
        # 본문 1행 · DB, app_releases, 확인을 앱 자동 배포 본문에 포함한다
        db.execute("""UPDATE app_releases SET checked=?, latest=coalesce(?,latest), reason=?
            WHERE stack=? AND vpc=? AND role=? AND version=? AND enabled=1""",  # 스택, VPC, 역할 조건에 맞는 행을 가려낸다
            (now(), latest, reason, *row))  # now를 record_release_check 처리에 사용한다


def schedule(store, row, latest):  # 저장소, 행을 받아 앱 자동 배포의 schedule 작업을 처리한다
    stack_id, vpc, role, version = row  # 스택 ID, VPC, 역할을 결과에서 나누어 받는다
    stack = selected_stack(stack_id)  # selected_stack 호출 결과를 스택 값으로 사용한다
    if not stack:  # 스택 조건이 성립하지 않는 경우를 처리한다
        return  # 앱 자동 배포 처리를 여기서 끝낸다
    runner = load_runner(stack)  # load_runner 호출 결과를 실행기 값으로 사용한다
    with runner.reserve():  # 앱 자동 배포 처리 후 자원을 정리할 수 있게 범위를 정한다
        state = running_state(store, stack, vpc, runner)  # running_state 호출 결과를 상태 값으로 사용한다
        with store.transaction(write=True) as db:  # 앱 자동 배포 변경을 트랜잭션 단위로 처리한다
            # 본문 1행 · 정책, DB, app_releases을 앱 자동 배포 본문에 포함한다
            policy = db.execute("""SELECT * FROM app_releases WHERE stack=? AND vpc=?
                AND role=? AND version=? AND enabled=1""", row).fetchone()  # 역할, 버전, 사용 여부 조건에 맞는 행을 가려낸다
            if not policy or latest in (policy["current"], policy["attempted"]):  # 현재 조건이 성립하지 않는 경우를 처리한다
                return  # 앱 자동 배포 처리를 여기서 끝낸다
            enqueue(db, stack_id, vpc, role, latest, state)  # 앱 자동 배포에서 enqueue를 호출한다


def reconcile(store, cache):  # 저장소, 캐시를 받아 앱 자동 배포의 reconcile 작업을 처리한다
    with store.transaction() as db:  # 앱 자동 배포 변경을 트랜잭션 단위로 처리한다
        # 본문 1행 · 조회한 행, DB, 스택을 앱 자동 배포 본문에 포함한다
        rows = db.execute("""SELECT stack,vpc,role,version,current,attempted,reason
            FROM app_releases WHERE enabled=1 ORDER BY checked,stack,role""").fetchall()  # app_releases 테이블에서 조회한다
    refreshed = set()  # refreshed 항목을 모을 빈 공간을 준비한다
    for item in rows:  # 앱 자동 배포에서 항목을 하나씩 처리한다
        row = tuple(item[:4])  # 앱 자동 배포의 행을 정한다
        role = item["role"]  # 지정한 위치에서 역할을 읽는다
        if role not in REPOS:  # 역할 조건이 성립하지 않는 경우를 처리한다
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        fresh = role not in cache or cache[role][0] <= time.monotonic()  # 현재 시점을 fresh 값으로 기록한다
        if fresh:  # fresh 조건에 따라 앱 자동 배포 처리를 나눈다
            refreshed.add(role)  # refreshed에 항목을 추가한다
            try:  # 앱 자동 배포 작업 중 발생할 예외를 이 범위에서 처리한다
                latest = published_revision(role)  # published_revision 호출 결과를 최근 값으로 사용한다
                reason = None if latest else "release_building"  # 조건에 맞춰 사유를 선택한다
            except (OSError, ValueError, subprocess.SubprocessError):  # 앱 자동 배포에서 OSError, ValueError, SubprocessError을 받아 처리한다
                latest, reason = None, "release_unavailable"  # 최근, 사유를 결과에서 나누어 받는다
            cache[role] = (time.monotonic() + 90, latest, reason)  # 캐시에 키별 값을 기록한다
        _, latest, reason = cache[role]  # _, 최근, 사유를 결과에서 나누어 받는다
        if item["attempted"] and latest != item["current"] and latest in (None, item["attempted"]):  # attempted 값이 비교 기준과 일치하는지 확인한다
            # A failed rollout requires an explicit retry or a newer revision.
            continue  # 현재 항목을 건너뛰고 다음 항목을 검사한다
        if latest and latest != item["current"]:  # 현재 값이 비교 기준과 일치하는지 확인한다
            try:  # 앱 자동 배포 작업 중 발생할 예외를 이 범위에서 처리한다
                schedule(store, row, latest)  # 앱 자동 배포에서 schedule를 호출한다
            except (DeploymentUnavailable, HTTPException, ExecutionError, WorkflowError,  # 앱 자동 배포에서 DeploymentUnavailable, HTTPException, ExecutionError을 받아 처리한다
                    sqlite3.Error, psycopg.Error, ValueError, OSError):  # sqlite3를 reconcile 처리에 사용한다
                reason = "release_waiting"  # 앱 자동 배포의 사유를 정한다
        if reason != item["reason"] or role in refreshed or (latest and latest != item["current"] and not reason):  # 사유 값이 비교 기준과 일치하는지 확인한다
            record_release_check(store, row, reason, latest)  # 앱 자동 배포에서 record_release_check을 호출한다


async def observe_releases():  # 앱 자동 배포에서 releases을 관측한다
    cache = {}  # 캐시 항목을 모을 빈 공간을 준비한다
    store = None  # 저장소 값이 아직 없음을 나타낸다
    while True:  # 앱 자동 배포의 반복을 계속할 조건을 확인한다
        try:  # 앱 자동 배포 작업 중 발생할 예외를 이 범위에서 처리한다
            directory = os.getenv("MGMT_ANSIBLE_WEB_STATE_DIR")  # 디렉터리를 MGMT_ANSIBLE_WEB_STATE_DIR에서 읽는다
            if directory:  # 디렉터리 조건에 따라 앱 자동 배포 처리를 나눈다
                if store is None:  # 저장소 값이 있는지 확인한다
                    store = await asyncio.to_thread(DeploymentStore, directory)  # 비동기 작업을 마친 뒤 저장소를 받는다
                await asyncio.to_thread(reconcile, store, cache)  # 앱 자동 배포에서 to_thread를 호출한다
        except Exception as error:  # 앱 자동 배포에서 Exception을 받아 처리한다
            LOG.warning("Application release check unavailable (%s)", type(error).__name__)  # 앱 자동 배포에서 warning을 호출한다
        await asyncio.sleep(15)  # 앱 자동 배포에서 sleep을 호출한다
