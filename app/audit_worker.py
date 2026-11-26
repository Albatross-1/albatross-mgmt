import argparse
import logging
import time

import psycopg

from .audit_runner import AuditUnavailable, collect_report, load_settings
from .audit_store import AuditStore
from .database_settings import database_dsn

logger = logging.getLogger(__name__)


def process_one(store: AuditStore) -> bool:
    assignment = store.claim()
    if assignment is None:
        return False
    run, fingerprint = assignment
    try:
        settings = load_settings()
        node = settings.nodes.get(run.node_id)
        if node is None or node.fingerprint() != fingerprint:
            raise AuditUnavailable("대상 등록이 변경되었습니다. 현재 등록을 확인하세요.")
        if run.kind == "repair" and not node.allow_auditd_repair:
            raise AuditUnavailable("이 노드에는 자동 조치가 승인되어 있지 않습니다.")
        report = collect_report(run, node, settings)
        current = load_settings()
        registered = current.nodes.get(run.node_id)
        if registered is None or registered.fingerprint() != fingerprint or current.revision != run.revision:
            raise AuditUnavailable("점검 중 대상 등록 또는 점검 커밋이 변경되었습니다.")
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
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        dsn = database_dsn()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    store = AuditStore(dsn)
    store.initialize()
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
