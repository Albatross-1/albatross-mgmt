"""서비스 중지 시점의 DB 백업과, 그 백업으로 이어 가는 삭제를 관리 DB와 AWS 없이 검증한다."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from app import ansible_workflow as workflow
from app.ansible_workflow import DeploymentStore
from app.terraform_runs import TerraformEvent, TerraformRunDetail
from tests import test_terraform_destroy_backup as destroy

BACKUP, OTHER, BUCKET, STACK = destroy.BACKUP, destroy.OLD_BACKUP, destroy.BUCKET, destroy.STACK
PRIMARY, STANDBY, CREATED = destroy.PRIMARY, destroy.STANDBY, destroy.CREATED
REPOSITORY = Path(__file__).resolve().parents[2]
OFF = "stopped unit=yes apps=unknown"


def load_worker():
    path = REPOSITORY / "deploy/scripts/ansible-web-worker.py"
    spec = importlib.util.spec_from_file_location("ansible_web_worker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeCli:
    """호스트 AWS CLI. 명령 인자를 해석해 두 DB EC2와 버킷의 응답을 낸다."""

    def __init__(self):
        self.calls = []
        self.state = {PRIMARY: "running", STANDBY: "running"}
        self.agents = {PRIMARY, STANDBY}
        self.probes = {PRIMARY: "primary unit=yes apps=1", STANDBY: "standby unit=yes apps=1"}
        self.results = {PRIMARY: BACKUP, STANDBY: "standby"}
        self.pending = False
        self.errors = {}
        self.manifest = {"schema": 1, "project": STACK, "source_instance_id": PRIMARY, "database": "app",
                         "backup_id": BACKUP, "archive_sha256": "0" * 64, "archive_bytes": 2048, "created_at": CREATED}
        self.size = 2048
        self.scripts = []

    def __call__(self, arguments, **_options):
        arguments = list(arguments)
        option = lambda name: arguments[arguments.index(name) + 1]  # noqa: E731
        operation = arguments[2] if arguments[1] != "s3" else "s3-cp"
        self.calls.append(operation)
        if code := self.errors.get(operation):
            return subprocess.CompletedProcess(arguments, 255, b"", (
                f"\nAn error occurred ({code}) when calling the Fixture operation: fixture\n").encode())
        if operation == "describe-instances":
            reply = {"Reservations": [{"Instances": [
                {"InstanceId": node, "State": {"Name": state}} for node, state in self.state.items()]}]}
        elif operation == "describe-instance-information":
            reply = {"InstanceInformationList": [{"InstanceId": node, "PingStatus": "Online"} for node in self.agents]}
        elif operation == "send-command":
            self.scripts.append(json.loads(option("--parameters")))
            reply = {"Command": {"CommandId": str(len(self.scripts))}}
        elif operation == "get-command-invocation":
            probing = self.scripts[int(option("--command-id")) - 1]["commands"] == [workflow.PROBE]
            node = option("--instance-id")
            text = (f"albatross-db state={self.probes[node]}\n" if probing
                    else f"albatross-backup result={self.results[node]}\n")
            reply = ({"Status": "InProgress"} if self.pending and not probing
                     else {"Status": "Success", "StandardOutputContent": text})
        elif operation == "get-caller-identity":
            reply = {"Account": "123456789012"}
        elif operation == "s3-cp":
            assert arguments[3] == f"s3://{BUCKET}/backups/{BACKUP}/manifest.json", arguments
            reply = self.manifest
        else:
            reply = {"ContentLength": self.size}
        return subprocess.CompletedProcess(arguments, 0, json.dumps(reply).encode(), b"")


@skipUnless(sys.platform == "linux", "The Ansible host worker uses Linux file locking")
class ServiceStopTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.module = load_worker()
        self.store = DeploymentStore(self.folder)
        self.state = json.dumps(destroy.stack_state(*destroy.PATRONI)).encode()
        self.targets = {PRIMARY: ("10.0.0.5", "db"), STANDBY: ("10.0.0.6", "db_standby"),
                        "api-a": ("10.0.0.7", "api"), "web-a": ("10.0.0.8", "web")}
        self.observed, self.api_unit = "running", "active"
        self.cli, self.elapsed, self.order = FakeCli(), 0.0, []
        self.stopped_ec2 = set()
        self.stack = Mock(id=STACK, project=STACK, region="ap-northeast-2", config={})
        self.stack.reserve.side_effect = lambda **_options: nullcontext()
        self.stack.state.side_effect = lambda: self.state
        self.stack.as_controller.side_effect = lambda *arguments: list(arguments)
        worker = self.worker = self.module.Worker.__new__(self.module.Worker)
        worker.stacks, worker.console, worker.workspace = {STACK: self.stack}, self.folder, self.store
        worker.uid, worker.revision = f"{os.getuid()}:{os.getgid()}", "a" * 64
        worker.prepare = self.prepare
        worker.inspect_services = Mock(side_effect=lambda *_args: (self.observed, True, False))
        worker.service = Mock(side_effect=self.service)
        self.enterContext(patch.object(self.module.time, "monotonic", side_effect=lambda: self.elapsed))
        self.enterContext(patch.object(self.module.time, "sleep", side_effect=self.wait))
        self.enterContext(patch.object(self.module.subprocess, "run", side_effect=self.aws))

    def wait(self, seconds):
        self.elapsed += seconds

    def aws(self, arguments, **options):
        if arguments[2] == "send-command" and "systemctl start albatross-db-backup" in "".join(arguments):
            self.order.append("backup")
        return self.cli(arguments, **options)

    def service(self, _run, _stack, _root, unit, action, _db, **_options):
        self.order.append(f"{unit}:{action}")

    def prepare(self, _run, _stack, root, _record):
        progress = root / "progress"
        progress.mkdir()
        active = self.api_unit == "active"
        (progress / "fastapi-api-a.json").write_text(json.dumps(
            {"installed": True, "unit": self.api_unit, "listening": active}))
        return nullcontext((self.state, self.targets, PRIMARY, self.stopped_ec2))

    def stop(self, action="stop"):
        self.order.clear()
        self.store.submit(STACK, str(uuid4()), "a" * 64, None, action)
        self.worker.deploy(self.store.claim_deployment(STACK))
        return self.store.deployments(STACK)[0]

    def backup_event(self, run):
        return [event for event in run["events"] if event["step"] == "stop_backup"][-1]

    def console(self):
        path = workflow.Path(self.module.spool_path(self.folder, STACK))
        _, rows = self.module.ConsoleSpool(path).read(None)
        return [json.loads(payload).get("text") for _, _, payload in rows]

    def test_backup_runs_between_fastapi_and_patroni(self):
        run = self.stop()
        self.assertEqual(run["status"], "succeeded")
        self.assertEqual(self.order, ["nginx:stop", "fastapi:stop", "backup", "postgresql:stop"])
        saved = self.backup_event(run)
        self.assertEqual((saved["status"], saved["code"], saved["backup_id"]), ("succeeded", "backup_verified", BACKUP))
        self.assertEqual(datetime.fromisoformat(saved["backup_at"]), datetime.fromisoformat(CREATED))
        self.assertIn(f"중지 전 DB 백업 확인 · {BACKUP} · 2026-12-14 12:00:00 KST", self.console())
        self.assertEqual(self.cli.scripts[1]["commands"], [workflow.BACKUP])

    def test_failures_are_reported_and_the_stop_continues(self):
        cases = {
            "db_server_stopped": lambda cli: cli.state.update({STANDBY: "stopped"}),
            "db_ssm_offline": lambda cli: cli.agents.discard(STANDBY),
            "db_service_stopped": lambda cli: cli.probes.update({STANDBY: OFF}),
            "backup_primary_missing": lambda cli: cli.results.update({PRIMARY: "standby"}),
            "backup_upload_failed": lambda cli: cli.results.update({PRIMARY: "upload"}),
            "backup_failed": lambda cli: cli.results.update({PRIMARY: "failed"}),
            "backup_permission_denied": lambda cli: cli.errors.update({"send-command": "AccessDeniedException"}),
            "backup_bucket_missing": lambda cli: cli.errors.update({"head-bucket": "404"}),
            "backup_unverified": lambda cli: setattr(cli, "size", 1),
            "backup_aws_unavailable": lambda cli: cli.errors.update({"describe-instances": "InternalError"}),
        }
        for code, change in cases.items():
            with self.subTest(code=code):
                self.cli = FakeCli()
                change(self.cli)
                run = self.stop()
                self.assertEqual(run["status"], "succeeded")
                self.assertEqual(self.order[-1], "postgresql:stop")
                event = self.backup_event(run)
                self.assertEqual((event["status"], event["code"]), ("failed", code))
                self.assertIn(f"중지 전 백업 실패: {workflow.BACKUP_REASONS[code]}", self.console())
        for wrong in ({"project": "another"}, {"source_instance_id": STANDBY}, {"schema": 2}, {"archive_bytes": None}):
            with self.subTest(wrong=wrong):
                self.cli = FakeCli()
                self.cli.manifest |= wrong
                self.assertEqual(self.backup_event(self.stop())["code"], "backup_unverified")

    def test_unexpected_aws_cli_output_does_not_stop_the_stop(self):
        with patch.object(self.module.subprocess, "run",
                          return_value=subprocess.CompletedProcess([], 0, b"not json", b"")):
            run = self.stop()
        self.assertEqual((run["status"], self.backup_event(run)["code"]), ("succeeded", "backup_error"))
        with patch.object(self.module.subprocess, "run", side_effect=subprocess.TimeoutExpired("aws", 45)):
            run = self.stop()
        self.assertEqual((run["status"], self.backup_event(run)["code"]), ("succeeded", "backup_aws_unavailable"))

    def test_slow_backup_ends_within_five_minutes_and_keeps_the_eight_minutes_for_the_stop(self):
        self.cli.pending = True
        self.worker.service.side_effect = lambda *args, **options: (self.service(*args, **options), self.wait(150))
        run = self.stop()
        self.assertEqual(self.backup_event(run)["code"], "backup_timeout")
        self.assertEqual((run["status"], self.order[-1]), ("succeeded", "postgresql:stop"))
        backup = self.elapsed - 3 * 150
        self.assertLessEqual(backup, self.module.STOP_BACKUP_TIMEOUT)
        self.assertGreater(self.elapsed, self.module.SERVICE_OPERATION_TIMEOUT)

    def test_single_database_stop_is_unchanged(self):
        del self.targets[STANDBY]
        self.state = json.dumps(destroy.stack_state((PRIMARY, "db"))).encode()
        for observed in ("running", "stopped"):
            self.observed = observed
            run = self.stop()
            self.assertEqual(run["status"], "succeeded")
            self.assertFalse([event for event in run["events"] if event["step"] == "stop_backup"])
        self.assertEqual(self.cli.calls, [])

    def test_stack_without_s3_backups_is_skipped_not_failed(self):
        self.state = json.dumps(destroy.stack_state(*destroy.PATRONI, backups=False)).encode()
        for observed in ("running", "stopped"):
            self.observed = observed
            event = self.backup_event(self.stop())
            self.assertEqual((event["status"], event["code"]), ("skipped", "backup_disabled"))
        self.assertFalse([line for line in self.console() if line and "실패" in line])

    def test_repeated_stop_keeps_the_earlier_backup_and_its_time(self):
        first = self.backup_event(self.stop())
        self.observed = "stopped"
        for _ in range(2):
            run = self.stop()
            kept = self.backup_event(run)
            self.assertEqual(self.order, [])
            self.assertEqual((kept["code"], kept["backup_id"], kept["verified_at"]),
                             ("earlier_backup_kept", BACKUP, first["observed_at"]))
            self.assertIn("already_stopped", [event["code"] for event in run["events"]])

    def test_retry_after_a_failed_patroni_stop_keeps_the_backup_only_if_fastapi_stayed_down(self):
        def fail(*args, **options):
            self.service(*args, **options)
            if args[3] == "postgresql":
                raise self.module.Blocked("stop_verification_failed")
        self.worker.service.side_effect = fail
        self.assertEqual(self.stop()["status"], "failed")
        self.worker.service.side_effect = self.service
        self.observed, self.cli.probes[PRIMARY] = "partial", OFF
        for unit, expected in (("inactive", "earlier_backup_kept"), ("active", "db_service_stopped"),
                               ("inactive", "db_service_stopped")):
            with self.subTest(unit=unit, expected=expected):
                self.api_unit = unit
                self.assertEqual(self.backup_event(self.stop())["code"], expected)

    def test_stopped_without_any_backup_is_reported(self):
        self.observed = "stopped"
        event = self.backup_event(self.stop())
        self.assertEqual((event["status"], event["code"]), ("failed", "stop_backup_missing"))
        self.assertIn("이 상태로는 인프라 삭제가 막힙니다. 서비스 가동 후 다시 중지하세요.", self.console())


class DestroyAfterStopTests(destroy.DestroyBackupTests):
    """삭제 시험의 준비 과정만 쓰고 기존 시험은 다시 실행하지 않는다."""

    def setUp(self):
        super().setUp()
        self.workspace = DeploymentStore(self.services)
        self.launched = datetime.now(UTC) - timedelta(days=1)
        self.aws.ec2.describe_instances.side_effect = lambda InstanceIds: {"Reservations": [{"Instances": [
            {"InstanceId": node, "State": {"Name": self.aws.states[node]}, "LaunchTime": self.launched}
            for node in InstanceIds]}]}
        self.off()

    def off(self, state="running"):
        for node in (PRIMARY, STANDBY):
            self.aws.states[node] = state
            self.aws.probes[node] = OFF

    def service(self, action="stop", *events, finished="succeeded"):
        self.workspace.submit(STACK, str(uuid4()), "a" * 64, None, action)
        run = self.workspace.claim_deployment(STACK)
        for status, code, backup in events:
            self.workspace.record(run["run_id"], "stop_backup", status, code, backup=backup)
        self.workspace.record(run["run_id"], "deployment", finished, "deployment_succeeded", finished=finished)

    def stopped(self, **options):
        self.service("stop", ("running", "backup_running", None),
                     ("succeeded", "backup_verified", {"backup_id": BACKUP, "backup_at": CREATED}), **options)

    def accepted(self):
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        saved = self.backup_event(run)
        self.assertEqual((saved.status, saved.evidence, saved.aws_id), ("succeeded", "stop_backup_reused", BACKUP))
        self.assertEqual(self.deleted, ["destroy"])
        self.assertIn(f"중지 시점 백업 사용 · {BACKUP} · 2026-12-14 12:00:00 KST", self.console)

    def rejected(self, reason, code="db_service_stopped"):
        self.assert_blocked(code)
        self.assertIn(f"중지 시점 백업을 쓸 수 없음: {reason}", self.console)

    def terraform(self, step, status="succeeded"):
        now = datetime.now(UTC)
        self.store.record(TerraformRunDetail(
            run_id=uuid4(), stack_id=STACK, source="dashboard", external_run_id=step, revision="fixture",
            status=status, updated_at=now, finished_at=now,
            events=[TerraformEvent(seq=1, source="dashboard", step=step, status=status, observed_at=now)]))

    def test_stop_backup_allows_the_destroy(self):
        self.stopped()
        self.accepted()
        self.assertEqual(self.aws.backup_commands, [])

    def test_stop_backup_allows_the_destroy_with_stopped_ec2(self):
        self.stopped()
        self.off("stopped")
        self.accepted()

    def test_repeated_and_failed_stops_keep_the_backup(self):
        self.stopped(finished="failed")
        self.service("stop")
        self.accepted()

    def test_running_database_gets_a_new_backup(self):
        self.stopped()
        self.aws.probes = {PRIMARY: "primary unit=yes apps=1", STANDBY: "standby unit=yes apps=1"}
        self.aws.results[PRIMARY] = OTHER
        self.aws.upload(OTHER)
        run = self.destroy()
        self.assertEqual((self.backup_event(run).evidence, self.backup_event(run).aws_id), ("backup_verified", OTHER))

    # a. 가장 최근 서비스 작업이 백업에 성공한 중지

    def test_a_last_service_run_must_be_a_stop_with_a_backup(self):
        reason = "마지막 서비스 작업이 백업에 성공한 중지가 아님"
        self.rejected(reason)
        self.service("stop")
        self.rejected(reason)
        self.stopped()
        self.service("stop", ("running", "backup_running", None), ("failed", "backup_upload_failed", None))
        self.rejected(reason)
        self.stopped()
        self.service("stop", ("running", "backup_running", None), finished="failed")
        self.rejected(reason)

    def test_a_service_start_after_the_stop_is_rejected(self):
        for finished in ("succeeded", "failed"):
            self.stopped()
            self.service("start", finished=finished)
            self.rejected("마지막 서비스 작업이 백업에 성공한 중지가 아님")

    # b. 그 뒤로 적용·가동·복구 없음

    def test_b_apply_after_the_stop_is_rejected(self):
        for status in ("succeeded", "failed"):
            with self.subTest(status=status):
                self.store.runs.clear()
                self.stopped()
                self.terraform("apply", status)
                self.rejected("백업 뒤에 인프라 작업이 있음")

    def test_b_apply_is_found_behind_a_failed_destroy(self):
        self.stopped()
        self.terraform("apply")
        self.rejected("백업 뒤에 인프라 작업이 있음")
        self.rejected("백업 뒤에 인프라 작업이 있음")

    def test_b_work_before_the_stop_is_allowed(self):
        self.terraform("apply")
        self.service("start")
        self.stopped()
        self.accepted()

    def test_b_recovery_after_the_stop_is_rejected(self):
        self.stopped()
        self.workspace.submit_recovery(STACK, str(uuid4()), PRIMARY, "start_ec2", account="123456789012",
                                       vpc=destroy.VPC, role="db", state_digest="0" * 64, targets=[], evidence={})
        run = self.workspace.claim_recovery(STACK)
        self.workspace.record_recovery(run["run_id"], "ec2_started", "succeeded")
        self.rejected("백업 뒤에 서비스 가동이나 서버 복구 작업이 있음")

    # c. S3에 그대로 있음

    def test_c_backup_must_still_be_in_s3(self):
        self.stopped()
        for change in (self.aws.backups.clear, lambda: self.aws.upload(BACKUP, size=1),
                       lambda: self.aws.upload(BACKUP, project="another")):
            self.aws.upload(BACKUP)
            change()
            self.rejected("S3에서 백업을 확인하지 못함")

    # DB가 계속 꺼져 있었는지

    def test_databases_must_have_stayed_off(self):
        reason = "모든 DB가 중지 뒤로 계속 꺼져 있었는지 확인하지 못함"
        self.stopped()
        self.aws.probes[PRIMARY] = "primary unit=yes apps=1"
        self.rejected(reason)
        self.off()
        self.launched = datetime.now(UTC) + timedelta(seconds=1)
        self.rejected(reason)
        self.off("stopped")
        self.rejected(reason, "db_server_stopped")

    def test_restart_between_repeated_stops_is_not_hidden(self):
        self.stopped()
        first = self.workspace.deployments(STACK)[0]["events"][-2]["observed_at"]
        self.launched = datetime.now(UTC)
        self.service("stop", ("succeeded", "earlier_backup_kept",
                              {"backup_id": BACKUP, "backup_at": CREATED, "verified_at": first}))
        self.rejected("모든 DB가 중지 뒤로 계속 꺼져 있었는지 확인하지 못함")

    def test_unreachable_server_is_not_assumed_to_be_off(self):
        self.stopped()
        self.aws.agents[STANDBY] = "ConnectionLost"
        self.assert_blocked("db_ssm_offline")

    def test_retry_after_a_partial_destroy_uses_the_same_backup(self):
        self.stopped()
        self.terraform_fails = True
        self.assertEqual(self.destroy().events[-1].evidence, "destroy_failed")
        self.terraform_fails = False
        self.deleted.clear()
        self.aws.agents = {}
        run = self.destroy()
        self.assertEqual((run.status, self.backup_event(run).evidence, self.backup_event(run).aws_id),
                         ("succeeded", "previous_backup_reused", BACKUP))

    def test_rejected_backup_still_offers_the_exception_delete(self):
        run = self.assert_blocked("db_service_stopped")
        self.assertEqual(destroy.module.check_skip(self.runner, self.store, run.run_id), "db_service_stopped")


# 상속한 기존 시험은 원래 클래스에서 실행한다. 여기서는 준비 과정만 재사용한다.
for _name in [name for name in dir(destroy.DestroyBackupTests) if name.startswith("test_")]:
    if _name not in vars(DestroyAfterStopTests):
        setattr(DestroyAfterStopTests, _name, None)


@skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class ReadinessRetryTests(TestCase):
    """서비스 가동 검증의 FastAPI 단계를 실제 Ansible과 로컬 HTTP 서버로 실행한다."""

    def verify(self, failures, *, database="10.0.0.5"):
        requests = []
        label = lambda value: sha256(value.encode()).hexdigest()[:24]  # noqa: E731

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                unavailable = len(requests) <= failures
                self.send_response(503 if unavailable else 200)
                self.send_header("X-Albatross-Node", label("api-a"))
                self.send_header("X-Albatross-Database", "unavailable" if unavailable else label(database))
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        import yaml

        plays = yaml.safe_load((REPOSITORY / "ansible/deployment/verify-example-deployment.yml").read_text())
        play = next(play for play in plays if play["hosts"] == "api")
        task, = play["tasks"]
        self.assertEqual((task["retries"], task["delay"]), (24, 5))
        task["delay"], task["retries"] = 0, 4
        task["ansible.builtin.uri"]["url"] = task["ansible.builtin.uri"]["url"].replace(
            "127.0.0.1:8000", f"127.0.0.1:{server.server_port}")
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "play.yml").write_text(yaml.safe_dump([play]))
            (root / "inventory.json").write_text(json.dumps({"all": {
                "vars": {"ansible_connection": "local", "ansible_python_interpreter": sys.executable},
                "children": {"api": {"hosts": {"api-a": {"albatross_node_id": "api-a"}}},
                             "db": {"hosts": {"db-a": {"ansible_host": "10.0.0.5"}}}}}}))
            done = subprocess.run(["ansible-playbook", "-i", str(root / "inventory.json"), str(root / "play.yml")],
                                  capture_output=True, text=True, timeout=90,
                                  env={**os.environ, "ANSIBLE_LOCAL_TEMP": str(root / "tmp"), "HOME": folder,
                                       "ANSIBLE_REMOTE_TEMP": str(root / "remote")})
        return done.returncode, len(requests), done.stdout + done.stderr

    def test_waits_while_the_database_route_recovers(self):
        code, requests, output = self.verify(2)
        self.assertEqual((code, requests), (0, 3), output)

    def test_still_fails_when_the_database_never_answers_or_is_another_one(self):
        for options in ({"failures": 100}, {"failures": 0, "database": "10.9.9.9"}):
            with self.subTest(**options):
                code, requests, output = self.verify(**options)
                self.assertNotEqual(code, 0, output)
                self.assertGreater(requests, 1)
