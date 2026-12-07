import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from uuid import uuid4

from botocore.exceptions import ClientError, ReadTimeoutError

from app.terraform_ecs_cleanup import JOURNAL, queue_task_definitions, read_journal, sweep_task_definitions
from app.terraform_execution import TerraformExecutor, TerraformTarget

ACCOUNT = "123456789012"
REGION = "ap-northeast-2"


def task_arn(project, revision=2):
    return f"arn:aws:ecs:{REGION}:{ACCOUNT}:task-definition/{project}-ingress:{revision}"


def task_resource(project, *, arn=None):
    return {"mode": "managed", "type": "aws_ecs_task_definition", "name": "ingress",
            "instances": [{"attributes": {"family": f"{project}-ingress", "arn": arn or task_arn(project)}}]}


def ecs_state(arn, resource_type="aws_ecs_task_definition"):
    key = "arn" if resource_type == "aws_ecs_task_definition" else "task_definition"
    return {"mode": "managed", "type": resource_type, "instances": [{"attributes": {key: arn}}]}


@skipUnless(sys.platform == "linux", "The dashboard Terraform executor requires Linux file locking")
class EcsCleanupTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.runtime = self.root / "runtime"
        self.runtime.mkdir(mode=0o700)
        self.runner = self.make_runner("albatross-amazon")
        self.arn = task_arn(self.runner.target.project)
        self.run_id = uuid4()
        self.path = self.runner.runtime / JOURNAL
        self.ecs = Mock()
        sts = patch.object(TerraformExecutor, "aws_session")
        self.addCleanup(sts.stop)
        self.aws_session = sts.start()
        self.aws_session.return_value.client.return_value = self.ecs

    def make_runner(self, project):
        root = self.root / project
        root.mkdir()
        (root / "core.tf").write_text("# trusted fixture\n")
        runner = TerraformExecutor(TerraformTarget(
            stack_id=project, project=project, region=REGION, root=root, lineage=uuid4(),
            aws_account_id=ACCOUNT,
        ), self.runtime, "/unused/terraform")
        self.state(runner)
        return runner

    @staticmethod
    def state(runner, *resources):
        (runner.root / "terraform.tfstate").write_text(json.dumps({
            "lineage": str(runner.target.lineage), "serial": 1, "resources": resources,
        }))

    def queue(self, *changes):
        with self.runner.reserve():
            return queue_task_definitions(self.runner, self.run_id, list(changes))

    def describe(self, status):
        self.ecs.describe_task_definition.return_value = {"taskDefinition": {"taskDefinitionArn": self.arn, "status": status}}

    def accept(self):
        self.ecs.delete_task_definitions.return_value = {
            "taskDefinitions": [{"taskDefinitionArn": self.arn, "status": "DELETE_IN_PROGRESS"}], "failures": [],
        }

    def test_receipt_is_deduplicated_and_never_crosses_stack_boundaries(self):
        amazon = self.runner.target.project
        ubuntu = self.make_runner("albatross-ubuntu")
        self.assertEqual(self.queue(task_resource(amazon), task_resource(ubuntu.target.project),
                                    task_resource(amazon)), 1)
        first = self.path.read_bytes()
        self.run_id = uuid4()
        self.assertEqual(self.queue(task_resource(amazon)), 0)
        self.assertEqual(self.path.read_bytes(), first)
        self.assertFalse((ubuntu.runtime / JOURNAL).exists())
        self.assertEqual(self.queue(task_resource(amazon, arn=task_arn(ubuntu.target.project))), 0)

    def test_active_or_still_referenced_revision_is_not_deleted(self):
        self.queue(task_resource(self.runner.target.project))
        self.state(self.runner, ecs_state(self.arn, "aws_ecs_service"))
        sweep_task_definitions(self.runner)
        self.ecs.describe_task_definition.assert_not_called()
        self.state(self.runner)
        self.describe("ACTIVE")
        sweep_task_definitions(self.runner)
        self.ecs.delete_task_definitions.assert_not_called()
        self.assertIn(self.arn, read_journal(self.path))

    def test_accepted_deletion_is_not_resubmitted_after_restart_and_missing_finishes(self):
        self.queue(task_resource(self.runner.target.project))
        self.describe("INACTIVE")
        self.accept()
        sweep_task_definitions(self.runner)
        self.ecs.delete_task_definitions.assert_called_once_with(taskDefinitions=[self.arn])
        self.assertEqual(read_journal(self.path)[self.arn].phase, "requested")
        restarted = TerraformExecutor(self.runner.target, self.runtime, self.runner.executable)
        sweep_task_definitions(restarted)  # ECS may still return a stale INACTIVE observation.
        self.describe("DELETE_IN_PROGRESS")
        sweep_task_definitions(restarted)
        self.ecs.delete_task_definitions.assert_called_once_with(taskDefinitions=[self.arn])
        self.ecs.describe_task_definition.side_effect = ClientError(
            {"Error": {"Code": "ClientException", "Message": "Unable to describe task definition."}}, "DescribeTaskDefinition",
        )
        sweep_task_definitions(restarted)
        self.assertEqual(read_journal(self.path), {})
        self.ecs.delete_task_definitions.assert_called_once()

    def test_denied_request_stays_queued_until_rechecked(self):
        self.queue(task_resource(self.runner.target.project))
        self.describe("INACTIVE")
        self.ecs.delete_task_definitions.side_effect = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "denied"}}, "DeleteTaskDefinitions",
        )
        sweep_task_definitions(self.runner)
        self.assertEqual(read_journal(self.path)[self.arn].phase, "retry")
        self.ecs.delete_task_definitions.side_effect = None
        self.accept()
        sweep_task_definitions(self.runner)
        self.assertEqual(read_journal(self.path)[self.arn].phase, "requested")
        self.assertEqual(self.ecs.delete_task_definitions.call_count, 2)

    def test_timeout_after_aws_acceptance_is_reconciled_before_retrying(self):
        self.queue(task_resource(self.runner.target.project))
        self.describe("INACTIVE")
        self.ecs.delete_task_definitions.side_effect = ReadTimeoutError(endpoint_url="https://ecs.example.test")
        sweep_task_definitions(self.runner)
        self.describe("DELETE_IN_PROGRESS")
        sweep_task_definitions(self.runner)
        self.assertEqual(read_journal(self.path)[self.arn].phase, "requested")
        self.ecs.delete_task_definitions.assert_called_once_with(taskDefinitions=[self.arn])

    def test_destroy_records_exact_state_revision_before_terraform_runs(self):
        runner = self.runner
        self.state(runner, task_resource(runner.target.project))
        run = SimpleNamespace(run_id=self.run_id)

        def execute(_lock, *args, **_kwargs):
            if args[0] == "init":
                return b""
            self.assertEqual(args[:2], ("destroy", "-auto-approve"))
            self.assertEqual(read_journal(self.path)[self.arn].run_id, self.run_id)
            self.state(runner)

        with patch.object(runner, "command", side_effect=execute) as command:
            with runner.reserve() as lock:
                runner.destroy(lock, Mock(), run, console=None, data_directory=runner.runtime / "provider-data")
        self.assertEqual([call.args[1] for call in command.call_args_list], ["init", "destroy"])
