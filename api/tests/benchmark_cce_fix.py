"""격리 컨테이너에서 실제 플레이북과 임시 파일만 쓰는 CCE 계약 v2 스크립트를 측정한다."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import audit_runner, audit_worker
from app.audit_models import NodeSettings
from app.audit_store import AuditStore
from tests.test_cce_fix_snapshot import metadata

NODE = "i-00000000000000001"
CODE = "U-02"
DSN = "postgresql://postgres@127.0.0.1:5432/audit_test"
ROOT = Path(__file__).resolve().parents[2] / "ansible/audit"


def fixture(folder):
    """임시 저장소에 점검 68개와 조치 한 개를 준비한다. 운영 SSH와 외부 Git은 사용하지 않는다."""
    def git(*args):
        return subprocess.check_output(["git", "-C", folder, *args], text=True).strip()

    def commit():
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-qm", "fixture")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    (folder / "check").mkdir()
    (folder / "fix").mkdir()
    marker = folder / "applied"
    times = folder / "times"
    info = metadata(CODE)
    before = {"code": CODE, "status": "fail", "evidence": "fixture"}
    proposed = dict(schema_version=1, contract_version=2, code=CODE, operation="dry-run",
                    changed=False, backup_id=None, reason_code="planned", rollback="not_requested",
                    plan=["fixture"], outcome="planned", message="", before=before, after=None)
    done = dict(proposed, operation="apply", outcome="applied", changed=True, reason_code="applied",
                backup_id="20261221T000000Z.abcdefgh", after={**before, "status": "pass"})

    def quoted(data):
        return shlex.quote(json.dumps(data))

    (folder / f"fix/{CODE}-fix.sh").write_text(f"""
set -eu
case "$1" in
  --contract-version) echo 2 ;;
  --describe) echo {quoted(info)} ;;
  --dry-run) date +%s%N >> {times}
    if test -e {folder}/drift; then echo {quoted(dict(proposed, plan=["changed"]))}
    else echo {quoted(proposed)}; fi ;;
  --apply) date +%s%N >> {times}; touch {marker}; echo {quoted(done)} ;;
  *) exit 2 ;;
esac
""")
    for name in ("fix_common.sh", "fix_state.py", "fix_pam.sh"):
        (folder / "fix" / name).write_text("# fixture\n")
    controls = json.loads((ROOT / "files/kisa_controls.json").read_text())
    for entry in controls:
        if entry["scope"] == "linux" and entry["method"] == "automatic":
            code = entry["id"]
            name = "auditd" if code == "linux.auditd.service" else code
            result = {"status": "pass", "evidence": "fixture"}
            check = f"echo {quoted(result)}\n"
            if code == CODE:
                check = f"if test ! -e {marker}; then echo {quoted(before)}; exit 0; fi\n" + check
            (folder / f"check/{name}.sh").write_text(check)
    upstream = commit()
    shutil.copytree(ROOT, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("checks", "__pycache__"))
    shutil.copytree(folder / "check", folder / "files/checks/unix")
    (folder / audit_runner.FIX_PIN).write_text(f"{upstream}\nmain\n")
    (folder / audit_runner.FIX_INDEX).write_text(json.dumps({"revision": upstream, "controls": {CODE: info}}))
    node = NodeSettings(name="bench", address="127.0.0.1", ssh_user="bench", ssh_port=22)
    nodes = {f"i-{index:017d}": node.model_copy(update={"name": f"bench-{index}"}) for index in range(1, 4)}
    return audit_runner.AuditSettings(commit(), folder, nodes, folder / "unused", None)


def local_only(path, run, node, settings, variables):
    host = {"ansible_connection": "local", "ansible_become": False,
            "ansible_python_interpreter": sys.executable, "albatross_report_path": str(path.parent / "report.json"),
            "albatross_audit_scope": run.audit_scope, **variables}
    path.write_text(json.dumps({"all": {"hosts": {"target": host}}}))


def measure(store, settings):
    node = settings.nodes[NODE]
    nodes = {NODE: node}
    revision = settings.revision
    results = {}
    fix = store.fixes

    def current():
        return fix.get(NODE, node.fingerprint(), CODE)

    def one(stage):
        start = time.monotonic()
        assert audit_worker.process_one(store)
        results[stage] = round(time.monotonic() - start, 3)
        print(stage, results[stage], flush=True)

    store.enqueue(nodes, revision, audit_scope="linux")
    one("initial")
    baseline = store.current_detail(NODE, node)
    assert baseline and len(baseline.report.findings) == 68, store.current_runs(nodes)
    fix.queue(NODE, node, revision, CODE, "preview", source_id=baseline.id)
    one("preview")
    assert current().state == "ready", current().error
    reject = os.environ.get("CCE_BENCH_DRIFT") == "1"
    if reject:
        (settings.repo / "drift").touch()
    fix.queue(NODE, node, revision, CODE, "apply", source_id=baseline.id, job_id=current().id)
    start = time.time()
    one("confirm_apply")
    if reject:
        assert current().state == "failed" and "미리보기" in current().error, current().error
        assert not (settings.repo / "applied").exists()
        assert not current().recheck_id
        print("설정 변경 감지, 적용과 재점검 모두 차단", flush=True)
        return
    assert current().state == "succeeded", current().error
    at = [int(line) / 1e9 for line in (settings.repo / "times").read_text().splitlines()]
    assert len(at) == 3
    results["until_verified_preview_script"] = round(at[1] - start, 3)
    results["before_apply_script"] = round(at[2] - start, 3)
    results["apply_script_to_finish"] = round(results["confirm_apply"] - (at[2] - start), 3)
    one("recheck")
    refreshed = store.current_detail(NODE, node)
    assert refreshed.id != baseline.id, store.current_runs(nodes)
    rows = {item.code: item for item in refreshed.report.findings}
    assert len(rows) == 68 and rows[CODE].status == "pass"
    if getattr(current(), "recheck_id", None):
        assert current().recheck_id == refreshed.id and current().recheck_state == "succeeded"
        assert {key for key, row in rows.items() if row.checked_at == refreshed.finished_at} == {CODE, "U-03"}
    results["rechecked"] = sum(row.checked_at == refreshed.finished_at for row in rows.values())
    results["end_to_end"] = round(sum(results[k] for k in ("preview", "confirm_apply", "recheck")), 3)
    # 세 서버를 동시에 접수하고, 기존 단일 워커와 새 워커의 실제 처리 폭으로 비교한다.
    jobs = store.enqueue(settings.nodes, revision, audit_scope="linux")
    clock = time.monotonic()
    if hasattr(audit_worker, "run_pool"):
        audit_worker.run_pool(store, drain=True)
    else:
        for _ in jobs:
            assert audit_worker.process_one(store)
    results["three_nodes"] = round(time.monotonic() - clock, 3)
    details = [store.current_detail(key, value) for key, value in settings.nodes.items()]
    assert all(detail and detail.id in {job.id for job in jobs} for detail in details)
    results["queue_wait"] = sorted(round((detail.started_at - detail.requested_at).total_seconds(), 3) for detail in details)
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    if os.environ.get("ALBATROSS_AUDIT_TEST_DSN") != DSN or os.geteuid() == 0 or not Path("/.dockerenv").exists():
        raise SystemExit("전용 Docker 테스트 환경이 필요합니다.")
    with TemporaryDirectory() as scratch:
        settings = fixture(Path(scratch))
        store = AuditStore(DSN)
        store.initialize()
        with patch.object(audit_worker, "load_settings", return_value=settings), \
                patch.object(audit_runner, "write_inventory", local_only):
            measure(store, settings)
