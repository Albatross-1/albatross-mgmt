import asyncio
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from app.deployment_console import ConsoleSpool, DashboardConsole, ansible_task_names, public_line, record, spool_path
from app.deployments.console import deployment_console
from app.terraform_execution import ExecutionError, TerraformExecutor


class ConsoleRecorderTests(TestCase):
    def test_dashboard_streams_plan_and_apply_but_keeps_the_machine_readable_plan_private(self):
        runner = SimpleNamespace(executable="terraform-fixture", root=Path.cwd(), environment={})
        lock = SimpleNamespace(fileno=lambda: 7)
        console = SimpleNamespace(publish=Mock())
        with (patch("app.terraform_execution.relay_command", return_value=0) as relay,
              patch("app.terraform_execution.subprocess.run", return_value=SimpleNamespace(stdout=b"plan", stderr=b"Error: invalid plan\n")) as run):
            self.assertEqual(TerraformExecutor.command(runner, lock, "plan", "-no-color", failure="plan_failed",
                                                        console=console), b"")
            self.assertEqual(TerraformExecutor.command(runner, lock, "show", "-json", "fixture.tfplan",
                                                        failure="plan_failed", console=console), b"plan")
        relay.assert_called_once()
        self.assertEqual(relay.call_args.args, (("terraform-fixture", "plan", "-no-color"), console.publish))
        self.assertEqual(relay.call_args.kwargs["pass_fds"], (7,))
        self.assertEqual(run.call_args.kwargs["stderr"], subprocess.PIPE)
        console.publish.assert_called_once_with("stderr", "Error: invalid plan")

    def test_dashboard_keeps_terraform_error_and_hides_sensitive_output(self):
        with TemporaryDirectory() as temporary:
            spool = ConsoleSpool(spool_path(Path(temporary), "fixture"))
            spool.initialize()
            terraform = DashboardConsole(spool, "plan")
            ansible = DashboardConsole(spool, "start", tool="ansible")
            terraform.publish("stdout", "Plan: 3 to add, 0 to change, 0 to destroy.\n")
            terraform.publish("stderr", "Error: Invalid value for variable\n")
            terraform.publish("stderr", "  on public-dns.auto.tfvars line 1:\n")
            terraform.publish("stderr", "│  1: variable_with_secret = exposed-tfvar\n")
            terraform.publish("stderr", "Details: the hosted zone ID must begin with Z.\n")
            ansible.publish("stdout", "TASK [Configure Nginx] *****\n")
            ansible.publish("stderr", 'fatal: [web-a]: FAILED! => {"password":"hidden-secret"}\n')
            ansible.publish("stderr", "-----BEGIN OPENSSH PRIVATE KEY-----\n")
            ansible.publish("stderr", "hidden-key-content\n")
            ansible.publish("stderr", "-----END OPENSSH PRIVATE KEY-----\n")
            ansible.publish("stdout", "PLAY RECAP *****\n")
            events = [json.loads(value) for _, _, value in spool.read(None)[1]]
            self.assertEqual([(row["tool"], row["stream"], row["text"]) for row in events], [
                ("terraform", "stdout", "Plan: 3 to add, 0 to change, 0 to destroy."),
                ("terraform", "stderr", "Error: Invalid value for variable"),
                ("terraform", "stderr", "  on public-dns.auto.tfvars line 1:"),
                ("terraform", "stderr", "Details: the hosted zone ID must begin with Z."),
                ("ansible", "stdout", "TASK [Configure Nginx] *****"),
                ("ansible", "stderr", 'fatal: [web-a]: FAILED! => {"password":[민감값 가림]'),
                ("ansible", "stderr", "[민감값 가림]"),
                ("ansible", "stdout", "PLAY RECAP *****"),
            ])

    def test_nonempty_backup_bucket_records_only_the_bucket_and_failure_reason(self):
        runner = SimpleNamespace(executable="terraform-fixture", root=Path.cwd(), environment={})
        lock = SimpleNamespace(fileno=lambda: 7)
        public = []
        console = SimpleNamespace(append=lambda kind, **event: public.append((kind, event)))

        def relay(_command, publish, **_options):
            publish("stderr", "Error: deleting S3 Bucket (albatross-test): StatusCode: 409, "
                    "RequestID: hidden, api error BucketNotEmpty: The bucket is not empty")
            return 1

        with (patch("app.terraform_execution.relay_command", side_effect=relay),
              self.assertRaises(ExecutionError) as failure):
            TerraformExecutor.command(runner, lock, "apply", "destroy.tfplan", failure="destroy_failed", console=console)

        self.assertEqual((failure.exception.code, failure.exception.aws_id),
                         ("backup_bucket_not_empty", "albatross-test"))
        self.assertEqual(public, [("log", {"stream": "stderr", "text": "S3 albatross-test: BucketNotEmpty"})])

    def test_subprocess_keeps_terminal_output_but_spools_only_public_fragments(self):
        with TemporaryDirectory() as temporary:
            spool = ConsoleSpool(spool_path(Path(temporary), "rocky"))
            out, err = SimpleNamespace(buffer=io.BytesIO()), SimpleNamespace(buffer=io.BytesIO())
            command = 'import sys; print("aws_subnet.web: Creating..."); print("Error: password=private-fixture", file=sys.stderr); sys.exit(4)'
            with (patch.dict("app.deployment_console.TOOLS", {"terraform": sys.executable}),
                  patch("app.deployment_console.sys.stdout", out), patch("app.deployment_console.sys.stderr", err)):
                self.assertEqual(record(spool, "fixture", "terraform", ["-c", command]), 4)

            _, rows = spool.read(None)
            self.assertIn(b"private-fixture", err.buffer.getvalue())
            self.assertNotIn("private-fixture", str(rows))
            payloads = [json.loads(payload) for _, _, payload in rows]
            self.assertEqual((payloads[0]["status"], payloads[-1]["status"], payloads[-1]["exit_code"]),
                             ("running", "failed", 4))
            self.assertEqual({(row["stream"], row["text"]) for row in payloads[1:-1]}, {
                ("stdout", "aws_subnet.web: Creating..."),
                ("stderr", "Error: see the original Terraform console for details."),
            })

    def test_dynamic_labels_and_tool_payloads_are_excluded(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "deploy.yml").write_text("- name: Nginx 설치\n- name: 비밀 설정 {{ secret }}\n", encoding="utf-8")
            names = ansible_task_names(directory)
        self.assertIn("Nginx 설치", public_line("ansible", "TASK [Nginx 설치] ********", names))
        self.assertNotIn("dynamic-fixture", public_line("ansible", "TASK [비밀 설정 dynamic-fixture] ********", names))
        self.assertEqual(public_line("ansible", 'fatal: [web-a]: FAILED! => {"secret":"fixture"}'), "fatal: [web-a]")
        self.assertIsNone(public_line("aws", '{"AccessKeyId":"fixture"}'))
        self.assertEqual(public_line("terraform", 'aws_subnet.web["secret-key"]: Creation complete after 2s [id=secret-id]'),
                         "aws_subnet.web[*]: Creation complete after 2s")
        self.assertEqual(public_line("terraform", 'module.network["private-key"].aws_nat_gateway.zone[0]: Still creating... [10s elapsed]'),
                         "module.network[*].aws_nat_gateway.zone[0]: Still creating... [10s elapsed]")

    def test_cursor_before_retained_history_is_reset_without_reusing_ids(self):
        with TemporaryDirectory() as temporary:
            spool = ConsoleSpool(spool_path(Path(temporary), "rocky"))
            other_spool = ConsoleSpool(spool_path(Path(temporary), "ubuntu"))
            spool.initialize()
            self.assertEqual(other_spool.read(None), (False, []))
            with patch("app.deployment_console.MAX_EVENTS", 3):
                for _ in range(5):
                    spool.append("log", run_id="one", tool="ansible", text="ok: [web-a]")
            reset, rows = spool.read(1)
            self.assertTrue(reset)
            self.assertEqual([row[0] for row in rows], [3, 4, 5])
            self.assertEqual(spool.read(5), (False, []))


