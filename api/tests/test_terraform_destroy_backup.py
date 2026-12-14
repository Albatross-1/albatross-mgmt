"""삭제 직전 DB 백업을 관리 DB와 AWS 없이 검증한다."""

import io
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

import psycopg
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from botocore.session import get_session
from botocore.validate import validate_parameters
from fastapi.testclient import TestClient

from app import terraform_api, terraform_destroy_backup as module
from app.ansible_workflow import DeploymentStore
from app.main import app
from app.terraform_execution import ExecutionError, TerraformExecutor, TerraformTarget
from app.terraform_runs import TerraformEvent, TerraformRun, TerraformRunDetail
from tests import isolate_management_endpoint

STACK = "qa-patroni"
PRIMARY, STANDBY = "i-0aaaaaaaaaaaaaaa1", "i-0aaaaaaaaaaaaaaa2"
BUCKET = "qa-patroni-db-fixture"
BACKUP, OLD_BACKUP = "a" * 32, "b" * 32
CREATED = "2026-12-14T03:00:00+00:00"
VPC = "vpc-0123456789abcdef0"


def aws_error(code, status=400, operation="Operation"):
    return ClientError({"Error": {"Code": code, "Message": "fixture"},
                        "ResponseMetadata": {"HTTPStatusCode": status, "HTTPHeaders": {}}}, operation)


class MemoryStore:
    """TerraformRunStore의 저장 규칙 중 이 흐름이 쓰는 조회만 흉내 낸다."""

    def __init__(self):
        self.runs = {}

    def record(self, run):
        self.runs[run.run_id] = run

    def list(self, stack_id, limit):
        rows = [run for run in self.runs.values() if run.stack_id == stack_id]
        rows.sort(key=lambda run: (run.status in {"queued", "running"}, run.updated_at), reverse=True)
        return [TerraformRun.model_validate(run.model_dump(exclude={"events"})) for run in rows[:limit]]

    def detail(self, stack_id, run_id):
        run = self.runs.get(run_id)
        return run if run and run.stack_id == stack_id else None

    def retained_backup_buckets(self, stack_id, *, incomplete_only=False):
        for run in sorted(self.runs.values(), key=lambda run: run.updated_at, reverse=True):
            buckets = {event.aws_id for event in run.events if event.step == "retain_backup"}
            if buckets:
                return sorted(buckets) if not incomplete_only or run.status != "succeeded" else []
        return []


class FakeAws:
    """두 DB EC2와 백업 버킷 한 개의 응답."""

    def __init__(self):
        self.ec2, self.ssm, self.s3, self.sts = Mock(), Mock(), Mock(), Mock()
        self.sts.get_caller_identity.return_value = {"Account": "123456789012"}
        self.states = {PRIMARY: "running", STANDBY: "running"}
        self.agents = {PRIMARY: "Online", STANDBY: "Online"}
        self.probes = {PRIMARY: "primary unit=yes apps=1", STANDBY: "standby unit=yes apps=1"}
        self.results = {PRIMARY: BACKUP, STANDBY: "standby"}
        self.replies = {}
        self.commands = []
        self.backups = {}
        self.upload(BACKUP)
        self.ec2.describe_instances.side_effect = lambda InstanceIds: {"Reservations": [{"Instances": [
            {"InstanceId": node, "State": {"Name": self.states[node]}} for node in InstanceIds]}]}
        self.ssm.describe_instance_information.side_effect = lambda Filters: {"InstanceInformationList": [
            {"InstanceId": node, "PingStatus": self.agents[node]} for node in Filters[0]["Values"] if node in self.agents]}
        self.ssm.send_command.side_effect = self.send
        self.ssm.get_command_invocation.side_effect = self.invocation
        self.s3.head_bucket.return_value = {"BucketRegion": "ap-northeast-2"}
        self.s3.get_object.side_effect = self.read
        self.s3.head_object.side_effect = self.head

    def client(self, name, **_options):
        return getattr(self, name)

    def upload(self, identity, *, source=PRIMARY, size=2048, project=STACK):
        self.backups[identity] = ({"schema": 1, "project": project, "source_instance_id": source, "database": "app",
                                   "backup_id": identity, "archive_sha256": "0" * 64, "archive_bytes": 2048,
                                   "created_at": CREATED}, size)

    def send(self, **request):
        validate_parameters(request, get_session().get_service_model("ssm").operation_model("SendCommand").input_shape)
        self.commands.append(request)
        return {"Command": {"CommandId": f"command-{len(self.commands)}"}}

    def invocation(self, CommandId, InstanceId):
        script = self.commands[int(CommandId.rsplit("-", 1)[1]) - 1]["Parameters"]["commands"][0]
        probing = script == module.PROBE
        if not probing and InstanceId in self.replies:
            return self.replies[InstanceId]
        output = (f"albatross-db state={self.probes[InstanceId]}\n" if probing
                  else f"albatross-backup result={self.results[InstanceId]}\n")
        return {"Status": "Success", "StandardOutputContent": output}

    def identity(self, bucket, key):
        identity = key.split("/")[1]
        if bucket != BUCKET or identity not in self.backups:
            raise aws_error("NoSuchKey", 404)
        return self.backups[identity]

    def read(self, Bucket, Key):
        return {"Body": io.BytesIO(json.dumps(self.identity(Bucket, Key)[0]).encode())}

    def head(self, Bucket, Key):
        return {"ContentLength": self.identity(Bucket, Key)[1]}

    @property
    def backup_commands(self):
        return [item for item in self.commands if item["Parameters"]["commands"][0] == module.BACKUP]


