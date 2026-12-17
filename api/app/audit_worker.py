import argparse  # 점검 워커에 필요한 argparse 모듈을 불러온다
import logging  # 점검 워커에 필요한 logging 모듈을 불러온다
import time  # 점검 워커에 필요한 time 모듈을 불러온다
from pathlib import Path  # pathlib에서 Path을 가져온다

import psycopg  # 점검 워커에 필요한 psycopg 모듈을 불러온다

from .audit_runner import AuditUnavailable, collect_report, collect_unix_fix, load_settings  # audit_runner에서 AuditUnavailable 등 4개 이름을 가져온다
from .audit_fixes import actionable  # audit_fixes에서 actionable를 가져온다
from .audit_models import FixResult, is_dbms  # audit_models에서 FixResult, is_dbms을 가져온다
from .audit_store import AuditStore, PendingRun  # audit_store에서 AuditStore, PendingRun을 가져온다
from .database_settings import database_dsn  # database_settings에서 database_dsn을 가져온다
from .incidents import IncidentStore  # incidents에서 IncidentStore를 가져온다

logger = logging.getLogger(__name__)  # 모듈 이름으로 점검 워커 로그를 구분한다


def registered_target(run, fingerprint):  # 실행, 지문을 받아 점검 워커의 registered_target 작업을 처리한다
    settings = load_settings()  # load_settings 호출 결과를 설정 값으로 사용한다
    node = settings.nodes.get(run.node_id)  # get 호출 결과를 노드 값으로 사용한다
    if node is None or node.fingerprint() != fingerprint or settings.revision != run.revision:  # 노드 값이 있는지 확인한다
        raise AuditUnavailable("대상 등록 또는 점검 커밋이 변경되었습니다. 현재 등록을 확인하세요.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
    return settings, node  # 점검 워커 처리 결과를 호출부에 반환한다


def process_unix_fix(store: AuditStore) -> bool:  # 점검 워커에서 process_unix_fix 조건을 판정한다
    job = store.fixes.claim()  # claim 호출 결과를 작업 값으로 사용한다
    if not job:  # 작업 조건이 성립하지 않는 경우를 처리한다
        return False  # 점검 워커 조건의 판정 결과를 거짓으로 반환한다
    run = store.fixes.audit_run(job)  # audit_run 호출 결과를 실행 값으로 사용한다
    fingerprint = job["enrollment_hash"]  # 지정한 위치에서 지문을 읽는다
    operation = job["operation"]  # 지정한 위치에서 operation을 읽는다
    result = None  # 결과 값이 아직 없음을 나타낸다
    conditional = {}  # conditional 항목을 모을 빈 공간을 준비한다
    try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
        settings, node = registered_target(run, fingerprint)  # 설정, 노드를 결과에서 나누어 받는다
        if job["code"] == "linux.auditd.service" and not node.allow_auditd_repair:  # 코드 값이 비교 기준과 일치하는지 확인한다
            raise AuditUnavailable("이 노드에는 감사 서비스 조치가 승인되어 있지 않습니다.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
        if operation == "apply":  # operation 값이 비교 기준과 일치하는지 확인한다
            approved = FixResult.model_validate(job["preview"])  # model_validate 호출 결과를 approved 값으로 사용한다
            fresh = collect_unix_fix(run, node, settings, job["code"], "preview")  # collect_unix_fix 호출 결과를 fresh 값으로 사용한다
            if not actionable(fresh.model_dump()) or (approved.plan, approved.before) != (fresh.plan, fresh.before):  # actionable 값이 비교 기준과 일치하는지 확인한다
                raise AuditUnavailable("현재 설정이 미리보기와 다릅니다. 변경 계획을 다시 확인하세요.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
            if is_dbms(job["code"]) and fresh.consent_required:  # 코드 조건에 따라 점검 워커 처리를 나눈다
                if not job["consent"]:  # consent 조건이 성립하지 않는 경우를 처리한다
                    raise AuditUnavailable("조치 영향에 대한 명시적 동의가 필요합니다.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
                conditional = {"consent_flag": fresh.consent_flag}  # 점검 워커의 conditional을 정한다
            settings, node = registered_target(run, fingerprint)  # 설정, 노드를 결과에서 나누어 받는다
        result = collect_unix_fix(run, node, settings, job["code"], operation,  # collect_unix_fix 호출 결과를 결과 값으로 사용한다
                                  consent=job["consent"], backup_id=job["backup_id"], **conditional)  # 점검 워커의 consent을 정한다
        expected = {"preview": {"planned"}, "apply": {"applied", "no_change", "planned"}, "rollback": {"rolled_back"}}  # 점검 워커의 예상을 정한다
        web_compliant = job["code"].startswith("WEB-") and result.outcome == "no_change"  # web_compliant 값을 결정할 조건을 비교한다
        accepted = (operation == "preview" and (result.standby_skipped or web_compliant)) or (  # 접수 값을 결정할 조건을 비교한다
            operation == "apply" and result.partial  # 점검 워커 값과 기대값을 비교한다
        )  # process_unix_fix의 인수 구성을 마친다
        if result.outcome not in expected[operation] and not accepted:  # result.outcome 조건이 성립하지 않는 경우를 처리한다
            raise AuditUnavailable(result.message or f"CCE 조치 결과 {result.outcome}")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
        registered_target(run, fingerprint)  # 점검 워커에서 registered_target을 호출한다
    except AuditUnavailable as exc:  # 점검 워커에서 AuditUnavailable를 받아 처리한다
        store.fixes.finish(job, result, str(exc))  # 점검 워커에서 finish을 호출한다
    except Exception as exc:  # 점검 워커에서 Exception을 받아 처리한다
        logger.error("CCE fix %s failed with %s", job["id"], type(exc).__name__)  # 점검 워커 처리 중 확인한 내용을 로그에 남긴다
        store.fixes.finish(job, result, "CCE 조치 워커 오류가 발생했습니다. 현재 상태를 확인하세요.")  # 점검 워커에서 finish을 호출한다
    else:  # 점검 워커에서 앞 조건에 해당하지 않는 경우를 처리한다
        store.fixes.finish(job, result)  # 점검 워커에서 finish을 호출한다
        if operation != "preview":  # operation 값이 비교 기준과 일치하는지 확인한다
            try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
                store.enqueue({run.node_id: node}, run.revision, audit_scope=run.audit_scope)  # 점검 워커에서 enqueue를 호출한다
            except PendingRun:  # 점검 워커에서 처리 중 발생한 오류를 받아 처리한다
                pass  # 이 분기에서는 추가 처리 없이 진행한다
    return True  # 점검 워커 조건의 판정 결과를 참으로 반환한다


def process_one(store: AuditStore) -> bool:  # 점검 워커에서 process_one 조건을 판정한다
    assignment = store.claim()  # claim 호출 결과를 assignment 값으로 사용한다
    if assignment is None:  # assignment 값이 있는지 확인한다
        return process_unix_fix(store)  # process_unix_fix 호출 결과를 반환한다
    run, fingerprint = assignment  # 실행, 지문을 결과에서 나누어 받는다

    def publish(progress):  # 진행률을 받아 점검 워커의 publish 작업을 처리한다
        try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
            store.record_progress(run.id, progress)  # 점검 워커에서 record_progress을 호출한다
        except psycopg.Error as exc:  # 점검 워커에서 Error을 받아 처리한다
            logger.warning("Audit %s progress update failed with %s", run.id, type(exc).__name__)  # 점검 워커 처리 중 확인한 내용을 로그에 남긴다

    try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
        settings, node = registered_target(run, fingerprint)  # 설정, 노드를 결과에서 나누어 받는다
        if run.web16_plan_id:  # run.web16_plan_id 조건에 따라 점검 워커 처리를 나눈다
            raise AuditUnavailable("이전 WEB-16 계획은 만료되었습니다. 다시 점검하세요.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
        elif run.kind == "repair" and not node.allow_auditd_repair:  # run.kind 값이 비교 기준과 일치하는지 확인한다
            raise AuditUnavailable("이 노드에는 자동 조치가 승인되어 있지 않습니다.")  # 점검 워커에서 AuditUnavailable를 호출부에 전달한다
        else:  # 점검 워커에서 앞 조건에 해당하지 않는 경우를 처리한다
            report = collect_report(run, node, settings, on_progress=publish)  # collect_report 호출 결과를 보고서 값으로 사용한다
        registered_target(run, fingerprint)  # 점검 워커에서 registered_target을 호출한다
    except AuditUnavailable as exc:  # 점검 워커에서 AuditUnavailable를 받아 처리한다
        store.finish(run, None, str(exc))  # 점검 워커에서 finish을 호출한다
    except Exception as exc:  # 점검 워커에서 Exception을 받아 처리한다
        logger.error("Audit %s failed with %s", run.id, type(exc).__name__)  # 점검 워커 처리 중 확인한 내용을 로그에 남긴다
        store.finish(run, None, "실행 워커 오류가 발생했습니다. 노드 상태를 다시 확인하세요.")  # 점검 워커에서 finish을 호출한다
    else:  # 점검 워커에서 앞 조건에 해당하지 않는 경우를 처리한다
        store.finish(run, report)  # 점검 워커에서 finish을 호출한다
    return True  # 점검 워커 조건의 판정 결과를 참으로 반환한다


def main():  # 점검 워커에서 명령행 인수를 받아 요청한 작업을 실행한다
    parser = argparse.ArgumentParser(description="Process an enrolled node's CCE audit jobs")  # ArgumentParser 호출 결과를 parser 값으로 사용한다
    parser.add_argument("--init-only", action="store_true")  # 점검 워커에서 add_argument을 호출한다
    parser.add_argument("--sql-directory", type=Path, help="mgmt-db SQL directory for management schemas")  # 점검 워커에서 add_argument을 호출한다
    parser.add_argument("--once", action="store_true")  # 점검 워커에서 add_argument을 호출한다
    args = parser.parse_args()  # parse_args 호출 결과를 인수 값으로 사용한다
    logging.basicConfig(level=logging.INFO)  # 점검 워커에서 basicConfig을 호출한다
    try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
        dsn = database_dsn()  # database_dsn 호출 결과를 dsn 값으로 사용한다
    except ValueError as exc:  # 점검 워커에서 ValueError을 받아 처리한다
        raise SystemExit(str(exc)) from None  # 점검 워커의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
    store = AuditStore(dsn)  # AuditStore 호출 결과를 저장소 값으로 사용한다
    store.initialize()  # 점검 워커에서 initialize를 호출한다
    if args.sql_directory:  # args.sql_directory 조건에 따라 점검 워커 처리를 나눈다
        IncidentStore(dsn).initialize(args.sql_directory)  # 점검 워커에서 IncidentStore를 호출한다
    if args.init_only:  # args.init_only 조건에 따라 점검 워커 처리를 나눈다
        return  # 점검 워커 처리를 여기서 끝낸다
    while True:  # 점검 워커의 반복을 계속할 조건을 확인한다
        try:  # 점검 워커 작업 중 발생할 예외를 이 범위에서 처리한다
            worked = process_one(store)  # process_one 호출 결과를 worked 값으로 사용한다
        except psycopg.Error as exc:  # 점검 워커에서 Error을 받아 처리한다
            logger.warning("Audit database operation failed with %s", type(exc).__name__)  # 점검 워커 처리 중 확인한 내용을 로그에 남긴다
            if args.once:  # args.once 조건에 따라 점검 워커 처리를 나눈다
                raise SystemExit(1) from None  # 점검 워커의 내부 예외 대신 호출부에 전달할 오류를 발생시킨다
            worked = False  # worked를 거짓으로 설정한다
        if args.once:  # args.once 조건에 따라 점검 워커 처리를 나눈다
            return  # 점검 워커 처리를 여기서 끝낸다
        if not worked:  # worked 조건이 성립하지 않는 경우를 처리한다
            time.sleep(2)  # 점검 워커에서 sleep을 호출한다


if __name__ == "__main__":  # 이름 값이 비교 기준과 일치하는지 확인한다
    main()  # 점검 워커에서 main을 호출한다
