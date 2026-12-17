"""Terraform local-exec 하위 Ansible 로그가 저장되기 전의 공개 범위를 확인한다."""

import json
import os
import shutil
import shlex
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.deployment_console import ConsoleSpool, DashboardConsole, spool_path
from app.terraform_execution import ExecutionError, TerraformExecutor
from app import terraform_sandbox
from tests import start_terraform_sandbox


class LocalExecConsoleTests(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.spool = ConsoleSpool(spool_path(folder, "fixture-stack"))
        self.spool.initialize()
        self.console = DashboardConsole(self.spool, "fixture-run")

    def emit(self, *lines, operation="apply", failure="apply_failed"):
        def relay(_command, publish, **_options):
            for line in lines:
                if isinstance(line, tuple):
                    publish(*line)
                else:
                    publish("stdout", line)
            return 0

        with patch("app.terraform_execution.relay_command", side_effect=relay):
            TerraformExecutor.run_command(
                SimpleNamespace(fileno=lambda: 5), operation, ("terraform", operation), {}, Path.cwd(),
                isolated=True, failure=failure, timeout=10, console=self.console,
            )
        events = [json.loads(raw) for _, kind, raw in self.spool.read(0)[1] if kind == "log"]
        self.assertTrue(all(e["tool"] == "terraform" and e["run_id"] == "fixture-run" for e in events))
        return [e["text"] for e in events]

    def test_apply_preserves_playbook_lines_and_context_before_the_recap(self):
        address = 'module.web["hidden-zone"].null_resource.deploy[0] (local-exec): '
        shown = "module.web[*].null_resource.deploy[0] (local-exec): "
        play = [
            "PLAY [web] *****", "TASK [Nginx 설치] *****", "changed: [web-a]",
            '    "msg": "패키지 설치 완료"', "RUNNING HANDLER [reload] *****", "ok: [web-a]",
            "skipping: [web-b]", "PLAY RECAP *****", "web-a   : ok=3 changed=1 failed=0",
        ]
        text = self.emit(
            "null_resource.deploy: Creating...",
            address + 'Executing: ["/bin/sh" "-c" "ansible-playbook -i inventory.yml site.yml -e hidden-args"]',
            address + "\x1b[33m[WARNING]: inventory check\x1b[0m",
            *(address + line + "\n" for line in play),
            "null_resource.deploy: Creation complete after 2s [id=hidden-id]",
        )
        self.assertEqual(text, [
            "null_resource.deploy: Creating...", shown + "[WARNING]: inventory check",
            *(shown + line for line in play), "null_resource.deploy: Creation complete after 2s",
        ])

    def test_interleaved_resources_mask_independent_private_keys_and_tokens_before_storage(self):
        one = 'terraform_data.deploy["first"] (local-exec): '
        two = 'terraform_data.deploy["second"] (local-exec): '
        text = self.emit(
            one + "TASK [first server] *****", two + "PLAY [second server] *****",
            one + "-----BEGIN OPENSSH PRIVATE KEY-----",
            two + 'ok: [host] => {"token":"hidden-1", "msg":"preserved", "password":"hidden-2"}',
            one + "hidden-3", two + "ok: [host]", one + "-----END OPENSSH PRIVATE KEY-----",
            one + "    cloudflare_api_key: hidden-4",
            one + "tailscale_auth_key=hidden-5", one + "https://user:hidden-6@example.test/path",
            one + "Bearer hidden-7", one + "AKIA1234567890ABCDEF", one + "tskey-auth-hidden-8",
            one + "github_pat_hidden9", one + "TASK [정상 진행] *****",
        )
        payloads = str(self.spool.read(0))
        for private in ("hidden", "AKIA1234567890ABCDEF", "BEGIN OPENSSH", "END OPENSSH"):
            self.assertNotIn(private, payloads)
        self.assertIn("preserved", payloads)
        self.assertIn("민감값 가림", payloads)
        self.assertTrue(any(row.endswith("ok: [host]") for row in text))
        self.assertTrue(text[-1].endswith("TASK [정상 진행] *****"))

    def test_destroy_keeps_error_but_not_wrapped_command_or_repeated_output(self):
        origin = "null_resource.cleanup (local-exec): "
        text = self.emit(
            origin + 'Executing: ["/bin/sh" "-c" "ansible-playbook cleanup.yml"]',
            origin + 'fatal: [web] => {"msg": "service offline", "password": "hidden-1"}',
            ("stderr", "Error: local-exec provisioner error"),
            ("stderr", '  with null_resource.cleanup["hidden-index"],'),
            ("stderr", "  12:   provisioner \"local-exec\" {"),
            ("stderr", "Error running command 'ansible-playbook -e"),
            ("stderr", "hidden-2 cleanup.yml': exit status 2."),
            ("stderr", "Output: "),
            ("stderr", "fatal: [web] => service offline hidden-3"),
            ("stderr", "Error: a separate failure"),
            operation="apply", failure="destroy_failed",
        )
        self.assertIn("Error: local-exec provisioner error", text)
        self.assertIn("Error: a separate failure", text)
        self.assertEqual(str(text).count("service offline"), 1)
        self.assertIn("exit status 2", str(text))
        self.assertNotIn("hidden", str(text))

    def test_shell_output_and_plan_remain_private_and_context_expires(self):
        prefix = "null_resource.job (local-exec): "
        text = self.emit(
            prefix + "Executing: [ansible-playbook site.yml]",
            prefix + "TASK [setup] *****",
            prefix + "Executing: [sh -c printenv]",
            prefix + "hidden-output", "output = hidden-plan",
            "null_resource.other (local-exec): hidden-other",
        )
        self.assertEqual(text, [prefix + "TASK [setup] *****"])
        text = self.emit(prefix + "hidden-next-command", operation="destroy", failure="destroy_failed")
        self.assertEqual(text, [prefix + "TASK [setup] *****"])
        text = self.emit(prefix + "TASK [hidden-plan] *****", operation="plan", failure="plan_failed")
        self.assertEqual(text, [prefix + "TASK [setup] *****"])

    def test_non_ansible_failure_keeps_diagnostics_and_masks_command_arguments(self):
        text = self.emit(
            "null_resource.job (local-exec): Executing: [sh -c hidden-command]",
            "null_resource.job (local-exec): hidden-shell-output",
            ("stderr", "Error: local-exec provisioner error"),
            ("stderr", "Error running command 'sh -c hidden-command': exit status 3. Output: missing file"),
            ("stderr", "permission denied"),
        )
        self.assertNotIn("hidden", str(text))
        self.assertEqual(text[-3:], ["local-exec: exit status 3", "missing file", "permission denied"])

    def test_ansible_command_arguments_and_inline_message_keep_other_result_fields(self):
        prefix = "terraform_data.node (local-exec): "
        text = self.emit(
            prefix + "TASK [test] *****",
            prefix + 'fatal: [node] => {"cmd": ["cloudflared", "--token", "hidden-cloud"], "rc": 1}',
            prefix + "changed: [node] => {'cmd': ['tailscale', '--authkey', 'hidden-tail'], 'rc': 0}",
            prefix + '    "msg": "password=hidden-word", "detail": "timeout", "token": "hidden-next"',
            prefix + '    "msg": "https://user:hidden@hidden@example.test/log", "result": "ok"',
            prefix + '    "cmd": "tailscale up --authkey hidden-key", "rc": 2',
        )
        self.assertNotIn("hidden", str(text))
        self.assertIn('"rc": 1', text[1])
        self.assertIn("'rc': 0", text[2])
        self.assertIn('"detail": "timeout"', text[3])
        self.assertIn('@example.test/log", "result": "ok"', text[4])
        self.assertIn('"rc": 2', text[5])

    def test_escaped_and_multiline_command_arrays_redact_only_the_right_argument(self):
        prefix = "terraform_data.web (local-exec): "
        other = "terraform_data.api (local-exec): "
        text = self.emit(
            prefix + "PLAY [web] *****",
            prefix + r'  "cmd": "result [\"tailscale\", \"--authkey\", \"hidden-nested\"]", "rc": 9',
            prefix + '  "cmd": [',
            prefix + '    "cloudflared",',
            prefix + '    "--token",',
            other + "TASK [API] *****",
            other + "ok: [other-node]",
            prefix + '    "hidden-separated",',
            prefix + '    "keep-this-argument"',
            prefix + '  ]',
        )
        self.assertNotIn("hidden", str(text))
        self.assertIn('"rc": 9', text[1])
        self.assertIn(other + "ok: [other-node]", text)
        self.assertIn(prefix + '    "keep-this-argument"', text)

    def test_wrapped_values_quotes_and_long_messages(self):
        prefix = 'module.db[0].terraform_data.setup (local-exec): '
        message = "설치 결과 " + "x" * 600
        text = self.emit(
            prefix + "PLAY [서버] *****",
            prefix + message,
            prefix + 'fatal: [web] => {"ansible_password": "hidden-\\"value", "rc": 7}',
            prefix + "    'ansible_become_pass': 'hidden-value', 'changed': False",
            prefix + '    "msg": "{\\"password\\": \\"hidden-other\\"}"',
            prefix + "    Authorization: Basic hidden-value",
            prefix + "    (censored due to no_log)",
            prefix + "-----BEGIN RSA PRIVATE KEY-----",
            prefix + "hidden-multiline",
            prefix + "-----END RSA PRIVATE KEY-----",
            prefix + "PLAY RECAP *****",
        )
        self.assertIn(prefix + message, text)
        self.assertNotIn("hidden", str(text))
        self.assertIn('"rc": 7', str(text))
        self.assertIn("'changed': False", str(text))
        self.assertIn(prefix + "    (censored due to no_log)", text)
        self.assertEqual(text[-1], prefix + "PLAY RECAP *****")

    @skipUnless(sys.platform == "linux" and shutil.which("terraform") and shutil.which("ansible-playbook"),
                "로컬 실행 검증에는 Linux, Terraform, Ansible이 필요합니다.")
    def test_real_playbook_in_temporary_builtin_terraform_resource(self):
        # 외부 공급자 없이 임시 디렉터리 안의 terraform_data와 localhost만 사용한다.
        folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        start_terraform_sandbox(self, folder)
        work, state, exchange, cache = [folder / d for d in ("work", "state", "exchange", "cache")]
        for path in (work, state, exchange, cache):
            path.mkdir()
        lock = self.enterContext((folder / "lock").open("wb"))
        playbook = shlex.quote(shutil.which("ansible-playbook"))
        command = f"{playbook} -i localhost, -c local site.yml -e test_input=dummy-argument"
        (work / "main.tf").write_text(
            'resource "terraform_data" "sample" {\n  provisioner "local-exec" {\n'
            f'    command = {json.dumps(command)}\n  }}\n}}\n'
        )
        (work / "site.yml").write_text(
            "- hosts: localhost\n  gather_facts: false\n  tasks:\n"
            "    - name: Console delivery check\n      ansible.builtin.debug:\n"
            "        msg:\n          password: dummy-password\n          detail: public-result\n"
            "    - name: Local error check\n      ansible.builtin.fail:\n        msg: public-failure\n"
        )

        def invoke(*args):
            launch = [sys.executable, terraform_sandbox.__file__, str(lock.fileno()),
                      str(work), str(state), str(exchange), str(cache), *args]
            env = {"MGMT_TERRAFORM_SANDBOX_SOCKET": os.environ["MGMT_TERRAFORM_SANDBOX_SOCKET"]}
            TerraformExecutor.run_command(lock, args[0], launch, env, work, isolated=True,
                                          failure="apply_failed", timeout=30, console=self.console)

        invoke("init", "-no-color", "-backend=false")
        invoke("plan", "-no-color", "-refresh=false", "-out=/exchange/plan")
        self.assertNotIn("TASK [", str(self.spool.read(0)))
        with self.assertRaises(ExecutionError):
            invoke("apply", "-no-color", "/exchange/plan")
        events = [json.loads(payload) for _, _, payload in self.spool.read(0)[1]]
        text = "\n".join(e["text"] for e in events)
        self.assertEqual(text.count("TASK [Console delivery check]"), 1)
        self.assertIn("public-result", text)
        self.assertIn("public-failure", text)
        self.assertIn("PLAY RECAP", text)
        self.assertIn("민감값 가림", text)
        self.assertNotIn("dummy-", text)
        self.assertTrue(any(e["stream"] == "stderr" and "local-exec" in e["text"] for e in events))
