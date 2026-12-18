import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "compose_settings.py"
SPEC = importlib.util.spec_from_file_location("compose_settings", SCRIPT)
settings = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(settings)


class ComposeSettingsTests(unittest.TestCase):
    def test_telegram_settings_are_private_optional_and_stable_across_update(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {}, clear=True):
            root = Path(folder)
            env = root / ".env"
            secret = root / "custom-ops/secrets/console-auth/telegram.json"
            secret.parent.mkdir(parents=True, mode=0o700)
            base = "MGMT_OPS_DIR=./custom-ops\nAWS_PROFILE=personal\nMGMT_PROMETHEUS_SSM_HOST=\n"
            token, chat = "123:dummy-credential", "-100000,234567"
            configured = base + f"TELEGRAM_BOT_TOKEN='{token}'\nTELEGRAM_CHAT_ID={chat} # group\n"

            def refresh(content, *options):
                env.write_text(content)
                result = subprocess.run([sys.executable, str(SCRIPT), "--file", str(env),
                                         "--runtime-defaults", *options], capture_output=True, text=True, check=True)
                self.assertEqual(env.read_text(), content)
                for private in (token, chat):
                    self.assertNotIn(private, result.stdout + result.stderr)

            refresh(base)
            refresh(configured, "--check")
            self.assertFalse(secret.exists())
            refresh(configured)
            self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
            first = json.loads(secret.read_text())
            self.assertEqual((first["token"], first["chat"]), (token, chat))
            refresh(configured)
            self.assertEqual(first, json.loads(secret.read_text()))
            refresh(configured + "TELEGRAM_SSM_PREFIX=/team/custom\n")
            self.assertNotEqual(first["generation"], json.loads(secret.read_text())["generation"])
            refresh(base)
            self.assertFalse(secret.exists())

    def test_observability_uses_the_same_ops_and_identity_as_each_vm(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {}, clear=True):
            base = Path(folder).resolve()
            env = base / ".env"
            values = {"MGMT_OPS_DIR": "./team/private-ops", "MGMT_GID": "1700", "AWS_PROFILE": "custom-profile"}
            ops = base / "team/private-ops"
            self.assertEqual(settings.monitoring_settings(env, values), {
                "ops": str(ops), "api_gid": 1700, "aws_home": str(ops / "aws"), "aws_profile": "custom-profile",
            })
            values["AWS_PROFILE"] = "albatross-team"
            self.assertEqual(settings.monitoring_settings(env, values), {
                "ops": str(ops), "api_gid": 1700, "aws_home": str(ops / "aws/login-home"), "aws_profile": "albatross",
            })

    def test_existing_monitoring_runner_is_detected_without_overwriting_vm_overrides(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {}, clear=True):
            run_dir = Path(folder)
            with patch.object(settings, "PROMETHEUS_SSM_PUBLICATION", run_dir):
                self.assertEqual(settings.monitoring_mount_change({}), {})
                (run_dir / "status.json").write_text('{"version":1,"stacks":{}}', encoding="utf-8")
                self.assertEqual(settings.monitoring_mount_change({}), {"MGMT_PROMETHEUS_SSM_HOST": str(run_dir)})
                self.assertEqual(settings.monitoring_mount_change({"MGMT_PROMETHEUS_SSM_HOST": "/custom/path"}), {})
                self.assertEqual(settings.monitoring_mount_change({"MGMT_PROMETHEUS_SSM_HOST": ""}), {})

    def test_upgrade_retains_each_vms_aws_connection(self):
        args = SimpleNamespace(legacy_images=None, legacy_ansible=None, legacy_terraform=None,
                               personal_recovery=None, check=False)
        for profile, has_manual, has_web, expected in (
            ("", True, False, "default"),
            ("", True, True, "albatross-team"),
            ("", False, True, "albatross-team"),
            ("course-account", True, True, "course-account"),
            ("default", True, True, "default"),
        ):
            with self.subTest(profile=profile, manual=has_manual, web=has_web):
                with TemporaryDirectory() as folder, patch.dict("os.environ", {"MGMT_OPS_DIR": ""}):
                    root = Path(folder)
                    env = root / ".env"
                    env.write_text(f"MGMT_IMAGE_TAG=latest\nAWS_PROFILE={profile}\n", encoding="utf-8")
                    aws = root / "ops" / "aws"
                    aws.mkdir(parents=True)
                    if has_manual:
                        (aws / "credentials").write_text("[default]\n", encoding="utf-8")
                    if has_web:
                        (aws / "login-home").mkdir()
                    settings.update(env, args)
                    self.assertEqual(settings.read(env)["AWS_PROFILE"], expected)

    def test_runtime_defaults_keep_an_explicit_profile_and_fill_an_absent_profile(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            env = root / ".env"
            (root / "ops" / "aws" / "login-home").mkdir(parents=True)
            base = "AWS_REGION=eu-west-1\nMGMT_PROMETHEUS_SSM_HOST=/srv/team/monitoring\n"
            command = [sys.executable, str(SCRIPT), "--file", str(env), "--runtime-defaults"]
            for given, expected in (
                (base + "AWS_PROFILE=training-profile\n", base + "AWS_PROFILE=training-profile\n"),
                (base, base + "AWS_PROFILE=albatross-team\n"),
            ):
                with self.subTest(profile=settings.entries(given).get("AWS_PROFILE")):
                    env.write_text(given, encoding="utf-8")
                    subprocess.run(command, check=True, capture_output=True, env={**os.environ, "MGMT_OPS_DIR": ""})
                    self.assertEqual(env.read_text(encoding="utf-8"), expected)

    def test_migrates_pins_and_optional_paths_without_replacing_operator_values(self):
        with TemporaryDirectory() as folder, patch.dict("os.environ", {"MGMT_OPS_DIR": ""}):
            base = Path(folder)
            env = base / ".env"
            original = (
                "COMPOSE_PROJECT_NAME=custom\nAWS_PROFILE=default\n"
                "MGMT_TEAM_AWS_CLI_HOST=/opt/aws-cli\nMGMT_OPS_DIR=./private\n"
                "MGMT_PERSONAL_RECOVERY=1\nMGMT_PERSONAL_BACKEND_PORT=18088\n"
                "MGMT_PROMETHEUS_SSM=1\nMGMT_HTTP_BIND=127.0.0.1\nMGMT_FE_IMAGE=existing/web:pin\n"
            )
            env.write_text(original, encoding="utf-8")
            (base / ".env.images").write_text(
                "MGMT_FE_IMAGE=old/web:pin\nMGMT_API_IMAGE=old/api:pin\nIGNORED=secret\n", encoding="utf-8"
            )
            ops = base / "private"
            ops.mkdir()
            (ops / "ansible-team.env").write_text("MGMT_ANSIBLE_WEB_STATE_HOST=/srv/work\n", encoding="utf-8")
            legacy_tf = base / "terraform.env"
            legacy_tf.write_text("MGMT_TERRAFORM_TARGETS_HOST=/srv/targets.json\n", encoding="utf-8")
            args = SimpleNamespace(legacy_images=None, legacy_ansible=None, legacy_terraform=legacy_tf,
                                   personal_recovery=None, check=True)

            self.assertGreater(settings.update(env, args), 0)
            self.assertEqual(env.read_text(encoding="utf-8"), original)
            self.assertFalse(env.with_name(".env.before-single-compose").exists())
            args.check = False
            self.assertGreater(settings.update(env, args), 0)
            self.assertEqual(env.with_name(".env.before-single-compose").read_text(encoding="utf-8"), original)
            result = settings.read(env)
            self.assertEqual(result["COMPOSE_PROJECT_NAME"], "custom")
            self.assertEqual(result["AWS_PROFILE"], "default")
            self.assertEqual(result["MGMT_FE_IMAGE"], "existing/web:pin")
            self.assertEqual(result["MGMT_API_IMAGE"], "old/api:pin")
            self.assertNotIn("IGNORED", result)
            self.assertEqual(result["COMPOSE_PROFILES"], "personal-recovery")
            self.assertEqual(result["MGMT_GATEWAY_PORT"], "18088")
            self.assertEqual(result["MGMT_PROMETHEUS_SSM_HOST"], "/run/albatross-prometheus-ssm")
            self.assertEqual(result["MGMT_ANSIBLE_WEB_STATE_HOST"], "/srv/work")
            self.assertEqual(result["MGMT_TERRAFORM_TARGETS_FILE"], "/run/terraform-targets.json")
            for key in ("MGMT_HTTP_BIND", "MGMT_PERSONAL_RECOVERY", "MGMT_PERSONAL_BACKEND_PORT", "MGMT_PROMETHEUS_SSM"):
                self.assertNotIn(key, result)
            self.assertEqual(settings.update(env, args), 0)

    def test_legacy_flags_respect_explicit_profiles_and_ssm_path(self):
        with TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text(
                "MGMT_IMAGE_TAG=v0.1.5\nMGMT_PERSONAL_RECOVERY=1\nCOMPOSE_PROFILES=\n"
                "MGMT_PROMETHEUS_SSM=1\nMGMT_PROMETHEUS_SSM_HOST=/srv/custom-ssm\n",
                encoding="utf-8",
            )
            args = SimpleNamespace(legacy_images=None, legacy_ansible=None, legacy_terraform=None,
                                   personal_recovery=None, check=False)
            self.assertEqual(settings.update(env, args), 2)
            result = settings.read(env)
            self.assertEqual(result["COMPOSE_PROFILES"], "")
            self.assertNotIn("MGMT_GATEWAY_PORT", result)
            self.assertEqual(result["MGMT_PROMETHEUS_SSM_HOST"], "/srv/custom-ssm")
            self.assertEqual(settings.update(env, args), 0)

    def test_personal_console_needs_no_second_port_and_preserves_legacy_values(self):
        with TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text("MGMT_IMAGE_TAG=stable\nMGMT_HTTP_PORT=8181\n", encoding="utf-8")
            args = SimpleNamespace(legacy_images=None, legacy_ansible=None,
                                   legacy_terraform=None, personal_recovery="true", check=False)
            settings.update(env, args)
            self.assertEqual(settings.read(env)["COMPOSE_PROFILES"], "personal-recovery")
            self.assertNotIn("MGMT_GATEWAY_PORT", settings.read(env))
            with env.open("a", encoding="utf-8") as stream:
                stream.write("MGMT_GATEWAY_PORT=18094\n")
            before = env.read_bytes()
            args.personal_recovery = None
            self.assertEqual(settings.update(env, args), 0)
            self.assertEqual(env.read_bytes(), before)

    def test_explicitly_disabling_recovery_returns_gateway_to_public_loopback_port(self):
        with TemporaryDirectory() as folder:
            env = Path(folder) / ".env"
            env.write_text(
                "MGMT_IMAGE_TAG=stable\nCOMPOSE_PROFILES=personal-recovery,db-recovery\n"
                "MGMT_GATEWAY_PORT=18087\nMGMT_HTTP_PORT=8080\n",
                encoding="utf-8",
            )
            args = SimpleNamespace(legacy_images=None, legacy_ansible=None,
                                   legacy_terraform=None, personal_recovery="false", check=False)
            settings.update(env, args)
            result = settings.read(env)
            self.assertEqual(result["COMPOSE_PROFILES"], "db-recovery")
            self.assertNotIn("MGMT_GATEWAY_PORT", result)
            self.assertEqual(settings.update(env, args), 0)


if __name__ == "__main__":
    unittest.main()