def instance(node, role):
    return {"mode": "managed", "type": "aws_instance", "name": "node",
            "instances": [{"index_key": role, "attributes": {"id": node, "tags": {"Role": role, "Project": STACK}}}]}


def stack_state(*nodes, backups=True, outputs=True):
    values = {"instances": {"value": {role: {"id": node, "role": role} for node, role in nodes}}} if outputs else {}
    resources = [instance(node, role) for node, role in nodes]
    if backups:
        resources.append({"mode": "managed", "type": "aws_s3_bucket", "name": "database", "instances": [{
            "index_key": 0, "attributes": {"id": BUCKET, "bucket": BUCKET, "tags_all": {
                "Project": STACK, "Name": f"{STACK}-database-backups", "AlbatrossDatabaseBackup": "true"}}}]})
        if outputs:
            values["database_recovery"] = {"value": {
                "backup_bucket": BUCKET, "backup_region": "ap-northeast-2", "backup_project": STACK}}
    return {"outputs": values, "resources": resources}


PATRONI = ((PRIMARY, "db"), (STANDBY, "db_standby"))


@skipUnless(sys.platform == "linux", "The dashboard Terraform executor requires Linux file locking")
class DestroyBackupTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        root, runtime, self.services = base / "stack", base / "runtime", base / "services"
        root.mkdir()
        runtime.mkdir(mode=0o700)
        self.services.mkdir()
        (root / "main.tf").write_text("# fixture\n")
        self.lineage = uuid4()
        self.runner = TerraformExecutor(TerraformTarget(
            stack_id=STACK, project=STACK, region="ap-northeast-2", root=root, lineage=self.lineage,
        ), runtime, "/unused/terraform")
        self.path = root / "terraform.tfstate"
        self.write(stack_state(*PATRONI))
        self.store = MemoryStore()
        self.aws = FakeAws()
        self.deleted = []
        self.console = []
        # 실행 사이의 순서를 시각으로 비교할 수 있게 실제 시계는 그대로 두고 대기만 없앤다.
        self.elapsed = 0.0
        self.enterContext(patch.dict(os.environ, MGMT_ANSIBLE_WEB_STATE_DIR=str(self.services),
                                     MGMT_ANSIBLE_WEB_STACKS=STACK))
        self.enterContext(patch("app.service_lifecycle.demo_active", return_value=False))
        self.enterContext(patch.object(TerraformExecutor, "aws_session", return_value=self.aws))
        self.enterContext(patch.object(module, "monotonic", side_effect=lambda: self.elapsed))
        self.enterContext(patch.object(module, "sleep", side_effect=self.wait))
        self.enterContext(patch.object(TerraformExecutor, "command", autospec=True, side_effect=self.command))
        self.enterContext(patch.object(TerraformExecutor, "run_command", side_effect=self.detach))
        spool = Mock()
        spool.append.side_effect = lambda kind, **item: self.console.append(item.get("text") or item.get("status"))
        self.enterContext(patch("app.terraform_execution.dashboard_console", return_value=spool))
        self.terraform_fails = False

    def wait(self, seconds):
        self.elapsed += seconds

    def write(self, state):
        serial = json.loads(self.path.read_bytes())["serial"] + 1 if self.path.exists() else 1
        self.path.write_text(json.dumps({"version": 4, "serial": serial, "lineage": str(self.lineage), **state}))

    def command(self, _runner, _lock, operation, *_args, **_options):
        if operation == "destroy":
            self.deleted.append(operation)
            if self.terraform_fails:
                raise ExecutionError("destroy_failed")
            self.write({"outputs": {}, "resources": []})
        return b""

    def detach(self, _lock, operation, *_args, **_options):
        self.assertEqual(operation, "state")
        state = json.loads(self.path.read_bytes())
        state["resources"] = [item for item in state["resources"] if not item["type"].startswith("aws_s3")]
        self.write({key: state[key] for key in ("outputs", "resources")})
        return b""

    def destroy(self, *events):
        now = datetime.now(UTC)
        run = TerraformRunDetail(
            run_id=uuid4(), stack_id=STACK, source="dashboard", external_run_id="fixture", revision="fixture",
            status="queued", updated_at=now,
            events=[TerraformEvent(seq=1, source="dashboard", step="destroy", status="queued", observed_at=now), *events],
        )
        self.store.record(run)
        self.runner.execute(self.runner.reserve(), self.store, run, "destroy")
        return self.store.detail(STACK, run.run_id)

    def backup_event(self, run):
        return next(event for event in reversed(run.events) if event.step == "backup_database")

    def assert_blocked(self, code):
        """삭제가 시작되지 않고 state와 저장된 계획이 그대로인지 확인한다."""
        before = self.path.read_bytes()
        self.runner.variable_plan_path.write_bytes(b"saved plan")
        run = self.destroy()
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", code))
        self.assertEqual((self.backup_event(run).status, self.backup_event(run).evidence), ("failed", code))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.runner.variable_plan_path.read_bytes(), b"saved plan")
        self.assertEqual(self.deleted, [])
        self.assertFalse([event for event in run.events if event.step == "retain_backup"])
        self.assertIn(module.MESSAGES[code], self.console)
        return run

    def partial_destroy(self):
        """백업에 성공한 뒤 Terraform이 중간에 실패한 삭제."""
        self.terraform_fails = True
        run = self.destroy()
        self.terraform_fails = False
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "destroy_failed"))
        self.assertEqual(self.backup_event(run).evidence, "backup_verified")
        self.deleted.clear()
        return run

    # 성공

    def test_verified_backup_precedes_state_detach_and_destroy(self):
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        saved = self.backup_event(run)
        self.assertEqual((saved.status, saved.evidence, saved.aws_id), ("succeeded", "backup_verified", BACKUP))
        steps = [(event.step, event.evidence) for event in run.events]
        self.assertLess(steps.index(("backup_database", "backup_verified")), steps.index(("retain_backup", "backup_bucket_retained")))
        self.assertLess(steps.index(("retain_backup", "backup_bucket_retained")), steps.index(("destroy", "terraform_destroy_started")))
        self.assertEqual(self.deleted, ["destroy"])
        self.assertIn(f"DB 백업 확인 · {BACKUP} · 2026-12-14 12:00:00 KST", self.console)
        backup, = self.aws.backup_commands
        self.assertEqual((backup["InstanceIds"], backup["DocumentName"]), ([PRIMARY, STANDBY], "AWS-RunShellScript"))
        self.assertIn("systemctl start albatross-db-backup.service", backup["Parameters"]["commands"][0])

    def test_promoted_standby_can_supply_the_backup(self):
        self.aws.probes = {PRIMARY: "standby unit=yes apps=1", STANDBY: "primary unit=yes apps=1"}
        self.aws.results = {PRIMARY: "standby", STANDBY: BACKUP}
        self.aws.upload(BACKUP, source=STANDBY)
        self.assertEqual(self.destroy().status, "succeeded")

    def test_service_started_while_backing_up_stops_the_destroy(self):
        def start(**request):
            if request["Parameters"]["commands"][0] == module.BACKUP:
                DeploymentStore(self.services).submit(STACK, str(uuid4()), "a" * 40, None)
            return self.aws.send(**request)

        self.aws.ssm.send_command.side_effect = start
        run = self.destroy()
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "service_busy"))
        self.assertEqual(self.deleted, [])

    def test_state_changed_while_backing_up_stops_the_destroy(self):
        original = self.aws.s3.head_object.side_effect

        def change(**request):
            self.write(stack_state(*PATRONI))
            return original(**request)

        self.aws.s3.head_object.side_effect = change
        run = self.destroy()
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "state_changed"))
        self.assertEqual(self.deleted, [])

    # 백업 없이 진행하는 경우

    def test_destroy_without_database_servers_records_the_skip(self):
        state = stack_state(*PATRONI)
        state["resources"] = [{"mode": "managed", "type": "aws_vpc", "name": "project",
                               "instances": [{"attributes": {"id": VPC}}]}]
        self.write(state)
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        self.assertEqual((self.backup_event(run).status, self.backup_event(run).evidence), ("skipped", "database_server_absent"))
        self.assertEqual(self.aws.commands, [])

    def test_never_started_database_is_skipped_even_without_a_bucket(self):
        self.write(stack_state(*PATRONI, backups=False))
        self.aws.probes = dict.fromkeys((PRIMARY, STANDBY), "absent unit=no apps=unknown")
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        self.assertEqual((self.backup_event(run).status, self.backup_event(run).evidence), ("skipped", "database_not_installed"))
        self.assertEqual(self.aws.backup_commands, [])

    def test_interrupted_first_deployment_without_an_application_database_is_skipped(self):
        self.aws.probes = {PRIMARY: "primary unit=no apps=0", STANDBY: "standby unit=no apps=0"}
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        self.assertEqual(self.backup_event(run).evidence, "application_database_absent")

    def test_single_database_and_other_stacks_keep_the_existing_flow(self):
        for nodes in (((PRIMARY, "db"),), ((PRIMARY, "db"), (STANDBY, "db_restore")), ((PRIMARY, "web"),)):
            with self.subTest(nodes=nodes):
                self.write(stack_state(*nodes))
                run = self.destroy()
                self.assertEqual(run.status, "succeeded", run.events)
                self.assertEqual([event.step for event in run.events],
                                 ["destroy", "preflight", "destroy", "retain_backup", "destroy"])
        self.assertEqual(self.aws.commands, [])

    # 삭제를 중단하는 경우

    def test_unavailable_servers_stop_the_destroy(self):
        for state in ("stopped", "stopping", "terminated"):
            with self.subTest(state=state):
                self.aws.states[STANDBY] = state
                self.assert_blocked("db_server_stopped")
        self.assertEqual(self.aws.commands, [])

    def test_missing_server_stops_the_destroy(self):
        self.aws.ec2.describe_instances.side_effect = aws_error("InvalidInstanceID.NotFound")
        self.assert_blocked("db_server_stopped")

    def test_disconnected_agent_stops_the_destroy(self):
        self.aws.agents[PRIMARY] = "ConnectionLost"
        self.assert_blocked("db_ssm_offline")
        self.aws.agents = {STANDBY: "Online"}
        self.assert_blocked("db_ssm_offline")

    def test_agent_lost_before_delivery_stops_the_destroy(self):
        self.aws.replies[PRIMARY] = {"Status": "TimedOut", "StatusDetails": "DeliveryTimedOut"}
        self.assert_blocked("db_ssm_offline")

    def test_stopped_postgresql_is_not_started_automatically(self):
        self.aws.probes = {PRIMARY: "stopped unit=yes apps=unknown", STANDBY: "stopped unit=yes apps=unknown"}
        self.assert_blocked("db_service_stopped")
        self.assertIn("서비스 가동 후 다시 삭제", module.MESSAGES["db_service_stopped"])
        self.assertEqual(self.aws.backup_commands, [])

    def test_partly_installed_database_with_one_stopped_node_is_not_treated_as_empty(self):
        self.aws.probes = {PRIMARY: "stopped unit=no apps=unknown", STANDBY: "absent unit=no apps=unknown"}
        self.assert_blocked("db_service_stopped")

    def test_application_database_without_a_backup_service_stops_the_destroy(self):
        self.aws.probes = {PRIMARY: "primary unit=no apps=1", STANDBY: "standby unit=no apps=1"}
        self.assert_blocked("backup_service_missing")

    def test_unreadable_probe_stops_the_destroy(self):
        self.aws.probes[PRIMARY] = "unexpected"
        self.assert_blocked("db_probe_failed")

    def test_disabled_backup_is_distinguished_from_a_missing_bucket(self):
        self.write(stack_state(*PATRONI, backups=False))
        self.assert_blocked("backup_disabled")
        self.write(stack_state(*PATRONI, backups=False, outputs=False))
        self.assert_blocked("backup_bucket_missing")
        self.write(stack_state(*PATRONI))
        self.aws.s3.head_bucket.side_effect = aws_error("404", 404)
        self.assert_blocked("backup_bucket_missing")
        self.assertEqual(self.aws.backup_commands, [])

    def test_management_permission_errors_are_reported_separately(self):
        denied = aws_error("AccessDeniedException", 403)
        for client, method in (("ec2", "describe_instances"), ("ssm", "describe_instance_information"),
                               ("ssm", "send_command"), ("ssm", "get_command_invocation"), ("s3", "get_object")):
            with self.subTest(method=method):
                self.aws = FakeAws()
                getattr(getattr(self.aws, client), method).side_effect = denied
                with patch.object(TerraformExecutor, "aws_session", return_value=self.aws):
                    self.assert_blocked("backup_permission_denied")
        self.aws = FakeAws()
        self.aws.s3.head_bucket.side_effect = aws_error("403", 403)
        with patch.object(TerraformExecutor, "aws_session", return_value=self.aws):
            self.assert_blocked("backup_permission_denied")

    def test_lost_aws_connection_stops_the_destroy(self):
        for failure in (NoCredentialsError(), EndpointConnectionError(endpoint_url="https://ssm.invalid"),
                        aws_error("ExpiredTokenException")):
            with self.subTest(failure=type(failure).__name__):
                self.aws.ssm.describe_instance_information.side_effect = failure
                self.assert_blocked("backup_aws_unavailable")

    def test_transient_poll_error_does_not_abandon_a_running_backup(self):
        normal, calls = self.aws.invocation, []

        def flaky(**request):
            calls.append(request)
            if len(calls) == 1:
                raise aws_error("InvocationDoesNotExist")
            if len(calls) == 2:
                raise EndpointConnectionError(endpoint_url="https://ssm.invalid")
            return normal(**request)

        self.aws.ssm.get_command_invocation.side_effect = flaky
        self.assertEqual(self.destroy().status, "succeeded")

    def test_upload_and_service_failures_stop_the_destroy(self):
        for result, code in (("upload", "backup_upload_failed"), ("failed", "backup_failed"), ("role", "backup_primary_missing")):
            with self.subTest(result=result):
                self.aws.results[PRIMARY] = result
                self.assert_blocked(code)

    def test_timeout_stops_the_destroy(self):
        self.aws.replies[PRIMARY] = {"Status": "InProgress"}
        self.assert_blocked("backup_timeout")
        self.assertGreaterEqual(self.elapsed, module.TOTAL_SECONDS)
        self.aws.replies[PRIMARY] = {"Status": "TimedOut", "StatusDetails": "ExecutionTimedOut"}
        self.elapsed = 0.0
        self.assert_blocked("backup_timeout")

    def test_only_standby_answers_stop_the_destroy(self):
        self.aws.probes[PRIMARY] = "standby unit=yes apps=1"
        self.assert_blocked("backup_primary_missing")
        self.assertEqual(self.aws.backup_commands, [])
        self.aws.probes[PRIMARY] = "primary unit=yes apps=1"
        self.aws.results[PRIMARY] = "standby"
        self.assert_blocked("backup_primary_missing")

    def test_backup_must_be_complete_in_s3(self):
        for change in (lambda: self.aws.backups.clear(), lambda: self.aws.upload(BACKUP, size=1),
                       lambda: self.aws.upload(BACKUP, source="i-0ffffffffffffffff"),
                       lambda: self.aws.upload(BACKUP, project="another")):
            self.aws.upload(BACKUP)
            change()
            self.assert_blocked("backup_unverified")

    # 일부만 삭제된 뒤 재시도

    def test_retry_makes_a_new_backup_while_the_database_answers(self):
        self.partial_destroy()
        self.aws.upload(OLD_BACKUP)
        self.aws.results[PRIMARY] = OLD_BACKUP
        run = self.destroy()
        self.assertEqual(run.status, "succeeded", run.events)
        self.assertEqual((self.backup_event(run).evidence, self.backup_event(run).aws_id), ("backup_verified", OLD_BACKUP))

    def test_retry_accepts_the_previous_backup_after_a_server_is_gone(self):
        self.partial_destroy()
        for outputs in (True, False):
            with self.subTest(outputs=outputs):
                # Standby와 출력이 먼저 사라지면 state만으로는 단일 DB와 구분되지 않는다.
                self.write(stack_state((PRIMARY, "db"), backups=False, outputs=outputs))
                self.aws.states[PRIMARY] = "terminated"
                self.terraform_fails = outputs
                run = self.destroy()
                self.assertEqual((self.backup_event(run).evidence, self.backup_event(run).aws_id),
                                 ("previous_backup_reused", BACKUP))
                self.assertEqual(self.deleted, ["destroy"])
                self.deleted.clear()
        self.assertEqual(run.status, "succeeded")

    def test_retry_accepts_the_previous_backup_when_the_upload_route_is_gone(self):
        self.partial_destroy()
        self.aws.results[PRIMARY] = "upload"
        run = self.destroy()
        self.assertEqual((run.status, self.backup_event(run).evidence), ("succeeded", "previous_backup_reused"))
        self.assertIn("새 DB 백업 실패. 직전 삭제에서 확인한 백업으로 진행", self.console)

    def test_previous_backup_is_rejected_after_a_service_start(self):
        self.partial_destroy()
        services = DeploymentStore(self.services)
        services.submit(STACK, str(uuid4()), "a" * 40, None)
        started = services.claim_deployment(STACK)
        services.record(started["run_id"], "deployment", "succeeded", "service_verified", finished="succeeded")
        self.aws.results[PRIMARY] = "upload"
        self.assert_blocked("backup_upload_failed")

    def test_service_stop_does_not_invalidate_the_previous_backup(self):
        self.partial_destroy()
        services = DeploymentStore(self.services)
        services.submit(STACK, str(uuid4()), "a" * 40, None, "stop")
        stopped = services.claim_deployment(STACK)
        services.record(stopped["run_id"], "deployment", "succeeded", "stop_verified", finished="succeeded")
        self.aws.probes = {PRIMARY: "stopped unit=yes apps=unknown", STANDBY: "stopped unit=yes apps=unknown"}
        self.assertEqual(self.backup_event(self.destroy()).evidence, "previous_backup_reused")

    def test_previous_backup_is_rejected_after_an_apply(self):
        self.partial_destroy()
        now = datetime.now(UTC)
        self.store.record(TerraformRunDetail(
            run_id=uuid4(), stack_id=STACK, source="dashboard", external_run_id="apply", revision="fixture",
            status="succeeded", updated_at=now, finished_at=now,
            events=[TerraformEvent(seq=1, source="dashboard", step="apply", status="succeeded", observed_at=now)]))
        self.aws.results[PRIMARY] = "upload"
        self.assert_blocked("backup_upload_failed")

    def test_previous_backup_is_rejected_when_it_left_s3_or_terraform_never_started(self):
        self.partial_destroy()
        self.aws.results[PRIMARY] = "upload"
        self.aws.backups.clear()
        self.assert_blocked("backup_upload_failed")

        self.store.runs.clear()
        self.aws = FakeAws()
        with patch.object(TerraformExecutor, "aws_session", return_value=self.aws):
            self.write(stack_state(*PATRONI))
            with patch.object(TerraformExecutor, "detach_backup_state", side_effect=ExecutionError("backup_retention_failed")):
                self.assertEqual(self.destroy().events[-1].evidence, "backup_retention_failed")
            self.aws.results[PRIMARY] = "upload"
            self.assert_blocked("backup_upload_failed")

    # 백업 없이 삭제

    def api(self, run_id, name=STACK, **headers):
        isolate_management_endpoint(self)
        app.dependency_overrides[terraform_api.same_origin] = lambda: None
        self.addCleanup(app.dependency_overrides.pop, terraform_api.same_origin, None)
        with (patch.object(terraform_api, "runner_and_store", return_value=(self.runner, self.store)),
              patch.object(terraform_api, "selected_stack", return_value=Mock(display_name=STACK))):
            body = {"skip_backup": {"failed_run_id": str(run_id), "stack_name": name}} if run_id else None
            return TestClient(app).post(f"/api/stacks/{STACK}/terraform/destroy", json=body)

    def test_operator_can_delete_without_a_backup_only_after_a_backup_failure(self):
        self.aws.results[PRIMARY] = "upload"
        failed = self.assert_blocked("backup_upload_failed")
        self.aws.commands.clear()

        self.assertEqual(self.api(failed.run_id, "다른 이름").status_code, 422)
        self.assertEqual(len(self.store.runs), 1)
        response = self.api(failed.run_id)
        self.assertEqual(response.status_code, 202, response.text)
        run = next(run for run in self.store.runs.values() if run.run_id != failed.run_id)
        self.assertEqual(run.status, "succeeded", run.events)
        approval = run.events[1]
        self.assertEqual((approval.step, approval.status, approval.evidence, approval.aws_id),
                         ("skip_backup", "succeeded", "backup_upload_failed", str(failed.run_id)))
        self.assertEqual((self.aws.commands, self.deleted), ([], ["destroy"]))
        self.assertIn("운영자 승인으로 DB 백업 없이 삭제", self.console)

    def test_default_request_never_skips_the_backup(self):
        self.aws.results[PRIMARY] = "upload"
        self.assert_blocked("backup_upload_failed")
        self.assertEqual(self.api(None).status_code, 202)
        self.assertEqual(self.deleted, [])

    def test_skip_is_refused_for_other_or_outdated_failures(self):
        partial = self.partial_destroy()
        for run_id in (partial.run_id, uuid4()):
            response = self.api(run_id)
            self.assertEqual((response.status_code, response.json()["detail"]["code"]), (409, "backup_skip_unavailable"))

        self.store.runs.clear()
        self.write(stack_state(*PATRONI))
        self.aws.results[PRIMARY] = "upload"
        first = self.assert_blocked("backup_upload_failed")
        self.assert_blocked("backup_upload_failed")
        self.assertEqual(self.api(first.run_id).status_code, 409)

        latest = self.assert_blocked("backup_upload_failed")
        services = DeploymentStore(self.services)
        services.submit(STACK, str(uuid4()), "a" * 40, None)
        started = services.claim_deployment(STACK)
        services.record(started["run_id"], "deployment", "succeeded", "service_verified", finished="succeeded")
        self.assertEqual(self.api(latest.run_id).status_code, 409)
        self.assertEqual(self.deleted, [])

    def test_interrupted_backup_cannot_be_skipped(self):
        now = datetime.now(UTC) - timedelta(minutes=1)
        run = TerraformRunDetail(
            run_id=uuid4(), stack_id=STACK, source="dashboard", external_run_id="fixture", revision="fixture",
            status="failed", updated_at=now, finished_at=now, events=[
                TerraformEvent(seq=1, source="dashboard", step="destroy", status="queued", observed_at=now),
                TerraformEvent(seq=2, source="dashboard", step="backup_database", status="running", observed_at=now),
                TerraformEvent(seq=3, source="dashboard", step="destroy", status="failed", observed_at=now,
                               evidence="execution_interrupted")])
        self.store.record(run)
        self.assertEqual(self.api(run.run_id).status_code, 409)

    def test_history_lookup_failure_never_turns_into_a_silent_skip(self):
        self.write(stack_state((PRIMARY, "db"), backups=False, outputs=False))
        with patch.object(self.store, "list", side_effect=psycopg.OperationalError("fixture")):
            run = self.destroy()
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "runner_error"))
        self.assertEqual(self.deleted, [])


