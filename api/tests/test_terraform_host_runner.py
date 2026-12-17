"""VM 실행기의 소켓 경로 변환과 기존 스택 호환성을 확인한다."""

import os
import runpy
import sys
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.terraform_configurations import snapshot_source


@skipUnless(sys.platform == "linux", "호스트 실행기는 Linux에서 동작한다.")
class HostRunnerTests(TestCase):
    def setUp(self):
        script = Path(__file__).resolve().parents[2] / "deploy/scripts/terraform-sandbox.py"
        self.command = runpy.run_path(str(script))["host_command"]
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.settings = SimpleNamespace(terraform="/usr/local/bin/terraform", ca=None)
        mounts = {Path("/srv/stacks"): self.root}
        self.enterContext(patch.dict(self.command.__globals__, {"mount_paths": lambda _: mounts}))
        self.paths = [self.root / name for name in ("work", "state", "exchange", "cache")]
        self.work, self.state, self.exchange, self.cache = self.paths
        for folder in self.paths:
            folder.mkdir()
        self.request = {
            "paths": [str(Path("/srv/stacks") / p.name) for p in self.paths],
            "env": {"AWS_REGION": "ap-northeast-2", "TF_VAR_project": "lab"},
            "key": True,
        }
        self.public_key = self.root / "team.pub"
        self.public_key.write_text("ssh-ed25519 team-public-key\n")
        mounts[Path("/opt/albatross/team-terraform.pub")] = self.public_key
        opened = self.enterContext(ExitStack())
        self.fds = []
        for path in [*self.paths, self.public_key]:
            fd = os.open(path, os.O_RDONLY)
            opened.callback(os.close, fd)
            self.fds.append(fd)

    def invoke(self, *args):
        return self.command(self.settings, list(args), self.fds, self.request)

    def test_saved_plan_and_state_use_the_original_host_paths(self):
        state = "-state=/state/terraform.tfstate"
        out = "-out=/exchange/plan"
        value = "-var=literal=/exchange/plan"
        plan = str(self.exchange / "plan")
        state_file = self.state / "terraform.tfstate"
        state_file.write_text("original")
        args, cwd, env = self.invoke("plan", state, value, out)
        self.assertEqual(args, [self.settings.terraform, "plan", f"-state={state_file}", value, f"-out={plan}"])
        self.assertEqual(cwd, self.work)
        self.assertEqual(env["TF_DATA_DIR"], str(self.work / ".albatross-terraform"))
        self.assertEqual(env["TF_PLUGIN_CACHE_DIR"], str(self.cache))
        self.assertEqual(env["TF_VAR_ssh_public_key_file"], str(self.public_key))
        self.assertIn("/usr/bin", env["PATH"].split(":"))
        # 인수만 대조한다. 호스트에 apply나 destroy 명령을 보내지 않는다.
        self.assertEqual(self.invoke("show", "-json", "/exchange/plan")[0][-1], plan)
        self.assertEqual(self.invoke("apply", state, "/exchange/plan")[0][-2:], [f"-state={state_file}", plan])
        self.assertEqual(self.invoke("destroy", state)[0][-1], f"-state={state_file}")
        self.assertEqual(state_file.read_text(), "original")

    def test_generic_folder_does_not_inherit_team_key_or_arbitrary_socket_env(self):
        self.request["env"] = {"AWS_ACCESS_KEY_ID": "sample", "PATH": "/untrusted"}
        for operation in ("init", "show", "plan"):
            _, _, env = self.invoke(operation)
            self.assertEqual("AWS_ACCESS_KEY_ID" in env, operation == "plan")
            self.assertNotIn("TF_VAR_ssh_public_key_file", env)
            self.assertNotIn("TF_VAR_ssh_public_key", env)
            self.assertNotIn("/untrusted", env["PATH"])

    def test_other_stacks_descriptor_is_rejected(self):
        self.fds[1] = self.fds[0]
        with self.assertRaises(ValueError):
            self.invoke("plan")

    def test_legacy_provider_link_reuses_stack_cache(self):
        relative = Path("registry.terraform.io/hashicorp/aws/6.75.0/linux_amd64")
        cached = self.cache / relative
        cached.mkdir(parents=True)
        link = self.work / ".albatross-terraform/providers" / relative
        link.parent.mkdir(parents=True)
        link.symlink_to(Path("/cache") / relative)
        self.invoke("show")
        self.assertTrue(link.samefile(cached))
        self.invoke("plan")
        self.assertTrue(link.samefile(cached))

    def test_snapshot_keeps_owner_execute_permission_for_scripts(self):
        source = self.root / "catalog"
        source.mkdir()
        (source / "main.tf").touch(mode=0o600)
        (source / "setup.sh").touch(mode=0o755)
        snapshot_source(source, self.work)
        self.assertEqual((self.work / "setup.sh").stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.work / "main.tf").stat().st_mode & 0o777, 0o600)
