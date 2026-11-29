import os
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from app.terraform_source_protocol import MAX_OUTPUT_BYTES

try:
    if sys.platform != "linux":
        raise ImportError
    from app.terraform_source_worker import plan, read_output, source_policy
except ImportError:
    plan = None


@skipUnless(plan, "Requires the Linux worker and requirements-terraform-source.txt")
class TerraformWorkerTests(TestCase):
    def test_parses_hcl_json_and_rejects_external_features(self):
        def policy(content, path="main.tf"):
            return source_policy([{"path": path, "content": content}])

        self.assertEqual(policy('{"resource":{"terraform_data":{"qa":{"input":"hello"}}}}', "main.tf.json"), (False, False, None))
        self.assertEqual(policy('resource "aws_lb_listener_rule" "qa" { action {} }'), (True, False, None))
        for hcl in ('module "qa" { source = "./child" }', 'terraform { backend "s3" {} }',
                    'resource "terraform_data" "qa" { provisioner "local-exec" {} }',
                    'data "external" "qa" {}'):
            with self.subTest(hcl=hcl):
                self.assertIsNotNone(policy(hcl)[2])

    def test_output_retains_summary_when_truncated(self):
        output = read_output(BytesIO(b"a" * (MAX_OUTPUT_BYTES + 1) + b"\nPlan: 124 to add, 0 to change, 0 to destroy.\n"))
        self.assertIn("[Terraform output truncated]", output)
        self.assertTrue(output.endswith("Plan: 124 to add, 0 to change, 0 to destroy.\n"))

    @skipUnless(os.getenv("ALBATROSS_PREVIEW_BWRAP") and os.getenv("ALBATROSS_PREVIEW_TERRAFORM"),
                "Requires real bubblewrap and Terraform test binaries")
    def test_actual_sandbox_plan_and_native_error(self):
        bwrap = Path(os.environ["ALBATROSS_PREVIEW_BWRAP"])
        terraform = Path(os.environ["ALBATROSS_PREVIEW_TERRAFORM"])
        with TemporaryDirectory() as scratch:
            mirror = Path(scratch) / "mirror"
            mirror.mkdir()
            host_file = Path(scratch) / "host-only"
            host_file.write_text("host-only")
            hcl = f'resource "terraform_data" "qa" {{\n input = fileexists("{host_file}")\n}}\n'
            output = plan([{"path": "main.tf", "content": hcl}], bwrap, terraform, mirror, ({}, {}))
            self.assertEqual(output["status"], "ready", output)
            self.assertIn("input  = false", output["stdout"])
            self.assertIn("1 to add", output["stdout"])
            broken = 'variable "qa" {\n  default =\n}\n'
            output = plan([{"path": "variables.tf", "content": broken}], bwrap, terraform, mirror, ({}, {}))
            self.assertEqual(output["status"], "failed", output)
            self.assertIn("on variables.tf line", output["stderr"])
            self.assertEqual(output["diagnostics"][0]["file"], "variables.tf")
            self.assertIsInstance(output["diagnostics"][0]["line"], int)