@skipUnless(sys.platform == "linux", "The scripts target Linux DB servers")
class ServerScriptTests(TestCase):
    """DB 서버에서 실행하는 셸을 가짜 명령으로 돌려 본다."""

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tool("runuser", 'shift 3\nexec "$@"')
        self.tool("pgrep", "exit 1")
        self.tool("psql", "exit 2")
        self.tool("systemctl", 'case "$1" in show) echo LoadState=not-found;; *) exit 3;; esac')
        self.tool("journalctl", 'cat "$JOURNAL" 2>/dev/null')

    def tool(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def run_script(self, script, pattern, journal=""):
        (self.root / "journal").write_text(journal)
        script = script.replace("/var/lib/albatross-patroni/data", str(self.root / "data"))
        done = subprocess.run(["/bin/sh", "-c", script], capture_output=True, text=True, check=True, timeout=30,
                              env={"PATH": f"{self.root}:/usr/bin:/bin", "JOURNAL": str(self.root / "journal")})
        return pattern.search(done.stdout).groups()

    def test_probe_distinguishes_absent_stopped_and_running_databases(self):
        probe = lambda: self.run_script(module.PROBE, module.PROBE_RESULT)  # noqa: E731
        self.assertEqual(probe(), ("absent", "no", "unknown"))
        self.tool("pgrep", "exit 0")
        self.assertEqual(probe(), ("stopped", "no", "unknown"))
        self.tool("pgrep", "exit 1")
        (self.root / "data").mkdir()
        (self.root / "data/PG_VERSION").write_text("18\n")
        self.assertEqual(probe(), ("stopped", "no", "unknown"))
        self.tool("systemctl", "echo LoadState=loaded")
        self.tool("psql", "echo 'primary 1'")
        self.assertEqual(probe(), ("primary", "yes", "1"))
        self.tool("psql", "echo 'standby 0'")
        self.assertEqual(probe(), ("standby", "yes", "0"))

    def test_backup_reports_only_the_agreed_result(self):
        backup = lambda journal: self.run_script(module.BACKUP, module.BACKUP_RESULT, journal)[0]  # noqa: E731
        self.tool("systemctl", "exit 0")
        manifest = json.dumps({"schema": 1, "project": STACK, "backup_id": BACKUP, "archive_bytes": 1})
        self.assertEqual(backup(f"Starting backup...\n{manifest}\nFinished.\n"), BACKUP)
        self.assertEqual(backup('{"status": "standby_skipped"}\n'), "standby")
        self.assertEqual(backup(""), "failed")
        self.tool("systemctl", "exit 1")
        self.assertEqual(backup(f"{manifest}\n"), "failed")
        self.assertEqual(backup("subprocess.CalledProcessError: Command '['aws', 's3', 'cp']' returned non-zero exit status 1.\n"), "upload")
        self.assertEqual(backup("ValueError: The node lost the Primary role while preparing the backup\n"), "role")
        self.assertEqual(backup("subprocess.CalledProcessError: Command '['pg_dump', '-w']' returned non-zero exit status 1.\n"), "failed")