class DeploymentConsoleStreamTests(IsolatedAsyncioTestCase):
    async def test_stream_replays_after_cursor_and_sees_new_rows_without_reconnecting(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            spool = ConsoleSpool(spool_path(directory, "fixture-stack"))
            spool.initialize()
            spool.append("run", run_id="one", tool="terraform", status="running", exit_code=None)
            spool.append("log", run_id="one", tool="terraform", stream="stdout", text="aws_subnet.web: Creating...")
            request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False), state=SimpleNamespace())
            environment = {"MGMT_ENV": "prod", "AWS_REGION": "ap-northeast-2", "MGMT_AWS_PROJECT": "fixture-stack",
                           "MGMT_ANSIBLE_PROGRESS_DIR": str(directory / "ansible-progress"),
                           "MGMT_DEPLOY_CONSOLE_DIR": str(directory)}
            with patch.dict(os.environ, environment, clear=True):
                response = await deployment_console("fixture-stack", request, last_event_id="1", after=0)
                stream = response.body_iterator
                try:
                    self.assertEqual(response.headers["x-accel-buffering"], "no")
                    self.assertIn("event: ready", await asyncio.wait_for(anext(stream), 2))
                    replay = await asyncio.wait_for(anext(stream), 2)
                    self.assertIn("id: 2\nevent: log", replay)
                    pending = asyncio.create_task(anext(stream))
                    await asyncio.sleep(0.1)
                    self.assertFalse(pending.done())
                    spool.append("run", run_id="one", tool="terraform", status="succeeded", exit_code=0)
                    self.assertIn("id: 3\nevent: run", await asyncio.wait_for(pending, 2))
                finally:
                    await stream.aclose()

    async def test_stream_stops_when_the_session_is_revoked(self):
        with TemporaryDirectory() as temporary:
            environment = {"MGMT_ENV": "prod", "AWS_REGION": "ap-northeast-2",
                           "MGMT_AWS_PROJECT": "fixture-stack", "MGMT_DEPLOY_CONSOLE_DIR": temporary}
            session_digest = bytes(32)
            request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False),
                                      state=SimpleNamespace(console_session_digest=session_digest))
            with (patch.dict(os.environ, environment, clear=True),
                  patch("app.deployments.console.monotonic", side_effect=[0, 5]),
                  patch("app.deployments.console.session_is_active", return_value=False) as active):
                response = await deployment_console("fixture-stack", request, last_event_id=None, after=None)
                self.assertIn("event: ready", await anext(response.body_iterator))
                with self.assertRaises(StopAsyncIteration):
                    await anext(response.body_iterator)
                active.assert_called_once_with(session_digest)
