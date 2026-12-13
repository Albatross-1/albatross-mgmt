import argparse
import logging
import time
from pathlib import Path

import psycopg

from .audit_runner import AuditUnavailable, collect_report, collect_unix_fix, collect_web16_change, load_settings
from .audit_fixes import actionable
from .audit_models import FixResult, is_dbms
from .audit_store import AuditStore, PendingRun
from .database_settings import database_dsn
from .incidents import IncidentStore

logger = logging.getLogger(__name__)


def registered_target(run, fingerprint):
    settings = load_settings()
    node = settings.nodes.get(run.node_id)
    if node is None or node.fingerprint() != fingerprint or settings.revision != run.revision:
        raise AuditUnavailable("대상 등록 또는 점검 커밋이 변경되었습니다. 현재 등록을 확인하세요.")
    return settings, node


def process_web16_plan(store: AuditStore) -> bool:
    assignment = store.claim_web16_plan()
    if assignment is None:
        return False
    plan_id, source, fingerprint = assignment
    try:
        settings, node = registered_target(source, fingerprint)
        change = collect_web16_change(source, node, settings)
        registered_target(source, fingerprint)
    except AuditUnavailable as exc:
        store.finish_web16_plan(plan_id, None, str(exc))
    except Exception as exc:
        logger.error("WEB-16 plan %s failed with %s", plan_id, type(exc).__name__)
        store.finish_web16_plan(plan_id, None, "변경 계획을 읽는 중 워커 오류가 발생했습니다.")
    else:
        store.finish_web16_plan(plan_id, change)
    return True


def process_unix_fix(store: AuditStore) -> bool:
    job = store.fixes.claim()
    if not job:
        return False
    run = store.fixes.audit_run(job)
    fingerprint = job["enrollment_hash"]
    operation = job["operation"]
    result = None
    conditional = {}
    try:
        settings, node = registered_target(run, fingerprint)
        if job["code"] == "linux.auditd.service" and not node.allow_auditd_repair:
            raise AuditUnavailable("이 노드에는 감사 서비스 조치가 승인되어 있지 않습니다.")
        if operation == "apply":
            approved = FixResult.model_validate(job["preview"])
            fresh = collect_unix_fix(run, node, settings, job["code"], "preview")
            if not actionable(fresh.model_dump()) or (approved.plan, approved.before) != (fresh.plan, fresh.before):
                raise AuditUnavailable("현재 설정이 미리보기와 다릅니다. 변경 계획을 다시 확인하세요.")
            if is_dbms(job["code"]) and fresh.consent_required:
                if not job["consent"]:
                    raise AuditUnavailable("조치 영향에 대한 명시적 동의가 필요합니다.")
                conditional = {"consent_flag": fresh.consent_flag}
            settings, node = registered_target(run, fingerprint)
        result = collect_unix_fix(run, node, settings, job["code"], operation,
                                  consent=job["consent"], backup_id=job["backup_id"], **conditional)
        expected = {"preview": {"planned"}, "apply": {"applied", "no_change", "planned"}, "rollback": {"rolled_back"}}
        accepted = (operation == "preview" and result.standby_skipped) or (operation == "apply" and result.partial)
        if result.outcome not in expected[operation] and not accepted:
            raise AuditUnavailable(result.message or f"CCE 조치 결과 {result.outcome}")
        registered_target(run, fingerprint)
    except AuditUnavailable as exc:
        store.fixes.finish(job, result, str(exc))
    except Exception as exc:
        logger.error("CCE fix %s failed with %s", job["id"], type(exc).__name__)
        store.fixes.finish(job, result, "CCE 조치 워커 오류가 발생했습니다. 현재 상태를 확인하세요.")
    else:
        store.fixes.finish(job, result)
        if operation != "preview":
            try:
                store.enqueue({run.node_id: node}, run.revision, audit_scope=run.audit_scope)
            except PendingRun:
                pass
    return True


def process_one(store: AuditStore) -> bool:
    assignment = store.claim()
    if assignment is None:
        return process_unix_fix(store) or process_web16_plan(store)
    run, fingerprint = assignment

    def publish(progress):
        try:
            store.record_progress(run.id, progress)
        except psycopg.Error as exc:
            logger.warning("Audit %s progress update failed with %s", run.id, type(exc).__name__)

    try:
        settings, node = registered_target(run, fingerprint)
        if run.web16_plan_id:
            change = store.web16_change_for_apply(run, fingerprint)
            if change is None or not change.actionable:
                raise AuditUnavailable("현재 점검 결과에 유효한 WEB-16 변경 계획이 없습니다.")
            collect_web16_change(run, node, settings, expected_plan=change.plan_hash)
            registered_target(run, fingerprint)
            try:
                report = collect_report(run, node, settings, on_progress=publish)
                if not any(row.scope == "Nginx" and row.code == "WEB-16" for row in report.findings):
                    raise AuditUnavailable("재점검 결과에 WEB-16 항목이 없습니다.")
            except AuditUnavailable as exc:
                raise AuditUnavailable(f"변경 후 재점검에 실패했습니다. Nginx를 다시 점검하세요. {exc}") from None
        elif run.kind == "repair" and not node.allow_auditd_repair:
            raise AuditUnavailable("이 노드에는 자동 조치가 승인되어 있지 않습니다.")
        else:
            report = collect_report(run, node, settings, on_progress=publish)
        registered_target(run, fingerprint)
    except AuditUnavailable as exc:
        store.finish(run, None, str(exc))
    except Exception as exc:
        logger.error("Audit %s failed with %s", run.id, type(exc).__name__)
        store.finish(run, None, "실행 워커 오류가 발생했습니다. 노드 상태를 다시 확인하세요.")
    else:
        store.finish(run, report)
    return True


def main():
    parser = argparse.ArgumentParser(description="Process an enrolled node's CCE audit jobs")
    parser.add_argument("--init-only", action="store_true")
    parser.add_argument("--sql-directory", type=Path, help="mgmt-db SQL directory for management schemas")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        dsn = database_dsn()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    store = AuditStore(dsn)
    store.initialize()
    if args.sql_directory:
        IncidentStore(dsn).initialize(args.sql_directory)
    if args.init_only:
        return
    while True:
        try:
            worked = process_one(store)
        except psycopg.Error as exc:
            logger.warning("Audit database operation failed with %s", type(exc).__name__)
            if args.once:
                raise SystemExit(1) from None
            worked = False
        if args.once:
            return
        if not worked:
            time.sleep(2)


if __name__ == "__main__":
    main()
