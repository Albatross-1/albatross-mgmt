import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, call, patch
from uuid import uuid4

from botocore.exceptions import ClientError
from fastapi import BackgroundTasks

from app import terraform_api as api, terraform_telegram as telegram
from app.terraform_configurations import ConfigurationPlanRequest
from app.terraform_execution import TerraformExecutor, TerraformTarget
from tests.test_terraform_configurations import History


class TelegramApplyTests(TestCase):
    token = "123456:fixture-not-a-token"
    chat = "-1000012345,234567"
    prefix = telegram.DEFAULT_PREFIX

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.secret = self.root / "telegram.json"
        self.enterContext(patch.object(telegram, "SECRET_FILE", self.secret))
        self.write_settings()
        for name in ("target-v2-amazon", "target-v2-ubuntu", "other"):
            (self.root / name).mkdir()
            (self.root / name / "main.tf").write_text("")
        self.stack = "fixture-telegram"
        state = self.root / "state"
        state.mkdir()
        target = TerraformTarget(stack_id=self.stack, project="fixture", region="eu-west-1",
                                 root=state, lineage=uuid4())
        (state / "terraform.tfstate").write_text(json.dumps({
            "lineage": str(target.lineage), "serial": 0, "resources": [], "outputs": {},
        }))
        self.runner = TerraformExecutor(target, self.root, "terraform")
        self.store = History()
        self.enterContext(patch.dict(os.environ, MGMT_TERRAFORM_CONFIGURATIONS_DIR=str(self.root)))
        self.enterContext(patch.object(api, "runner_and_store", return_value=(self.runner, self.store)))
        self.enterContext(patch.object(api, "guard_terraform"))
        self.enterContext(patch.object(self.runner, "prepare_isolated_root"))
        self.console = self.enterContext(patch("app.terraform_execution.dashboard_console")).return_value
        self.aws = self.enterContext(patch.object(self.runner, "aws_session"))
        self.ssm = self.aws.return_value.client.return_value
        self.command = self.enterContext(patch.object(self.runner, "command", side_effect=self.terraform))
        self.plan = {
            "format_version": "1.2", "complete": True, "applyable": True,
            "variables": {"telegram_ssm_prefix": {"value": self.prefix}},
            "resource_changes": [{"address": 'aws_instance.monitoring["a"]', "mode": "managed",
                                  "type": "aws_instance", "name": "monitoring", "change": {"actions": ["create"]}}],
        }
        self.names = [self.prefix + "/bot-token", self.prefix + "/chat-id"]
        self.ssm.get_parameters.return_value = {"Parameters": [], "InvalidParameters": self.names}
        self.order = Mock()
        self.order.attach_mock(self.ssm, "ssm")
        self.order.attach_mock(self.command, "command")

    def write_settings(self, **changes):
        config = dict(generation=str(uuid4()), token=self.token, chat=self.chat, prefix="")
        self.secret.write_text(json.dumps({**config, **changes}))
        self.secret.chmod(0o600)

    def terraform(self, _lock, operation, *args, **kwargs):
        if operation == "plan":
            self.runner.configuration_plan.touch()
        if operation == "show":
            return json.dumps(self.plan).encode()
        return b""

    def prepare(self, name="target-v2-amazon"):
        tasks = BackgroundTasks()
        preview = api.prepare_configuration_plan(self.stack, ConfigurationPlanRequest(configuration_id=name), tasks)
        asyncio.run(tasks())
        self.assertFalse(self.ssm.mock_calls)
        return self.runner.read_configuration_plan(preview.plan_id).preview

    def confirm(self, preview):
        tasks = BackgroundTasks()
        api.confirm_configuration_plan(self.stack, preview.plan_id, api.EmptyRequest(), tasks)
        asyncio.run(tasks())
        return self.store.detail(self.stack, preview.plan_id)

    def assert_redacted(self):
        public = str(self.console.mock_calls) + str(self.command.mock_calls) + str(self.store.runs)
        public += str(self.runner.environment) + repr(telegram.settings())
        for path in self.root.rglob("*"):
            if path.is_file() and path != self.secret:
                public += path.read_text()
        for private in (self.token, self.chat):
            self.assertNotIn(private, public)

    def test_only_confirm_writes_both_secure_strings_before_apply_and_replay_does_not_write(self):
        preview = self.prepare()
        self.assertTrue(preview.telegram_sync)
        self.assertNotIn("generation", preview.model_dump_json())
        self.assert_redacted()
        self.assertEqual(self.confirm(preview).status, "succeeded")
        self.assertEqual(self.confirm(preview).status, "succeeded")
        self.aws.return_value.client.assert_called_once_with("ssm", region_name="eu-west-1")
        self.ssm.get_parameters.assert_called_once_with(Names=self.names, WithDecryption=True)
        self.assertEqual(self.ssm.put_parameter.call_args_list, [
            call(Name=name, Value=value, Type="SecureString", Overwrite=False)
            for name, value in zip(self.names, (self.token, self.chat))
        ])
        self.assertEqual([c[0] for c in self.order.mock_calls][-3:],
                         ["ssm.put_parameter", "ssm.put_parameter", "command"])
        self.assertEqual(self.command.call_args.args[1], "apply")
        self.assert_redacted()

    def test_ubuntu_same_parameters_are_untouched_and_destroy_does_not_sync(self):
        self.ssm.get_parameters.return_value = {"Parameters": [
            {"Name": name, "Type": "SecureString", "Value": value}
            for name, value in zip(self.names, (self.token, self.chat))
        ][::-1]}
        preview = self.prepare("target-v2-ubuntu")
        self.assertEqual(self.confirm(preview).status, "succeeded")
        self.ssm.put_parameter.assert_not_called()
        tasks = BackgroundTasks()
        with patch.object(self.runner, "destroy", side_effect=lambda lock, store, run, *a, **kw: run) as destroy:
            api.destroy(self.stack, tasks)
            asyncio.run(tasks())
            destroy.assert_called_once()
        self.ssm.get_parameters.assert_called_once()
        self.ssm.put_parameter.assert_not_called()

    def test_operator_and_plan_must_agree_on_nondefault_prefix_and_only_changed_value_is_written(self):
        prefix = "/custom/telegram"
        self.plan["variables"]["telegram_ssm_prefix"]["value"] = prefix
        self.assertEqual(self.prepare().error, "telegram_prefix_mismatch")
        self.write_settings(prefix=prefix, chat=self.chat.replace(",", ", "))
        self.ssm.get_parameters.return_value = {"Parameters": [
            {"Name": prefix + "/bot-token", "Value": "old", "Type": "SecureString"},
            {"Name": prefix + "/chat-id", "Value": self.chat, "Type": "SecureString"},
        ]}
        self.assertEqual(self.confirm(self.prepare()).status, "succeeded")
        self.ssm.put_parameter.assert_called_once_with(Name=prefix + "/bot-token", Type="SecureString",
                                                       Value=self.token, Overwrite=True)

    def test_empty_settings_keep_existing_ssm_even_if_file_is_added_after_plan(self):
        self.secret.unlink()
        preview = self.prepare()
        self.assertFalse(preview.telegram_sync)
        self.write_settings()
        self.assertEqual(self.confirm(preview).status, "succeeded")
        self.aws.assert_not_called()

    def test_incomplete_invalid_or_insecure_settings_block_only_monitoring_creation(self):
        for values in ({"chat": ""}, {"token": ""}, {"token": "bot"}, {"chat": "12345,wrong"}):
            self.write_settings(**values)
            self.assertEqual(self.prepare().error, "telegram_invalid")
        self.write_settings()
        self.secret.chmod(0o644)
        self.assertEqual(self.prepare().error, "telegram_invalid")
        self.assertFalse(self.prepare("other").telegram_sync)
        self.plan["resource_changes"][0]["change"]["actions"] = ["update"]
        self.assertFalse(self.prepare().telegram_sync)
        self.plan["resource_changes"][0]["change"]["actions"] = ["delete", "create"]
        self.assertEqual(self.prepare().error, "apply_destructive")
        self.aws.assert_not_called()

    def test_rotated_settings_require_fresh_review(self):
        preview = self.prepare()
        self.write_settings()
        run = self.confirm(preview)
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "telegram_changed"))
        self.assertFalse(self.ssm.mock_calls)
        self.assertNotIn("apply", [c.args[1] for c in self.command.call_args_list])

    def test_partial_write_failure_is_redacted_and_stops_apply(self):
        self.ssm.put_parameter.side_effect = [None, ClientError({
            "Error": {"Code": "AccessDenied", "Message": self.token + self.chat}}, "PutParameter")]
        run = self.confirm(self.prepare())
        self.assertEqual((run.status, run.events[-1].evidence), ("failed", "telegram_sync_failed"))
        self.assertIsNone(self.runner.stored_configuration_plan())
        self.assertFalse(self.runner.configuration_root(run.run_id).exists())
        self.assertNotIn("apply", [c.args[1] for c in self.command.call_args_list])
        self.assert_redacted()
        # SSM writes are not atomic. A fresh approval must repair just the missing half.
        self.ssm.reset_mock(side_effect=True)
        self.ssm.get_parameters.return_value = {
            "Parameters": [{"Name": self.names[0], "Type": "SecureString", "Value": self.token}],
            "InvalidParameters": [self.names[1]],
        }
        self.assertEqual(self.confirm(self.prepare()).status, "succeeded")
        self.ssm.put_parameter.assert_called_once_with(Name=self.names[1], Type="SecureString",
                                                       Value=self.chat, Overwrite=False)
        self.assert_redacted()

    def test_never_overwrite_unreadable_or_nonsecret_parameters(self):
        for params in ([], [{"Name": self.names[0], "Type": "String", "Value": "unrelated"}]):
            self.ssm.get_parameters.return_value = {"Parameters": params, "InvalidParameters": [self.names[1]]}
            with self.assertRaisesRegex(telegram.TelegramError, "telegram_sync_failed"):
                telegram.sync_parameters(self.aws.return_value, "eu-west-1", telegram.settings().generation)
        self.ssm.put_parameter.assert_not_called()

    def test_install_settings_through_approved_apply_to_both_grafana_boot_scripts(self):
        repo = Path(__file__).resolve().parents[2]
        base = self.root / "install"
        path = base / "ops/secrets/console-auth/telegram.json"
        path.parent.mkdir(mode=0o700, parents=True)
        env = base / ".env"
        env.write_text(f"TELEGRAM_BOT_TOKEN={self.token}\nTELEGRAM_CHAT_ID={self.chat}\n")
        command = [sys.executable, str(repo / "deploy/scripts/compose_settings.py"), "--file", str(env),
                   "--runtime-defaults"]
        with patch.object(telegram, "SECRET_FILE", path):
            subprocess.run(command, env={}, check=True, capture_output=True)
            preview = self.prepare()
            subprocess.run(command, env={}, check=True, capture_output=True)
            self.assertEqual(self.confirm(preview).status, "succeeded")
        values = {c.kwargs["Name"]: c.kwargs["Value"] for c in self.ssm.put_parameter.call_args_list}
        for os_name in ("amazon", "ubuntu"):
            source = repo / f"terraform/target-v2-{os_name}/monitoring"
            script = (source / "setup.sh.tftpl").read_text()
            script = script[script.index("tg() {"):script.index("unset TG_TOKEN")]
            script = script.replace("${region}", "eu-west-1").replace("${telegram_prefix}", self.prefix)
            script = script.replace("/etc/albatross-mon/", "./").replace("/opt/albatross/", "./")
            script = script.replace("/tmp/tg-extra.yml", "./tg-extra.yml")
            mock = """
aws() {
    [[ "$1 $2 $3 $4 $5 $7" == "ssm get-parameter --region eu-west-1 --name --with-decryption" ]] || return 1
    case "$6" in
        /albatross-amazon/telegram/bot-token) echo "$TOKEN";;
        /albatross-amazon/telegram/chat-id) echo "$CHAT";;
        *) return 1;;
    esac
}
sleep() { return 1; }
"""
            work = self.root / os_name
            alert = work / "grafana/provisioning/alerting"
            alert.mkdir(parents=True)
            (alert / "policies.yml").touch()
            (work / "telegram.yml").write_bytes((source / "grafana/telegram.yml").read_bytes())
            result = subprocess.run(["bash", "-eu"], input=mock + script, cwd=work, check=True, timeout=4,
                                    text=True, capture_output=True, env={"TOKEN": values[self.names[0]],
                                                                      "CHAT": values[self.names[1]]})
            generated = (work / "grafana.env").read_text()
            self.assertIn("TELEGRAM_BOT_TOKEN=" + self.token, generated)
            self.assertIn("TELEGRAM_CHAT_ID=-1000012345", generated)
            contact = (alert / "telegram.yml").read_text()
            self.assertIn('chatid: "234567"', contact)
            self.assertIn('bottoken: "$TELEGRAM_BOT_TOKEN"', contact)
            self.assertNotIn(self.token, result.stdout + result.stderr + contact)
